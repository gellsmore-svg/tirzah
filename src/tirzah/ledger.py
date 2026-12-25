"""Generic semantic ledger.

A SQLite store for stable identities, typed entities, versioned assertions,
ordered sequences and reproducible extension indexes. It has no domain
vocabulary. Callers decide what an entity type or a predicate means.

Observed assertions cannot be superseded or retracted. A correction of
observed evidence is a further assertion, not a replacement. Other assertions
stay in the file when superseded or retracted so a later reader can see what
was replaced or withdrawn. Retraction records no replacement claim.

Query pages always report the total and whether the returned rows cover the
requested window. Retrieval is exhaustive within the filter. It is not ranked.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sqlite3
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

EPISTEMIC_CLASSES = (
    "observed",
    "derived",
    "inferred",
    "proposed",
    "accepted",
    "alternative",
)
STATUSES = ("active", "superseded", "retracted")
RECORD_FORMAT = "tirzah-ledger-records-1"
_RECORD_KINDS = (
    "header",
    "instance",
    "blob",
    "blob_use",
    "entity",
    "assertion",
    "retraction",
    "sequence_member",
    "end",
)
_IDENT = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
# Above this many matches, a short page is cheaper in key order than as a sort.
_SORT_LIMIT = 50_000
# Values in one IN list. SQLite's own limit is higher.
_CHUNK = 400
_EXTENSION = re.compile(r"^x_[a-z][a-z0-9_]{0,62}$")
_SQL_TYPE = {"TEXT", "INTEGER"}

Constraint = Callable[[str, str, Mapping[str, Any]], None]


_FACT_TABLES = (
    ("instances", "instance_id"),
    ("blobs", "sha256"),
    ("blob_uses", "instance_id, sha256, provenance"),
    ("entities", "instance_id, entity_id"),
    ("assertions", "instance_id, assertion_id"),
    ("retractions", "instance_id, assertion_id"),
    ("sequence_members", "instance_id, sequence_id, position"),
)


class LedgerError(ValueError):
    """The ledger refused a call."""


class Conflict(LedgerError):
    """An immutable record already exists with a different body."""


class ConstraintRejected(LedgerError):
    """A consumer constraint rejected a write."""


def _assertion_order(total: int, limit: int | None) -> str:
    """Order by assertion id without letting that order choose the plan.

    ``assertion_id`` is the primary key, so SQLite prefers to walk every
    assertion in the instance and skip the sort. That is right only for a
    short page of a predicate with very many rows, where the page fills early.
    Otherwise the filter's own index should answer and the result be sorted.
    The unary plus keeps the same order and withdraws the key from the plan.
    """
    if limit is not None and total > _SORT_LIMIT:
        return "assertion_id"
    return "+assertion_id"


def canonical_json(value: Any) -> str:
    """Stable JSON for equality and lookup."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _check_ident(value: str, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise LedgerError(f"{label} must be a non-empty string")
    return value.strip()


@dataclass(frozen=True)
class QueryPage:
    """One exhaustive page of a deterministic query."""

    total: int
    offset: int
    limit: int | None
    complete: bool
    rows: tuple[dict[str, Any], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "offset": self.offset,
            "limit": self.limit,
            "complete": self.complete,
            "rows": [dict(row) for row in self.rows],
        }


def _snapshot_uri(path: Path, *, immutable: bool = True) -> str:
    """A SQLite URI that opens a file read-only, and unchanging unless told otherwise, also on a UNC path."""
    from urllib.parse import quote

    posix = path.resolve().as_posix()
    return "file://" + ("" if posix.startswith("/") else "/") + quote(posix, safe="/:") + ("?mode=ro&immutable=1" if immutable else "?mode=ro")


def _pending_log(path: Path) -> bool:
    """Whether committed writes still wait in the write-ahead log, outside the main file."""
    log = Path(str(path) + "-wal")
    return log.is_file() and log.stat().st_size > 0


