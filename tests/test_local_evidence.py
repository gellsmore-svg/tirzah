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


def _pilot_config(uri, db, tmp_path):
    path = tmp_path / "pilot.json"
    paths = {name: str(tmp_path / name) for name in ("ingest", "archive", "staging", "dead_letter")}
    path.write_text(json.dumps({
        "mongo": {"uri": uri, "database": db.name},
        "runtime": {"local_evidence_at_ingestion": True},
        "paths": paths,
    }))
    return path


def _cli(config, *args):
    run = subprocess.run([sys.executable, "-m", "tirzah.cli", *args],
                         capture_output=True, text=True, check=True, timeout=25,
                         env={**os.environ, "TIRZAH_CONFIG": str(config)})
    assert run.stdout, run.stderr
    return json.loads(run.stdout)


@pytest.mark.parametrize("mode", ["full", "diff"])
def test_ingestion_publishes_positioned_spans_for_repeated_passages(real_mongo, tmp_path, mode):
    uri, db = real_mongo
    config = _pilot_config(uri, db, tmp_path)
    first_file = tmp_path / "first.md"
    passage = "capybara 🐱e\u0301  notes\r\ncontinues here"
    original = f"# First\r\n\r\n{passage}\r\n\r\n# Second\r\n\r\n{passage}\r\n"
    first_file.write_bytes(original.encode("utf-8"))
    initial = _cli(config, "ingest-one", str(first_file), "--ingestion-epoch", "same-epoch")
    source = initial["document_id"]
    assert initial["local_evidence"]["status"] == "ready"
    [found] = _rpc(config, [source], [_call("search_memory", query="capybara")])
    spans = {hit["reference"]["start"]: hit["reference"] for hit in found["results"]}
    assert set(spans) == {original.index(passage), original.rindex(passage)}
    assert {ref["revision_id"] for ref in spans.values()} == {initial["local_evidence"]["revision_id"]}
    old = spans[original.index(passage)]
    [page] = _rpc(config, [source], [_call("read_memory", reference=old, max_chars=10)])
    [rest] = _rpc(config, [source], [_call("read_memory", reference=page["continuation"])])
    assert page["text"] + rest["text"] == passage
    assert page["provenance"]["span_basis"] == "positioned-parser-v1"

    replacement_path = tmp_path / "renamed.md"
    replacement = f"\r\n\r\n{original}"
    replacement_path.write_bytes(replacement.encode("utf-8"))
    opts = ["--diff-only"] if mode == "diff" else []
    rebuild_args = ["rebuild-document", source, "--source", str(replacement_path),
                    "--ingestion-epoch", "same-epoch", *opts]
    compared = _cli(config, *rebuild_args, "--compare")
    assert "local_evidence" not in compared
    assert db.local_evidence_revisions.count_documents({}) == 1
    rebuilt = _cli(config, *rebuild_args)
    assert rebuilt["document_id"] == source
    assert rebuilt["local_evidence"]["status"] == "ready"
    stale, stale_cont, found = _rpc(config, [source], [
        _call("read_memory", reference=old),
        _call("read_memory", reference=page["continuation"]),
        _call("search_memory", query="capybara"),
    ])
    assert stale == stale_cont == {"error": "stale_version"}
    new_refs = {hit["reference"]["start"]: hit["reference"] for hit in found["results"]}
    assert set(new_refs) == {replacement.index(passage), replacement.rindex(passage)}
    new = new_refs[replacement.index(passage)]
    if mode == "diff":
        assert new["node_id"] == old["node_id"]
    [new_page] = _rpc(config, [source], [_call("read_memory", reference=new)])
    assert new_page["text"] == passage
    assert new_page["provenance"]["source_path"] == str(replacement_path)

    # Even same text/epoch/tree cannot reuse a prior pilot revision.
    repeated = _cli(config, *rebuild_args)
    assert repeated["local_evidence"]["revision_id"] != new["revision_id"]
    [stale_again] = _rpc(config, [source], [_call("read_memory", reference=new)])
    assert stale_again == {"error": "stale_version"}


def test_queued_ingestion_records_spans_before_moving_file(real_mongo, tmp_path):
    uri, db = real_mongo
    config = _pilot_config(uri, db, tmp_path)
    inbox = tmp_path / "ingest"
    inbox.mkdir()
    path = inbox / "queued.txt"
    path.write_text("A capybara sentence.", encoding="utf-8")
    run = _cli(config, "process-inbox")
    [result] = run["processed"]
    assert result["local_evidence"]["status"] == "ready"
    assert not path.exists()
    [response] = _rpc(config, [result["document_id"]], [_call("search_memory", query="capybara")])
    assert response["results"]


def test_opt_in_does_not_publish_transformed_formats(real_mongo, tmp_path):
    uri, db = real_mongo
    config = _pilot_config(uri, db, tmp_path)
    path = tmp_path / "transformed.csv"
    path.write_text("name,description\nitem,capybara\n", encoding="utf-8")
    result = _cli(config, "ingest-one", str(path))
    assert result["ok"]
    assert result["local_evidence"] == {"status": "unavailable", "reason": "no_verified_spans"}
    assert db.local_evidence_revisions.count_documents({}) == 0
    [response] = _rpc(config, [result["document_id"]], [_call("search_memory", query="capybara")])
    assert response == {"results": []}
