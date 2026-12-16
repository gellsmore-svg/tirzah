"""Append-only record log for ledger-shaped facts.

The log is the authoritative portable file. ``index.sqlite`` is a derived
index and can be rebuilt from the log. This is not a whole-state snapshot
and it does not use the experimental one-mebibyte snapshot limit.

Consumer constraints are process-local. Reopening the log does not restore
them. A rejected write is not appended.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from tirzah.ledger import RECORD_FORMAT, Ledger, LedgerError, canonical_json

OPLOG_FORMAT = "tirzah-ledger-oplog-1"


class RecordLog:
    """One directory. The JSONL file is authoritative. The SQLite file is derived."""

    def __init__(self, directory: Path, ledger: Ledger):
        self.directory = directory
        self.log_path = directory / "records.jsonl"
        self.manifest_path = directory / "manifest.json"
        self._ledger = ledger
        self._batch: list[dict[str, Any]] | None = None
        self._depth = 0

    @classmethod
    def open(cls, directory: str | Path) -> "RecordLog":
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        log_path = directory / "records.jsonl"
        manifest_path = directory / "manifest.json"
        index_path = directory / "index.sqlite"
        if not log_path.exists():
            if any(path.exists() for path in (manifest_path, index_path)):
                raise LedgerError("record log is missing its authoritative file")
            _write_text(log_path, _line({"format": OPLOG_FORMAT, "kind": "header", "constraints": "re-register"}))
            ledger = Ledger(index_path)
            opened = cls(directory, ledger)
            opened._write_manifest()
            return opened
        _drop_partial_tail(log_path)
        if _manifest_matches(manifest_path, log_path) and index_path.exists():
            return cls(directory, Ledger(index_path))
        _discard_index(index_path)
        ledger = Ledger(index_path)
        try:
            _replay(ledger, log_path)
        except Exception:
            ledger.close()
            _discard_index(index_path)
            raise
        opened = cls(directory, ledger)
        opened._write_manifest()
        return opened

    def close(self) -> None:
        self._ledger.close()

    def register_constraint(self, constraint) -> None:
        self._ledger.register_constraint(constraint)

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

    def get_entity(self, instance_id: str, entity_id: str):
        return self._ledger.get_entity(instance_id, entity_id)

    def get_blob(self, digest: str):
        return self._ledger.get_blob(digest)

    def get_sequence(self, instance_id: str, sequence_id: str):
        return self._ledger.get_sequence(instance_id, sequence_id)

    def query_assertions(self, instance_id: str, **fields: Any):
        return self._ledger.query_assertions(instance_id, **fields)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        if self._depth:
            yield
            return
        self._depth = 1
        self._batch = []
        try:
            with self._ledger.transaction():
                yield
                if self._batch:
                    self._append_commit(self._batch)
            if self._batch:
                self._write_manifest()
        finally:
            self._batch = None
            self._depth = 0

    def _mutate(self, operation: dict[str, Any], apply) -> None:
        if self._depth:
            apply()
            assert self._batch is not None
            self._batch.append(operation)
            return
        with self._ledger.transaction():
            apply()
            self._append_commit([operation])
        self._write_manifest()

    def _append_commit(self, operations: list[dict[str, Any]]) -> None:
        _append(self.log_path, _line({"kind": "commit", "operations": operations}))

    def _write_manifest(self) -> None:
        body = {
            "format": OPLOG_FORMAT,
            "log_bytes": self.log_path.stat().st_size,
            "index": "derived",
            "interchange": RECORD_FORMAT,
        }
        temporary = Path(str(self.manifest_path) + ".partial")
        _write_text(temporary, _line(body))
        os.replace(temporary, self.manifest_path)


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


def _drop_partial_tail(path: Path) -> None:
    data = path.read_bytes()
    if not data:
        raise LedgerError("record log is empty")
    if data.endswith(b"\n"):
        return
    trimmed = data[: data.rfind(b"\n") + 1]
    if not trimmed:
        raise LedgerError("record log has no complete record")
    path.write_bytes(trimmed)


def _manifest_matches(manifest_path: Path, log_path: Path) -> bool:
    if not manifest_path.is_file():
        return False
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return False
    return manifest.get("format") == OPLOG_FORMAT and manifest.get("log_bytes") == log_path.stat().st_size


def _discard_index(path: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(path) + suffix)
        if candidate.exists():
            candidate.unlink()


def _replay(ledger: Ledger, path: Path) -> None:
    started = False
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
