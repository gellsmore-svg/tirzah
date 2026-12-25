"""Generic ledger behaviour. No domain vocabulary."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from tirzah.ledger import Conflict, Ledger, LedgerError
from tirzah.record_log import RecordLog


def _open(tmp_path) -> Ledger:
    ledger = Ledger(tmp_path / "ledger.sqlite")
    ledger.create_instance("one", config={"consumer": "test"}, authority="tester")
    return ledger


def test_instances_are_isolated_and_idempotent(tmp_path):
    ledger = _open(tmp_path)
    ledger.create_instance("one", config={"consumer": "test"}, authority="tester")
    ledger.create_instance("two", config={"consumer": "other"}, authority="tester")
    provenance = {"source": "fixture"}
    ledger.put_entity(
        "one", "item-1", "item", {"name": "alpha"}, authority="tester", provenance=provenance
    )
    assert ledger.get_entity("two", "item-1") is None
    again = ledger.get_entity("one", "item-1")
    assert again is not None
    assert again["payload"]["name"] == "alpha"
    with pytest.raises(Conflict):
        ledger.create_instance("one", config={"consumer": "changed"}, authority="tester")


def test_has_instance_does_not_create_one(tmp_path):
    ledger = Ledger(tmp_path / "ledger.sqlite")
    assert ledger.has_instance("one") is False
    ledger.create_instance("one", config={"consumer": "test"}, authority="tester")
    assert ledger.has_instance("one") is True
    assert ledger.has_instance("two") is False
    with pytest.raises(LedgerError):
        ledger.has_instance("")


def test_observed_evidence_cannot_be_superseded(tmp_path):
    ledger = _open(tmp_path)
    provenance = {"source": "fixture"}
    ledger.put_entity("one", "item-1", "item", {"name": "alpha"}, authority="tester", provenance=provenance)
    ledger.add_assertion(
        "one",
        "fact-1",
        subject_id="item-1",
        predicate="colour",
        literal="red",
        epistemic_class="observed",
        authority="tester",
        provenance=provenance,
    )
    with pytest.raises(LedgerError, match="observed"):
        ledger.supersede(
            "one",
            "fact-1",
            replacement_id="fact-2",
            literal="blue",
            epistemic_class="derived",
            authority="tester",
            provenance=provenance,
        )
    page = ledger.query_assertions("one", subject_id="item-1", status="active")
    assert page.total == 1
    assert page.complete is True
    assert page.rows[0]["literal"] == "red"


def test_non_observed_supersession_keeps_history(tmp_path):
    ledger = _open(tmp_path)
    provenance = {"source": "fixture"}
    ledger.put_entity("one", "item-1", "item", {"name": "alpha"}, authority="tester", provenance=provenance)
    ledger.add_assertion(
        "one",
        "fact-1",
        subject_id="item-1",
        predicate="label",
        literal="first",
        epistemic_class="proposed",
        authority="tester",
        provenance=provenance,
    )
    ledger.supersede(
        "one",
        "fact-1",
        replacement_id="fact-2",
        literal="second",
        epistemic_class="accepted",
        authority="reviewer",
        provenance={"source": "review"},
    )
    active = ledger.query_assertions("one", subject_id="item-1", status="active")
    old = ledger.query_assertions("one", subject_id="item-1", status="superseded")
    assert [row["literal"] for row in active.rows] == ["second"]
    assert [row["literal"] for row in old.rows] == ["first"]
    assert active.rows[0]["supersedes"] == "fact-1"


def test_retraction_keeps_the_row_and_writes_no_replacement(tmp_path):
    ledger = _open(tmp_path)
    provenance = {"source": "fixture"}
    ledger.put_entity("one", "item-1", "item", {"name": "alpha"}, authority="tester", provenance=provenance)
    ledger.add_assertion(
        "one",
        "fact-observed",
        subject_id="item-1",
        predicate="colour",
        literal="red",
        epistemic_class="observed",
        authority="tester",
        provenance=provenance,
    )
    ledger.add_assertion(
        "one",
        "fact-derived",
        subject_id="item-1",
        predicate="label",
        literal="first",
        epistemic_class="derived",
        authority="tester",
        provenance=provenance,
    )
    with pytest.raises(LedgerError, match="observed"):
        ledger.retract("one", "fact-observed", authority="tester", provenance={"source": "withdraw"})
    assert ledger.get_assertion("one", "fact-observed")["status"] == "active"
    assert ledger.get_retraction("one", "fact-observed") is None
    ledger.retract("one", "fact-derived", authority="reviewer", provenance={"source": "withdraw", "reason": "no longer held"})
    assert ledger.get_assertion("one", "fact-derived")["status"] == "retracted"
    withdrawal = ledger.get_retraction("one", "fact-derived")
    assert withdrawal["authority"] == "reviewer"
    assert withdrawal["provenance"]["reason"] == "no longer held"
    active = ledger.query_assertions("one", subject_id="item-1", predicate="label", status="active")
    assert active.total == 0
    assert ledger.subject_ids("one", predicate="label", status="retracted") == ["item-1"]
    assert ledger.subject_ids("one", predicate="label", status="active") == []
    with pytest.raises(LedgerError, match="not active"):
        ledger.retract("one", "fact-derived", authority="reviewer", provenance={"source": "withdraw"})
    destination = tmp_path / "records.jsonl"
    ledger.export_records(destination)
    restored = Ledger.import_records(destination, tmp_path / "restored.sqlite")
    assert restored.get_assertion("one", "fact-derived")["status"] == "retracted"
    assert restored.get_retraction("one", "fact-derived")["provenance"]["source"] == "withdraw"
    assert restored.get_assertion("one", "fact-observed")["literal"] == "red"
    restored.close()
    log = RecordLog.open(tmp_path / "portable")
    log.create_instance("one", config={"consumer": "test"}, authority="tester")
    log.put_entity("one", "item-1", "item", {"name": "alpha"}, authority="tester", provenance=provenance)
    log.add_assertion(
        "one",
        "fact-derived",
        subject_id="item-1",
        predicate="label",
        literal="first",
        epistemic_class="derived",
        authority="tester",
        provenance=provenance,
    )
    log.retract("one", "fact-derived", authority="reviewer", provenance={"source": "withdraw"})
    log.close()
    index = tmp_path / "portable" / "index.sqlite"
    index.unlink()
    for suffix in ("-wal", "-shm"):
        Path(str(index) + suffix).unlink(missing_ok=True)
    reopened = RecordLog.open(tmp_path / "portable")
    assert reopened._ledger.get_assertion("one", "fact-derived")["status"] == "retracted"
    assert reopened._ledger.get_retraction("one", "fact-derived")["authority"] == "reviewer"
    reopened.close()
    ledger.close()


def test_literals_by_subject_keeps_assertion_order_across_chunks(tmp_path):
    ledger = _open(tmp_path)
    provenance = {"source": "fixture"}
    ledger.put_entity("one", "item-1", "item", {"name": "alpha"}, authority="tester", provenance=provenance)
    ledger.add_assertion(
        "one",
        "fact-b",
        subject_id="item-1",
        predicate="label",
        literal="second",
        epistemic_class="derived",
        authority="tester",
        provenance=provenance,
    )
    ledger.add_assertion(
        "one",
        "fact-a",
        subject_id="item-1",
        predicate="label",
        literal="first",
        epistemic_class="derived",
        authority="tester",
        provenance=provenance,
    )
    ids = ["item-1"]
    for index in range(400):
        entity_id = f"item-{index:04d}"
        ids.append(entity_id)
        ledger.put_entity(
            "one", entity_id, "item", {"n": index}, authority="tester", provenance=provenance
        )
        ledger.add_assertion(
            "one",
            f"fact-{index:04d}",
            subject_id=entity_id,
            predicate="label",
            literal=index,
            epistemic_class="derived",
            authority="tester",
            provenance=provenance,
        )
    found = ledger.literals_by_subject("one", ["missing", *ids], predicate="label")
    assert found["missing"] == []
    assert [row["assertion_id"] for row in found["item-1"]] == ["fact-a", "fact-b"]
    assert [row["literal"] for row in found["item-1"]] == ["first", "second"]
    assert len(found) == 402
    assert found["item-0000"][0]["literal"] == 0
    assert found["item-0399"][0]["literal"] == 399
    assert ledger.literals_by_subject("one", [], predicate="label") == {}
    ledger.close()


def test_query_page_reports_completeness(tmp_path):
    ledger = _open(tmp_path)
    provenance = {"source": "fixture"}
    for index in range(5):
        ledger.put_entity(
            "one",
            f"item-{index}",
            "item",
            {"n": index},
            authority="tester",
            provenance=provenance,
        )
        ledger.add_assertion(
            "one",
            f"fact-{index}",
            subject_id=f"item-{index}",
            predicate="kind",
            literal="same",
            epistemic_class="derived",
            authority="tester",
            provenance=provenance,
        )
    page = ledger.subjects_matching(
        "one",
        [{"predicate": "kind", "literal": "same"}],
        limit=2,
        offset=0,
    )
    assert page.total == 5
    assert page.complete is False
    assert [row["subject_id"] for row in page.rows] == ["item-0", "item-1"]
    rest = ledger.subjects_matching(
        "one",
        [{"predicate": "kind", "literal": "same"}],
        limit=10,
        offset=2,
    )
    assert rest.complete is True
    assert rest.total == 5
    assert [row["subject_id"] for row in rest.rows] == ["item-2", "item-3", "item-4"]


def test_traversal_is_directional(tmp_path):
    ledger = _open(tmp_path)
    provenance = {"source": "fixture"}
    for entity_id in ("left", "right"):
        ledger.put_entity("one", entity_id, "item", {}, authority="tester", provenance=provenance)
    ledger.add_assertion(
        "one",
        "link-1",
        subject_id="left",
        predicate="joins",
        object_id="right",
        epistemic_class="derived",
        authority="tester",
        provenance=provenance,
    )
    outward = ledger.traverse("one", "left", "joins", direction="out")
    inward = ledger.traverse("one", "right", "joins", direction="in")
    assert outward.rows[0]["object_id"] == "right"
    assert inward.rows[0]["subject_id"] == "left"


def test_extension_rows_do_not_cross_instances(tmp_path):
    ledger = _open(tmp_path)
    ledger.create_instance("two", config={"consumer": "other"}, authority="tester")
    ledger.create_extension_table("x_mark", (("label", "TEXT"), ("n", "INTEGER")))
    ledger.create_extension_index("idx_mark_label", "x_mark", ("label",))
    ledger.extension_replace("x_mark", "one", [{"label": "a", "n": 1}, {"label": "b", "n": 2}])
    ledger.extension_insert("x_mark", "two", [{"label": "a", "n": 9}])
    page = ledger.extension_query("x_mark", "one", {"label": "a"})
    assert page.total == 1
    assert page.rows[0]["n"] == 1
    assert page.complete is True


def test_extension_count_groups_matching_rows_by_one_column(tmp_path):
    ledger = _open(tmp_path)
    ledger.create_instance("two", config={"consumer": "other"}, authority="tester")
    ledger.create_extension_table("x_pair", (("key", "TEXT"), ("n", "INTEGER")))
    ledger.extension_replace("x_pair", "one", [{"key": k, "n": 2} for k in ("a\tb", "a\tb", "c\tb", "a\tc", "a_x\tb")])
    ledger.extension_insert("x_pair", "two", [{"key": "a\tb", "n": 2}])
    assert ledger.extension_count("x_pair", "one", {"n": 2}, group_by="key", like={"key": "%\tb"}) == [("a\tb", 2), ("a_x\tb", 1), ("c\tb", 1)]
    assert ledger.extension_count("x_pair", "one", {}, group_by="key", like={"key": "a!_%"}) == [("a_x\tb", 1)]
    with pytest.raises(LedgerError):
        ledger.extension_count("x_pair", "one", {}, group_by="key; DROP")


def test_interrupt_stops_a_running_read_and_leaves_the_ledger_usable(tmp_path):
    import sqlite3
    import threading

    ledger = _open(tmp_path)
    timer = threading.Timer(0.2, ledger.interrupt)
    timer.start()
    with pytest.raises(sqlite3.OperationalError, match="interrupted"):
        ledger._conn.execute("WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT COUNT(*) FROM n").fetchone()
    timer.join()
    assert ledger.has_instance("one")


def test_backup_reopens(tmp_path):
    ledger = _open(tmp_path)
    provenance = {"source": "fixture"}
    ledger.put_blob("one", b"abc", media_type="text/plain", provenance=provenance, authority="tester")
    destination = tmp_path / "copy.sqlite"
    ledger.backup(destination)
    ledger.close()
    copy = Ledger(destination)
    row = copy._conn.execute("SELECT content FROM blobs").fetchone()
    assert bytes(row["content"]) == b"abc"
    copy.close()


def test_entity_body_is_immutable(tmp_path):
    ledger = _open(tmp_path)
    provenance = {"source": "fixture"}
    ledger.put_entity("one", "item-1", "item", {"name": "alpha"}, authority="tester", provenance=provenance)
    ledger.put_entity("one", "item-1", "item", {"name": "alpha"}, authority="tester", provenance=provenance)
    with pytest.raises(Conflict):
        ledger.put_entity("one", "item-1", "item", {"name": "beta"}, authority="tester", provenance=provenance)


def test_constraint_can_reject_a_write(tmp_path):
    ledger = _open(tmp_path)

    def reject_type(_instance, operation, record):
        if operation == "put_entity" and record["entity_type"] == "forbidden":
            raise LedgerError("type is not allowed")

    ledger.register_constraint(reject_type)
    with pytest.raises(LedgerError, match="not allowed"):
        ledger.put_entity("one", "item-1", "forbidden", {}, authority="tester", provenance={"source": "x"})


def test_backup_refuses_an_existing_destination(tmp_path):
    ledger = _open(tmp_path)
    destination = tmp_path / "copy.sqlite"
    destination.write_bytes(b"already")
    with pytest.raises(LedgerError, match="already exists"):
        ledger.backup(destination)
    assert destination.read_bytes() == b"already"


def test_record_interchange_preserves_history_and_reopens(tmp_path):
    ledger = _open(tmp_path)
    provenance = {"source": "fixture", "note": "kept"}
    ledger.put_entity("one", "item-1", "item", {"name": "alpha"}, authority="tester", provenance=provenance)
    ledger.put_entity("one", "item-2", "item", {"name": "beta"}, authority="tester", provenance=provenance)
    digest = ledger.put_blob(
        "one", b"evidence", media_type="text/plain", provenance=provenance, authority="tester"
    )
    ledger.add_assertion(
        "one",
        "fact-1",
        subject_id="item-1",
        predicate="label",
        literal={"text": "first"},
        epistemic_class="proposed",
        authority="tester",
        provenance=provenance,
    )
    ledger.supersede(
        "one",
        "fact-1",
        replacement_id="fact-2",
        literal={"text": "second"},
        epistemic_class="derived",
        authority="tester",
        provenance=provenance,
    )
    ledger.add_assertion(
        "one",
        "fact-3",
        subject_id="item-1",
        predicate="seen",
        literal="red",
        epistemic_class="observed",
        authority="tester",
        provenance=provenance,
    )
    ledger.set_sequence("one", "order", ["item-1", "item-2"], authority="tester", provenance=provenance)
    portable = RecordLog.open(tmp_path / "portable")
    _populate(portable)
    assert _view(portable) == _view(ledger)
    portable.close()
    index = tmp_path / "portable" / "index.sqlite"
    index.unlink()
    for suffix in ("-wal", "-shm"):
        Path(str(index) + suffix).unlink(missing_ok=True)
    reopened = RecordLog.open(tmp_path / "portable")
    assert _view(reopened) == _view(ledger)
    assert reopened.get_blob(digest)["content"] == b"evidence"
    reopened.close()
    ledger.create_extension_table("x_mark", (("label", "TEXT"),))
    ledger.extension_insert("x_mark", "one", [{"label": "extension-sentinel-not-evidence"}])
    original_revision = ledger.get_entity("one", "item-1")["revision"]
    destination = tmp_path / "records.jsonl"
    exported = ledger.export_records(destination)
    text = destination.read_text(encoding="utf-8")
    assert "extension-sentinel-not-evidence" not in text
    assert text.startswith('{"authoritative":"these-records"')
    assert "\n" in text
    restored = Ledger.import_records(destination, tmp_path / "restored.sqlite")
    assert _view(restored) == _view(ledger)
    assert restored.get_entity("one", "item-1")["revision"] == original_revision
    assert restored.get_entity("one", "item-1")["provenance"]["note"] == "kept"
    assert restored.get_blob(digest)["content"] == b"evidence"
    with pytest.raises(LedgerError, match="observed"):
        restored.supersede(
            "one",
            "fact-3",
            replacement_id="fact-4",
            literal="blue",
            epistemic_class="derived",
            authority="tester",
            provenance=provenance,
        )

    def reject_type(_instance, operation, record):
        if operation == "put_entity" and record["entity_type"] == "forbidden":
            raise LedgerError("type is not allowed")

    restored.register_constraint(reject_type)
    with pytest.raises(LedgerError, match="not allowed"):
        restored.put_entity("one", "nope", "forbidden", {}, authority="tester", provenance=provenance)
    restored.close()
    ledger.close()
    assert exported["records"] > 0
    assert exported["bytes"] == destination.stat().st_size


def test_a_record_file_can_exceed_the_snapshot_limit(tmp_path):
    from tirzah.experimental.semantic_store import MAX_STATE_BYTES

    ledger = _open(tmp_path)
    payload = {"note": "n" * 800}
    provenance = {"source": "fixture"}
    for number in range(1500):
        ledger.put_entity(
            "one", f"item-{number}", "item", payload, authority="tester", provenance=provenance
        )
    destination = tmp_path / "records.jsonl"
    exported = ledger.export_records(destination)
    assert MAX_STATE_BYTES == 1024 * 1024
    assert exported["bytes"] > MAX_STATE_BYTES
    restored = Ledger.import_records(destination, tmp_path / "restored.sqlite")
    page = restored.query_entities("one", entity_type="item", limit=None)
    assert page.total == 1500
    assert page.complete is True
    restored.close()
    ledger.close()


def test_an_interrupted_record_file_is_not_imported(tmp_path):
    ledger = _open(tmp_path)
    ledger.put_entity("one", "item-1", "item", {"name": "alpha"}, authority="tester", provenance={"source": "fixture"})
    destination = tmp_path / "records.jsonl"
    ledger.export_records(destination)
    lines = destination.read_text(encoding="utf-8").splitlines()
    destination.write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")
    target = tmp_path / "restored.sqlite"
    with pytest.raises(LedgerError, match="end marker"):
        Ledger.import_records(destination, target)
    assert not target.exists()
    assert not Path(str(target) + "-wal").exists()
    ledger.close()


def test_deleting_the_index_rebuilds_it_from_the_log(tmp_path):
    log = RecordLog.open(tmp_path / "portable")
    log.create_instance("one", config={"consumer": "test"}, authority="tester")
    log.put_entity("one", "item-1", "item", {"name": "alpha"}, authority="tester", provenance={"source": "fixture"})
    log.close()
    index = tmp_path / "portable" / "index.sqlite"
    index.unlink()
    for suffix in ("-wal", "-shm"):
        Path(str(index) + suffix).unlink(missing_ok=True)
    (tmp_path / "portable" / "manifest.json").unlink()
    reopened = RecordLog.open(tmp_path / "portable")
    assert reopened.get_entity("one", "item-1")["payload"]["name"] == "alpha"
    reopened.close()


def test_a_commit_failure_after_publication_rebuilds_the_index(tmp_path):
    log = RecordLog.open(tmp_path / "portable")
    log.create_instance("one", config={"consumer": "test"}, authority="tester")
    real_append = log._append_commit

    def append(operations):
        real_append(operations)
        raise sqlite3.OperationalError("injected after the commit line")

    log._append_commit = append
    log.put_entity("one", "item-1", "item", {"name": "alpha"}, authority="tester", provenance={"source": "fixture"})
    assert log.get_entity("one", "item-1")["payload"]["name"] == "alpha"
    log.close()
    reopened = RecordLog.open(tmp_path / "portable")
    assert reopened.get_entity("one", "item-1")["payload"]["name"] == "alpha"
    reopened.close()


def _write_items(directory: str, prefix: str) -> None:
    log = RecordLog.open(directory)
    for number in range(10):
        log.put_entity(
            "one",
            f"{prefix}-{number}",
            "item",
            {"name": prefix, "number": number},
            authority="tester",
            provenance={"source": "fixture"},
        )
    log.close()


def test_two_processes_keep_both_writers(tmp_path):
    import multiprocessing

    directory = tmp_path / "portable"
    log = RecordLog.open(directory)
    log.create_instance("one", config={"consumer": "test"}, authority="tester")
    log.close()
    context = multiprocessing.get_context("fork")
    processes = [
        context.Process(target=_write_items, args=(str(directory), name))
        for name in ("left", "right")
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join()
    assert [process.exitcode for process in processes] == [0, 0]
    reopened = RecordLog.open(directory)
    page = reopened.query_entities("one", entity_type="item", limit=None)
    assert page.total == 20
    reopened.close()


def test_two_threads_keep_both_writers(tmp_path):
    import threading

    log = RecordLog.open(tmp_path / "portable")
    log.create_instance("one", config={"consumer": "test"}, authority="tester")
    errors = []

    def write(prefix: str) -> None:
        try:
            for number in range(30):
                log.put_entity(
                    "one",
                    f"{prefix}-{number}",
                    "item",
                    {"name": prefix, "number": number},
                    authority="tester",
                    provenance={"source": "fixture"},
                )
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=write, args=(name,)) for name in ("left", "right")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    page = log.query_entities("one", entity_type="item", limit=None)
    assert page.total == 60
    assert page.complete is True
    log.close()


def test_a_failed_record_transaction_appends_nothing(tmp_path):
    log = RecordLog.open(tmp_path / "portable")
    log.create_instance("one", config={"consumer": "test"}, authority="tester")
    before = log.log_path.stat().st_size
    with pytest.raises(LedgerError, match="stop"):
        with log.transaction():
            log.put_entity(
                "one", "item-1", "item", {"name": "alpha"}, authority="tester", provenance={"source": "fixture"}
            )
            raise LedgerError("stop")
    assert log.get_entity("one", "item-1") is None
    assert log.log_path.stat().st_size == before
    log.close()


def _populate(store) -> None:
    provenance = {"source": "fixture", "note": "kept"}
    store.create_instance("one", config={"consumer": "test"}, authority="tester")
    store.put_entity("one", "item-1", "item", {"name": "alpha"}, authority="tester", provenance=provenance)
    store.put_entity("one", "item-2", "item", {"name": "beta"}, authority="tester", provenance=provenance)
    store.put_blob("one", b"evidence", media_type="text/plain", provenance=provenance, authority="tester")
    store.add_assertion(
        "one",
        "fact-1",
        subject_id="item-1",
        predicate="label",
        literal={"text": "first"},
        epistemic_class="proposed",
        authority="tester",
        provenance=provenance,
    )
    store.supersede(
        "one",
        "fact-1",
        replacement_id="fact-2",
        literal={"text": "second"},
        epistemic_class="derived",
        authority="tester",
        provenance=provenance,
    )
    store.add_assertion(
        "one",
        "fact-3",
        subject_id="item-1",
        predicate="seen",
        literal="red",
        epistemic_class="observed",
        authority="tester",
        provenance=provenance,
    )
    store.set_sequence("one", "order", ["item-1", "item-2"], authority="tester", provenance=provenance)


def _view(store) -> dict:
    active = store.query_assertions("one", subject_id="item-1", status="active", limit=None)
    superseded = store.query_assertions("one", subject_id="item-1", status="superseded", limit=None)

    def rows(page):
        return [
            (row["assertion_id"], row["literal"], row["epistemic_class"], row["status"], row["supersedes"])
            for row in page.rows
        ]

    first = store.get_entity("one", "item-1")
    second = store.get_entity("one", "item-2")
    return {
        "entities": [
            (first["payload"], first["provenance"], first["revision"]),
            (second["payload"], second["provenance"], second["revision"]),
        ],
        "active": rows(active),
        "superseded": rows(superseded),
        "sequence": store.get_sequence("one", "order")["entity_ids"],
    }


def test_database_file_is_sqlite(tmp_path):
    ledger = _open(tmp_path)
    ledger.close()
    connection = sqlite3.connect(tmp_path / "ledger.sqlite")
    tables = {
        row[0]
        for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    connection.close()
    assert {"instances", "entities", "assertions", "blobs", "sequence_members"} <= tables


def test_a_rare_predicate_is_read_from_its_index_in_the_same_order(tmp_path, monkeypatch):
    """The primary key answers the ordering and would otherwise be walked in full."""
    from tirzah import ledger as module

    ledger = _open(tmp_path)
    provenance = {"source": "fixture"}
    ledger.put_entity("one", "item-1", "item", {}, authority="tester", provenance=provenance)
    for number in range(40):
        ledger.add_assertion(
            "one",
            f"a{(number * 7) % 40:02d}",
            subject_id="item-1",
            predicate="rare" if number % 10 == 0 else "common",
            literal=number,
            epistemic_class="derived",
            authority="tester",
            provenance=provenance,
        )
    plans = []
    ledger._conn.set_trace_callback(plans.append)
    rare = ledger.query_assertions("one", predicate="rare", limit=None)
    ledger._conn.set_trace_callback(None)
    selected = next(item for item in plans if item.startswith("SELECT * FROM assertions"))
    plan = " ".join(
        str(row["detail"]) for row in ledger._conn.execute("EXPLAIN QUERY PLAN " + selected)
    )
    assert "idx_assert_pred" in plan
    ids = [row["assertion_id"] for row in rare.rows]
    assert ids == sorted(ids) and rare.total == 4

    sorted_pages = [ledger.query_assertions("one", predicate="common", limit=7, offset=at).rows for at in range(0, 36, 7)]
    monkeypatch.setattr(module, "_SORT_LIMIT", 0)
    keyed_pages = [ledger.query_assertions("one", predicate="common", limit=7, offset=at).rows for at in range(0, 36, 7)]
    assert sorted_pages == keyed_pages


def test_a_ledger_opened_read_only_reads_and_refuses_writes(tmp_path):
    import sqlite3

    from tirzah.ledger import Ledger, LedgerError

    path = tmp_path / "ledger.sqlite"
    writer = Ledger(path)
    writer.create_instance("one", config={}, authority="test")
    writer.put_entity("one", "e1", "thing", {"name": "first"}, authority="test", provenance={"source": "test"})
    writer.close()
    reader = Ledger(path, read_only=True)
    assert reader.get_entity("one", "e1")["payload"] == {"name": "first"}
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        reader.put_entity("one", "e2", "thing", {}, authority="test", provenance={"source": "test"})
    reader.close()
    assert not (tmp_path / "ledger.sqlite-wal").exists()
    with pytest.raises(LedgerError, match="no ledger"):
        Ledger(tmp_path / "missing.sqlite", read_only=True)


def test_subjects_matching_gives_the_same_subjects_whichever_filter_is_broad(tmp_path):
    from tirzah.ledger import Ledger

    ledger = Ledger(tmp_path / "ledger.sqlite")
    ledger.create_instance("one", config={}, authority="test")
    for number in range(40):
        subject = f"s{number}"
        ledger.put_entity("one", subject, "thing", {"n": number}, authority="test", provenance={"source": "test"})
        for predicate, value in (("role", "common"), ("group", f"g{number % 8}")):
            ledger.add_assertion("one", f"a:{subject}:{predicate}", subject_id=subject, predicate=predicate, literal=value,
                                 epistemic_class="observed", authority="test", provenance={"source": "test"})  # fmt: skip
    narrow = {"predicate": "group", "literal": "g3"}
    broad = {"predicate": "role", "literal": "common"}
    one = ledger.subjects_matching("one", [broad, narrow], limit=None).rows
    two = ledger.subjects_matching("one", [narrow, broad], limit=None).rows
    assert [row["subject_id"] for row in one] == [row["subject_id"] for row in two] == ["s11", "s19", "s27", "s3", "s35"]
    assert ledger.subjects_matching("one", [broad, {"predicate": "group", "literal": "none"}], limit=None).total == 0
    ledger.close()


def test_a_read_only_ledger_sees_writes_still_in_the_write_ahead_log(tmp_path):
    path = tmp_path / "ledger.sqlite"
    writer = Ledger(path)
    writer.create_instance("one", config={}, authority="tester")
    writer.put_entity("one", "first", "item", {"n": 1}, authority="tester", provenance={"source": "fixture"})
    # The writer stays open, so its writes stay in the log and out of the main file.
    writer._conn.execute("PRAGMA wal_autocheckpoint = 0")
    writer.put_entity("one", "second", "item", {"n": 2}, authority="tester", provenance={"source": "fixture"})
    assert Path(str(path) + "-wal").stat().st_size > 0
    reader = Ledger(path, read_only=True)
    assert reader.get_entity("one", "second") is not None
    reader.close()
    writer.close()
    # With the log folded in and gone, the unchanging snapshot is used again.
    assert not Path(str(path) + "-wal").exists() or Path(str(path) + "-wal").stat().st_size == 0
    again = Ledger(path, read_only=True)
    assert again.get_entity("one", "second") is not None
    again.close()


def test_the_instance_revision_moves_with_every_write_and_only_then(tmp_path):
    ledger = _open(tmp_path)
    ledger.create_instance("two", config={"consumer": "other"}, authority="tester")
    start = ledger.instance_revision("one")
    ledger.put_entity("one", "item-1", "item", {"name": "a"}, authority="tester", provenance={"source": "f"})
    after_entity = ledger.instance_revision("one")
    assert after_entity > start
    ledger.get_entity("one", "item-1")
    ledger.put_entity("two", "item-1", "item", {"name": "b"}, authority="tester", provenance={"source": "f"})
    assert ledger.instance_revision("one") == after_entity, "reading, or writing another instance, changes nothing"
    ledger.add_assertion("one", "a1", subject_id="item-1", predicate="p", literal="x", epistemic_class="proposed",
                         authority="tester", provenance={"source": "f"})
    assert ledger.instance_revision("one") > after_entity
    with pytest.raises(LedgerError):
        ledger.instance_revision("absent")


@pytest.mark.parametrize("direction", ["out", "in", "both"])
def test_traversal_reads_only_the_rows_at_that_end(tmp_path, direction):
    ledger = _open(tmp_path)
    provenance = {"source": "fixture"}
    with ledger.transaction():
        for number in range(60):
            ledger.put_entity("one", f"item-{number:02d}", "item", {}, authority="tester", provenance=provenance)
        for number in range(1, 60):
            ledger.add_assertion(
                "one", f"link-{number:02d}", subject_id=f"item-{number:02d}", predicate="after",
                object_id=f"item-{number // 2:02d}", epistemic_class="accepted",
                authority="tester", provenance=provenance,
            )
    statements = []
    ledger._conn.set_trace_callback(statements.append)
    page = ledger.traverse("one", "item-10", "after", direction=direction)
    ledger._conn.set_trace_callback(None)
    expected = {"out": ["link-10"], "in": ["link-20", "link-21"], "both": ["link-10", "link-20", "link-21"]}
    assert [row["assertion_id"] for row in page.rows] == expected[direction]
    plans = [
        row[3] for statement in statements if "FROM assertions" in statement
        for row in ledger._conn.execute(f"EXPLAIN QUERY PLAN {statement}")
    ]
    searches = [plan for plan in plans if "SEARCH assertions" in plan]
    assert searches
    assert all("object_id=?" in plan or "subject_id=?" in plan for plan in searches)
    ledger.close()
