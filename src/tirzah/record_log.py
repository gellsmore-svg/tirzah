"""Append-only record log for ledger-shaped facts.

The log is the authoritative portable file. ``index.sqlite`` is a derived
index and can be rebuilt from the log. This is not a whole-state snapshot
and it does not use the experimental one-mebibyte snapshot limit.

A write is published when its commit line has been appended. If the index
commit fails after that line, the index is rebuilt from the log and the
write stands. A failure before the line, or part way through it,
leaves the log as it was and is raised. Writers take an exclusive file lock;
readers take a shared lock. Threads in one process share a lock as well,
because a file lock does not exclude threads of the same process.

An open handle checks the index against the log each time it takes the lock.
Another process may have rebuilt the index, or stopped after its commit line
and before its index commit. The handle then reopens or rebuilds the index
before it reads or writes, so the index is never a second source of truth.

Consumer constraints are process-local. Reopening the log does not restore
them. A rebuild on an open handle keeps them, and replay does not apply them,
because the log holds writes that were already accepted.
"""

from __future__ import annotations

import base64
import fcntl
import hashlib
import json
import os
import tempfile
import threading
import uuid
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from tirzah.ledger import RECORD_FORMAT, Ledger, LedgerError, canonical_json

_THREAD_GUARD = threading.Lock()
_THREAD_LOCKS: dict[str, threading.Lock] = {}


def _thread_lock(directory: Path) -> threading.Lock:
    key = str(directory.resolve())
    with _THREAD_GUARD:
        lock = _THREAD_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _THREAD_LOCKS[key] = lock
        return lock

OPLOG_FORMAT = "tirzah-ledger-oplog-1"


class PositionLost(LedgerError):
    """A reader's position belongs to a history that this log no longer holds."""


