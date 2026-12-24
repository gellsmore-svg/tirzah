"""Independent deterministic controls for the isolated semantic engine."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import tracemalloc
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from threading import Barrier, Event
from uuid import uuid4

import pytest

from tirzah.experimental import segmented_store, semantic_engine, semantic_store
from tirzah.experimental.consumer import open_json, open_mongo
from tirzah.experimental.consumer_example import ADMIN as EXAMPLE_ADMIN
from tirzah.experimental.consumer_example import exercise, fixed_clock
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
from tirzah.experimental.segmented_store import SegmentedJsonStore, SegmentedMongoStore
from tirzah.experimental.semantic_store import MAX_STATE_BYTES, JsonStore, MongoStore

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


@pytest.fixture(
    params=[
        "json",
        pytest.param("mongo", marks=pytest.mark.real_mongo),
        "json-segmented",
        pytest.param("mongo-segmented", marks=pytest.mark.real_mongo),
    ]
)
def backend(request, tmp_path):
    """Whole-snapshot stores and the experimental segmented layout behind the same contract."""
    if request.param == "json":
        path = tmp_path / "memory.json"
        return lambda: JsonStore(path), {"path": str(path)}
    if request.param == "json-segmented":
        path = tmp_path / "memory-segmented"
        return lambda: SegmentedJsonStore(path), {"path": str(path), "layout": "segmented"}
    client, uri = request.getfixturevalue("mongo_server")
    collection = client["tirzah_semantic_experiment"]["fixture_" + uuid4().hex]
    if request.param == "mongo-segmented":
        config = {"uri": uri, "collection": collection.name, "layout": "segmented"}
        return lambda: SegmentedMongoStore(collection), config
    return lambda: MongoStore(collection), {"uri": uri, "collection": collection.name}


def _segmented(config) -> bool:
    return config.get("layout") == "segmented"


def _backend_name(config) -> str:
    name = "json" if "path" in config else "mongo"
    return f"{name}-segmented" if _segmented(config) else name


def _persisted_bytes(store) -> int:
    if hasattr(store, "bytes_on_disk"):
        sizes = store.bytes_on_disk()
        return sizes["manifest"] + sizes["segments"] + sizes.get("pages", 0)
    return len(semantic_store.encode(store.load()))


def engine(store_factory):
    return SemanticEngine(store_factory(), ADMIN, clock=lambda: NOW)


def test_public_consumer_example(backend):
    factory, config = backend
    if "path" in config:
        reopen = lambda: open_json(config["path"], administrator=EXAMPLE_ADMIN, clock=fixed_clock)
    else:
        collection = factory().collection
        reopen = lambda: open_mongo(collection, administrator=EXAMPLE_ADMIN, clock=fixed_clock)

    result = exercise(reopen)
    assert result["api_version"] == 1
    assert result["denied_read"] == "Unavailable"
    assert result["stale_edit"] == "Conflict"
    for generation, view in enumerate((result["historical"], result["current"]), 1):
        interpretation = ["assertion", "interpretation", generation]
        report = ["assertion", "reported-count", generation]
        evidence = ["source", "observation", generation]
        assert view["status"] == "complete"
        assert view["mapping"] == ["mapping", "verification-view", generation]
        assert view["assertions"] == [interpretation]
        records = {tuple(record["ref"]): record for record in view["records"]}
        assert records[tuple(interpretation)]["ground_groups"] == [[{"ref": report}]]
        expected = [[{"ref": evidence, "span": [0, 8]}, {"ref": ["source", "procedure", 1], "span": [0, 7]}]]
        if generation == 1:
            expected.append([{"ref": ["source", "audit", 1], "span": [0, 8]}])
        assert records[tuple(report)]["ground_groups"] == expected
        assert result["evidence"][generation - 1]["source"] == evidence
        assert not any("private" in identity[1] for identity in records)
    assert [span["text"] for span in result["evidence"]] == ["Count: 2", "Count: 1"]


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

    recorded_at = svc.revision(WRITER, WORK)
    with edit(svc) as tx:
        tx.grant(AUDITOR, SECRET, set())
    assert svc.active(AUDITOR, WORK, at_revision=recorded_at) == denied_view
    assert svc.export_mapping(AUDITOR, r["main"]) == exported


def test_large_mapping_can_be_revised_without_bypassing_prior_grounds(backend):
    factory, _ = backend
    svc = engine(factory)
    refs = seed(svc)

    roots = []
    for start in range(0, MAX_REFERENCES, MAX_EDITS // 4):
        with edit(svc, WRITER) as tx:
            for index in range(start, min(start + MAX_EDITS // 4, MAX_REFERENCES)):
                sources = [
                    tx.source(f"large-source-{index}-{part}", WORK, f"Evidence {index}, part {part}.")
                    for part in range(3)
                ]
                roots.append(
                    tx.assertion(
                        f"large-root-{index}",
                        WORK,
                        "supports",
                        refs["signal"],
                        refs["recovery"],
                        (tuple(Span(source, 0, 8) for source in sources),),
                    )
                )

    with edit(svc) as tx:
        # Keep a restricted root at the end, beyond the public read budget.
        restricted = tx.mapping("large-restricted", WORK, (*roots[:-1], refs["hidden"]))
        mapping = tx.mapping("large-open", WORK, tuple(roots))
        tx.select(WORK, mapping)
    old_revision = svc.revision(WRITER, WORK)
    old_view = svc.active(READER, WORK)
    assert old_view["status"] == "partial"

    with pytest.raises(Unavailable):
        with edit(svc, WRITER) as tx:
            tx.mapping(restricted.key, WORK, (roots[-1],), prior=restricted)
    assert svc.revision(WRITER, WORK) == old_revision

    with edit(svc, WRITER) as tx:
        revised = tx.mapping(mapping.key, WORK, (roots[-1],), prior=mapping)
        tx.select(WORK, revised)
    assert revised.revision == mapping.revision + 1
    assert svc.active(READER, WORK)["assertions"] == [roots[-1].data()]
    assert svc.active(READER, WORK, at_revision=old_revision) == old_view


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


def _spaced_encode(state, *, limit=None):
    """Reproduce the first experiment's encoding for compatibility and benchmark comparisons."""
    serialized = json.dumps(state, sort_keys=True, ensure_ascii=False, allow_nan=False)
    payload = (serialized + "\n").encode("utf-8")
    cap = MAX_STATE_BYTES if limit is None else limit
    if len(payload) > cap:
        raise Bounds("Experiment store exceeds its snapshot limit.")
    return payload


