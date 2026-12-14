"""Generic semantic ledger.

A SQLite store for stable identities, typed entities, versioned assertions,
ordered sequences and reproducible extension indexes. It has no domain
vocabulary. Callers decide what an entity type or a predicate means.

Observed assertions cannot be superseded. A correction of observed evidence is
a further assertion, not a replacement. Other assertions stay in the file when
superseded so a later reader can see what was replaced.

Query pages always report the total and whether the returned rows cover the
requested window. Retrieval is exhaustive within the filter. It is not ranked.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections.abc import Callable, Iterator, Mapping, Sequence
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
STATUSES = ("active", "superseded")
_IDENT = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
_EXTENSION = re.compile(r"^x_[a-z][a-z0-9_]{0,62}$")
_SQL_TYPE = {"TEXT", "INTEGER"}

Constraint = Callable[[str, str, Mapping[str, Any]], None]


class LedgerError(ValueError):
    """The ledger refused a call."""


class Conflict(LedgerError):
    """An immutable record already exists with a different body."""


class ConstraintRejected(LedgerError):
    """A consumer constraint rejected a write."""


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


class Ledger:
    """One SQLite file. Instances inside it do not read each other."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._depth = 0
        self._tx_revision: dict[str, int] = {}
        self._constraints: list[Constraint] = []
        self._create_schema()

    def close(self) -> None:
        self._conn.close()

    def register_constraint(self, constraint: Constraint) -> None:
        if not callable(constraint):
            raise LedgerError("constraint must be callable")
        self._constraints.append(constraint)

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
            f"SELECT * FROM assertions WHERE {where} ORDER BY assertion_id",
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
        parts: list[str] = []
        params: list[Any] = []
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
            parts.append(f"SELECT subject_id FROM assertions WHERE {clause}")
            params.extend(local)
        intersect = " INTERSECT ".join(parts)
        count_sql = f"SELECT COUNT(*) AS n FROM ({intersect})"
        select_sql = f"SELECT subject_id FROM ({intersect}) ORDER BY subject_id"
        return self._page(count_sql, params, select_sql, params, limit, offset, lambda row: {"subject_id": row["subject_id"]})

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
            f"SELECT * FROM ({union}) ORDER BY assertion_id",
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
        except Exception:
            if self._depth == 1:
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
            CREATE INDEX IF NOT EXISTS idx_assert_object
                ON assertions(instance_id, object_id, predicate, status);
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
