"""Failure, recovery and shared use of a record log. No domain vocabulary."""

from __future__ import annotations

import json
import multiprocessing
import os
import signal
import threading
import time

import pytest

import tirzah.record_log as record_log
from tirzah.ledger import ConstraintRejected, LedgerError
from tirzah.record_log import RecordLog

BY = {"authority": "tester", "provenance": {"source": "fixture"}}


def _new(directory) -> RecordLog:
    log = RecordLog.open(directory)
    log.create_instance("one", config={"consumer": "test"}, authority="tester")
    return log


def _put(log: RecordLog, *names: str) -> None:
    with log.transaction():
        for name in names:
            log.put_entity("one", name, "item", {"name": name}, **BY)


def _names(log: RecordLog) -> list[str]:
    return [row["entity_id"] for row in log.query_entities("one", limit=None).rows]


def _operation(name: str) -> dict:
    return {
        "op": "put_entity", "instance_id": "one", "entity_id": name,
        "entity_type": "item", "payload": {"name": name}, **BY,
    }


def test_an_open_handle_follows_an_index_that_another_handle_rebuilt(tmp_path):
    log = _new(tmp_path)
    _put(log, "a")
    other = RecordLog.open(tmp_path)
    other.rebuild()
    _put(other, "b")
    _put(log, "c")
    assert _names(log) == _names(other) == _names(RecordLog.open(tmp_path)) == ["a", "b", "c"]
    assert log.verify()["matches"]


def test_an_open_handle_takes_up_a_commit_whose_writer_stopped_before_the_index(tmp_path):
    log = _new(tmp_path)
    _put(log, "a")
    record_log._append(log.log_path, record_log._line({"kind": "commit", "operations": [_operation("stopped")]}))
    assert _names(log) == ["a", "stopped"]
    _put(log, "b")
    assert log.verify()["matches"]


def test_an_open_handle_cuts_off_a_line_another_writer_left_unfinished(tmp_path):
    log = _new(tmp_path)
    _put(log, "a")
    with log.log_path.open("a") as handle:
        handle.write('{"kind":"commit","opera')
    _put(log, "b")
    for line in log.log_path.read_text().splitlines():
        json.loads(line)
    assert _names(RecordLog.open(tmp_path)) == ["a", "b"]


@pytest.mark.parametrize("written", [0, 1, 40])
def test_an_append_that_stops_part_way_is_raised_and_leaves_no_trace(tmp_path, monkeypatch, written):
    log = _new(tmp_path)
    _put(log, "a")
    before = log.log_path.read_bytes()

    def partial(path, text):
        with path.open("a") as handle:
            handle.write(text[:written])
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(record_log, "_append", partial)
        with pytest.raises(OSError):
            _put(log, "lost", "also-lost")
    assert log.log_path.read_bytes() == before
    assert _names(log) == ["a"]
    _put(log, "b")
    assert _names(RecordLog.open(tmp_path)) == ["a", "b"]


def test_an_interrupt_before_publication_rolls_back_and_one_after_it_does_not(tmp_path):
    log = _new(tmp_path)
    with pytest.raises(KeyboardInterrupt), log.transaction():
        log.put_entity("one", "a", "item", {}, **BY)
        raise KeyboardInterrupt
    assert _names(log) == []
    real = log._append_commit

    def interrupted(operations):
        real(operations)
        raise KeyboardInterrupt

    log._append_commit = interrupted
    with pytest.raises(KeyboardInterrupt):
        _put(log, "b")
    log._append_commit = real
    assert _names(log) == ["b"]
    assert log.verify()["matches"]


def test_a_rebuild_that_stops_half_way_is_not_mistaken_for_a_finished_index(tmp_path, monkeypatch):
    log = _new(tmp_path)
    _put(log, "a")
    _put(log, "b")
    real, calls = record_log._apply, []

    def stops(ledger, operation):
        calls.append(operation)
        if len(calls) == 3:
            os._exit(9)
        real(ledger, operation)

    child = os.fork()
    if not child:
        record_log._apply = stops
        # A separate handle on purpose: a forked lock file shares its lock with the parent.
        RecordLog.open(tmp_path).rebuild()
        os._exit(0)
    assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == 9
    assert not log.manifest_path.exists()
    assert _names(log) == ["a", "b"]