def test_existing_spaced_snapshots_accept_compact_commits(backend, monkeypatch):
    factory, config = backend
    if _segmented(config):
        pytest.skip("whole-snapshot encoding compatibility; the segmented layout has its own format")
    with monkeypatch.context() as old_format:
        old_format.setattr(semantic_store, "encode", _spaced_encode)
        original = engine(factory)
        refs = seed(original)
        before = original.active(READER, WORK)
        old_revision = original.revision(WRITER, WORK)

    current = engine(factory)
    assert current.active(READER, WORK) == before
    with current.edit(WRITER, old_revision) as tx:
        mapping = tx.mapping("compact", WORK, (refs["chain"],))
        tx.select(WORK, mapping)
    reopened = engine(factory)
    assert reopened.revision(WRITER, WORK) == old_revision + 1
    assert reopened.active(READER, WORK, at_revision=old_revision) == before
    assert reopened.active(READER, WORK)["mapping"] == mapping.data()
    updated = reopened.store.load()
    payload = semantic_store.encode(updated)
    spaced_payload = _spaced_encode(updated)
    assert json.loads(payload) == json.loads(spaced_payload)
    assert len(payload) < len(spaced_payload)


def test_snapshot_costs_and_capacity(backend):
    factory, config = backend
    writer = engine(factory)
    refs = seed(writer, include_denied=False)
    with edit(writer, WRITER) as tx:
        alternate = tx.mapping("only-joint", WORK, (refs["joint"],))
    mappings = (refs["main"], alternate)
    views = [writer.read_mapping(READER, mapping) for mapping in mappings]
    if _segmented(config):
        pytest.skip("whole-snapshot capacity; the segmented layout is measured by the history benchmark")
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

        snapshot_bytes = len(semantic_store.encode(writer.store.load()))
        print(
            f"{backend_name} {source_count} sources, {snapshot_bytes} bytes, median ms: "
            f"select {median(select_times) / 1e6:.2f}, read {median(read_times) / 1e6:.2f}, "
            f"reopen and read {median(reopen_times) / 1e6:.2f}"
        )

    revision = writer.revision(WRITER, WORK)
    expected = writer.active(READER, WORK)
    if backend_name == "json":
        with writer.edit(WRITER, revision) as tx:
            tx.source("overflow-a", WORK, "x" * MAX_TEXT_BYTES)
            tx.source("overflow-b", WORK, "y" * MAX_TEXT_BYTES)
            tx.select(WORK, refs["main"])
        grown = engine(factory)
        assert grown.revision(WRITER, WORK) == revision + 1
        assert len(semantic_store.encode(grown.store.load())) > MAX_STATE_BYTES
        assert grown.read(READER, Ref("source", "overflow-a", 1))["text"].startswith("x")
        return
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


