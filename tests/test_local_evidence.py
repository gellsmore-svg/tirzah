"""Opt-in real Mongo acceptance for the local MCP entry point."""
import hashlib
import json
import os
import subprocess
import sys
from uuid import uuid4

import pytest
from pymongo import MongoClient

from tirzah.db.repositories import commit_ingestion, rebuild_document
from tirzah.local_evidence import register_revision
from tirzah.models.ingestion import IngestedNode, IngestionResult, SourceRef


@pytest.fixture
def real_mongo():
    uri = os.getenv("TIRZAH_TEST_MONGO_URI")
    if not uri:
        pytest.skip("Set TIRZAH_TEST_MONGO_URI to a disposable MongoDB instance.")
    with MongoClient(uri, serverSelectionTimeoutMS=3000) as client:
        client.admin.command("ping")
        db = client[f"tirzah_local_evidence_test_{uuid4().hex}"]
        try:
            yield uri, db
        finally:
            client.drop_database(db.name)


def _ingestion(path, text, passage):
    return IngestionResult(
        source=SourceRef(path=path, kind="text",
                         checksum_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest()),
        title=path, summary="", nodes=[
            IngestedNode(node_key="root", title="Source", text=passage),
        ],
    )


def _rpc(config, scope, calls):
    cmd = [sys.executable, "-m", "tirzah.local_evidence", "serve"]
    for source in scope:
        cmd.extend(["--source-id", str(source)])
    data = "".join(json.dumps({"jsonrpc": "2.0", "id": i, "method": name, "params": params}) + "\n"
                   for i, (name, params) in enumerate(calls))
    run = subprocess.run(cmd, input=data, text=True, capture_output=True, check=True,
                         timeout=15, env={**os.environ, "TIRZAH_CONFIG": str(config)})
    responses = [json.loads(line) for line in run.stdout.splitlines()]
    assert len(responses) == len(calls), run.stderr
    result = [response["result"] for response in responses]
    return [json.loads(response["content"][0]["text"]) if "content" in response else response
            for response in result]


def _call(name, **kwargs):
    return "tools/call", {"name": f"tirzah.{name}", "arguments": kwargs}


@pytest.mark.parametrize("mode", ["full", "diff"])
def test_real_mongo_search_cite_reingest_and_scope(real_mongo, tmp_path, mode):
    from bson import ObjectId

    uri, db = real_mongo
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"mongo": {"uri": uri, "database": db.name}}))
    passage = "capybara 🐱e\u0301  notes\r\n" + " abc" * 4200
    original = "Title 🐟\r\n\r\n" + passage + "\n"
    source = ObjectId(commit_ingestion(db, _ingestion("old.txt", original, passage))["document_id"])

    with pytest.raises(ValueError, match="explicit"):
        register_revision(db, source, original.encode(), association="")
    with pytest.raises(ValueError, match="bytes"):
        register_revision(db, source, b"not the current input", association="Operator checked input")
    first = register_revision(db, source, original.encode(), association="Initial registration.")
    assert register_revision(db, source, original.encode(), association="Retry.") == first
    listing, found = _rpc(config, [source], [
        ("tools/list", {}), _call("search_memory", query="capybara"),
    ])
    assert {tool["name"] for tool in listing["tools"]} == {"tirzah.search_memory", "tirzah.read_memory"}
    [hit] = found["results"]
    reference = hit["reference"]
    start = original.index(passage)
    assert (reference["start"], reference["end"]) == (start, start + len(passage))
    assert reference["revision_id"] == first["revision_id"]

    [page1] = _rpc(config, [source], [_call("read_memory", reference=reference, max_chars=10)])
    continuation = page1["continuation"]
    [page2] = _rpc(config, [source], [_call("read_memory", reference=continuation, max_chars=16000)])
    [page3] = _rpc(config, [source], [_call("read_memory", reference=page2["continuation"])])
    assert page1["text"] + page2["text"] + page3["text"] == passage
    assert page1["citation"]["end"] == continuation["start"]
    assert page3["continuation"] is None
    assert page1["offset_unit"] == "unicode_code_point"
    assert page1["provenance"]["source_sha256"] == hashlib.sha256(original.encode()).hexdigest()

    changed = "capybara newer evidence only"
    rebuild_document(db, str(source), _ingestion("renamed.txt", changed, changed), mode=mode)
    second = register_revision(db, source, changed.encode(),
                               association="Operator confirmed old.txt was renamed to renamed.txt.")
    assert second["source_id"] == first["source_id"]
    assert second["revision_id"] != first["revision_id"]
    stale, stale_cont, fresh = _rpc(config, [source], [
        _call("read_memory", reference=reference), _call("read_memory", reference=continuation),
        _call("search_memory", query="capybara"),
    ])
    assert stale == stale_cont == {"error": "stale_version"}
    [new_hit] = fresh["results"]
    assert new_hit["reference"]["revision_id"] == second["revision_id"]
    [new_page] = _rpc(config, [source], [_call("read_memory", reference=new_hit["reference"])])
    assert new_page["text"] == changed
    assert new_page["provenance"]["source_path"] == "renamed.txt"
    assert db.local_evidence_revisions.find_one({"revision_id": first["revision_id"]})["text"] == original

    other_text = "another authorised document"
    other = ObjectId(commit_ingestion(
        db, _ingestion("other.txt", other_text, other_text),
    )["document_id"])
    register_revision(db, other, other_text.encode(), association="Different local caller's source.")
    denied = _rpc(config, [other], [
        _call("read_memory", reference=reference),
        _call("read_memory", reference=new_hit["reference"]),
        _call("read_memory", reference={**reference, "source_id": str(ObjectId())}),
        _call("search_memory", query="capybara"),
    ])
    assert denied[:3] == [{"error": "evidence_unavailable"}] * 3
    assert denied[3] == {"results": []}
