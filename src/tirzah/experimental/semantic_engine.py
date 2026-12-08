"""Local semantic primitives for the bounded, noncanonical Tirzah experiment."""

from __future__ import annotations

import hashlib
import re
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

from .semantic_store import Bounds, Conflict, Store

MAX_TEXT_BYTES = 64 * 1024
MAX_REFERENCES = 32
MAX_CLOSURE = 128
MAX_EDITS = 32
KINDS = {"source", "entity", "assertion", "contract", "mapping"}
TOKEN = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}")


class Unavailable(ValueError):
    """An identity is absent or outside the caller's scope."""


class Denied(ValueError):
    """The principal lacks the required local grant."""


class ContractViolation(ValueError):
    """The requested structure does not meet its declared contract."""


def _token(token: str) -> None:
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        raise ValueError("Expected a bounded identity or type token.")


@dataclass(frozen=True, slots=True)
class Ref:
    kind: str
    key: str
    revision: int

    def __post_init__(self):
        _token(self.key)
        if self.kind not in KINDS or type(self.revision) is not int or self.revision < 1:
            raise ValueError("Invalid revision reference.")

    def data(self) -> list:
        return [self.kind, self.key, self.revision]


@dataclass(frozen=True, slots=True)
class Span:
    source: Ref
    start: int
    end: int

    def __post_init__(self):
        if (
            self.source.kind != "source"
            or type(self.start) is not int
            or type(self.end) is not int
            or not 0 <= self.start < self.end
        ):
            raise ValueError("Expected a nonempty span in an exact source revision.")


@dataclass(frozen=True, slots=True)
class Rule:
    relation: str
    subject_type: str
    object_type: str
    requires_grounds: bool = True

    def __post_init__(self):
        for value in (self.relation, self.subject_type, self.object_type):
            _token(value)
        if type(self.requires_grounds) is not bool:
            raise ValueError("requires_grounds must be Boolean.")


def _count(values: tuple | list) -> None:
    if len(values) > MAX_REFERENCES:
        raise Bounds("Reference or rule count exceeds the experimental limit.")


