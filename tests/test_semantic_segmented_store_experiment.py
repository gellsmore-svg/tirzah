"""Robustness controls for the experimental segmented layout (BUILD-NEXT 8 December 2026).

The behavioural suite in ``test_semantic_engine_experiment`` already runs on the
segmented backends. These tests add the cases specific to a manifest that
publishes immutable segments: interruption on either side of publication,
checkpoints, revocation for historical reads, missing segments and the
reversible experimental migration.
"""

from __future__ import annotations

import json

import pytest

from tirzah.experimental import segmented_store
from tirzah.experimental.segmented_store import SegmentedJsonStore, SegmentedMongoStore
from tirzah.experimental.semantic_engine import Denied, Ref, Span, Unavailable
from tirzah.experimental.semantic_store import JsonStore

from . import test_semantic_engine_experiment as baseline

backend = baseline.backend
mongo_server = baseline.mongo_server
engine, edit, seed = baseline.engine, baseline.edit, baseline.seed
READER, WRITER, AUDITOR, ADMIN = baseline.READER, baseline.WRITER, baseline.AUDITOR, baseline.ADMIN
WORK, OTHER = baseline.WORK, baseline.OTHER


def _segmented_only(config):
    if not baseline._segmented(config):
        pytest.skip("segmented layout control")


def _grow_history(service, refs, generations):
    """Revise a grounded assertion pair and its selected mapping, as in the history benchmark."""
    for generation in range(1, generations + 1):
        prior = generation - 1
        source = (refs["a"], refs["b"])[prior % 2]
        with edit(service, WRITER) as tx:
            ground = tx.assertion(
                "history-ground",
                WORK,
                "supports",
                refs["signal"],
                refs["recovery"],
                ((Span(source, 0, 8),),),
                prior=Ref("assertion", "history-ground", prior) if prior else None,
            )
            derived = tx.assertion(
                "history-derived",
                WORK,
                "qualifies",
                refs["alternate"],
                refs["recovery"],
                ((ground,),),
                prior=Ref("assertion", "history-derived", prior) if prior else None,
            )
            mapping = tx.mapping(
                "history-selection",
                WORK,
                (derived,),
                prior=Ref("mapping", "history-selection", prior) if prior else None,
            )
            tx.select(WORK, mapping)


def _every_view(service, principal=READER):
    """Outcome of the active view at every recorded revision, for both scopes."""
    views = {}
    last = service.store.load()["revision"]
    for scope in (WORK, OTHER):
        for revision in range(0, last + 1):
            try:
                views[scope, revision] = service.active(principal, scope, at_revision=revision)
            except (Unavailable, Denied) as error:
                views[scope, revision] = type(error).__name__
    return views


def _subprocess_commit(config, patch):
    return baseline._process(
        config,
        patch
        + """
with svc.edit("fixture-writer", svc.revision("fixture-writer", "work")) as tx:
    tx.source("crash-probe", "work", "Written by an interrupted or completed commit.")
""",
    )


def test_interruption_between_segment_write_and_publication(backend):
    factory, config = backend
    _segmented_only(config)
    service = engine(factory)
    seed(service)
    revision = service.revision(WRITER, WORK)
    expected = _every_view(service)
    before = factory().bytes_on_disk()

    killed = _subprocess_commit(config, "store._publish = lambda *args: os._exit(73)\nimport os\n")
    assert killed.returncode == 73, killed.stderr

    after = factory().bytes_on_disk()
    # The new segment reached storage but no manifest names it.
    assert after["segment_count"] == before["segment_count"] + 1
    assert after["manifest"] == before["manifest"]
    reopened = engine(factory)
    assert reopened.revision(WRITER, WORK) == revision
    assert _every_view(reopened) == expected
    with pytest.raises(Unavailable):
        reopened.read(READER, Ref("source", "crash-probe", 1))
    with edit(reopened, WRITER) as tx:
        tx.source("recovered", WORK, "A later transaction publishes normally.")
    assert reopened.revision(WRITER, WORK) == revision + 1


def test_interruption_after_publication_keeps_the_published_revision(backend):
    factory, config = backend
    _segmented_only(config)
    service = engine(factory)
    seed(service)
    revision = service.revision(WRITER, WORK)

    completed = _subprocess_commit(
        config,
        """
import os
publish = store._publish
def publish_then_exit(*args):
    publish(*args)
    os._exit(74)
store._publish = publish_then_exit
""",
    )
    assert completed.returncode == 74, completed.stderr
    reopened = engine(factory)
    assert reopened.revision(WRITER, WORK) == revision + 1
    assert reopened.read(READER, Ref("source", "crash-probe", 1))["text"].startswith("Written by")