class Ledger:
    """One SQLite file. Instances inside it do not read each other."""

    def __init__(self, path: str | Path, *, read_only: bool = False, check_same_thread: bool = True):
        """Open or create a ledger.

        ``read_only`` opens an existing ledger as an unchanging snapshot: no
        journal file, no lock and no schema change, so it can be read from a
        file system where SQLite cannot lock, such as a network share. Every
        write is refused. It assumes that no other process writes the file
        while it is open; if one does, reads may be inconsistent. Writes still
        in the write-ahead log are read through it; where that cannot be done,
        the ledger is refused rather than shown as it was before them.
        """
        self.path = Path(path)
        self.read_only = read_only
        if read_only:
            if not self.path.is_file():
                raise LedgerError(f"no ledger at {self.path}")
            if _pending_log(self.path):
                # An unchanging snapshot ignores the log, and would show the ledger as it was
                # before those writes without saying so. Read through the log instead.
                self._conn = sqlite3.connect(_snapshot_uri(self.path, immutable=False), uri=True)
                try:
                    self._conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
                except sqlite3.Error as exc:
                    self._conn.close()
                    raise LedgerError(
                        f"{self.path} has committed writes in its write-ahead log that a read-only snapshot "
                        f"would not see, and the log cannot be read here ({exc}); open it once with write access "
                        "on a local disk to fold them in"
                    ) from exc
            else:
                self._conn = sqlite3.connect(_snapshot_uri(self.path), uri=True)
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(self.path, check_same_thread=check_same_thread)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._depth = 0
        self._tx_revision: dict[str, int] = {}
        self._filter_sizes: dict[tuple, int] = {}
        self._constraints: list[Constraint] = []
        if not read_only:
            self._conn.execute("PRAGMA journal_mode = WAL")
            self._create_schema()

    def close(self) -> None:
        self._conn.close()

    def register_constraint(self, constraint: Constraint) -> None:
        if not callable(constraint):
            raise LedgerError("constraint must be callable")
        self._constraints.append(constraint)

    def has_instance(self, instance_id: str) -> bool:
        instance_id = _check_ident(instance_id, "instance_id")
        row = self._conn.execute(
            "SELECT 1 FROM instances WHERE instance_id = ?",
            (instance_id,),
        ).fetchone()
        return row is not None

    def create_instance(self, instance_id: str, *, config: Mapping[str, Any], authority: str) -> None:
        instance_id = _check_ident(instance_id, "instance_id")
        authority = _check_ident(authority, "authority")
        if not isinstance(config, Mapping):
            raise LedgerError("config must be an object")
        body = canonical_json(dict(config))
        existing = self._conn.execute(
            "SELECT config, authority FROM instances WHERE instance_id = ?",
            (instance_id,),
        ).fetchone()
        if existing is not None:
            if existing["config"] != body:
                raise Conflict(f"instance {instance_id} already exists with a different config")
            return
        record = {"instance_id": instance_id, "config": dict(config), "authority": authority}
        self._constrain(instance_id, "create_instance", record)
        with self.transaction():
            self._conn.execute(
                "INSERT INTO instances(instance_id, config, authority, revision) VALUES (?, ?, ?, 0)",
                (instance_id, body, authority),
            )

    def put_blob(
        self,
        instance_id: str,
        data: bytes,
        *,
        media_type: str,
        provenance: Mapping[str, Any],
        authority: str,
    ) -> str:
        self._require_instance(instance_id)
        if not isinstance(data, bytes):
            raise LedgerError("blob data must be bytes")
        if not isinstance(media_type, str) or not media_type.strip() or len(media_type) > 200:
            raise LedgerError("media_type must be a short non-empty string")
        media_type = media_type.strip()
        authority = _check_ident(authority, "authority")
        provenance = self._provenance(provenance)
        digest = _sha256(data)
        record = {
            "sha256": digest,
            "media_type": media_type,
            "nbytes": len(data),
            "provenance": provenance,
            "authority": authority,
        }
        self._constrain(instance_id, "put_blob", record)
        with self.transaction():
            self._conn.execute(
                "INSERT OR IGNORE INTO blobs(sha256, nbytes, media_type, content) VALUES (?, ?, ?, ?)",
                (digest, len(data), media_type, data),
            )
            self._conn.execute(
                """
                INSERT OR IGNORE INTO blob_uses(instance_id, sha256, provenance, authority, revision)
                VALUES (?, ?, ?, ?, ?)
                """,
                (instance_id, digest, canonical_json(provenance), authority, self._revision(instance_id)),
            )
        return digest

    def put_entity(
        self,
        instance_id: str,
        entity_id: str,
        entity_type: str,
        payload: Mapping[str, Any],
        *,
        authority: str,
        provenance: Mapping[str, Any],
    ) -> None:
        self._require_instance(instance_id)
        entity_id = _check_ident(entity_id, "entity_id")
        entity_type = _check_ident(entity_type, "entity_type")
        if not isinstance(payload, Mapping):
            raise LedgerError("payload must be an object")
        authority = _check_ident(authority, "authority")
        provenance = self._provenance(provenance)
        body = canonical_json(dict(payload))
        record = {
            "entity_id": entity_id,
            "entity_type": entity_type,
            "payload": dict(payload),
            "authority": authority,
            "provenance": provenance,
        }
        self._constrain(instance_id, "put_entity", record)
        with self.transaction():
            existing = self._conn.execute(
                """
                SELECT entity_type, payload FROM entities
                WHERE instance_id = ? AND entity_id = ?
                """,
                (instance_id, entity_id),
            ).fetchone()
            if existing is not None:
                if existing["entity_type"] != entity_type or existing["payload"] != body:
                    raise Conflict(f"entity {entity_id} already exists with a different body")
                return
            self._conn.execute(
                """
                INSERT INTO entities(instance_id, entity_id, entity_type, payload, authority, provenance, revision)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    instance_id,
                    entity_id,
                    entity_type,
                    body,
                    authority,
                    canonical_json(provenance),
                    self._revision(instance_id),
                ),
            )

    def add_assertion(
        self,
        instance_id: str,
        assertion_id: str,
        *,
        subject_id: str,
        predicate: str,
        object_id: str | None = None,
        literal: Any = None,
        epistemic_class: str,
        authority: str,
        provenance: Mapping[str, Any],
        supersedes: str | None = None,
    ) -> None:
        self._require_instance(instance_id)
        assertion_id = _check_ident(assertion_id, "assertion_id")
        subject_id = _check_ident(subject_id, "subject_id")
        predicate = _check_ident(predicate, "predicate")
        epistemic_class = _check_ident(epistemic_class, "epistemic_class")
        if epistemic_class not in EPISTEMIC_CLASSES:
            allowed = ", ".join(EPISTEMIC_CLASSES)
            raise LedgerError(f"unknown epistemic class {epistemic_class!r}; allowed: {allowed}")
        if (object_id is None) == (literal is None):
            raise LedgerError("an assertion needs exactly one of object_id or literal")
        if object_id is not None:
            object_id = _check_ident(object_id, "object_id")
        authority = _check_ident(authority, "authority")
        provenance = self._provenance(provenance)
        literal_json = None if literal is None else canonical_json(literal)
        record = {
            "assertion_id": assertion_id,
            "subject_id": subject_id,
            "predicate": predicate,
            "object_id": object_id,
            "literal": literal,
            "epistemic_class": epistemic_class,
            "authority": authority,
            "provenance": provenance,
            "supersedes": supersedes,
        }
        self._constrain(instance_id, "add_assertion", record)
        with self.transaction():
            self._require_entity(instance_id, subject_id)
            if object_id is not None:
                self._require_entity(instance_id, object_id)
            if supersedes is not None:
                self._mark_superseded(instance_id, supersedes, replacing_observed=False)
            existing = self._conn.execute(
                """
                SELECT subject_id, predicate, object_id, literal, epistemic_class, status
                FROM assertions WHERE instance_id = ? AND assertion_id = ?
                """,
                (instance_id, assertion_id),
            ).fetchone()
            if existing is not None:
                same = (
                    existing["subject_id"] == subject_id
                    and existing["predicate"] == predicate
                    and existing["object_id"] == object_id
                    and existing["literal"] == literal_json
                    and existing["epistemic_class"] == epistemic_class
                    and existing["status"] == "active"
                )
                if not same:
                    raise Conflict(f"assertion {assertion_id} already exists with a different body")
                return
            self._conn.execute(
                """
                INSERT INTO assertions(
                    instance_id, assertion_id, subject_id, predicate, object_id, literal,
                    epistemic_class, status, authority, provenance, revision, supersedes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?)
                """,
                (
                    instance_id,
                    assertion_id,
                    subject_id,
                    predicate,
                    object_id,
                    literal_json,
                    epistemic_class,
                    authority,
                    canonical_json(provenance),
                    self._revision(instance_id),
                    supersedes,
                ),
            )

    def supersede(
        self,
        instance_id: str,
        assertion_id: str,
        *,
        replacement_id: str,
        predicate: str | None = None,
        object_id: str | None = None,
        literal: Any = None,
        epistemic_class: str,
        authority: str,
        provenance: Mapping[str, Any],
    ) -> None:
        """Replace a non-observed assertion and keep the old row."""
        self._require_instance(instance_id)
        row = self._conn.execute(
            """
            SELECT subject_id, predicate, epistemic_class, status
            FROM assertions WHERE instance_id = ? AND assertion_id = ?
            """,
            (instance_id, assertion_id),
        ).fetchone()
        if row is None:
            raise LedgerError(f"unknown assertion {assertion_id}")
        if row["epistemic_class"] == "observed":
            raise LedgerError("observed evidence cannot be superseded")
        if row["status"] != "active":
            raise LedgerError(f"assertion {assertion_id} is not active")
        self.add_assertion(
            instance_id,
            replacement_id,
            subject_id=row["subject_id"],
            predicate=predicate or row["predicate"],
            object_id=object_id,
            literal=literal,
            epistemic_class=epistemic_class,
            authority=authority,
            provenance=provenance,
            supersedes=assertion_id,
        )

    def retract(
        self,
        instance_id: str,
        assertion_id: str,
        *,
        authority: str,
        provenance: Mapping[str, Any],
    ) -> None:
        """Withdraw a non-observed assertion without recording a replacement claim.

        The row stays, with status ``retracted``. Observed evidence cannot be
        retracted. A second retract of the same assertion is refused.
        """
        self._require_instance(instance_id)
        assertion_id = _check_ident(assertion_id, "assertion_id")
        authority = _check_ident(authority, "authority")
        provenance = self._provenance(provenance)
        row = self._conn.execute(
            """
            SELECT subject_id, epistemic_class, status
            FROM assertions WHERE instance_id = ? AND assertion_id = ?
            """,
            (instance_id, assertion_id),
        ).fetchone()
        if row is None:
            raise LedgerError(f"unknown assertion {assertion_id}")
        if row["epistemic_class"] == "observed":
            raise LedgerError("observed evidence cannot be retracted")
        if row["status"] != "active":
            raise LedgerError(f"assertion {assertion_id} is not active")
        record = {
            "assertion_id": assertion_id,
            "subject_id": row["subject_id"],
            "authority": authority,
            "provenance": provenance,
        }
        self._constrain(instance_id, "retract_assertion", record)
        with self.transaction():
            self._conn.execute(
                """
                UPDATE assertions SET status = 'retracted'
                WHERE instance_id = ? AND assertion_id = ?
                """,
                (instance_id, assertion_id),
            )
            self._conn.execute(
                """
                INSERT INTO retractions(instance_id, assertion_id, authority, provenance, revision)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    instance_id,
                    assertion_id,
                    authority,
                    canonical_json(provenance),
                    self._revision(instance_id),
                ),
            )

    def instance_revision(self, instance_id: str) -> int:
        """The instance's write revision: it increases with every committed entity,
        assertion, retraction or supersession, and never decreases. A reader can
        keep something derived from the instance and know, by comparing this, that
        nothing has been written since."""
        self._require_instance(instance_id)
        row = self._conn.execute("SELECT revision FROM instances WHERE instance_id = ?", (instance_id,)).fetchone()
        return int(row["revision"])

    def instance_revisions(self) -> dict[str, int]:
        """The write revision of every instance in this ledger."""
        rows = self._conn.execute("SELECT instance_id, revision FROM instances ORDER BY instance_id").fetchall()
        return {row["instance_id"]: int(row["revision"]) for row in rows}

    def revisions_written(self) -> dict[str, int]:
        """The new revision of each instance that the transaction under way has changed."""
        return dict(self._tx_revision)

    def content_digest(self) -> str:
        """SHA-256 of every stored fact, in key order. Extension rows are derived and left out."""
        digest = hashlib.sha256()
        for table, key in _FACT_TABLES:
            digest.update(f"{table}\n".encode("utf-8"))
            for row in self._conn.execute(f"SELECT * FROM {table} ORDER BY {key}"):
                digest.update(repr(tuple(row)).encode("utf-8"))
        return digest.hexdigest()

    def get_assertion(self, instance_id: str, assertion_id: str) -> dict[str, Any] | None:
        self._require_instance(instance_id)
        assertion_id = _check_ident(assertion_id, "assertion_id")
        row = self._conn.execute(
            "SELECT * FROM assertions WHERE instance_id = ? AND assertion_id = ?",
            (instance_id, assertion_id),
        ).fetchone()
        if row is None:
            return None
        return self._assertion_dict(row)

    def get_retraction(self, instance_id: str, assertion_id: str) -> dict[str, Any] | None:
        self._require_instance(instance_id)
        assertion_id = _check_ident(assertion_id, "assertion_id")
        row = self._conn.execute(
            """
            SELECT authority, provenance, revision
            FROM retractions WHERE instance_id = ? AND assertion_id = ?
            """,
            (instance_id, assertion_id),
        ).fetchone()
        if row is None:
            return None
        return self._retraction_dict({"assertion_id": assertion_id, **dict(row)})

    def subject_ids(
        self,
        instance_id: str,
        *,
        predicate: str,
        status: str = "active",
    ) -> list[str]:
        """Distinct subjects that carry one predicate. The predicate value is not returned."""
        self._require_instance(instance_id)
        predicate = _check_ident(predicate, "predicate")
        if status not in STATUSES:
            raise LedgerError(f"unknown status {status!r}")
        rows = self._conn.execute(
            """
            SELECT DISTINCT subject_id FROM assertions
            WHERE instance_id = ? AND predicate = ? AND status = ?
            ORDER BY subject_id
            """,
            (instance_id, predicate, status),
        ).fetchall()
        return [row["subject_id"] for row in rows]

    def literals_by_subject(
        self,
        instance_id: str,
        subject_ids: Sequence[str],
        *,
        predicate: str,
        status: str | None = "active",
    ) -> dict[str, list[dict[str, Any]]]:
        """Active assertions for many subjects of one predicate, in one read per chunk."""
        self._require_instance(instance_id)
        predicate = _check_ident(predicate, "predicate")
        if status is not None and status not in STATUSES:
            raise LedgerError(f"unknown status {status!r}")
        cleaned = [_check_ident(subject_id, "subject_id") for subject_id in subject_ids]
        grouped: dict[str, list[dict[str, Any]]] = {subject_id: [] for subject_id in cleaned}
        if not cleaned:
            return grouped
        for start in range(0, len(cleaned), 400):
            part = cleaned[start : start + 400]
            marks = ", ".join("?" for _ in part)
            # subject_id leads so the subject index can answer the chunk.
            # Ordering by assertion_id in SQL is the primary key. With an IN
            # list, that plan scans every assertion in the instance.
            clauses = f"instance_id = ? AND subject_id IN ({marks}) AND predicate = ?"
            params: list[Any] = [instance_id, *part, predicate]
            if status is not None:
                clauses += " AND status = ?"
                params.append(status)
            rows = self._conn.execute(
                f"SELECT * FROM assertions WHERE {clauses}",
                params,
            ).fetchall()
            for row in sorted(rows, key=lambda item: item["assertion_id"]):
                grouped[row["subject_id"]].append(self._assertion_dict(row))
        return grouped

    def set_sequence(
        self,
        instance_id: str,
        sequence_id: str,
        entity_ids: Sequence[str],
        *,
        authority: str,
        provenance: Mapping[str, Any],
    ) -> None:
        self._require_instance(instance_id)
        sequence_id = _check_ident(sequence_id, "sequence_id")
        authority = _check_ident(authority, "authority")
        provenance = self._provenance(provenance)
        cleaned = tuple(_check_ident(entity_id, "entity_id") for entity_id in entity_ids)
        record = {"sequence_id": sequence_id, "entity_ids": cleaned, "authority": authority, "provenance": provenance}
        self._constrain(instance_id, "set_sequence", record)
        with self.transaction():
            for entity_id in cleaned:
                self._require_entity(instance_id, entity_id)
            existing = self._conn.execute(
                """
                SELECT position, entity_id FROM sequence_members
                WHERE instance_id = ? AND sequence_id = ?
                ORDER BY position
                """,
                (instance_id, sequence_id),
            ).fetchall()
            current = tuple(row["entity_id"] for row in existing)
            if existing:
                if current != cleaned:
                    raise Conflict(f"sequence {sequence_id} already exists with different members")
                return
            revision = self._revision(instance_id)
            self._conn.executemany(
                """
                INSERT INTO sequence_members(instance_id, sequence_id, position, entity_id, authority, provenance, revision)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (instance_id, sequence_id, position, entity_id, authority, canonical_json(provenance), revision)
                    for position, entity_id in enumerate(cleaned)
                ],
            )

    def get_entity(self, instance_id: str, entity_id: str) -> dict[str, Any] | None:
        self._require_instance(instance_id)
        row = self._conn.execute(
            "SELECT * FROM entities WHERE instance_id = ? AND entity_id = ?",
            (instance_id, entity_id),
        ).fetchone()
        return None if row is None else self._entity_dict(row)

    def get_blob(self, digest: str) -> dict[str, Any] | None:
        digest = _check_ident(digest, "sha256")
        row = self._conn.execute(
            "SELECT sha256, nbytes, media_type, content FROM blobs WHERE sha256 = ?",
            (digest,),
        ).fetchone()
        if row is None:
            return None
        return {
            "sha256": row["sha256"],
            "nbytes": row["nbytes"],
            "media_type": row["media_type"],
            "content": bytes(row["content"]),
        }

    def get_sequence(self, instance_id: str, sequence_id: str) -> dict[str, Any] | None:
        self._require_instance(instance_id)
        sequence_id = _check_ident(sequence_id, "sequence_id")
        rows = self._conn.execute(
            """
            SELECT entity_id, authority, provenance, revision FROM sequence_members
            WHERE instance_id = ? AND sequence_id = ?
            ORDER BY position
            """,
            (instance_id, sequence_id),
        ).fetchall()
        if not rows:
            return None
        return {
            "sequence_id": sequence_id,
            "entity_ids": [row["entity_id"] for row in rows],
            "authority": rows[0]["authority"],
            "provenance": json.loads(rows[0]["provenance"]),
            "revision": rows[0]["revision"],
        }

    def query_entities(
        self,
        instance_id: str,
        *,
        entity_type: str | None = None,
        limit: int | None = 100,
        offset: int = 0,
    ) -> QueryPage:
        self._require_instance(instance_id)
        self._check_window(limit, offset)
        clauses = ["instance_id = ?"]
        params: list[Any] = [instance_id]
        if entity_type is not None:
            clauses.append("entity_type = ?")
            params.append(_check_ident(entity_type, "entity_type"))
        where = " AND ".join(clauses)
        return self._page(
            f"SELECT COUNT(*) AS n FROM entities WHERE {where}",
            params,
            f"SELECT * FROM entities WHERE {where} ORDER BY entity_id",
            params,
            limit,
            offset,
            self._entity_dict,
        )

    def query_assertions(
        self,
        instance_id: str,
        *,
        subject_id: str | None = None,
        predicate: str | None = None,
        object_id: str | None = None,
        literal: Any = None,
        match_literal: bool = False,
        epistemic_class: str | None = None,
        status: str | None = "active",
        limit: int | None = 100,
        offset: int = 0,
    ) -> QueryPage:
        self._require_instance(instance_id)
        self._check_window(limit, offset)
        clauses = ["instance_id = ?"]
        params: list[Any] = [instance_id]
        if subject_id is not None:
            clauses.append("subject_id = ?")
            params.append(subject_id)
        if predicate is not None:
            clauses.append("predicate = ?")
            params.append(predicate)
        if object_id is not None:
            clauses.append("object_id = ?")
            params.append(object_id)
        if match_literal:
            clauses.append("literal = ?")
            params.append(canonical_json(literal))
        if epistemic_class is not None:
            if epistemic_class not in EPISTEMIC_CLASSES:
                raise LedgerError(f"unknown epistemic class {epistemic_class!r}")
            clauses.append("epistemic_class = ?")
            params.append(epistemic_class)
        if status is not None:
            if status not in STATUSES:
                raise LedgerError(f"unknown status {status!r}")
            clauses.append("status = ?")
            params.append(status)
        where = " AND ".join(clauses)
        return self._page(
            f"SELECT COUNT(*) AS n FROM assertions WHERE {where}",
            params,
            lambda total: (
                f"SELECT * FROM assertions WHERE {where} "
                f"ORDER BY {_assertion_order(total, limit)}"
            ),
            params,
            limit,
            offset,
            self._assertion_dict,
        )

    def subjects_matching(
        self,
        instance_id: str,
        filters: Sequence[Mapping[str, Any]],
        *,
        status: str = "active",
        limit: int | None = 100,
        offset: int = 0,
    ) -> QueryPage:
        """Subjects that carry every filter. Each filter is one active assertion."""
        self._require_instance(instance_id)
        self._check_window(limit, offset)
        if status not in STATUSES:
            raise LedgerError(f"unknown status {status!r}")
        if not filters:
            raise LedgerError("subjects_matching requires at least one filter")
        clauses: list[tuple[str, list[Any]]] = []
        for index, item in enumerate(filters):
            predicate = _check_ident(str(item.get("predicate", "")), "predicate")
            clause = "instance_id = ? AND predicate = ? AND status = ?"
            local: list[Any] = [instance_id, predicate, status]
            if "literal" in item:
                clause += " AND literal = ?"
                local.append(canonical_json(item["literal"]))
            elif "object_id" in item and item["object_id"] is not None:
                clause += " AND object_id = ?"
                local.append(_check_ident(str(item["object_id"]), "object_id"))
            else:
                raise LedgerError(f"filter {index} needs a literal or an object_id")
            clauses.append((clause, local))
        # The most selective filter drives; each other filter is checked per candidate
        # through the subject index. Intersecting whole result sets read every subject of
        # a broad filter (a role shared by most rows) even when another filter names a few.
        if len(clauses) > 1:
            revision = self.instance_revision(instance_id)

            def size(entry: tuple[str, list[Any]]) -> int:
                clause, local = entry
                # A full count runs on the predicate index alone; a capped one lets two broad filters tie.
                # A count changes only with a write, so it is kept for the instance's revision: a broad
                # filter (a role most rows share) is counted once, not on every query. A stale count (inside
                # an open transaction, say) changes only which filter drives, never the answer.
                key = (clause, tuple(local), revision)
                if key not in self._filter_sizes:
                    if len(self._filter_sizes) > 512:
                        self._filter_sizes.clear()
                    self._filter_sizes[key] = self._conn.execute(f"SELECT COUNT(*) FROM assertions WHERE {clause}", local).fetchone()[0]
                return self._filter_sizes[key]

            clauses.sort(key=size)
        driver, driver_params = clauses[0]
        sql = f"SELECT a.subject_id FROM assertions a WHERE {' AND '.join('a.' + part.strip() for part in driver.split(' AND '))}"
        params: list[Any] = list(driver_params)
        for clause, local in clauses[1:]:
            correlated = " AND ".join("x." + part.strip() for part in clause.split(" AND "))
            sql += f" AND EXISTS (SELECT 1 FROM assertions x WHERE x.subject_id = a.subject_id AND {correlated})"
            params.extend(local)
        # Ordering in SQL makes the planner walk every subject in the instance.
        # The predicate index answers the filter; the page is ordered afterwards.
        rows = self._conn.execute(sql, params).fetchall()
        ordered = sorted({row["subject_id"] for row in rows})
        total = len(ordered)
        if limit is None:
            selected = ordered[offset:]
            page_limit = None
        else:
            selected = ordered[offset : offset + limit]
            page_limit = limit
        materialised = tuple({"subject_id": item} for item in selected)
        complete = offset + len(materialised) >= total
        return QueryPage(
            total=total,
            offset=offset,
            limit=page_limit,
            complete=complete,
            rows=materialised,
        )

    def traverse(
        self,
        instance_id: str,
        start_id: str,
        predicate: str,
        *,
        direction: str = "out",
        status: str = "active",
        limit: int | None = 100,
        offset: int = 0,
    ) -> QueryPage:
        self._require_instance(instance_id)
        self._check_window(limit, offset)
        if direction not in {"out", "in", "both"}:
            raise LedgerError("direction must be out, in or both")
        if status not in STATUSES:
            raise LedgerError(f"unknown status {status!r}")
        predicate = _check_ident(predicate, "predicate")
        start_id = _check_ident(start_id, "start_id")
        branches = []
        params: list[Any] = []
        if direction in {"out", "both"}:
            branches.append(
                "SELECT assertion_id, subject_id, object_id, 'out' AS direction FROM assertions "
                "WHERE instance_id = ? AND subject_id = ? AND predicate = ? AND status = ? AND object_id IS NOT NULL"
            )
            params.extend([instance_id, start_id, predicate, status])
        if direction in {"in", "both"}:
            branches.append(
                "SELECT assertion_id, subject_id, object_id, 'in' AS direction FROM assertions "
                "WHERE instance_id = ? AND object_id = ? AND predicate = ? AND status = ? "
            )
            params.extend([instance_id, start_id, predicate, status])
        union = " UNION ALL ".join(branches)
        return self._page(
            f"SELECT COUNT(*) AS n FROM ({union})",
            params,
            # The unary plus keeps the order and stops the primary key from serving it,
            # which would read every assertion in the instance to find a few.
            f"SELECT * FROM ({union}) ORDER BY +assertion_id",
            params,
            limit,
            offset,
            lambda row: {
                "assertion_id": row["assertion_id"],
                "subject_id": row["subject_id"],
                "object_id": row["object_id"],
                "direction": row["direction"],
            },
        )

    def reach(
        self,
        instance_id: str,
        start_ids: Iterable[str],
        follow: Sequence[tuple[str, str]],
        *,
        stop: Iterable[str] = (),
        status: str = "active",
        max_depth: int | None = None,
        limit: int = 1000,
    ) -> dict[str, Any]:
        """Entities reached from ``start_ids`` over several steps, nearest first, with how.

        ``follow`` names each predicate to follow and its direction, ``out`` or
        ``in``. Which predicates mean that one thing relies on another is the
        caller's judgement; this only follows them. An entity is listed once,
        with its ``depth``, the entity and assertion ``before`` it on one
        shortest path, and every step by which it was ``reached_from``, so a
        cycle ends and a second path is not lost. That holds for a start too,
        when another start or a cycle leads to it.

        At most ``limit`` entities are listed, starts included. ``complete`` is
        false when that limit, or ``max_depth``, left something out, and then
        ``cut_by`` names which. ``starts_left_out`` lists the starts there was no
        room for, and ``unfollowed`` the listed entities from which a step
        leads to something that is not listed. An entity in ``stop`` is neither
        listed nor followed. The caller asked for that, so it does not make the
        result incomplete, but each one that was met is in ``stopped_at``.
        """
        self._require_instance(instance_id)
        if status not in STATUSES:
            raise LedgerError(f"unknown status {status!r}")
        if not 1 <= limit <= 100000:
            raise LedgerError("limit must be from 1 to 100000")
        if max_depth is not None and max_depth < 1:
            raise LedgerError("max_depth must be at least 1")
        if not follow:
            raise LedgerError("reach requires at least one predicate to follow")
        steps = []
        for predicate, direction in follow:
            if direction not in {"out", "in"}:
                raise LedgerError("a followed predicate's direction must be out or in")
            steps.append((_check_ident(predicate, "predicate"), direction))
        stop, met = set(stop), set()
        found: dict[str, dict[str, Any]] = {}
        left_out, unfollowed, cut_by = [], {}, set()
        for start in dict.fromkeys(start_ids):
            self._require_entity(instance_id, _check_ident(start, "start_id"))
            if start in stop:
                met.add(start)
            elif len(found) >= limit:
                left_out.append(start)
                cut_by.add("limit")
            else:
                found[start] = {"entity_id": start, "depth": 0, "before": None, "reached_from": []}
        frontier, depth = list(found), 0
        while frontier:
            depth += 1
            arrivals: dict[str, list[dict[str, Any]]] = {}
            for predicate, direction in steps:
                near, far = ("subject_id", "object_id") if direction == "out" else ("object_id", "subject_id")
                for at in range(0, len(frontier), _CHUNK):
                    part = frontier[at : at + _CHUNK]
                    for row in self._conn.execute(
                        f"SELECT {near} AS near, {far} AS far, assertion_id FROM assertions "
                        f"WHERE instance_id = ? AND predicate = ? AND status = ? AND object_id IS NOT NULL "
                        f"AND {near} IN ({', '.join('?' * len(part))})",
                        (instance_id, predicate, status, *part),
                    ):
                        arrivals.setdefault(row["near"], []).append(
                            {"far": row["far"], "assertion_id": row["assertion_id"], "predicate": predicate}
                        )
            following = []
            for near in frontier:
                for step in sorted(arrivals.get(near, ()), key=lambda item: item["assertion_id"]):
                    far = step["far"]
                    if far in stop:
                        met.add(far)
                        continue
                    held = found.get(far)
                    if held is None:
                        beyond = max_depth is not None and depth > max_depth
                        if beyond or len(found) >= limit:
                            cut_by.add("max_depth" if beyond else "limit")
                            unfollowed[near] = None
                            continue
                        held = found[far] = {"entity_id": far, "depth": depth, "before": None, "reached_from": []}
                        following.append(far)
                    by = {"entity_id": near, "assertion_id": step["assertion_id"], "predicate": step["predicate"]}
                    if held["depth"] and held["before"] is None:
                        held["before"] = by
                    held["reached_from"].append(by)
            frontier = following
        return {
            "complete": not cut_by, "cut_by": sorted(cut_by), "starts_left_out": left_out,
            "unfollowed": list(unfollowed), "stopped_at": sorted(met), "items": list(found.values()),
        }

    def changes(self, instance_id: str, since: int, *, through: int | None = None) -> dict[str, Any]:
        """What was written after revision ``since``, so a reader can take up only that.

        Entities, assertions and retractions are listed in the order they were
        written. A superseding assertion names the one it ``supersedes``. Each
        assertion's status is its present one. Blobs and sequences are left out.
        ``through`` bounds the revisions read, and one before ``since`` is
        refused. Pass the returned ``through`` as the next ``since``: it never
        goes back, and there is more to read while it is less than
        ``current``. Nothing here says what a change means.
        """
        current = self.instance_revision(instance_id)
        if since < 0 or since > current:
            raise LedgerError(f"since must be from 0 to the current revision, {current}")
        if through is not None and through < since:
            raise LedgerError(f"through must not be before since, {since}")
        through = current if through is None else min(through, current)
        found: dict[str, Any] = {"since": since, "through": through, "current": current}
        for table, name, adapt in (
            ("entities", "entities", self._entity_dict),
            ("assertions", "assertions", self._assertion_dict),
            ("retractions", "retractions", self._retraction_dict),
        ):
            rows = [] if through == since else self._conn.execute(
                f"SELECT * FROM {table} WHERE instance_id = ? AND revision > ? AND revision <= ? "
                f"ORDER BY revision, rowid",
                (instance_id, since, through),
            )
            found[name] = [adapt(row) for row in rows]
        return found

    def create_extension_table(self, name: str, columns: Sequence[tuple[str, str]]) -> None:
        """Create an `x_` table. The ledger does not treat its rows as evidence."""
        if not _EXTENSION.match(name):
            raise LedgerError("extension tables must be named x_<identifier>")
        if not columns:
            raise LedgerError("extension table needs columns")
        specs: list[str] = []
        for column, sql_type in columns:
            if not _IDENT.match(column):
                raise LedgerError(f"illegal extension column {column!r}")
            if sql_type not in _SQL_TYPE:
                raise LedgerError(f"unsupported column type {sql_type!r}")
            specs.append(f"{column} {sql_type} NOT NULL")
        specs.insert(0, "instance_id TEXT NOT NULL")
        ddl = f"CREATE TABLE IF NOT EXISTS {name} ({', '.join(specs)})"
        self._conn.execute(ddl)
        self._conn.commit()

    def create_extension_index(self, name: str, table: str, columns: Sequence[str]) -> None:
        if not _EXTENSION.match(table):
            raise LedgerError("extension indexes belong on x_ tables")
        if not _IDENT.match(name):
            raise LedgerError("illegal index name")
        if not columns or any(not _IDENT.match(column) for column in columns):
            raise LedgerError("illegal index columns")
        column_sql = ", ".join(["instance_id", *columns])
        self._conn.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {table} ({column_sql})")
        self._conn.commit()

    def extension_delete_instance(self, name: str, instance_id: str) -> None:
        self._require_extension(name)
        self._require_instance(instance_id)
        with self.transaction():
            self._conn.execute(f"DELETE FROM {name} WHERE instance_id = ?", (instance_id,))

    def extension_insert(self, name: str, instance_id: str, rows: Sequence[Mapping[str, Any]]) -> int:
        self._require_extension(name)
        self._require_instance(instance_id)
        if not rows:
            return 0
        columns = tuple(rows[0].keys())
        if any(not _IDENT.match(column) for column in columns):
            raise LedgerError("illegal extension column")
        if any(tuple(row.keys()) != columns for row in rows):
            raise LedgerError("extension rows must share one column set")
        placeholders = ", ".join("?" for _ in ("instance_id", *columns))
        column_sql = ", ".join(("instance_id", *columns))
        values = [(instance_id, *[row[column] for column in columns]) for row in rows]
        with self.transaction():
            self._conn.executemany(
                f"INSERT INTO {name} ({column_sql}) VALUES ({placeholders})",
                values,
            )
        return len(rows)

    def extension_replace(self, name: str, instance_id: str, rows: Sequence[Mapping[str, Any]]) -> int:
        self._require_extension(name)
        self._require_instance(instance_id)
        if not rows:
            with self.transaction():
                self._conn.execute(f"DELETE FROM {name} WHERE instance_id = ?", (instance_id,))
            return 0
        columns = tuple(rows[0].keys())
        if any(not _IDENT.match(column) for column in columns):
            raise LedgerError("illegal extension column")
        if any(tuple(row.keys()) != columns for row in rows):
            raise LedgerError("extension rows must share one column set")
        placeholders = ", ".join("?" for _ in ("instance_id", *columns))
        column_sql = ", ".join(("instance_id", *columns))
        values = [
            (instance_id, *[row[column] for column in columns])
            for row in rows
        ]
        with self.transaction():
            self._conn.execute(f"DELETE FROM {name} WHERE instance_id = ?", (instance_id,))
            self._conn.executemany(
                f"INSERT INTO {name} ({column_sql}) VALUES ({placeholders})",
                values,
            )
        return len(rows)

    def extension_query(
        self,
        name: str,
        instance_id: str,
        equals: Mapping[str, Any],
        *,
        limit: int | None = 100,
        offset: int = 0,
        order_by: Sequence[str] = (),
    ) -> QueryPage:
        self._require_extension(name)
        self._require_instance(instance_id)
        self._check_window(limit, offset)
        clauses = ["instance_id = ?"]
        params: list[Any] = [instance_id]
        for column, value in equals.items():
            if not _IDENT.match(column):
                raise LedgerError(f"illegal extension column {column!r}")
            clauses.append(f"{column} = ?")
            params.append(value)
        order = "rowid"
        if order_by:
            if any(not _IDENT.match(column) for column in order_by):
                raise LedgerError("illegal order column")
            order = ", ".join(order_by)
        where = " AND ".join(clauses)
        return self._page(
            f"SELECT COUNT(*) AS n FROM {name} WHERE {where}",
            params,
            f"SELECT * FROM {name} WHERE {where} ORDER BY {order}",
            params,
            limit,
            offset,
            lambda row: {key: row[key] for key in row.keys() if key != "instance_id"},
        )

    def interrupt(self) -> None:
        """Stop the statement running on this ledger's connection, from any thread.

        The interrupted call raises ``sqlite3.OperationalError("interrupted")``;
        the connection stays usable. Nothing is written by an interrupted read.
        """
        self._conn.interrupt()

    def extension_count(
        self,
        name: str,
        instance_id: str,
        equals: Mapping[str, Any],
        *,
        group_by: str,
        like: Mapping[str, str] | None = None,
    ) -> list[tuple[Any, int]]:
        """Rows per value of one column, for rows matching ``equals`` and the ``like`` patterns.

        A ``like`` pattern uses ``%`` and ``_`` as SQL does; ``!`` escapes them.
        """
        self._require_extension(name)
        self._require_instance(instance_id)
        clauses = ["instance_id = ?"]
        params: list[Any] = [instance_id]
        for column, value in equals.items():
            if not _IDENT.match(column):
                raise LedgerError(f"illegal extension column {column!r}")
            clauses.append(f"{column} = ?")
            params.append(value)
        for column, pattern in (like or {}).items():
            if not _IDENT.match(column):
                raise LedgerError(f"illegal extension column {column!r}")
            clauses.append(f"{column} LIKE ? ESCAPE '!'")
            params.append(pattern)
        if not _IDENT.match(group_by):
            raise LedgerError(f"illegal extension column {group_by!r}")
        rows = self._conn.execute(
            f"SELECT {group_by} AS value, COUNT(*) AS n FROM {name} WHERE {' AND '.join(clauses)} GROUP BY {group_by} ORDER BY n DESC, value",
            params,
        ).fetchall()
        return [(row["value"], row["n"]) for row in rows]

    def export_records(self, destination: str | Path) -> dict[str, Any]:
        """Write one JSON record per line.

        The file is not one snapshot document. Extension tables are omitted
        because they are derived indexes. Consumer constraints are callables
        and are not stored; the caller registers them again after import.
        """
        target = Path(destination)
        if target.exists():
            raise LedgerError(f"record destination already exists: {target}")
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(str(target) + ".partial")
        if temporary.exists():
            raise LedgerError(f"record destination already exists: {temporary}")
        count = 0
        own_read = self._depth == 0
        try:
            if own_read:
                self._conn.execute("BEGIN")
            with temporary.open("w", encoding="utf-8") as handle:
                handle.write(
                    _record_line(
                        {
                            "format": RECORD_FORMAT,
                            "kind": "header",
                            "constraints": "re-register",
                            "extension_tables": "omitted",
                            "authoritative": "these-records",
                        }
                    )
                )
                for row in self._conn.execute("SELECT * FROM instances ORDER BY instance_id"):
                    handle.write(
                        _record_line(
                            {
                                "kind": "instance",
                                "instance_id": row["instance_id"],
                                "config": json.loads(row["config"]),
                                "authority": row["authority"],
                                "revision": row["revision"],
                            }
                        )
                    )
                    count += 1
                for row in self._conn.execute("SELECT * FROM blobs ORDER BY sha256"):
                    handle.write(
                        _record_line(
                            {
                                "kind": "blob",
                                "sha256": row["sha256"],
                                "nbytes": row["nbytes"],
                                "media_type": row["media_type"],
                                "content_b64": base64.b64encode(bytes(row["content"])).decode("ascii"),
                            }
                        )
                    )
                    count += 1
                for row in self._conn.execute(
                    """
                    SELECT * FROM blob_uses
                    ORDER BY instance_id, sha256, provenance
                    """
                ):
                    handle.write(
                        _record_line(
                            {
                                "kind": "blob_use",
                                "instance_id": row["instance_id"],
                                "sha256": row["sha256"],
                                "provenance": json.loads(row["provenance"]),
                                "authority": row["authority"],
                                "revision": row["revision"],
                            }
                        )
                    )
                    count += 1
                for row in self._conn.execute(
                    "SELECT * FROM entities ORDER BY instance_id, entity_id"
                ):
                    handle.write(
                        _record_line(
                            {
                                "kind": "entity",
                                "instance_id": row["instance_id"],
                                "entity_id": row["entity_id"],
                                "entity_type": row["entity_type"],
                                "payload": json.loads(row["payload"]),
                                "authority": row["authority"],
                                "provenance": json.loads(row["provenance"]),
                                "revision": row["revision"],
                            }
                        )
                    )
                    count += 1
                for row in self._conn.execute(
                    "SELECT * FROM assertions ORDER BY instance_id, assertion_id"
                ):
                    handle.write(
                        _record_line(
                            {
                                "kind": "assertion",
                                "instance_id": row["instance_id"],
                                "assertion_id": row["assertion_id"],
                                "subject_id": row["subject_id"],
                                "predicate": row["predicate"],
                                "object_id": row["object_id"],
                                "literal": None if row["literal"] is None else json.loads(row["literal"]),
                                "epistemic_class": row["epistemic_class"],
                                "status": row["status"],
                                "authority": row["authority"],
                                "provenance": json.loads(row["provenance"]),
                                "revision": row["revision"],
                                "supersedes": row["supersedes"],
                            }
                        )
                    )
                    count += 1
                for row in self._conn.execute(
                    """
                    SELECT * FROM retractions
                    ORDER BY instance_id, assertion_id
                    """
                ):
                    handle.write(
                        _record_line(
                            {
                                "kind": "retraction",
                                "instance_id": row["instance_id"],
                                "assertion_id": row["assertion_id"],
                                "authority": row["authority"],
                                "provenance": json.loads(row["provenance"]),
                                "revision": row["revision"],
                            }
                        )
                    )
                    count += 1
                for row in self._conn.execute(
                    """
                    SELECT * FROM sequence_members
                    ORDER BY instance_id, sequence_id, position
                    """
                ):
                    handle.write(
                        _record_line(
                            {
                                "kind": "sequence_member",
                                "instance_id": row["instance_id"],
                                "sequence_id": row["sequence_id"],
                                "position": row["position"],
                                "entity_id": row["entity_id"],
                                "authority": row["authority"],
                                "provenance": json.loads(row["provenance"]),
                                "revision": row["revision"],
                            }
                        )
                    )
                    count += 1
                handle.write(_record_line({"kind": "end", "records": count}))
        except Exception:
            temporary.unlink(missing_ok=True)
            raise
        finally:
            if own_read:
                self._conn.execute("ROLLBACK")
        os.replace(temporary, target)
        return {"format": RECORD_FORMAT, "records": count, "bytes": target.stat().st_size}

    @classmethod
    def import_records(cls, source: str | Path, destination: str | Path) -> "Ledger":
        """Open a new ledger from a record file. The destination must not exist."""
        source = Path(source)
        destination = Path(destination)
        if not source.is_file():
            raise LedgerError(f"record source is missing: {source}")
        if destination.exists():
            raise LedgerError(f"record destination already exists: {destination}")
        ledger = cls(destination)
        try:
            _import_records(ledger, source)
        except Exception:
            ledger.close()
            _discard_sqlite(destination)
            raise
        return ledger

    def backup(self, destination: str | Path) -> None:
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise LedgerError(f"backup destination already exists: {target}")
        copy = sqlite3.connect(target)
        try:
            self._conn.backup(copy)
        finally:
            copy.close()

    def integrity(self) -> dict[str, Any]:
        """Structural counts. This does not judge domain completeness."""
        instances = self._conn.execute("SELECT COUNT(*) AS n FROM instances").fetchone()["n"]
        entities = self._conn.execute("SELECT COUNT(*) AS n FROM entities").fetchone()["n"]
        assertions = self._conn.execute(
            "SELECT status, COUNT(*) AS n FROM assertions GROUP BY status"
        ).fetchall()
        return {
            "instances": instances,
            "entities": entities,
            "assertions": {row["status"]: row["n"] for row in assertions},
            "foreign_keys": "on",
        }

    @contextmanager
    def transaction(self) -> Iterator[None]:
        self._depth += 1
        try:
            if self._depth == 1:
                self._conn.execute("BEGIN IMMEDIATE")
            yield
            if self._depth == 1:
                self._conn.execute("COMMIT")
                self._tx_revision.clear()
        except BaseException:
            if self._depth == 1:
                if self._conn.in_transaction:
                    self._conn.execute("ROLLBACK")
                self._tx_revision.clear()
            raise
        finally:
            self._depth -= 1

    def _create_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS instances (
                instance_id TEXT PRIMARY KEY,
                config TEXT NOT NULL,
                authority TEXT NOT NULL,
                revision INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS blobs (
                sha256 TEXT PRIMARY KEY,
                nbytes INTEGER NOT NULL,
                media_type TEXT NOT NULL,
                content BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS blob_uses (
                instance_id TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                provenance TEXT NOT NULL,
                authority TEXT NOT NULL,
                revision INTEGER NOT NULL,
                PRIMARY KEY (instance_id, sha256, provenance),
                FOREIGN KEY (sha256) REFERENCES blobs(sha256)
            );
            CREATE TABLE IF NOT EXISTS entities (
                instance_id TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                entity_type TEXT NOT NULL,
                payload TEXT NOT NULL,
                authority TEXT NOT NULL,
                provenance TEXT NOT NULL,
                revision INTEGER NOT NULL,
                PRIMARY KEY (instance_id, entity_id)
            );
            CREATE INDEX IF NOT EXISTS idx_entities_type
                ON entities(instance_id, entity_type, entity_id);
            CREATE TABLE IF NOT EXISTS assertions (
                instance_id TEXT NOT NULL,
                assertion_id TEXT NOT NULL,
                subject_id TEXT NOT NULL,
                predicate TEXT NOT NULL,
                object_id TEXT,
                literal TEXT,
                epistemic_class TEXT NOT NULL,
                status TEXT NOT NULL,
                authority TEXT NOT NULL,
                provenance TEXT NOT NULL,
                revision INTEGER NOT NULL,
                supersedes TEXT,
                PRIMARY KEY (instance_id, assertion_id),
                FOREIGN KEY (instance_id, subject_id) REFERENCES entities(instance_id, entity_id),
                FOREIGN KEY (instance_id, object_id) REFERENCES entities(instance_id, entity_id)
            );
            CREATE INDEX IF NOT EXISTS idx_assert_pred
                ON assertions(instance_id, predicate, status, literal);
            CREATE INDEX IF NOT EXISTS idx_assert_subject
                ON assertions(instance_id, subject_id, predicate, status);
            -- assertion_id keeps ORDER BY assertion_id on this prefix from scanning the primary key.
            CREATE INDEX IF NOT EXISTS idx_assert_subject_id
                ON assertions(instance_id, subject_id, predicate, status, assertion_id);
            CREATE INDEX IF NOT EXISTS idx_assert_object
                ON assertions(instance_id, object_id, predicate, status);
            CREATE TABLE IF NOT EXISTS retractions (
                instance_id TEXT NOT NULL,
                assertion_id TEXT NOT NULL,
                authority TEXT NOT NULL,
                provenance TEXT NOT NULL,
                revision INTEGER NOT NULL,
                PRIMARY KEY (instance_id, assertion_id),
                FOREIGN KEY (instance_id, assertion_id)
                    REFERENCES assertions(instance_id, assertion_id)
            );
            -- A reader that takes up what changed since a revision reads only that.
            CREATE INDEX IF NOT EXISTS idx_entities_revision ON entities(instance_id, revision);
            CREATE INDEX IF NOT EXISTS idx_assert_revision ON assertions(instance_id, revision);
            CREATE INDEX IF NOT EXISTS idx_retractions_revision ON retractions(instance_id, revision);
            CREATE TABLE IF NOT EXISTS sequence_members (
                instance_id TEXT NOT NULL,
                sequence_id TEXT NOT NULL,
                position INTEGER NOT NULL,
                entity_id TEXT NOT NULL,
                authority TEXT NOT NULL,
                provenance TEXT NOT NULL,
                revision INTEGER NOT NULL,
                PRIMARY KEY (instance_id, sequence_id, position),
                FOREIGN KEY (instance_id, entity_id) REFERENCES entities(instance_id, entity_id)
            );
            """
        )
        self._conn.commit()

    def _require_instance(self, instance_id: str) -> None:
        instance_id = _check_ident(instance_id, "instance_id")
        row = self._conn.execute(
            "SELECT 1 FROM instances WHERE instance_id = ?",
            (instance_id,),
        ).fetchone()
        if row is None:
            raise LedgerError(f"unknown instance {instance_id}")

    def _require_entity(self, instance_id: str, entity_id: str) -> None:
        row = self._conn.execute(
            "SELECT 1 FROM entities WHERE instance_id = ? AND entity_id = ?",
            (instance_id, entity_id),
        ).fetchone()
        if row is None:
            raise LedgerError(f"unknown entity {entity_id}")

    def _require_extension(self, name: str) -> None:
        if not _EXTENSION.match(name):
            raise LedgerError("extension tables must be named x_<identifier>")
        row = self._conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (name,),
        ).fetchone()
        if row is None:
            raise LedgerError(f"unknown extension table {name}")

    def _revision(self, instance_id: str) -> int:
        if instance_id in self._tx_revision:
            return self._tx_revision[instance_id]
        if self._depth == 0:
            raise LedgerError("internal write outside a transaction")
        self._conn.execute(
            "UPDATE instances SET revision = revision + 1 WHERE instance_id = ?",
            (instance_id,),
        )
        row = self._conn.execute(
            "SELECT revision FROM instances WHERE instance_id = ?",
            (instance_id,),
        ).fetchone()
        self._tx_revision[instance_id] = int(row["revision"])
        return self._tx_revision[instance_id]

    def _mark_superseded(self, instance_id: str, assertion_id: str, *, replacing_observed: bool) -> None:
        row = self._conn.execute(
            """
            SELECT epistemic_class, status FROM assertions
            WHERE instance_id = ? AND assertion_id = ?
            """,
            (instance_id, assertion_id),
        ).fetchone()
        if row is None:
            raise LedgerError(f"unknown assertion {assertion_id}")
        if row["epistemic_class"] == "observed" or replacing_observed:
            raise LedgerError("observed evidence cannot be superseded")
        if row["status"] != "active":
            raise LedgerError(f"assertion {assertion_id} is not active")
        self._conn.execute(
            """
            UPDATE assertions SET status = 'superseded'
            WHERE instance_id = ? AND assertion_id = ?
            """,
            (instance_id, assertion_id),
        )

    def _constrain(self, instance_id: str, operation: str, record: Mapping[str, Any]) -> None:
        for constraint in self._constraints:
            try:
                constraint(instance_id, operation, record)
            except LedgerError:
                raise
            except Exception as exc:
                raise ConstraintRejected(str(exc)) from exc

    def _provenance(self, provenance: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(provenance, Mapping) or not provenance:
            raise LedgerError("provenance must be a non-empty object")
        return dict(provenance)

    def _check_window(self, limit: int | None, offset: int) -> None:
        if offset < 0:
            raise LedgerError("offset must be zero or greater")
        if limit is not None and (limit < 1 or limit > 10000):
            raise LedgerError("limit must be from 1 to 10000, or omitted for a full page")

    def _page(self, count_sql, count_params, select_sql, select_params, limit, offset, adapt) -> QueryPage:
        total = int(self._conn.execute(count_sql, count_params).fetchone()["n"])
        if callable(select_sql):
            select_sql = select_sql(total)
        if limit is None:
            rows = self._conn.execute(select_sql, select_params).fetchall()
            selected = rows[offset:]
            page_limit = None
        else:
            selected = self._conn.execute(
                f"{select_sql} LIMIT ? OFFSET ?",
                (*select_params, limit, offset),
            ).fetchall()
            page_limit = limit
        materialised = tuple(adapt(row) for row in selected)
        complete = offset + len(materialised) >= total
        return QueryPage(total=total, offset=offset, limit=page_limit, complete=complete, rows=materialised)

    def _entity_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "entity_id": row["entity_id"],
            "entity_type": row["entity_type"],
            "payload": json.loads(row["payload"]),
            "authority": row["authority"],
            "provenance": json.loads(row["provenance"]),
            "revision": row["revision"],
        }

    def _retraction_dict(self, row: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "assertion_id": row["assertion_id"],
            "authority": row["authority"],
            "provenance": json.loads(row["provenance"]),
            "revision": row["revision"],
        }

    def _assertion_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "assertion_id": row["assertion_id"],
            "subject_id": row["subject_id"],
            "predicate": row["predicate"],
            "object_id": row["object_id"],
            "literal": None if row["literal"] is None else json.loads(row["literal"]),
            "epistemic_class": row["epistemic_class"],
            "status": row["status"],
            "authority": row["authority"],
            "provenance": json.loads(row["provenance"]),
            "revision": row["revision"],
            "supersedes": row["supersedes"],
        }


