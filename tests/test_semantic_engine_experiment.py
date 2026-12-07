"""Independent deterministic controls for the isolated semantic engine."""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from threading import Barrier, Event
from uuid import uuid4

import pytest

from tirzah.experimental.semantic_engine import (
    MAX_EDITS,
    MAX_REFERENCES,
    MAX_TEXT_BYTES,
    Bounds,
    Conflict,
    ContractViolation,
    Denied,
    Ref,
    Rule,
    SemanticEngine,
    Span,
    Unavailable,
)
from tirzah.experimental.semantic_store import JsonStore, MongoStore, encode

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 7, 17, tzinfo=timezone.utc)
ADMIN = "fixture-admin"
WRITER = "fixture-writer"
READER = "fixture-reader"
AUDITOR = "fixture-auditor"
WORK = "work"
SECRET = "restricted"
OTHER = "other"


@pytest.fixture(scope="module")
def mongo_server(tmp_path_factory):
    from pymongo import MongoClient
    from pymongo.errors import PyMongoError

    binary = shutil.which("mongod")
    if not binary:
        pytest.skip("real MongoDB requires mongod")
    directory = tmp_path_factory.mktemp("semantic-mongo")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    uri = f"mongodb://127.0.0.1:{port}/?directConnection=true"
    proc = subprocess.Popen(
        [
            binary,
            "--bind_ip",
            "127.0.0.1",
            "--port",
            str(port),
            "--dbpath",
            str(directory),
            "--logpath",
            str(directory / "fixture.log"),
            "--quiet",
        ]
    )
    client = MongoClient(uri, serverSelectionTimeoutMS=300)
    try:
        until = time.monotonic() + 12
        while time.monotonic() < until:
            if proc.poll() is not None:
                pytest.fail("Fixture mongod exited during startup.")
            try:
                client.admin.command("ping")
                break
            except PyMongoError:
                time.sleep(0.1)
        else:
            pytest.fail("Fixture mongod did not become ready.")
        yield client, uri
    finally:
        client.close()
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=4)


@pytest.fixture(params=["json", pytest.param("mongo", marks=pytest.mark.real_mongo)])
def backend(request, tmp_path):
    if request.param == "json":
        path = tmp_path / "memory.json"
        return lambda: JsonStore(path), {"path": str(path)}
    client, uri = request.getfixturevalue("mongo_server")
    collection = client["tirzah_semantic_experiment"]["fixture_" + uuid4().hex]
    return lambda: MongoStore(collection), {"uri": uri, "collection": collection.name}


def engine(store_factory):
    return SemanticEngine(store_factory(), ADMIN, clock=lambda: NOW)


def edit(service, principal=ADMIN, scope=WORK):
    return service.edit(principal, service.revision(principal, scope))


def seed(service, *, include_denied=True):
    """Same corpus for both stores. References originate from successful writes."""
    with edit(service) as change:
        change.grant(WRITER, WORK, {"read", "write", "export"})
        change.grant(WRITER, OTHER, {"read", "write"})
        change.grant(READER, WORK, {"read", "export"})
        change.grant(READER, OTHER, {"read"})
        change.grant(AUDITOR, WORK, {"read", "export"})
        change.grant(AUDITOR, SECRET, {"read"})
        a = change.source("source-a", WORK, "An alert was recorded.", portable=True)
        b = change.source("source-b", WORK, "Recovery is independently assessed.", portable=True)
        c = (
            change.source("source-c", SECRET, "SEALED trial identifies a recovery outcome.", portable=True)
            if include_denied
            else None
        )
        signal = change.entity("signal", WORK, "observation", portable=True)
        recovery = change.entity("recovery", WORK, "claim", portable=True)
        contract = change.contract(
            "rules",
            WORK,
            (
                Rule("supports", "observation", "claim"),
                Rule("qualifies", "assertion", "claim"),
            ),
            portable=True,
        )
        change.adopt_contract(WORK, contract)
        joint = change.assertion(
            "joint", WORK, "supports", signal, recovery, ((Span(a, 0, 12), Span(b, 0, 8)),), portable=True
        )
        alternate = change.assertion(
            "alternate", WORK, "supports", signal, recovery, ((Span(a, 0, 12),), (Span(b, 0, 8),)), portable=True
        )
        chain = change.assertion("chain", WORK, "qualifies", joint, recovery, ((alternate,),), portable=True)
        roots = [joint, alternate, chain]
        hidden = None
        if c is not None:
            inner = change.assertion(
                "inner-restricted", WORK, "supports", signal, recovery, ((Span(c, 0, 6),),), portable=True
            )
            hidden = change.assertion(
                "outer-restricted", WORK, "qualifies", inner, recovery, ((inner,), (Span(a, 0, 4),)), portable=True
            )
            # A denied candidate precedes every eligible one.
            roots.insert(0, hidden)
        main = change.mapping("main", WORK, tuple(roots), portable=True)
        sibling = change.mapping("sibling", OTHER, (chain,))
        change.select(WORK, main)
        change.select(OTHER, sibling)
    return {
        "a": a,
        "b": b,
        "restricted": c,
        "recovery": recovery,
        "signal": signal,
        "contract": contract,
        "joint": joint,
        "alternate": alternate,
        "chain": chain,
        "main": main,
        "sibling": sibling,
        "hidden": hidden,
    }