def test_checkpoint_preserves_every_view_and_retains_segments(backend):
    factory, config = backend
    _segmented_only(config)
    service = engine(factory)
    refs = seed(service, include_denied=False)
    _grow_history(service, refs, 12)
    revision = service.store.load()["revision"]
    expected = {principal: _every_view(service, principal) for principal in (READER, AUDITOR)}
    before = factory().bytes_on_disk()

    summary = factory().checkpoint()
    assert summary["records"] > 0

    reopened = engine(factory)
    assert reopened.store.load()["revision"] == revision
    assert {principal: _every_view(reopened, principal) for principal in (READER, AUDITOR)} == expected
    after = factory().bytes_on_disk()
    assert after["segment_count"] == before["segment_count"] + 1

    # A current view now decodes the checkpoint alone.
    state = reopened.store.load()
    snapshot = baseline.semantic_engine._Snapshot(state, READER, ADMIN)
    selected = Ref(*state["selections"][WORK][-1]["mapping"])
    baseline.SemanticEngine._mapping_view(snapshot, selected, 32)
    assert state["entries"].segments_read == 1


def test_writer_loaded_before_a_checkpoint_still_commits(backend):
    factory, config = backend
    _segmented_only(config)
    service = engine(factory)
    refs = seed(service, include_denied=False)
    _grow_history(service, refs, 3)
    with edit(service, WRITER) as tx:
        factory().checkpoint()
        added = tx.source("after-checkpoint", WORK, "Recorded by a writer that loaded first.")
    reopened = engine(factory)
    assert reopened.read(READER, added)["text"] == "Recorded by a writer that loaded first."
    assert reopened.active(READER, WORK)["mapping"] == Ref("mapping", "history-selection", 3).data()


def test_revocation_applies_to_historical_reads(backend):
    factory, _ = backend
    service = engine(factory)
    refs = seed(service, include_denied=False)
    _grow_history(service, refs, 4)
    first = service.active(READER, WORK, at_revision=2)
    assert first["mapping"] == Ref("mapping", "history-selection", 1).data()

    with edit(service) as tx:
        tx.grant(READER, WORK, set())
    with pytest.raises(Denied):
        service.active(READER, WORK, at_revision=2)
    with pytest.raises(Unavailable):
        service.read(READER, Ref("assertion", "history-ground", 1))
    # A principal whose grant remains still reads the same historical view.
    assert service.active(AUDITOR, WORK, at_revision=2) == first


def test_missing_segment_fails_instead_of_returning_a_partial_view(backend):
    factory, config = backend
    _segmented_only(config)
    service = engine(factory)
    refs = seed(service, include_denied=False)
    _grow_history(service, refs, 2)
    store = factory()
    paged = segmented_store._normalise(store._read_manifest())["segments"]
    first_segment = segmented_store._Paged(paged, store._read_page)[0]
    if isinstance(store, SegmentedJsonStore):
        (store.segments / f"{first_segment}.json").unlink()
        expected_error = FileNotFoundError
    else:
        assert isinstance(store, SegmentedMongoStore)
        store.collection.delete_one({"_id": f"{store.namespace}:segment:{first_segment}"})
        expected_error = ValueError
    with pytest.raises(expected_error):
        engine(factory).active(READER, WORK)


def test_reversible_migration_reproduces_every_historical_view(backend, tmp_path):
    factory, config = backend
    _segmented_only(config)
    source = engine(lambda: JsonStore(tmp_path / "whole-snapshot.json"))
    refs = seed(source)
    _grow_history(source, refs, 6)
    snapshot = source.store.load()
    expected = {principal: _every_view(source, principal) for principal in (READER, AUDITOR)}

    factory().import_snapshot(json.loads(json.dumps(snapshot)))
    migrated = engine(factory)
    assert {principal: _every_view(migrated, principal) for principal in (READER, AUDITOR)} == expected
    assert factory().export_snapshot() == snapshot

    # Import refuses a populated store rather than merging histories.
    with pytest.raises(baseline.Conflict):
        factory().import_snapshot(snapshot)


# --- Paged index (M1 P1) ---------------------------------------------------------


def _paired(factory, tmp_path, generations):
    """Apply the same operations to the segmented store and a whole-snapshot reference."""
    segmented = engine(factory)
    reference = engine(lambda: JsonStore(tmp_path / "reference.json"))
    for service in (segmented, reference):
        refs = seed(service, include_denied=False)
        _grow_history(service, refs, generations)
    return segmented, reference


def test_paged_index_matches_whole_snapshot_views(backend, tmp_path, monkeypatch):
    factory, config = backend
    _segmented_only(config)
    monkeypatch.setattr(segmented_store, "PAGE_SIZE", 4)
    segmented, reference = _paired(factory, tmp_path, 14)
    sizes = factory().bytes_on_disk()
    assert sizes["page_count"] > 0
    expected = {principal: _every_view(reference, principal) for principal in (READER, AUDITOR)}
    for service in (segmented, engine(factory)):
        assert {principal: _every_view(service, principal) for principal in (READER, AUDITOR)} == expected
    assert factory().export_snapshot() == reference.store.load()
    factory().checkpoint()
    assert {principal: _every_view(engine(factory), principal) for principal in (READER, AUDITOR)} == expected
    assert factory().export_snapshot() == reference.store.load()
    # Discovery and history lookups work across page boundaries.
    assert engine(factory).latest(READER, WORK, "assertion", "history-ground").revision == 14