def _record_line(value: dict[str, Any]) -> str:
    return canonical_json(value) + "\n"


def _discard_sqlite(path: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(path) + suffix)
        if candidate.exists():
            candidate.unlink()


def _import_records(ledger: Ledger, source: Path) -> None:
    seen_kind = 0
    count = 0
    ended = False
    with ledger.transaction():
        with source.open(encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, 1):
                if not line.endswith("\n") or not line.strip():
                    raise LedgerError(f"incomplete record at line {line_number}")
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise LedgerError(f"incomplete record at line {line_number}") from exc
                if not isinstance(record, dict) or record.get("kind") not in _RECORD_KINDS:
                    raise LedgerError(f"unrecognised record at line {line_number}")
                kind = record["kind"]
                if line_number == 1 and kind != "header":
                    raise LedgerError("record file has no header")
                order = _RECORD_KINDS.index(kind)
                if order < seen_kind or (kind == "header" and line_number != 1):
                    raise LedgerError(f"record {kind} is out of order at line {line_number}")
                seen_kind = order
                if ended:
                    raise LedgerError("records follow the end marker")
                try:
                    if kind == "header":
                        if record.get("format") != RECORD_FORMAT:
                            raise LedgerError("unrecognised ledger record file")
                        continue
                    if kind == "end":
                        if record.get("records") != count:
                            raise LedgerError("record count does not match the end marker")
                        ended = True
                        continue
                    _insert_record(ledger, record, line_number)
                except LedgerError:
                    raise
                except (KeyError, TypeError, ValueError) as exc:
                    raise LedgerError(f"record at line {line_number} is incomplete") from exc
                count += 1
        if not ended:
            raise LedgerError("record file has no end marker")
        dangling = ledger._conn.execute(
            """
            SELECT assertion_id FROM assertions AS later
            WHERE supersedes IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM assertions AS earlier
                WHERE earlier.instance_id = later.instance_id
                  AND earlier.assertion_id = later.supersedes
            )
            """
        ).fetchone()
        if dangling is not None:
            raise LedgerError(f"assertion {dangling['assertion_id']} supersedes a missing assertion")
        missing_reason = ledger._conn.execute(
            """
            SELECT assertion_id FROM assertions
            WHERE status = 'retracted' AND NOT EXISTS (
                SELECT 1 FROM retractions
                WHERE retractions.instance_id = assertions.instance_id
                  AND retractions.assertion_id = assertions.assertion_id
            )
            """
        ).fetchone()
        if missing_reason is not None:
            raise LedgerError(
                f"retracted assertion {missing_reason['assertion_id']} has no retraction record"
            )
        orphan = ledger._conn.execute(
            """
            SELECT assertion_id FROM retractions
            WHERE NOT EXISTS (
                SELECT 1 FROM assertions
                WHERE assertions.instance_id = retractions.instance_id
                  AND assertions.assertion_id = retractions.assertion_id
                  AND assertions.status = 'retracted'
                  AND assertions.epistemic_class != 'observed'
            )
            """
        ).fetchone()
        if orphan is not None:
            raise LedgerError(f"retraction {orphan['assertion_id']} does not withdraw an assertion")