def test_shared_primitives_and_historical_selection(backend):
    factory, _ = backend
    svc = engine(factory)
    r = seed(svc)
    initial_revision = svc.revision(WRITER, WORK)
    assert svc.read_span(READER, Span(r["a"], 0, 12))["text"] == "An alert was"
    joint = svc.read(READER, r["joint"])
    alternatives = svc.read(READER, r["alternate"])
    assert [len(group) for group in joint["ground_groups"]] == [2]
    assert [len(group) for group in alternatives["ground_groups"]] == [1, 1]
    assert joint["ref"] != alternatives["ref"]
    before = svc.active(READER, WORK)
    other_before = svc.active(READER, OTHER)
    with edit(svc) as tx:
        rules_v2 = tx.contract(
            "rules",
            WORK,
            (
                Rule("supports", "observation", "claim"),
                Rule("qualifies", "assertion", "claim"),
            ),
            prior=r["contract"],
            portable=True,
        )
        tx.adopt_contract(WORK, rules_v2)
        a2 = tx.source("source-a", WORK, "A later alert was recorded.", prior=r["a"], portable=True)
        joint_v2 = tx.assertion(
            "joint",
            WORK,
            "supports",
            r["signal"],
            r["recovery"],
            ((Span(a2, 0, 12), Span(r["b"], 0, 8)),),
            prior=r["joint"],
            portable=True,
        )
        # Use the same logical chain ID, while the old mapping keeps the exact old revision.
        chain_v2 = tx.assertion(
            "chain", WORK, "qualifies", joint_v2, r["recovery"], ((r["alternate"],),), prior=r["chain"], portable=True
        )
        map2 = tx.mapping("candidate", WORK, (joint_v2, chain_v2), portable=True)
        tx.select(WORK, map2)
    updated_revision = svc.revision(WRITER, WORK)
    assert svc.active(READER, WORK)["assertions"] == [joint_v2.data(), chain_v2.data()]
    assert svc.read(READER, joint_v2)["contract"] == rules_v2.data()
    assert svc.active(READER, WORK, at_revision=initial_revision) == before
    assert svc.active(READER, OTHER) == other_before
    historic = {tuple(item["ref"]): item for item in before["records"]}
    assert historic[tuple(r["chain"].data())]["subject"] == r["joint"].data()
    assert historic[tuple(r["joint"].data())]["contract"] == r["contract"].data()
    assert historic[tuple(r["a"].data())]["text"] == "An alert was recorded."
    with edit(svc) as tx:
        tx.select(WORK, r["main"])
        retired = tx.retire_assertion(joint_v2)
    assert svc.read(READER, retired)["status"] == "retired"
    assert svc.read(READER, joint_v2)["status"] == "active"
    assert svc.active(READER, WORK) == before
    assert svc.active(READER, WORK, at_revision=updated_revision)["mapping"] == map2.data()