def _assert_history_view(view, generation, evidence):
    mapping = Ref("mapping", "history-selection", generation).data()
    derived = Ref("assertion", "history-derived", generation).data()
    ground = Ref("assertion", "history-ground", generation).data()
    assert (view["status"], view["mapping"], view["assertions"]) == ("complete", mapping, [derived])
    records = {tuple(record["ref"]): record for record in view["records"]}
    assert records[tuple(derived)]["ground_groups"] == [[{"ref": ground}]]
    assert records[tuple(ground)]["ground_groups"] == [[{"ref": evidence.data(), "span": [0, 8]}]]
    assert tuple(evidence.data()) in records


def _time_calls(patches, target, name, samples):
    operation = getattr(target, name)

    def measured(*args, **kwargs):
        started = time.perf_counter_ns()
        result = operation(*args, **kwargs)
        samples.append(time.perf_counter_ns() - started)
        return result

    patches.setattr(target, name, measured)


def _profile_history_reads(service, first_revision, profile):
    monkeypatch, commits = profile
    for mode, revision in (("current", None), ("oldest", first_revision)):
        times = {phase: [] for phase in ("read", "load", "decode", "lookup")}
        with monkeypatch.context() as patches:
            _time_calls(patches, service, "active", times["read"])
            _time_calls(patches, service.store, "load", times["load"])
            _time_calls(patches, semantic_store, "decode", times["decode"])
            _time_calls(patches, segmented_store, "_load", times["decode"])
            _time_calls(patches, semantic_engine, "_selection_at", times["lookup"])
            for _ in range(12):
                service.active(READER, WORK, at_revision=revision)
        medians = ", ".join(f"{phase} {median(samples) / 1e6:.4f}" for phase, samples in times.items())
        print(f"  {mode} phase medians ms: {medians}")
    print(f"  adapter commit median ms: {median(commits) / 1e6:.4f}")


def _measure_history(service, backend_name, generation, evidence, first_revision, write_times, *, profile=None):
    if os.environ.get("TIRZAH_HISTORY_CHECKPOINT") == "1" and hasattr(service.store, "checkpoint"):
        service.store.checkpoint()
    current_reads, historical_reads = [], []
    for _ in range(12):
        started = time.perf_counter_ns()
        current = service.active(READER, WORK)
        current_read = time.perf_counter_ns()
        historical = service.active(READER, WORK, at_revision=first_revision)
        finished = time.perf_counter_ns()
        current_reads.append(current_read - started)
        historical_reads.append(finished - current_read)
        _assert_history_view(current, generation, evidence[(generation - 1) % len(evidence)])
        _assert_history_view(historical, 1, evidence[0])

    tracemalloc.start()
    service.active(READER, WORK)
    peak_kib = tracemalloc.get_traced_memory()[1] / 1024
    tracemalloc.stop()
    size = _persisted_bytes(service.store)
    split = f" peak read memory {peak_kib:.0f} KiB"
    if hasattr(service.store, "bytes_on_disk"):
        parts = service.store.bytes_on_disk()
        split += (
            f" (manifest {parts['manifest']}, {parts['segment_count']} segments, {parts.get('page_count', 0)} pages)"
        )
    print(
        f"{backend_name} {generation} history changes, {size} bytes{split}, median ms "
        f"write {median(write_times) / 1e6:.2f}, current {median(current_reads) / 1e6:.2f}, "
        f"oldest {median(historical_reads) / 1e6:.2f}"
    )
    if profile is not None:
        _profile_history_reads(service, first_revision, profile)