def test_interruption_after_pages_are_written_before_publication(backend, tmp_path, monkeypatch):
    factory, config = backend
    _segmented_only(config)
    monkeypatch.setattr(segmented_store, "PAGE_SIZE", 4)
    service, _ = _paired(factory, tmp_path, 3)
    revision = service.store.load()["revision"]
    expected = _every_view(service)
    before = factory().bytes_on_disk()
    killed = baseline._process(
        config,
        """
import os
import tirzah.experimental.segmented_store as segmented_store
segmented_store.PAGE_SIZE = 4
write_page = store._write_page
def write_then_exit(*args):
    write_page(*args)
    os._exit(75)
store._write_page = write_then_exit
from tirzah.experimental.semantic_engine import Ref, Span
with svc.edit("fixture-writer", svc.revision("fixture-writer", "work")) as tx:
    prior = None
    for number in range(4):
        # Four revisions of one key fill one index page in this commit.
        prior = tx.source("page-probe", "work", f"Revision {number} fills an index page.", prior=prior)
""",
    )
    assert killed.returncode == 75, killed.stderr
    after = factory().bytes_on_disk()
    assert after["page_count"] > before["page_count"]
    assert after["manifest"] == before["manifest"]
    reopened = engine(factory)
    assert reopened.store.load()["revision"] == revision
    assert _every_view(reopened) == expected


def test_v1_manifest_still_loads_and_upgrades_on_commit(backend, tmp_path):
    factory, config = backend
    _segmented_only(config)
    service, reference = _paired(factory, tmp_path, 3)
    store = factory()
    manifest = segmented_store._normalise(store._read_manifest())
    assert not manifest["segments"]["pages"]

    def flatten(paged):
        return paged["tail"]

    v1 = {
        **manifest,
        "format": "tirzah-semantic-segmented-experiment-v1",
        "index": {kind: {key: flatten(p) for key, p in keys.items()} for kind, keys in manifest["index"].items()},
        "selections": {scope: flatten(p) for scope, p in manifest["selections"].items()},
        "segments": flatten(manifest["segments"]),
    }
    store._publish(manifest["revision"], lambda current: {**v1, "generation": current["generation"] + 1})
    assert store._read_manifest()["format"].endswith("-v1")
    assert _every_view(engine(factory)) == _every_view(reference)
    with edit(engine(factory), WRITER) as tx:
        tx.source("after-upgrade", WORK, "Written through a v1 manifest.")
    assert factory()._read_manifest()["format"].endswith("-v2")
    assert engine(factory).read(READER, Ref("source", "after-upgrade", 1))["text"].startswith("Written")


# --- Opt-in scattered-graph measurement ------------------------------------------


@pytest.mark.skipif(
    not __import__("os").environ.get("TIRZAH_SCATTERED_BENCHMARK"),
    reason="set TIRZAH_SCATTERED_BENCHMARK=1 to measure scattered-graph reads",
)
def test_scattered_graph_costs(backend):
    """A view whose 32 roots were written in separate commits among unrelated history."""
    import time
    import tracemalloc
    from statistics import median

    factory, config = backend
    fillers = int(__import__("os").environ.get("TIRZAH_SCATTERED_FILLERS", "24"))
    service = engine(factory)
    refs = seed(service, include_denied=False)
    roots, write_times = [], []
    for index in range(32):
        for filler in range(fillers):
            with edit(service, WRITER) as tx:
                tx.source(f"filler-{index}-{filler}", OTHER, "Unrelated history between graph writes.")
        started = time.perf_counter()
        with edit(service, WRITER) as tx:
            evidence = tx.source(f"evidence-{index}", WORK, f"Observation {index} was recorded.")
            roots.append(
                tx.assertion(
                    f"scattered-{index}",
                    WORK,
                    "supports",
                    refs["signal"],
                    refs["recovery"],
                    ((Span(evidence, 0, 11),),),
                )
            )
        write_times.append((time.perf_counter() - started) * 1000)
    with edit(service, WRITER) as tx:
        tx.select(WORK, tx.mapping("scattered", WORK, tuple(roots)))

    def measure(label):
        reads = []
        for _ in range(12):
            started = time.perf_counter()
            view = service.active(READER, WORK)
            reads.append((time.perf_counter() - started) * 1000)
        assert view["status"] == "complete" and len(view["assertions"]) == 32
        started = time.perf_counter()
        engine(factory).active(READER, WORK)
        reopen = (time.perf_counter() - started) * 1000
        tracemalloc.start()
        service.active(READER, WORK)
        peak = tracemalloc.get_traced_memory()[1] / 1024
        tracemalloc.stop()
        print(
            f"| {baseline._backend_name(config)}{label} | {service.store.load()['revision']} | "
            f"{baseline._persisted_bytes(service.store)} | {median(write_times):.2f} | {median(reads):.2f} | "
            f"{reopen:.2f} | {peak:.0f} |"
        )

    print()
    measure("")
    if hasattr(service.store, "checkpoint"):
        factory().checkpoint()
        measure(" + checkpoint")