def test_denied_and_absent_cognition_and_export(backend, tmp_path):
    factory, config = backend
    svc = engine(factory)
    r = seed(svc)
    denied_view = svc.active(READER, WORK)
    absent_roots = [value.data() for value in (r["joint"], r["alternate"], r["chain"])]
    assert denied_view["assertions"] == absent_roots
    if "path" in config:
        absent_svc = engine(lambda: JsonStore(tmp_path / "absent.json"))
    else:
        store = factory()
        absent_svc = engine(lambda: MongoStore(store.collection, namespace="absent-control"))
    absent_refs = seed(absent_svc, include_denied=False)
    assert absent_svc.active(READER, WORK) == denied_view

    visible = svc.read_mapping(READER, r["main"], limit=1)
    assert (visible["status"], visible["assertions"]) == ("partial", absent_roots[:1])
    with pytest.raises(Unavailable) as denied:
        svc.read(READER, r["hidden"])
    with pytest.raises(Unavailable) as missing:
        svc.read(READER, Ref("assertion", "missing", 1))
    assert str(denied.value) == str(missing.value)
    with pytest.raises(Unavailable):
        with edit(svc, WRITER) as tx:
            tx.assertion("cannot-use", WORK, "qualifies", r["joint"], r["recovery"], ((r["hidden"],),))

    # This principal can read the secret scope, but has no export permission there.
    audited = svc.read_mapping(AUDITOR, r["main"])
    assert r["hidden"].data() in audited["assertions"]
    exported = svc.export_mapping(AUDITOR, r["main"])
    assert exported["assertions"] == absent_roots
    assert absent_svc.export_mapping(READER, absent_refs["main"]) == exported
    with pytest.raises(Unavailable):
        svc.export_mapping(ADMIN, r["main"])
    payload = json.dumps(exported, ensure_ascii=False, sort_keys=True)
    for hidden in (
        "SEALED",
        "outer-restricted",
        "inner-restricted",
        "source-c",
        "An alert was recorded.",
        "fixture-admin",
    ):
        assert hidden not in payload
    assert '"sha256"' in payload


def test_contract_adoption_and_incomplete_edits_are_refused(backend):
    factory, _ = backend
    svc = engine(factory)
    r = seed(svc)
    revision = svc.revision(WRITER, WORK)
    before = svc.active(READER, WORK)
    with pytest.raises(Denied, match="store authority"):
        SemanticEngine(factory(), "replacement-admin").active("replacement-admin", WORK)
    with pytest.raises(Denied):
        with edit(svc, WRITER) as tx:
            tx.contract("ungranted", WORK, (Rule("new", "observation", "claim"),))
    with pytest.raises(ContractViolation):
        with edit(svc) as tx:
            # Immutable candidate can be created, but its incompatible adoption fails the transaction.
            bad = tx.contract("rules", WORK, (Rule("supports", "claim", "observation"),), prior=r["contract"])
            tx.adopt_contract(WORK, bad)
    with pytest.raises(Unavailable):
        svc.read(READER, Ref("contract", "rules", 2))
    with pytest.raises(ContractViolation):
        with edit(svc, WRITER) as tx:
            tx.assertion("ungrounded", WORK, "supports", r["signal"], r["recovery"], ())
    with pytest.raises(ContractViolation):
        with edit(svc, WRITER) as tx:
            tx.assertion("bad-span", WORK, "supports", r["signal"], r["recovery"], ((Span(r["a"], 0, 1000),),))
    with pytest.raises(Conflict):
        with edit(svc, WRITER) as tx:
            tx.source("source-a", WORK, "A conflicting replacement.")
    with pytest.raises(Bounds):
        with edit(svc, WRITER) as tx:
            tx.mapping("over-limit", WORK, (r["joint"],) * (MAX_REFERENCES + 1))
    with pytest.raises(Bounds):
        with edit(svc, WRITER) as tx:
            for index in range(MAX_EDITS + 1):
                tx.entity(f"new-{index}", WORK, "claim")
    assert svc.revision(WRITER, WORK) == revision
    assert svc.active(READER, WORK) == before
    with pytest.raises(Unavailable):
        svc.read(READER, Ref("entity", "new-0", 1))