class RecordLog:
    """One directory. The JSONL file is authoritative. The SQLite file is derived."""

    def __init__(self, directory: Path):
        self.directory = directory
        self.log_path = directory / "records.jsonl"
        self.manifest_path = directory / "manifest.json"
        self.index_path = directory / "index.sqlite"
        self._ledger: Ledger | None = None
        self._index_identity: tuple[int, int] | None = None
        self._constraints: list[Any] = []
        self._batch: list[dict[str, Any]] | None = None
        self._depth = 0
        self._owner: int | None = None
        self._exclusive = False
        self._lock_file = None
        self._thread_lock = _thread_lock(directory)

    @classmethod
    def open(cls, directory: str | Path) -> "RecordLog":
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        opened = cls(directory)
        opened._lock_file = (directory / "lock").open("a+")
        try:
            with opened._locked(True):
                pass
        except BaseException:
            opened.close()
            raise
        return opened

    def close(self) -> None:
        self._close_index()
        handle = self._lock_file
        self._lock_file = None
        if handle is not None:
            handle.close()

    def register_constraint(self, constraint) -> None:
        with self._locked(False):
            self._ledger.register_constraint(constraint)
            self._constraints.append(constraint)

    def create_instance(self, instance_id: str, *, config: dict[str, Any], authority: str) -> None:
        self._mutate(
            {"op": "create_instance", "instance_id": instance_id, "config": dict(config), "authority": authority},
            lambda: self._ledger.create_instance(instance_id, config=config, authority=authority),
        )

    def put_entity(
        self,
        instance_id: str,
        entity_id: str,
        entity_type: str,
        payload: dict[str, Any],
        *,
        authority: str,
        provenance: dict[str, Any],
    ) -> None:
        self._mutate(
            {
                "op": "put_entity",
                "instance_id": instance_id,
                "entity_id": entity_id,
                "entity_type": entity_type,
                "payload": dict(payload),
                "authority": authority,
                "provenance": dict(provenance),
            },
            lambda: self._ledger.put_entity(
                instance_id,
                entity_id,
                entity_type,
                payload,
                authority=authority,
                provenance=provenance,
            ),
        )

    def put_blob(
        self,
        instance_id: str,
        data: bytes,
        *,
        media_type: str,
        provenance: dict[str, Any],
        authority: str,
    ) -> str:
        digest = hashlib.sha256(data).hexdigest()
        self._mutate(
            {
                "op": "put_blob",
                "instance_id": instance_id,
                "content_b64": base64.b64encode(data).decode("ascii"),
                "media_type": media_type,
                "provenance": dict(provenance),
                "authority": authority,
            },
            lambda: self._ledger.put_blob(
                instance_id,
                data,
                media_type=media_type,
                provenance=provenance,
                authority=authority,
            ),
        )
        return digest

    def add_assertion(self, instance_id: str, assertion_id: str, **fields: Any) -> None:
        operation = {"op": "add_assertion", "instance_id": instance_id, "assertion_id": assertion_id, **fields}
        self._mutate(
            operation,
            lambda: self._ledger.add_assertion(instance_id, assertion_id, **fields),
        )

    def supersede(self, instance_id: str, assertion_id: str, **fields: Any) -> None:
        operation = {"op": "supersede", "instance_id": instance_id, "assertion_id": assertion_id, **fields}
        self._mutate(
            operation,
            lambda: self._ledger.supersede(instance_id, assertion_id, **fields),
        )

    def retract(
        self,
        instance_id: str,
        assertion_id: str,
        *,
        authority: str,
        provenance: dict[str, Any],
    ) -> None:
        operation = {
            "op": "retract",
            "instance_id": instance_id,
            "assertion_id": assertion_id,
            "authority": authority,
            "provenance": dict(provenance),
        }
        self._mutate(
            operation,
            lambda: self._ledger.retract(
                instance_id,
                assertion_id,
                authority=authority,
                provenance=provenance,
            ),
        )

    def set_sequence(self, instance_id: str, sequence_id: str, entity_ids, **fields: Any) -> None:
        operation = {
            "op": "set_sequence",
            "instance_id": instance_id,
            "sequence_id": sequence_id,
            "entity_ids": list(entity_ids),
            **fields,
        }
        self._mutate(
            operation,
            lambda: self._ledger.set_sequence(instance_id, sequence_id, entity_ids, **fields),
        )

    def has_instance(self, instance_id: str) -> bool:
        with self._locked(False):
            return self._ledger.has_instance(instance_id)

    def instance_revision(self, instance_id: str) -> int:
        with self._locked(False):
            return self._ledger.instance_revision(instance_id)

    def get_assertion(self, instance_id: str, assertion_id: str):
        with self._locked(False):
            return self._ledger.get_assertion(instance_id, assertion_id)

    def get_retraction(self, instance_id: str, assertion_id: str):
        with self._locked(False):
            return self._ledger.get_retraction(instance_id, assertion_id)

    def literals_by_subject(self, instance_id: str, subject_ids: Sequence[str], **fields: Any):
        with self._locked(False):
            return self._ledger.literals_by_subject(instance_id, subject_ids, **fields)

    def traverse(self, instance_id: str, start_id: str, predicate: str, **fields: Any):
        with self._locked(False):
            return self._ledger.traverse(instance_id, start_id, predicate, **fields)

    def reach(self, instance_id: str, start_ids: Iterable[str], follow: Sequence[tuple[str, str]], **fields: Any):
        with self._locked(False):
            return self._ledger.reach(instance_id, start_ids, follow, **fields)

    def changes(self, instance_id: str, since: int, *, commit: str | None = None, **fields: Any):
        """``Ledger.changes``, for a reader that may hold a position from another history.

        ``commit`` is the one that ``position`` gave with ``since``. If the log
        was restored from a backup and written to again, the same revision is
        another commit, and the reader is refused rather than given changes
        that do not follow what it holds.
        """
        with self._locked(False):
            if commit is not None and self._commit_at(instance_id, since) != commit:
                raise PositionLost(
                    f"revision {since} of {instance_id!r} is not the one that was read; read the instance again"
                )
            return self._ledger.changes(instance_id, since, **fields)

    def position(self, instance_id: str) -> dict[str, Any]:
        """Where the instance has got to: what a reader keeps in order to ask for later ``changes``.

        ``commit`` identifies the write that led here. It is None when that was
        written before commits had an identity, and then it cannot be checked.
        """
        with self._locked(False):
            revision = self._ledger.instance_revision(instance_id)
            return {"revision": revision, "commit": self._commit_at(instance_id, revision)}

    def _commit_at(self, instance_id: str, revision: int) -> str | None:
        """The commit that brought an instance to a revision, looked for from the end of the log."""
        for line in _lines_from_end(self.log_path):
            record = json.loads(line)
            if "id" not in record:
                return None  # nor has any commit before it
            reached = record["revisions"].get(instance_id)
            if reached is None or reached > revision:
                continue
            return record["id"] if reached == revision else None
        return None

    def integrity(self) -> dict[str, Any]:
        with self._locked(False):
            return self._ledger.integrity()

    def export_records(self, destination: str | Path) -> dict[str, Any]:
        with self._locked(False):
            return self._ledger.export_records(destination)

    def get_entity(self, instance_id: str, entity_id: str):
        with self._locked(False):
            return self._ledger.get_entity(instance_id, entity_id)

    def get_blob(self, digest: str):
        with self._locked(False):
            return self._ledger.get_blob(digest)

    def get_sequence(self, instance_id: str, sequence_id: str):
        with self._locked(False):
            return self._ledger.get_sequence(instance_id, sequence_id)

    def query_entities(self, instance_id: str, **fields: Any):
        with self._locked(False):
            return self._ledger.query_entities(instance_id, **fields)

    def query_assertions(self, instance_id: str, **fields: Any):
        with self._locked(False):
            return self._ledger.query_assertions(instance_id, **fields)

    @contextmanager
    def reading(self) -> Iterator[None]:
        """Hold one shared lock, so several queries see one published state.

        A write inside the block is refused. It would need the exclusive lock.
        """
        with self._locked(False):
            yield

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Publish every write in the block as one commit line, or none of them."""
        if self._owner == threading.get_ident() and self._depth:
            yield
            return
        with self._writing():
            self._depth = 1
            self._batch = []
            try:
                with self._publication():
                    yield
                    if self._batch:
                        self._append_commit(self._batch)
            finally:
                self._batch = None
                self._depth = 0

    def _mutate(self, operation: dict[str, Any], apply) -> None:
        if self._owner == threading.get_ident() and self._depth:
            apply()
            assert self._batch is not None
            self._batch.append(operation)
            return
        with self._writing(), self._publication():
            apply()
            self._append_commit([operation])

    def verify(self) -> dict[str, Any]:
        """Replay the whole log beside the index and compare what they hold.

        This reads every commit, so its cost grows with the log. A difference
        means the index was altered outside this class. ``rebuild`` discards it.
        """
        with self._locked(False), tempfile.TemporaryDirectory(dir=self.directory) as scratch:
            replayed = Ledger(Path(scratch) / "index.sqlite")
            try:
                commits = _replay(replayed, self.log_path)
                expected = replayed.content_digest()
            finally:
                replayed.close()
            found = self._ledger.content_digest()
        return {"commits": commits, "log_digest": expected, "index_digest": found, "matches": expected == found}

    def rebuild(self) -> None:
        """Discard the derived index and replay the log."""
        with self._writing():
            self._rebuild_index()

    @contextmanager
    def _writing(self) -> Iterator[None]:
        if self._owner == threading.get_ident() and not self._exclusive:
            raise LedgerError("a write is not allowed inside a read of the same record log")
        with self._locked(True):
            yield

    @contextmanager
    def _publication(self) -> Iterator[None]:
        """Run one index transaction whose commit line may be appended inside it."""
        before = self.log_path.stat().st_size
        try:
            with self._ledger.transaction():
                yield
        except BaseException as exc:
            if not _published(self.log_path, before):
                raise
            self._rebuild_index()
            if not isinstance(exc, Exception):
                raise
        else:
            if self.log_path.stat().st_size != before:
                self._write_manifest()

    @contextmanager
    def _locked(self, exclusive: bool) -> Iterator[None]:
        if self._owner == threading.get_ident():
            yield
            return
        if self._lock_file is None:
            raise LedgerError("record log is not open")
        self._thread_lock.acquire()
        try:
            fcntl.flock(self._lock_file.fileno(), fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
            self._owner = threading.get_ident()
            self._exclusive = exclusive
            if not self._index_is_current():
                if not exclusive:
                    # Not an atomic upgrade, so the check is repeated under the new lock.
                    # The stronger lock is then kept; this block still may not write.
                    fcntl.flock(self._lock_file.fileno(), fcntl.LOCK_EX)
                self._bring_index_up()
            yield
        finally:
            self._owner = None
            self._exclusive = False
            if self._lock_file is not None:
                fcntl.flock(self._lock_file.fileno(), fcntl.LOCK_UN)
            self._thread_lock.release()

    def _index_is_current(self) -> bool:
        return (
            self._ledger is not None
            and self._index_identity == _identity(self.index_path)
            and _manifest_matches(self.manifest_path, self.log_path)
        )

    def _bring_index_up(self) -> None:
        """Reopen or rebuild the index. The caller holds the exclusive lock."""
        if self._index_is_current():
            return
        if not self.log_path.exists():
            if self.manifest_path.exists() or self.index_path.exists():
                raise LedgerError("record log is missing its authoritative file")
            _write_text(
                self.log_path, _line({"format": OPLOG_FORMAT, "kind": "header", "constraints": "re-register"})
            )
            _sync_directory(self.directory)
        _drop_partial_tail(self.log_path)
        if _manifest_matches(self.manifest_path, self.log_path) and self.index_path.exists():
            self._close_index()
            self._open_index()
            if _recorded_revisions(self.manifest_path) == self._ledger.instance_revisions():
                return
        self._rebuild_index()

    def _open_index(self) -> None:
        self._ledger = Ledger(self.index_path, check_same_thread=False)
        self._index_identity = _identity(self.index_path)

    def _close_index(self) -> None:
        ledger, self._ledger, self._index_identity = self._ledger, None, None
        if ledger is not None:
            ledger.close()

    def _rebuild_index(self) -> None:
        self._close_index()
        _drop_partial_tail(self.log_path)
        # Without the manifest, a rebuild that stops half way is not mistaken for a finished one.
        self.manifest_path.unlink(missing_ok=True)
        _discard_index(self.index_path)
        self._open_index()
        try:
            _replay(self._ledger, self.log_path)
        except BaseException:
            self._close_index()
            _discard_index(self.index_path)
            raise
        for constraint in self._constraints:
            self._ledger.register_constraint(constraint)
        self._write_manifest()

    def _append_commit(self, operations: list[dict[str, Any]]) -> None:
        # The identity tells this history from one that was restored and then written to again.
        _append(self.log_path, _line({
            "kind": "commit", "id": uuid.uuid4().hex, "operations": operations,
            "revisions": self._ledger.revisions_written(),
        }))

    def _write_manifest(self) -> None:
        body = {
            "format": OPLOG_FORMAT,
            "log_bytes": self.log_path.stat().st_size,
            "index": "derived",
            "interchange": RECORD_FORMAT,
            "revisions": self._ledger.instance_revisions(),
        }
        temporary = Path(str(self.manifest_path) + ".partial")
        try:
            # Not synced. A lost or stale manifest only causes a rebuild.
            temporary.write_text(_line(body), encoding="utf-8")
            os.replace(temporary, self.manifest_path)
        except OSError:
            # The commit is already published. The old manifest no longer matches
            # the log, so the next lock holder rebuilds the index.
            pass


def _line(value: dict[str, Any]) -> str:
    return canonical_json(value) + "\n"


def _write_text(path: Path, text: str) -> None:
    with path.open("w", encoding="utf-8") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())


def _append(path: Path, text: str) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())


def _published(path: Path, before: int) -> bool:
    """Whether a whole commit line stands after ``before``. Anything less is cut off."""
    if path.stat().st_size <= before:
        return False
    with path.open("r+b") as handle:
        handle.seek(-1, os.SEEK_END)
        if handle.read(1) == b"\n":
            try:
                os.fsync(handle.fileno())
                return True
            except OSError:
                pass
        handle.truncate(before)
        os.fsync(handle.fileno())
    return False


def _drop_partial_tail(path: Path) -> None:
    """Cut an unfinished last line in place. Complete lines are not rewritten."""
    with path.open("r+b") as handle:
        size = handle.seek(0, os.SEEK_END)
        if not size:
            raise LedgerError("record log is empty")
        end = size
        while end:
            start = max(0, end - 65536)
            handle.seek(start)
            found = handle.read(end - start).rfind(b"\n")
            if found >= 0:
                end = start + found + 1
                break
            end = start
        if not end:
            raise LedgerError("record log has no complete record")
        if end != size:
            handle.truncate(end)
            os.fsync(handle.fileno())


def _identity(path: Path) -> tuple[int, int] | None:
    try:
        found = path.stat()
    except FileNotFoundError:
        return None
    return (found.st_dev, found.st_ino)


def _sync_directory(path: Path) -> None:
    handle = os.open(path, os.O_RDONLY)
    try:
        os.fsync(handle)
    finally:
        os.close(handle)


def _read_manifest(path: Path) -> dict[str, Any]:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    return manifest if isinstance(manifest, dict) else {}


def _manifest_matches(manifest_path: Path, log_path: Path) -> bool:
    manifest = _read_manifest(manifest_path)
    if manifest.get("format") != OPLOG_FORMAT or not log_path.exists():
        return False
    return manifest.get("log_bytes") == log_path.stat().st_size


def _recorded_revisions(manifest_path: Path) -> Any:
    return _read_manifest(manifest_path).get("revisions")


def _discard_index(path: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(path) + suffix)
        if candidate.exists():
            candidate.unlink()


def _replay(ledger: Ledger, path: Path) -> int:
    started = False
    commits = 0
    for line_number, record in enumerate(_records(path), 1):
        kind = record.get("kind")
        if kind == "header":
            if started or record.get("format") != OPLOG_FORMAT:
                raise LedgerError(f"unrecognised record log header at line {line_number}")
            started = True
            continue
        if not started:
            raise LedgerError("record log has no header")
        if kind != "commit" or not isinstance(record.get("operations"), list):
            raise LedgerError(f"unexpected record at line {line_number}")
        with ledger.transaction():
            for operation in record["operations"]:
                _apply(ledger, operation)
        commits += 1
    return commits


def _lines_from_end(path: Path) -> Iterator[bytes]:
    """The complete lines of a file, last first, without reading what comes before the last one asked for."""
    with path.open("rb") as handle:
        at, held = handle.seek(0, os.SEEK_END), b""
        while at:
            start = max(0, at - 65536)
            handle.seek(start)
            held = handle.read(at - start) + held
            at = start
            first, *lines = held.split(b"\n")
            yield from (line for line in reversed(lines) if line)
            held = first
        if held:
            yield held


def _records(path: Path) -> Iterator[dict[str, Any]]:
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.endswith("\n"):
                raise LedgerError(f"incomplete record at line {line_number}")
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                raise LedgerError(f"incomplete record at line {line_number}") from exc
            if not isinstance(record, dict):
                raise LedgerError(f"unrecognised record at line {line_number}")
            yield record


def _apply(ledger: Ledger, operation: dict[str, Any]) -> None:
    kind = operation.get("op")
    if kind == "create_instance":
        ledger.create_instance(operation["instance_id"], config=operation["config"], authority=operation["authority"])
        return
    if kind == "put_entity":
        ledger.put_entity(
            operation["instance_id"],
            operation["entity_id"],
            operation["entity_type"],
            operation["payload"],
            authority=operation["authority"],
            provenance=operation["provenance"],
        )
        return
    if kind == "put_blob":
        ledger.put_blob(
            operation["instance_id"],
            base64.b64decode(operation["content_b64"], validate=True),
            media_type=operation["media_type"],
            provenance=operation["provenance"],
            authority=operation["authority"],
        )
        return
    if kind == "add_assertion":
        fields = {key: value for key, value in operation.items() if key not in {"op", "instance_id", "assertion_id"}}
        ledger.add_assertion(operation["instance_id"], operation["assertion_id"], **fields)
        return
    if kind == "supersede":
        fields = {key: value for key, value in operation.items() if key not in {"op", "instance_id", "assertion_id"}}
        ledger.supersede(operation["instance_id"], operation["assertion_id"], **fields)
        return
    if kind == "retract":
        ledger.retract(
            operation["instance_id"],
            operation["assertion_id"],
            authority=operation["authority"],
            provenance=operation["provenance"],
        )
        return
    if kind == "set_sequence":
        fields = {
            key: value
            for key, value in operation.items()
            if key not in {"op", "instance_id", "sequence_id", "entity_ids"}
        }
        ledger.set_sequence(
            operation["instance_id"],
            operation["sequence_id"],
            operation["entity_ids"],
            **fields,
        )
        return
    raise LedgerError(f"unknown record operation {kind}")