def _insert_record(ledger: Ledger, record: dict[str, Any], line_number: int) -> None:
    kind = record["kind"]
    try:
        if kind == "instance":
            ledger._conn.execute(
                "INSERT INTO instances(instance_id, config, authority, revision) VALUES (?, ?, ?, ?)",
                (
                    record["instance_id"],
                    canonical_json(record["config"]),
                    record["authority"],
                    int(record["revision"]),
                ),
            )
            return
        if kind == "blob":
            content = base64.b64decode(record["content_b64"], validate=True)
            digest = _sha256(content)
            if digest != record["sha256"] or len(content) != int(record["nbytes"]):
                raise LedgerError(f"blob digest does not match line {line_number}")
            ledger._conn.execute(
                "INSERT INTO blobs(sha256, nbytes, media_type, content) VALUES (?, ?, ?, ?)",
                (digest, len(content), record["media_type"], content),
            )
            return
        if kind == "blob_use":
            ledger._conn.execute(
                """
                INSERT INTO blob_uses(instance_id, sha256, provenance, authority, revision)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    record["instance_id"],
                    record["sha256"],
                    canonical_json(record["provenance"]),
                    record["authority"],
                    int(record["revision"]),
                ),
            )
            return
        if kind == "entity":
            ledger._conn.execute(
                """
                INSERT INTO entities(
                    instance_id, entity_id, entity_type, payload, authority, provenance, revision
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["instance_id"],
                    record["entity_id"],
                    record["entity_type"],
                    canonical_json(record["payload"]),
                    record["authority"],
                    canonical_json(record["provenance"]),
                    int(record["revision"]),
                ),
            )
            return
        if kind == "assertion":
            _insert_assertion(ledger, record, line_number)
            return
        if kind == "retraction":
            _insert_retraction(ledger, record, line_number)
            return
        if kind == "sequence_member":
            ledger._conn.execute(
                """
                INSERT INTO sequence_members(
                    instance_id, sequence_id, position, entity_id, authority, provenance, revision
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["instance_id"],
                    record["sequence_id"],
                    int(record["position"]),
                    record["entity_id"],
                    record["authority"],
                    canonical_json(record["provenance"]),
                    int(record["revision"]),
                ),
            )
            return
    except sqlite3.IntegrityError as exc:
        raise LedgerError(f"record at line {line_number} does not fit the ledger") from exc
    raise LedgerError(f"unrecognised record at line {line_number}")


def _insert_assertion(ledger: Ledger, record: dict[str, Any], line_number: int) -> None:
    object_id = record.get("object_id")
    literal = record.get("literal")
    if (object_id is None) == (literal is None):
        raise LedgerError(f"assertion at line {line_number} needs exactly one of object_id or literal")
    epistemic_class = record["epistemic_class"]
    status = record["status"]
    if epistemic_class not in EPISTEMIC_CLASSES:
        raise LedgerError(f"unknown epistemic class at line {line_number}")
    if status not in STATUSES:
        raise LedgerError(f"unknown status at line {line_number}")
    if epistemic_class == "observed" and status != "active":
        raise LedgerError(f"observed evidence at line {line_number} cannot be inactive")
    try:
        ledger._conn.execute(
            """
            INSERT INTO assertions(
                instance_id, assertion_id, subject_id, predicate, object_id, literal,
                epistemic_class, status, authority, provenance, revision, supersedes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record["instance_id"],
                record["assertion_id"],
                record["subject_id"],
                record["predicate"],
                object_id,
                None if literal is None else canonical_json(literal),
                epistemic_class,
                status,
                record["authority"],
                canonical_json(record["provenance"]),
                int(record["revision"]),
                record.get("supersedes"),
            ),
        )
    except sqlite3.IntegrityError as exc:
        raise LedgerError(f"record at line {line_number} does not fit the ledger") from exc


def _insert_retraction(ledger: Ledger, record: dict[str, Any], line_number: int) -> None:
    try:
        ledger._conn.execute(
            """
            INSERT INTO retractions(instance_id, assertion_id, authority, provenance, revision)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                record["instance_id"],
                record["assertion_id"],
                record["authority"],
                canonical_json(record["provenance"]),
                int(record["revision"]),
            ),
        )
    except (sqlite3.IntegrityError, KeyError, TypeError) as exc:
        raise LedgerError(f"retraction at line {line_number} does not fit the ledger") from exc