def test_independent_writers_cannot_overwrite_each_other(backend):
    factory, _ = backend
    svc = engine(factory)
    r = seed(svc)
    stale = svc.revision(WRITER, WORK)
    barrier = Barrier(2)

    def compete(name):
        contender = engine(factory)
        try:
            with contender.edit(WRITER, stale) as tx:
                barrier.wait(timeout=5)
                return tx.mapping(name, WORK, (r["joint"],))
        except Conflict:
            return None

    with ThreadPoolExecutor(2) as pool:
        result = list(pool.map(compete, ("contender-a", "contender-b")))
    assert svc.revision(WRITER, WORK) == stale + 1
    (winner,) = (ref for ref in result if ref is not None)
    loser = "contender-a" if winner.key == "contender-b" else "contender-b"
    assert svc.read_mapping(READER, winner)["assertions"] == [r["joint"].data()]
    with pytest.raises(Unavailable):
        svc.read_mapping(READER, Ref("mapping", loser, 1))
    with pytest.raises(Conflict):
        with svc.edit(WRITER, stale) as tx:
            tx.select(WORK, winner)
    assert svc.active(READER, WORK)["mapping"] == r["main"].data()


def test_readers_keep_coherent_views_across_a_selection_switch(backend, monkeypatch):
    factory, _ = backend
    writer = engine(factory)
    refs = seed(writer)
    historic_revision = writer.revision(WRITER, WORK)
    historic_view = writer.active(READER, WORK)
    other_view = writer.active(READER, OTHER)
    with edit(writer, WRITER) as tx:
        current = tx.mapping("current", WORK, (refs["alternate"],))
        tx.select(WORK, current)
    current_revision = writer.revision(WRITER, WORK)
    current_view = writer.active(READER, WORK)

    snapshots_loaded = Barrier(3)
    resume_readers = Event()

    def paused_reader():
        reader = engine(factory)
        load = reader.store.load

        def pause_after_load():
            snapshot = load()
            snapshots_loaded.wait(timeout=10)
            assert resume_readers.wait(timeout=10)
            return snapshot

        monkeypatch.setattr(reader.store, "load", pause_after_load)
        return reader

    current_reader = paused_reader()
    historic_reader = paused_reader()
    with ThreadPoolExecutor(2) as pool:
        active = pool.submit(current_reader.active, READER, WORK)
        recorded = pool.submit(historic_reader.active, READER, WORK, at_revision=historic_revision)
        try:
            snapshots_loaded.wait(timeout=10)
            with writer.edit(WRITER, current_revision) as tx:
                source = tx.source("source-a", WORK, "An alert was independently verified.", prior=refs["a"])
                assertion = tx.assertion(
                    "joint",
                    WORK,
                    "supports",
                    refs["signal"],
                    refs["recovery"],
                    ((Span(source, 0, 12),),),
                    prior=refs["joint"],
                )
                next_mapping = tx.mapping("next", WORK, (assertion,))
                tx.select(WORK, next_mapping)
        finally:
            resume_readers.set()

        assert active.result(timeout=10) == current_view
        assert recorded.result(timeout=10) == historic_view

    reopened = engine(factory)
    next_view = reopened.active(READER, WORK)
    assert next_view["mapping"] == next_mapping.data()
    assert next_view["assertions"] == [assertion.data()]
    records = {tuple(entry["ref"]): entry for entry in next_view["records"]}
    assert records[tuple(source.data())]["text"] == "An alert was independently verified."
    assert tuple(refs["a"].data()) not in records
    assert reopened.active(READER, WORK, at_revision=historic_revision) == historic_view
    assert reopened.active(READER, WORK, at_revision=current_revision) == current_view
    assert reopened.active(READER, OTHER) == other_view


