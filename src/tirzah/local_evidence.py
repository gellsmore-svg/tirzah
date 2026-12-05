"""Opt-in, operator-scoped local proof of revision-pinned citations.

This is not the legacy MCP handler, an HTTP service, or baseline activation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from bson import ObjectId
from keturah import Registry, capability, manifest
from keturah.mcp import run_stdio_server
from pymongo.errors import DuplicateKeyError, PyMongoError

from tirzah.config import load_config
from tirzah.db.client import get_database
from tirzah.models.ingestion import TREE_STATUS_ACTIVE
from tirzah.retrieval.queries import search_nodes

OFFSET_UNIT = "unicode_code_point"
MAX_BYTES = 1024 * 1024
MAX_NODES = 2000
MAX_SCOPE = 16
MAX_PAGE = 16000


def _error(code: str) -> dict:
    return {"error": code}


def _object_id(value: object) -> ObjectId | None:
    return ObjectId(value) if isinstance(value, str) and ObjectId.is_valid(value) else None


def _current(db, source_id: ObjectId) -> dict | None:
    doc = db.documents.find_one({"_id": source_id})
    if not doc:
        return None
    source = doc.get("source") or {}
    epoch, checksum = doc.get("ingestion_epoch"), source.get("checksum_sha256")
    if not epoch or not checksum:
        return None
    trees = list(db.trees.find({
        "document_id": source_id, "ingestion_epoch": epoch, "status": TREE_STATUS_ACTIVE,
    }, {"_id": 1}).limit(2))
    if len(trees) != 1:
        return None
    tree_id = trees[0]["_id"]
    generation = doc.get("local_evidence_generation")
    key = f"{source_id}:{tree_id}:{epoch}:{checksum}"
    return {
        "key": f"{key}:{generation}" if generation else key,
        "generation": generation,
        "tree_id": tree_id,
        "epoch": epoch,
        "checksum": checksum,
        "source_path": source.get("path"),
    }


def register_revision(db, source_id: ObjectId, raw: bytes, *, association: str) -> dict:
    """Operator attests continuity to an existing logical document ID.

    Reuse the graph and its epoch. Save only exact, unambiguous mappings; a
    transformed/duplicate node never receives guessed source coordinates.
    """
    if not association.strip() or len(association) > 512:
        raise ValueError("An explicit source association note (1–512 characters) is required.")
    if len(raw) > MAX_BYTES:
        raise ValueError("Pilot source exceeds 1 MiB.")
    text = raw.decode("utf-8", errors="strict")
    current = _current(db, source_id)
    if not current or hashlib.sha256(raw).hexdigest() != current["checksum"]:
        raise ValueError("Source bytes do not match the current active ingestion.")
    if current["generation"]:
        raise ValueError("This ingestion uses parser-recorded spans; rebuild to regenerate them.")
    nodes = list(db.nodes.find(
        {"document_id": source_id, "tree_id": current["tree_id"],
         "ingestion_epoch": current["epoch"], "status": TREE_STATUS_ACTIVE},
        {"text": 1},
    ).limit(MAX_NODES + 1))
    if len(nodes) > MAX_NODES:
        raise ValueError("Pilot source has too many nodes.")
    spans = {}
    for node in nodes:
        part = node.get("text")
        if isinstance(part, str) and part:
            start = text.find(part)
            if start >= 0 and text.find(part, start + 1) == -1:
                spans[str(node["_id"])] = [start, start + len(part)]
    if not spans or current != _current(db, source_id):
        raise ValueError("No exact spans, or the active ingestion changed.")
    return _save_revision(db, source_id, current, text, spans, association)


def _save_revision(db, source_id, current, text, spans, association):
    entry = {
        "_id": current["key"], "source_id": source_id, "revision_id": uuid4().hex,
        "text": text, "spans": spans,
        "provenance": {"source_path": current["source_path"],
                       "source_sha256": current["checksum"],
                       "ingestion_epoch": current["epoch"],
                       "canonicalisation": "strict-utf8/no-normalisation-v1",
                       "association": association.strip(),
                       "span_basis": "positioned-parser-v1" if current["generation"] else "manual-exact-match"},
    }
    try:
        db.local_evidence_revisions.insert_one(entry)
    except DuplicateKeyError:
        previous = db.local_evidence_revisions.find_one({"_id": current["key"]})
        if not previous or any(previous.get(k) != entry[k] for k in ("text", "spans")):
            raise ValueError("Existing revision differs; a new ingestion revision is required.") from None
        entry = previous
    return {"source_id": str(source_id), "revision_id": entry["revision_id"],
            "mapped_nodes": len(spans)}


def prepare_ingestion_evidence(result, config) -> None:
    if getattr(config, "local_evidence_at_ingestion", False):
        # An operator grouping epoch is not a revision ID. In a diff rebuild
        # the same tree, epoch and source bytes may all be reused.
        result.local_evidence_generation = uuid4().hex


def publish_ingestion_evidence(db, result, inserted, text: str, *, association: str) -> None:
    """Record verified parser spans after a graph write; leave no partial snapshot."""
    generation = result.local_evidence_generation
    if generation is None:
        return
    inserted["local_evidence"] = {"status": "unavailable", "reason": "no_verified_spans"}
    raw = text.encode("utf-8")
    if len(raw) > MAX_BYTES or len(result.nodes) > MAX_NODES:
        inserted["local_evidence"]["reason"] = "source_limit"
        return
    if not any(node.source_span is not None for node in result.nodes):
        return
    try:
        source_id = ObjectId(inserted["document_id"])
        current = _current(db, source_id)
        if (not current or current["generation"] != generation
                or current["tree_id"] != ObjectId(inserted["tree_id"])
                or current["checksum"] != hashlib.sha256(raw).hexdigest()):
            inserted["local_evidence"]["reason"] = "source_changed"
            return
        rows = list(db.nodes.find(
            {"document_id": source_id, "tree_id": current["tree_id"], "status": TREE_STATUS_ACTIVE},
            {"node_key": 1, "text": 1},
        ).limit(MAX_NODES + 1))
        if len(rows) > MAX_NODES:
            inserted["local_evidence"]["reason"] = "source_limit"
            return
        by_key = {row["node_key"]: row for row in rows}
        spans = {}
        for node in result.nodes:
            span = node.source_span
            if span is None:
                continue
            row = by_key.get(node.node_key)
            if (not isinstance(span, list) or len(span) != 2
                    or any(type(offset) is not int for offset in span)):
                return
            start, end = span
            if (not row or not 0 <= start < end <= len(text)
                    or row["text"] != node.text or text[start:end] != node.text):
                return
            spans[str(row["_id"])] = span
        if spans and current == _current(db, source_id):
            inserted["local_evidence"] = {
                "status": "ready", **_save_revision(db, source_id, current, text, spans, association),
            }
    except (PyMongoError, ValueError):
        # Graph ingestion is already durable. Never advertise the graph write
        # as a failed ingestion and blindly retry it on a separate write error.
        inserted["local_evidence"]["reason"] = "snapshot_write_unverified"


def _ref(source_id, revision_id, node_id, start, end):
    return {"source_id": str(source_id), "revision_id": revision_id, "node_id": node_id,
            "start": start, "end": end}


def evidence_handlers(db, source_scope: frozenset[ObjectId]):
    """One immutable operator-provisioned scope per trusted stdio process."""
    if len(source_scope) > MAX_SCOPE:
        raise ValueError(f"Pilot supports at most {MAX_SCOPE} sources per process.")

    def search_memory(query="", limit=10):
        if (not isinstance(query, str) or not query.strip() or len(query) > 256
                or type(limit) is not int or not 1 <= limit <= 50):
            return _error("invalid_query")
        hits = []
        try:
            for source in sorted(source_scope):
                current = _current(db, source)
                if not current:
                    continue
                revision = db.local_evidence_revisions.find_one(
                    {"_id": current["key"]}, {"revision_id": 1, "spans": 1},
                )
                if not revision:
                    continue
                source_hits = []
                for hit in search_nodes(db, query=query, document_id=str(source), limit=limit):
                    node_id = hit["node_id"]
                    if (hit.get("tree_id") != str(current["tree_id"])
                            or (not current["generation"]
                                and hit.get("ingestion_epoch") != current["epoch"])
                            or node_id not in revision["spans"]):
                        continue
                    start, end = revision["spans"][node_id]
                    source_hits.append({
                        "reference": _ref(source, revision["revision_id"], node_id, start, end),
                        "preview": hit.get("text_preview", ""), "offset_unit": OFFSET_UNIT,
                    })
                if current == _current(db, source):
                    hits.extend(source_hits[:limit - len(hits)])
                if len(hits) == limit:
                    break
        except PyMongoError:
            return _error("evidence_unavailable")
        return {"results": hits}

    def read_memory(reference=None, max_chars=6000):
        unavailable = _error("evidence_unavailable")
        if not isinstance(reference, dict):
            return unavailable
        source = _object_id(reference.get("source_id"))
        # Scope is checked before any source/revision lookup or diagnostic.
        if source not in source_scope:
            return unavailable
        revision_id, node_id = reference.get("revision_id"), reference.get("node_id")
        start, end = reference.get("start"), reference.get("end")
        if (not isinstance(revision_id, str) or len(revision_id) != 32
                or _object_id(node_id) is None or type(start) is not int or type(end) is not int
                or type(max_chars) is not int or not 1 <= max_chars <= MAX_PAGE):
            return _error("invalid_reference")
        try:
            current = _current(db, source)
            if not current:
                return unavailable
            revision = db.local_evidence_revisions.find_one(
                {"_id": current["key"], "revision_id": revision_id},
            )
            if not revision:
                prior = db.local_evidence_revisions.find_one(
                    {"source_id": source, "revision_id": revision_id}, {"_id": 1},
                )
                return (_error("stale_version")
                        if prior and prior["_id"] != current["key"] else unavailable)
            span = revision["spans"].get(node_id)
            if not span or not span[0] <= start < end <= span[1]:
                return unavailable
            node_filter = {"_id": _object_id(node_id), "document_id": source,
                           "tree_id": current["tree_id"], "status": TREE_STATUS_ACTIVE}
            if not current["generation"]:
                node_filter["ingestion_epoch"] = current["epoch"]
            if not db.nodes.find_one(node_filter, {"_id": 1}):
                return unavailable
            page_end = min(end, start + max_chars)
            if current != _current(db, source):
                return _error("stale_version")
            return {
                "text": revision["text"][start:page_end],
                "citation": _ref(source, revision_id, node_id, start, page_end),
                "offset_unit": OFFSET_UNIT,
                "provenance": revision["provenance"],
                "continuation": (_ref(source, revision_id, node_id, page_end, end)
                                 if page_end < end else None),
            }
        except PyMongoError:
            return unavailable

    return {"tirzah.search_memory": search_memory, "tirzah.read_memory": read_memory}


def _schema(properties, required):
    return {"type": "object", "properties": properties, "required": required,
            "additionalProperties": False}


def run_local_mcp(db, scope):
    fields = {k: {"type": "string"} for k in ("source_id", "revision_id", "node_id")}
    fields.update({k: {"type": "integer", "minimum": 0} for k in ("start", "end")})
    registry = Registry([manifest("tirzah", version="0.1.0", capabilities=[
        capability("search_memory", "Search pinned passages within the local process scope.",
                   input_schema=_schema({"query": {"type": "string", "maxLength": 256},
                                         "limit": {"type": "integer", "minimum": 1, "maximum": 50}},
                                        ["query"])),
        capability("read_memory", "Read an exact Unicode code-point span from a search reference.",
                   input_schema=_schema({"reference": _schema(fields, list(fields)),
                                         "max_chars": {"type": "integer", "minimum": 1,
                                                       "maximum": MAX_PAGE}}, ["reference"])),
    ])])
    run_stdio_server(registry, handlers=evidence_handlers(db, scope), server_name="tirzah-local-evidence")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    snapshot = sub.add_parser("register")
    snapshot.add_argument("source_id")
    snapshot.add_argument("file", type=Path)
    snapshot.add_argument("--association", required=True)
    serve = sub.add_parser("serve")
    serve.add_argument("--source-id", action="append", default=[])
    args = parser.parse_args()
    ids = [args.source_id] if args.command == "register" else args.source_id
    if not all(_object_id(value) is not None for value in ids):
        parser.error("Source IDs must be Tirzah document ObjectIds.")
    db = get_database(load_config().mongo)
    if args.command == "register":
        with args.file.open("rb") as source:
            print(json.dumps(register_revision(
                db, ObjectId(args.source_id), source.read(MAX_BYTES + 1),
                association=args.association,
            )))
    else:
        run_local_mcp(db, frozenset(ObjectId(value) for value in ids))


if __name__ == "__main__":
    main()