def test_an_index_older_than_the_manifest_says_is_rebuilt_on_open(tmp_path):
    log = _new(tmp_path)
    _put(log, "a")
    log.close()
    kept = log.index_path.read_bytes()
    log = RecordLog.open(tmp_path)
    _put(log, "b")
    log.close()
    log.index_path.write_bytes(kept)
    assert _names(RecordLog.open(tmp_path)) == ["a", "b"]


def test_a_rebuild_keeps_the_constraints_of_an_open_handle(tmp_path):
    log = _new(tmp_path)

    def refuse(_instance, operation, record):
        if operation == "put_entity" and record["entity_id"] == "refused":
            raise ValueError("refused")

    log.register_constraint(refuse)
    log.rebuild()
    with pytest.raises(ConstraintRejected):
        _put(log, "refused")


def test_a_corrupt_complete_line_is_refused_rather_than_skipped(tmp_path):
    log = _new(tmp_path)
    _put(log, "a")
    _put(log, "b")
    log.close()
    lines = log.log_path.read_text().splitlines(keepends=True)
    lines[2] = lines[2][:30] + "\n"
    log.log_path.write_text("".join(lines))
    with pytest.raises(LedgerError, match="line 3"):
        RecordLog.open(tmp_path)


def test_a_missing_log_is_not_replaced_from_the_index(tmp_path):
    log = _new(tmp_path)
    log.close()
    log.log_path.unlink()
    with pytest.raises(LedgerError, match="authoritative"):
        RecordLog.open(tmp_path)


def test_verify_finds_an_index_that_was_edited_and_rebuild_discards_the_edit(tmp_path):
    log = _new(tmp_path)
    _put(log, "a")
    log._ledger._conn.execute("UPDATE entities SET payload = '{}'")
    log._ledger._conn.commit()
    assert log.verify()["matches"] is False
    log.rebuild()
    assert log.verify()["matches"] is True
    assert log.get_entity("one", "a")["payload"] == {"name": "a"}


def test_reading_holds_one_state_and_refuses_a_write(tmp_path):
    log, other = _new(tmp_path), RecordLog.open(tmp_path)
    _put(log, "a")
    finished = threading.Event()

    def write():
        _put(other, "b")
        finished.set()

    with log.reading():
        writer = threading.Thread(target=write)
        writer.start()
        assert _names(log) == ["a"]
        assert not finished.wait(0.2)
        assert _names(log) == ["a"]
        with pytest.raises(LedgerError, match="inside a read"):
            _put(log, "c")
    writer.join()
    assert _names(log) == ["a", "b"]


def _pairs(directory: str, prefix: str) -> None:
    log = RecordLog.open(directory)
    number = 0
    while True:
        _put(log, f"{prefix}-{number}-left", f"{prefix}-{number}-right")
        number += 1


def test_killed_writers_leave_whole_transactions_only(tmp_path):
    log = _new(tmp_path)
    context = multiprocessing.get_context("fork")
    for attempt in range(8):
        writers = [context.Process(target=_pairs, args=(str(tmp_path), f"w{attempt}{side}")) for side in "xy"]
        for writer in writers:
            writer.start()
        time.sleep(0.05 + attempt * 0.013)
        for writer in writers:
            os.kill(writer.pid, signal.SIGKILL)
            writer.join()
        _put(log, f"mark-{attempt}")
    names = set(_names(log))
    assert {f"mark-{attempt}" for attempt in range(8)} <= names
    lefts = {name[:-5] for name in names if name.endswith("-left")}
    rights = {name[:-6] for name in names if name.endswith("-right")}
    assert lefts and lefts == rights
    assert log.verify()["matches"]