def test_snapshot_costs_and_capacity(backend):
    factory, config = backend
    writer = engine(factory)
    refs = seed(writer, include_denied=False)
    with edit(writer, WRITER) as tx:
        alternate = tx.mapping("only-joint", WORK, (refs["joint"],))
    mappings = (refs["main"], alternate)
    views = [writer.read_mapping(READER, mapping) for mapping in mappings]
    backend_name = "json" if "path" in config else "mongo"

    source_count = 0
    for target in (16, 128, 224):
        while source_count < target:
            batch_end = min(target, source_count + MAX_EDITS)
            with edit(writer, WRITER) as tx:
                for index in range(source_count, batch_end):
                    tx.source(f"synthetic-{index}", WORK, "x" * 4096)
            source_count = batch_end

        select_times, read_times, reopen_times = [], [], []
        for sample in range(12):
            selected = sample % len(mappings)
            started = time.perf_counter_ns()
            with edit(writer, WRITER) as tx:
                tx.select(WORK, mappings[selected])
            committed = time.perf_counter_ns()
            active = writer.active(READER, WORK)
            read = time.perf_counter_ns()
            reopened = engine(factory).active(READER, WORK)
            finished = time.perf_counter_ns()
            assert active == reopened == views[selected]
            select_times.append(committed - started)
            read_times.append(read - committed)
            reopen_times.append(finished - read)

        snapshot_bytes = len(encode(writer.store.load()))
        print(
            f"{backend_name} {source_count} sources, {snapshot_bytes} bytes, median ms: "
            f"select {median(select_times) / 1e6:.2f}, read {median(read_times) / 1e6:.2f}, "
            f"reopen and read {median(reopen_times) / 1e6:.2f}"
        )

    revision = writer.revision(WRITER, WORK)
    expected = writer.active(READER, WORK)
    with pytest.raises(Bounds, match="snapshot limit"):
        with writer.edit(WRITER, revision) as tx:
            tx.source("overflow-a", WORK, "x" * MAX_TEXT_BYTES)
            tx.source("overflow-b", WORK, "y" * MAX_TEXT_BYTES)
            tx.select(WORK, refs["main"])
    reopened = engine(factory)
    assert reopened.revision(WRITER, WORK) == revision
    assert reopened.active(READER, WORK) == expected
    with pytest.raises(Unavailable):
        reopened.read(READER, Ref("source", "overflow-a", 1))


def _process(config, instructions):
    setup = """
import json
import sys
from pathlib import Path
from tirzah.experimental.semantic_engine import SemanticEngine
from tirzah.experimental.semantic_store import JsonStore, MongoStore
config = json.loads(sys.argv[1])
if "path" in config:
    store = JsonStore(Path(config["path"]))
else:
    from pymongo import MongoClient
    client = MongoClient(config["uri"], serverSelectionTimeoutMS=2000)
    store = MongoStore(client["tirzah_semantic_experiment"][config["collection"]])
svc = SemanticEngine(store, "fixture-admin")
"""
    return subprocess.run(
        [sys.executable, "-c", setup + instructions, json.dumps(config)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=12,
    )


def test_restart_and_actual_process_interruption(backend):
    factory, config = backend
    svc = engine(factory)
    seed(svc)
    revision = svc.revision(WRITER, WORK)
    expected = svc.active(READER, WORK)
    killed = _process(
        config,
        """
import os
if "path" in config:
    # Exit after the replacement bytes have been synced, before publishing them.
    import tirzah.experimental.semantic_store as persistence
    persistence.os.replace = lambda *args: os._exit(73)
else:
    # Exit after editing the transaction but before the Mongo compare-and-set.
    store.commit = lambda *args: os._exit(73)
with svc.edit("fixture-writer", svc.revision("fixture-writer", "work")) as tx:
    tx.source("uncommitted", "work", "This staged source must not be published.")
""",
    )
    assert killed.returncode == 73, killed.stderr
    reopened = _process(
        config,
        """
revision = svc.revision("fixture-writer", "work")
print(json.dumps({"revision": revision, "view": svc.active("fixture-reader", "work")}))
""",
    )
    assert reopened.returncode == 0, reopened.stderr
    assert json.loads(reopened.stdout) == {"revision": revision, "view": expected}
    with pytest.raises(Unavailable):
        svc.read(READER, Ref("source", "uncommitted", 1))
    with edit(svc, WRITER) as tx:
        tx.source("recovered", WORK, "A subsequent transaction can be published.")
    assert svc.revision(WRITER, WORK) == revision + 1


@pytest.mark.real_mongo
def test_backends_return_identical_fixture_outputs(mongo_server, tmp_path):
    client, _ = mongo_server
    json_service = engine(lambda: JsonStore(tmp_path / "parity.json"))
    mongo_service = engine(lambda: MongoStore(client["tirzah_semantic_experiment"]["parity_" + uuid4().hex]))
    jr = seed(json_service)
    mr = seed(mongo_service)
    assert jr == mr
    assert json_service.active(READER, WORK) == mongo_service.active(READER, WORK)
    assert json_service.export_mapping(AUDITOR, jr["main"]) == mongo_service.export_mapping(AUDITOR, mr["main"])