def test_fixed_corpus_growing_history(backend, monkeypatch):
    factory, config = backend
    benchmark = os.environ.get("TIRZAH_HISTORY_BENCHMARK")
    full_run = benchmark in {"1", "spaced"}
    if benchmark == "spaced":
        monkeypatch.setattr(semantic_store, "encode", _spaced_encode)
    service = engine(factory)
    refs = seed(service, include_denied=False)
    evidence = (refs["a"], refs["b"])
    initial_state = service.store.load()
    other = service.active(READER, OTHER)
    seed_revision = service.revision(WRITER, WORK)
    first_revision = seed_revision + 1
    backend_name = _backend_name(config)
    checkpoints = (16, 128, 512, 943, 1024, 2048, 4096) if full_run else (16,)
    write_times = deque(maxlen=12)
    profile = None
    if os.environ.get("TIRZAH_HISTORY_PROFILE") == "1":
        commits = deque(maxlen=12)
        _time_calls(monkeypatch, service.store, "commit", commits)
        profile = (monkeypatch, commits)
    accepted = 0
    rejected = None

    for generation in range(1, 4097 if full_run else 17):
        source = evidence[(generation - 1) % len(evidence)]
        prior = generation - 1
        started = time.perf_counter_ns()
        try:
            with edit(service, WRITER) as tx:
                ground = tx.assertion(
                    "history-ground",
                    WORK,
                    "supports",
                    refs["signal"],
                    refs["recovery"],
                    ((Span(source, 0, 8),),),
                    prior=Ref("assertion", "history-ground", prior) if prior else None,
                    portable=True,
                )
                derived = tx.assertion(
                    "history-derived",
                    WORK,
                    "qualifies",
                    refs["alternate"],
                    refs["recovery"],
                    ((ground,),),
                    prior=Ref("assertion", "history-derived", prior) if prior else None,
                    portable=True,
                )
                mapping = tx.mapping(
                    "history-selection",
                    WORK,
                    (derived,),
                    prior=Ref("mapping", "history-selection", prior) if prior else None,
                    portable=True,
                )
                tx.select(WORK, mapping)
        except Bounds as exc:
            if not full_run or not ("snapshot limit" in str(exc) or "manifest exceeds" in str(exc)):
                raise
            rejected = generation
            break
        write_times.append(time.perf_counter_ns() - started)
        accepted = generation
        if accepted in checkpoints:
            _measure_history(service, backend_name, accepted, evidence, first_revision, write_times, profile=profile)

    reopened = engine(factory)
    assert reopened.revision(WRITER, WORK) == seed_revision + accepted
    assert reopened.store.load()["entries"]["source"] == initial_state["entries"]["source"]
    assert reopened.active(READER, OTHER) == other
    historical_generations = (1, accepted // 2, accepted) if full_run else range(1, accepted + 1)
    for generation in historical_generations:
        revision = seed_revision + generation
        view = reopened.active(READER, WORK, at_revision=revision)
        _assert_history_view(view, generation, evidence[(generation - 1) % len(evidence)])

    if full_run and rejected is not None:
        assert rejected == accepted + 1
        with pytest.raises(Unavailable):
            reopened.read_mapping(READER, Ref("mapping", "history-selection", rejected))
        if accepted not in checkpoints:
            _measure_history(reopened, backend_name, accepted, evidence, first_revision, write_times, profile=profile)
        print(f"{backend_name} rejected change {rejected} at its 1 MiB limit")
    elif full_run:
        print(f"{backend_name} accepted all {accepted} changes without reaching a limit")


def _process(config, instructions):
    setup = """
import json
import sys
from pathlib import Path
from tirzah.experimental.semantic_engine import SemanticEngine
from tirzah.experimental.semantic_store import JsonStore, MongoStore
from tirzah.experimental.segmented_store import SegmentedJsonStore, SegmentedMongoStore
config = json.loads(sys.argv[1])
segmented = config.get("layout") == "segmented"
if "path" in config:
    store = (SegmentedJsonStore if segmented else JsonStore)(Path(config["path"]))
else:
    from pymongo import MongoClient
    client = MongoClient(config["uri"], serverSelectionTimeoutMS=2000)
    collection = client["tirzah_semantic_experiment"][config["collection"]]
    store = (SegmentedMongoStore if segmented else MongoStore)(collection)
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