def _text(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected a nonempty text value.")
    if len(value.encode("utf-8")) > MAX_TEXT_BYTES:
        raise Bounds("Text exceeds the experimental limit.")
    return value


def _endpoint_type(ref: Ref, records: dict[Ref, dict]) -> str:
    if ref.kind == "entity":
        return records[ref]["type"]
    if ref.kind == "assertion":
        return "assertion"
    raise ContractViolation("Relation endpoints must be entities or assertions.")


def _check_rule(assertion: dict, contract: dict, records: dict[Ref, dict]) -> None:
    rule = contract["rules"].get(assertion["relation"])
    if (
        rule is None
        or rule["subject_type"] != _endpoint_type(Ref(*assertion["subject"]), records)
        or rule["object_type"] != _endpoint_type(Ref(*assertion["object"]), records)
    ):
        raise ContractViolation("The relation or endpoint types do not match the selected contract.")
    if rule["requires_grounds"] and not assertion["ground_groups"]:
        raise ContractViolation("The selected contract requires explicit grounds.")


def _selection_at(selections, cutoff: int) -> dict | None:
    return next((selection for selection in reversed(selections) if selection["at_revision"] <= cutoff), None)


class _Snapshot:
    def __init__(self, state: dict, principal: str, administrator: str):
        _token(principal)
        self.state = state
        self.principal = principal
        self.administrator = administrator

    def allowed(self, scope: str, permission: str) -> bool:
        permissions = self.state["grants"].get(self.principal, {}).get(scope, ())
        return (self.principal == self.administrator and permission != "export") or permission in permissions

    def demand(self, scope: str, permission: str) -> None:
        _token(scope)
        if not self.allowed(scope, permission):
            raise Denied("The requested operation is outside the local grant.")

    def _entry(self, ref: Ref) -> dict:
        versions = self.state["entries"].get(ref.kind, {}).get(ref.key, ())
        if ref.revision > len(versions):
            raise Unavailable("Requested material is unavailable.")
        return versions[ref.revision - 1]

    @staticmethod
    def _dependencies(ref: Ref, entry: dict) -> list[Ref]:
        if ref.kind == "assertion":
            return [
                Ref(*entry["contract"]),
                Ref(*entry["subject"]),
                Ref(*entry["object"]),
                *(Ref(*ground["ref"]) for group in entry["ground_groups"] for ground in group),
            ]
        if ref.kind == "mapping":
            return [Ref(*item) for item in entry["assertions"]]
        return []

    def closure(self, ref: Ref, *, portable: bool = False) -> dict[Ref, dict]:
        pending = [ref]
        found: dict[Ref, dict] = {}
        while pending:
            item = pending.pop()
            if item in found:
                continue
            record = self._entry(item)
            if not self.allowed(record["scope"], "read"):
                raise Unavailable("Requested material is unavailable.")
            if portable and (not record["portable"] or not self.allowed(record["scope"], "export")):
                raise Unavailable("Requested material is unavailable.")
            if len(found) == MAX_CLOSURE:
                raise Bounds("Transitive reference limit exceeded.")
            found[item] = record
            pending.extend(self._dependencies(item, record))
        return found

    def mapping_header(self, ref: Ref, *, portable: bool = False) -> dict:
        if ref.kind != "mapping":
            raise ValueError("Expected a mapping revision.")
        header = self._entry(ref)
        if not self.allowed(header["scope"], "read"):
            raise Unavailable("Requested material is unavailable.")
        if portable and (not header["portable"] or not self.allowed(header["scope"], "export")):
            raise Unavailable("Requested material is unavailable.")
        return header


class Transaction(_Snapshot):
    """Write into a private snapshot. The engine publishes only a complete transaction."""

    def __init__(self, state: dict, principal: str, administrator: str, recorded_at: str):
        super().__init__(state, principal, administrator)
        self.recorded_at = recorded_at
        self.edits = 0

    def _edited(self) -> None:
        if self.edits >= MAX_EDITS:
            raise Bounds("Transaction operation limit exceeded.")
        self.edits += 1

    def _append(self, kind: str, key: str, scope: str, payload: dict, *, prior: Ref | None, portable: bool) -> Ref:
        _token(key)
        if type(portable) is not bool:
            raise ValueError("Portable selection must be explicit.")
        versions = self.state["entries"].get(kind, {}).get(key, ())
        if versions:
            current = Ref(kind, key, len(versions))
            if kind == "mapping":
                self._check_mapping_for_write(scope, current)
            elif self.closure(current)[current]["scope"] != scope:
                raise Unavailable("Requested material is unavailable.")
            if current != prior:
                raise Conflict("The expected item revision does not match the current revision.")
        elif prior is not None:
            raise Unavailable("Requested material is unavailable.")
        ref = Ref(kind, key, len(versions) + 1)
        self._edited()
        bucket = self.state["entries"].setdefault(kind, {}).setdefault(key, [])
        bucket.append(
            {
                **payload,
                "ref": ref.data(),
                "scope": scope,
                "portable": portable,
                "recorded_at": self.recorded_at,
                "recorded_by": self.principal,
            }
        )
        return ref

    def grant(self, principal: str, scope: str, permissions: set[str]) -> None:
        if self.principal != self.administrator:
            raise Denied("Only the configured local administrator manages grants.")
        _token(principal)
        _token(scope)
        if permissions - {"read", "write", "configure", "export"} or (permissions and "read" not in permissions):
            raise ValueError("Local grants must use explicit permissions with read access.")
        self._edited()
        self.state["grants"].setdefault(principal, {})[scope] = sorted(permissions)

    def source(self, key: str, scope: str, text: str, *, prior: Ref | None = None, portable: bool = False) -> Ref:
        self.demand(scope, "write")
        return self._append(
            "source",
            key,
            scope,
            {
                "text": _text(text),
                "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            },
            prior=prior,
            portable=portable,
        )

    def entity(self, key: str, scope: str, entity_type: str, *, portable: bool = False) -> Ref:
        self.demand(scope, "write")
        _token(entity_type)
        return self._append("entity", key, scope, {"type": entity_type}, prior=None, portable=portable)

    def contract(
        self, key: str, scope: str, rules: tuple[Rule, ...], *, prior: Ref | None = None, portable: bool = False
    ) -> Ref:
        self.demand(scope, "configure")
        _count(rules)
        by_relation = {rule.relation: asdict(rule) for rule in rules}
        if len(by_relation) != len(rules) or not rules:
            raise ContractViolation("A contract needs distinct declared relations.")
        return self._append("contract", key, scope, {"rules": by_relation}, prior=prior, portable=portable)

    def adopt_contract(self, scope: str, ref: Ref) -> None:
        self.demand(scope, "configure")
        contract = self.closure(ref)[ref]
        if ref.kind != "contract" or contract["scope"] != scope:
            raise ContractViolation("Adopt a contract revision for the same scope.")
        # Check all stored assertions in this scope before making the rules active.
        # Historic views retain the contract used on their exact revisions.
        for key, versions in self.state["entries"].get("assertion", {}).items():
            latest = versions[-1]
            if latest["scope"] != scope or latest["status"] == "retired":
                continue
            existing = Ref("assertion", key, len(versions))
            closure = self.closure(existing)
            _check_rule(closure[existing], contract, closure)
        self._edited()
        self.state["contracts"].setdefault(scope, []).append(ref.data())

    def assertion(
        self,
        key: str,
        scope: str,
        relation: str,
        subject: Ref,
        object_: Ref,
        grounds: tuple[tuple[Ref | Span, ...], ...],
        *,
        prior: Ref | None = None,
        portable: bool = False,
    ) -> Ref:
        self.demand(scope, "write")
        _token(relation)
        contract_history = self.state["contracts"].get(scope)
        if not contract_history:
            raise ContractViolation("Adopt an applicable contract before asserting a relation.")
        contract_ref = Ref(*contract_history[-1])
        contract = self.closure(contract_ref)[contract_ref]
        records = self.closure(subject) | self.closure(object_)
        _count(grounds)
        if sum(len(group) for group in grounds) > MAX_REFERENCES:
            raise Bounds("Ground reference count exceeds the experimental limit.")
        groups = []
        for group in grounds:
            if not group or len(set(group)) != len(group):
                raise ContractViolation("Ground groups must be nonempty and contain distinct references.")
            items = []
            for ground in group:
                if isinstance(ground, Span):
                    source = self.closure(ground.source)[ground.source]
                    if ground.end > len(source["text"]):
                        raise ContractViolation("An evidence span is outside its exact revision.")
                    items.append({"ref": ground.source.data(), "span": [ground.start, ground.end]})
                elif isinstance(ground, Ref) and ground.kind == "assertion":
                    self.closure(ground)
                    items.append({"ref": ground.data()})
                else:
                    raise ContractViolation("Grounds require an evidence span or an assertion revision.")
            groups.append(items)
        payload = {
            "contract": contract_ref.data(),
            "relation": relation,
            "subject": subject.data(),
            "object": object_.data(),
            "ground_groups": groups,
            "status": "active",
        }
        _check_rule(payload, contract, records)
        # Check the bound across the full dependency graph before recording it.
        dependencies = {
            ref for dep in self._dependencies(Ref("assertion", key, 1), payload) for ref in self.closure(dep)
        }
        if len(dependencies) >= MAX_CLOSURE:
            raise Bounds("Transitive reference limit exceeded.")
        return self._append("assertion", key, scope, payload, prior=prior, portable=portable)

    def retire_assertion(self, ref: Ref) -> Ref:
        if ref.kind != "assertion":
            raise ValueError("Expected an assertion revision.")
        existing = self.closure(ref)[ref]
        self.demand(existing["scope"], "write")
        if existing["status"] == "retired":
            raise ContractViolation("The assertion is already retired.")
        payload = {key: existing[key] for key in ("contract", "relation", "subject", "object", "ground_groups")}
        return self._append(
            "assertion",
            ref.key,
            existing["scope"],
            payload | {"status": "retired"},
            prior=ref,
            portable=existing["portable"],
        )

    def mapping(
        self, key: str, scope: str, assertions: tuple[Ref, ...], *, prior: Ref | None = None, portable: bool = False
    ) -> Ref:
        self.demand(scope, "write")
        _count(assertions)
        if len(set(assertions)) != len(assertions) or any(ref.kind != "assertion" for ref in assertions):
            raise ContractViolation("Mappings select distinct exact assertion revisions.")
        for ref in assertions:
            if self.closure(ref)[ref]["status"] == "retired":
                raise ContractViolation("A mapping can select an earlier active revision of a retired assertion.")
        return self._append(
            "mapping", key, scope, {"assertions": [ref.data() for ref in assertions]}, prior=prior, portable=portable
        )

    def _check_mapping_for_write(self, scope: str, ref: Ref) -> None:
        header = self.mapping_header(ref)
        if header["scope"] != scope:
            raise Unavailable("Requested material is unavailable.")
        # Apply the closure limit to each root, as when creating a mapping.
        for item in header["assertions"]:
            self.closure(Ref(*item))

    def select(self, scope: str, ref: Ref) -> None:
        self.demand(scope, "write")
        self._check_mapping_for_write(scope, ref)
        self._edited()
        self.state["selections"].setdefault(scope, []).append(
            {
                "mapping": ref.data(),
                "at_revision": self.state["revision"] + 1,
                "recorded_at": self.recorded_at,
            }
        )


class SemanticEngine:
    """Storage-independent scoped operations. The local principal is host-supplied."""

    def __init__(self, store: Store, administrator: str, *, clock=None):
        _token(administrator)
        self.store = store
        self.administrator = administrator
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def _state(self) -> dict:
        state = self.store.load()
        configured = state["administrator"]
        if configured is not None and configured != self.administrator:
            raise Denied("The configured administrator differs from the store authority.")
        return state

    def _snapshot(self, principal: str) -> _Snapshot:
        return _Snapshot(self._state(), principal, self.administrator)

    def revision(self, principal: str, scope: str) -> int:
        snapshot = self._snapshot(principal)
        if not (snapshot.allowed(scope, "write") or snapshot.allowed(scope, "configure")):
            raise Denied("A local write or configuration grant is required.")
        return snapshot.state["revision"]

    @contextmanager
    def edit(self, principal: str, expected: int):
        state = self._state()
        if principal != self.administrator and not any(
            {"write", "configure"}.intersection(permissions)
            for permissions in state["grants"].get(principal, {}).values()
        ):
            raise Denied("A local write or configuration grant is required.")
        if type(expected) is not int or state["revision"] != expected:
            raise Conflict("The store revision changed.")
        transaction = Transaction(
            state, principal, self.administrator, self.clock().astimezone(timezone.utc).isoformat()
        )
        yield transaction
        if transaction.edits:
            state["administrator"] = self.administrator
            state["revision"] += 1
            self.store.commit(expected, state)

    def read(self, principal: str, ref: Ref) -> dict:
        if ref.kind == "mapping":
            # Return scoped views for mappings, never a mixed list of raw reference IDs.
            return self.read_mapping(principal, ref)
        return self._snapshot(principal).closure(ref)[ref]

    def latest(self, principal: str, scope: str, kind: str, key: str) -> Ref:
        """Find an exact visible latest reference in the requested scope."""
        snapshot = self._snapshot(principal)
        _token(scope)
        _token(key)
        versions = self._discoverable(snapshot, scope, kind).get(key, ())
        if versions and versions[-1]["scope"] == scope:
            ref = Ref(*versions[-1]["ref"])
            snapshot.closure(ref)
            return ref
        raise Unavailable("Requested material is unavailable.")

    def list_latest(
        self, principal: str, scope: str, kind: str, *, limit: int = MAX_REFERENCES
    ) -> tuple[Ref, ...]:
        """List a bounded prefix of the scoped, visible current reference keys."""
        if type(limit) is not int or not 1 <= limit <= MAX_REFERENCES:
            raise Bounds("Discovery limit exceeds the experimental bounds.")
        _token(scope)
        snapshot = self._snapshot(principal)
        versions_by_key = self._discoverable(snapshot, scope, kind)
        visible = []
        for key in sorted(versions_by_key):
            entry = versions_by_key[key][-1]
            if entry["scope"] != scope:
                continue
            ref = Ref(*entry["ref"])
            try:
                snapshot.closure(ref)
            except Unavailable:
                continue
            visible.append(ref)
            if len(visible) == limit:
                break
        return tuple(visible)

    @staticmethod
    def _discoverable(snapshot: _Snapshot, scope: str, kind: str) -> dict:
        if kind not in {"source", "entity", "contract", "assertion"}:
            raise ValueError("Discovery expects source, entity, contract or assertion.")
        if not snapshot.allowed(scope, "read"):
            return {}
        return snapshot.state["entries"].get(kind, {})

    def read_span(self, principal: str, span: Span) -> dict:
        record = self._snapshot(principal).closure(span.source)[span.source]
        if span.end > len(record["text"]):
            raise Unavailable("Requested material is unavailable.")
        return {
            "source": span.source.data(),
            "sha256": record["sha256"],
            "start": span.start,
            "end": span.end,
            "text": record["text"][span.start : span.end],
        }

    @staticmethod
    def _mapping_view(snapshot: _Snapshot, ref: Ref, limit: int, *, portable: bool = False) -> dict:
        if type(limit) is not int or not 1 <= limit <= MAX_REFERENCES:
            raise Bounds("Mapping read limit exceeds the experimental bounds.")
        header = snapshot.mapping_header(ref, portable=portable)
        visible = []
        records = {}
        for item in header["assertions"]:
            assertion = Ref(*item)
            try:
                closure = snapshot.closure(assertion, portable=portable)
            except Unavailable:
                continue
            if len(visible) >= limit or len(records.keys() | closure.keys()) > MAX_CLOSURE:
                return {
                    "status": "partial",
                    "mapping": ref.data(),
                    "assertions": visible,
                    "records": list(records.values()),
                }
            visible.append(item)
            for dependency, entry in closure.items():
                records[dependency] = _portable_record(dependency.kind, entry) if portable else entry
        return {"status": "complete", "mapping": ref.data(), "assertions": visible, "records": list(records.values())}

    def read_mapping(self, principal: str, ref: Ref, *, limit: int = MAX_REFERENCES) -> dict:
        return self._mapping_view(self._snapshot(principal), ref, limit)

    def active(
        self, principal: str, scope: str, *, at_revision: int | None = None, limit: int = MAX_REFERENCES
    ) -> dict:
        snapshot = self._snapshot(principal)
        snapshot.demand(scope, "read")
        if at_revision is not None and (
            type(at_revision) is not int or not 0 <= at_revision <= snapshot.state["revision"]
        ):
            raise Unavailable("Requested material is unavailable.")
        cutoff = snapshot.state["revision"] if at_revision is None else at_revision
        selected = _selection_at(snapshot.state["selections"].get(scope, ()), cutoff)
        if selected is None:
            raise Unavailable("Requested material is unavailable.")
        return self._mapping_view(snapshot, Ref(*selected["mapping"]), limit)

    def export_mapping(self, principal: str, ref: Ref) -> dict:
        """Select explicitly portable records, with all grounds in the export grant."""
        return self._mapping_view(self._snapshot(principal), ref, MAX_REFERENCES, portable=True)


def _portable_record(kind: str, entry: dict) -> dict:
    fields = {
        "source": ("sha256",),
        "entity": ("type",),
        "contract": ("rules",),
        "assertion": ("contract", "relation", "subject", "object", "ground_groups", "status"),
    }
    return {field: entry[field] for field in ("ref", *fields[kind])}
