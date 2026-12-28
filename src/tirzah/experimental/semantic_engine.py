"""Local semantic primitives for the bounded, noncanonical Tirzah experiment."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import defaultdict, deque
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone

from . import semantic_relationships as relationships
from .semantic_store import Bounds, Conflict, Store

MAX_TEXT_BYTES = 64 * 1024
MAX_REFERENCES = 32
MAX_CLOSURE = 128
MAX_EDITS = 32
MAX_ATTRIBUTES = 32
MAX_ATTRIBUTE_TEXT = 4 * 1024
MAX_WORK_BYTES = 16 * 1024
KINDS = {"source", "entity", "assertion", "contract", "mapping", "work", "relationship"}
PERMISSIONS = {"read", "write", "configure", "export", "attest"}
ATTRIBUTE_TYPES = {"string", "integer", "number", "boolean"}
WORK_STATES = {"pending", "claimed", "done", "failed"}
DISCOVERABLE = {"source", "entity", "contract", "assertion", "work", "relationship"}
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
    """A declared relation. Endpoint scopes are explicit cross-model references.

    ``subject_scope``/``object_scope`` are only accepted by contracts that declare
    their types (strict contracts). ``None`` means the asserting scope itself.
    """

    relation: str
    subject_type: str
    object_type: str
    requires_grounds: bool = True
    subject_scope: str | None = None
    object_scope: str | None = None

    def __post_init__(self):
        for value in (self.relation, self.subject_type, self.object_type):
            _token(value)
        for value in (self.subject_scope, self.object_scope):
            if value is not None:
                _token(value)
        if type(self.requires_grounds) is not bool:
            raise ValueError("requires_grounds must be Boolean.")

    def data(self) -> dict:
        # Unqualified rules keep the v1 record shape.
        record = {
            "relation": self.relation,
            "subject_type": self.subject_type,
            "object_type": self.object_type,
            "requires_grounds": self.requires_grounds,
        }
        if self.subject_scope is not None:
            record["subject_scope"] = self.subject_scope
        if self.object_scope is not None:
            record["object_scope"] = self.object_scope
        return record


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


def _strict(contract: dict) -> bool:
    return "types" in contract


def _check_rule(assertion: dict, contract: dict, records: dict[Ref, dict], scope: str, lookup=None) -> None:
    """Check an assertion against a contract revision.

    Legacy contracts (no declared types) keep v1 matching by type token. Strict
    contracts also require each endpoint to live in its declared scope; an
    endpoint outside the asserting scope must be in a declared, exactly pinned
    reference whose contract declares that type. Declaring a reference grants
    no read access: the writer's own grants still govern the closure.
    """
    rule = contract["rules"].get(assertion["relation"])
    if (
        rule is None
        or rule["subject_type"] != _endpoint_type(Ref(*assertion["subject"]), records)
        or rule["object_type"] != _endpoint_type(Ref(*assertion["object"]), records)
    ):
        raise ContractViolation("The relation or endpoint types do not match the selected contract.")
    if rule["requires_grounds"] and not assertion["ground_groups"]:
        raise ContractViolation("The selected contract requires explicit grounds.")
    if not _strict(contract):
        return
    for side in ("subject", "object"):
        endpoint = Ref(*assertion[side])
        declared = rule.get(f"{side}_scope") or scope
        actual = records[endpoint]["scope"]
        if actual != declared:
            raise ContractViolation("An endpoint is outside the scope its rule declares.")
        if endpoint.kind != "entity":
            continue
        endpoint_type = records[endpoint]["type"]
        if declared == scope:
            if endpoint_type not in contract["types"]:
                raise ContractViolation("The endpoint type is not declared by the contract.")
            continue
        pinned = contract.get("references", {}).get(declared)
        if pinned is None or lookup is None:
            raise ContractViolation("The endpoint scope is not a declared reference of the contract.")
        referenced = lookup(Ref(*pinned))
        if not _strict(referenced) or endpoint_type not in referenced["types"]:
            raise ContractViolation("The referenced contract revision does not declare the endpoint type.")


def _type_specs(types: dict) -> dict:
    if not isinstance(types, dict) or not types:
        raise ContractViolation("Declared types must be a nonempty mapping.")
    _count(list(types))
    specs = {}
    for name, spec in types.items():
        _token(name)
        attributes = (spec or {}).get("attributes", {})
        if not isinstance(attributes, dict) or set(spec or {}) - {"attributes"}:
            raise ContractViolation("A type declares only its attributes.")
        if len(attributes) > MAX_ATTRIBUTES:
            raise Bounds("Attribute count exceeds the experimental limit.")
        declared = {}
        for attribute, rule in attributes.items():
            _token(attribute)
            if (
                not isinstance(rule, dict)
                or rule.get("type") not in ATTRIBUTE_TYPES
                or type(rule.get("required", False)) is not bool
                or set(rule) - {"type", "required"}
            ):
                raise ContractViolation("Attributes declare a supported type and optional required flag.")
            declared[attribute] = {"type": rule["type"], "required": rule.get("required", False)}
        specs[name] = {"attributes": declared}
    return specs


def _check_value(kind: str, value) -> None:
    valid = (
        (kind == "string" and isinstance(value, str) and len(value.encode("utf-8")) <= MAX_ATTRIBUTE_TEXT)
        or (kind == "integer" and type(value) is int)
        or (kind == "number" and type(value) in (int, float) and math.isfinite(value))
        or (kind == "boolean" and type(value) is bool)
    )
    if not valid:
        raise ContractViolation("An attribute value does not match its declared type.")


def _check_entity(entity: dict, contract: dict | None) -> None:
    """Attributes are only accepted under a strict contract that declares them."""
    attributes = entity.get("attributes")
    if contract is None or not _strict(contract):
        if attributes:
            raise ContractViolation("Attributes need an adopted contract that declares the type's schema.")
        return
    spec = contract["types"].get(entity["type"])
    if spec is None:
        raise ContractViolation("The entity type is not declared by the adopted contract.")
    attributes = attributes or {}
    declared = spec["attributes"]
    if set(attributes) - set(declared):
        raise ContractViolation("An attribute is not declared for this type.")
    for name, rule in declared.items():
        if name in attributes:
            _check_value(rule["type"], attributes[name])
        elif rule["required"]:
            raise ContractViolation("A required attribute is missing.")


def _bounded_json(value: dict, what: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"The {what} must be a JSON object.")
    try:
        encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise ValueError(f"The {what} must be plain JSON.") from error
    if len(encoded.encode("utf-8")) > MAX_WORK_BYTES:
        raise Bounds(f"The {what} exceeds the experimental limit.")
    return json.loads(encoded)


def _selection_at(selections, cutoff: int) -> dict | None:
    # Selections are appended with increasing store revisions; bisect touches O(log n) entries.
    low, high = 0, len(selections)
    while low < high:
        middle = (low + high) // 2
        if selections[middle]["at_revision"] <= cutoff:
            low = middle + 1
        else:
            high = middle
    return selections[low - 1] if low else None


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
        if ref.kind == "relationship":
            return [Ref(*entry["subject"]), Ref(*entry["object"]), *(
                Ref(*item) for account in entry["accounts"]
                for item in (*account["uses"], *(ground["ref"] for ground in account["grounds"])))]
        if ref.kind == "work" and entry.get("trigger"):
            return [Ref(*entry["trigger"])]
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

    def is_current(self, ref: Ref, record: dict) -> bool:
        versions = self.state["entries"].get(ref.kind, {}).get(ref.key, ())
        return len(versions) == ref.revision and record.get("status") != "retired"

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
        if permissions - PERMISSIONS or (permissions and "read" not in permissions):
            raise ValueError("Local grants must use explicit permissions with read access.")
        self._edited()
        self.state["grants"].setdefault(principal, {})[scope] = sorted(permissions)

    def source(
        self,
        key: str,
        scope: str,
        text: str,
        *,
        prior: Ref | None = None,
        portable: bool = False,
        speaker: str | None = None,
    ) -> Ref:
        """Record a source revision. ``speaker`` is host-attested and needs an ``attest`` grant."""
        self.demand(scope, "write")
        payload = {
            "text": _text(text),
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        }
        if speaker is not None:
            _token(speaker)
            self.demand(scope, "attest")
            # Distinct from recorded_by: who said it, as attested by the recording principal.
            payload["attestation"] = {"speaker": speaker, "attested_by": self.principal}
        return self._append("source", key, scope, payload, prior=prior, portable=portable)

    def _adopted(self, scope: str) -> dict | None:
        history = self.state["contracts"].get(scope)
        if not history:
            return None
        ref = Ref(*history[-1])
        return self.closure(ref)[ref]

    def adopted_contract(self, scope: str) -> dict | None:
        """Return the adopted contract from this authorised transaction snapshot."""
        self.demand(scope, "read")
        return deepcopy(self._adopted(scope))

    def entity(
        self,
        key: str,
        scope: str,
        entity_type: str,
        *,
        attributes: dict | None = None,
        prior: Ref | None = None,
        portable: bool = False,
    ) -> Ref:
        """Record an entity revision. Attributes are checked against the adopted strict contract."""
        self.demand(scope, "write")
        _token(entity_type)
        payload = {"type": entity_type}
        if attributes is not None:
            if not isinstance(attributes, dict):
                raise ValueError("Attributes must be a mapping.")
            payload["attributes"] = dict(attributes)
        if prior is not None:
            if prior.kind != "entity" or self.closure(prior)[prior]["type"] != entity_type:
                raise ContractViolation("An entity revision keeps its identity's type.")
        _check_entity(payload, self._adopted(scope))
        return self._append("entity", key, scope, payload, prior=prior, portable=portable)

    def contract(
        self,
        key: str,
        scope: str,
        rules: tuple[Rule, ...],
        *,
        prior: Ref | None = None,
        portable: bool = False,
        types: dict | None = None,
        references: dict[str, Ref] | None = None,
    ) -> Ref:
        """Record a contract revision. Declaring ``types`` makes it strict (scope-checked endpoints)."""
        self.demand(scope, "configure")
        _count(rules)
        by_relation = {rule.relation: rule.data() for rule in rules}
        if len(by_relation) != len(rules) or not rules:
            raise ContractViolation("A contract needs distinct declared relations.")
        payload = {"rules": by_relation}
        qualified = any(rule.subject_scope or rule.object_scope for rule in rules)
        if types is None:
            if qualified or references:
                raise ContractViolation("Scoped endpoints and references need declared types.")
            return self._append("contract", key, scope, payload, prior=prior, portable=portable)
        payload["types"] = _type_specs(types)
        pinned = {}
        for name, ref in (references or {}).items():
            _token(name)
            if name == scope or not isinstance(ref, Ref) or ref.kind != "contract":
                raise ContractViolation("A reference pins an exact contract revision of another scope.")
            referenced = self.closure(ref)[ref]
            if referenced["scope"] != name:
                raise ContractViolation("A reference pins a contract of the named scope.")
            pinned[name] = ref.data()
        _count(list(pinned))
        for rule in rules:
            for side in ("subject", "object"):
                declared = getattr(rule, f"{side}_scope")
                if declared is not None and declared != scope and declared not in pinned:
                    raise ContractViolation("A rule names a scope the contract does not reference.")
        if pinned:
            payload["references"] = pinned
        return self._append("contract", key, scope, payload, prior=prior, portable=portable)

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
            _check_rule(closure[existing], contract, closure, scope, self._lookup)
        for key, versions in self.state["entries"].get("entity", {}).items():
            if versions[-1]["scope"] == scope:
                _check_entity(versions[-1], contract)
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
        _check_rule(payload, contract, records, scope, self._lookup)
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

    # --- Relationships with an identity and meaning of their own ----------------

    def _account(self, *, label, meaning, context, perspective, standing, carries, uses, grounds) -> dict:
        _token(standing)
        if standing == "withdrawn":
            raise ValueError("Use withdraw_account, which keeps what was said.")
        if carries not in relationships.CARRIES:
            raise ValueError("carries must be one of: " + ", ".join(relationships.CARRIES))
        if len(uses) + len(grounds) > MAX_REFERENCES:
            raise Bounds("Reference count exceeds the experimental limit.")
        shown = []
        for ground in grounds:
            if isinstance(ground, Span):
                if ground.end > len(self.closure(ground.source)[ground.source]["text"]):
                    raise ContractViolation("An evidence span is outside its exact revision.")
                shown.append({"ref": ground.source.data(), "span": [ground.start, ground.end]})
            else:
                shown.append({"ref": self._joinable(ground).data()})
        return {
            "context": relationships.words(context, "context", optional=True),
            "perspective": relationships.words(perspective, "perspective", optional=True),
            "label": relationships.words(label, "label"), "meaning": relationships.words(meaning, "meaning"),
            "standing": standing, "carries": carries,
            "uses": [self._joinable(ref).data() for ref in uses], "grounds": shown,
        }

    def _joinable(self, ref) -> Ref:
        if not isinstance(ref, Ref) or ref.kind not in relationships.ENDPOINTS:
            raise ContractViolation("A relationship joins and cites sources, entities, assertions and relationships.")
        self.closure(ref)
        return ref

    def relationship(
        self, key: str, scope: str, subject: Ref, object_: Ref, *, label: str, meaning: str, because: str,
        context: str | None = None, perspective: str | None = None, standing: str = "stated",
        carries: str = "neither", uses: tuple[Ref, ...] = (), grounds: tuple[Ref | Span, ...] = (),
        prior: Ref | None = None, portable: bool = False,
    ) -> Ref:
        """Record a relationship, or what it means in one context or to one party.

        ``label`` is short and ``meaning`` says it in full. With ``prior``, the account for the same context and
        perspective is replaced, or a further one is added, and all others stay as they were. The ends keep their
        identity for good, though a later revision may look at later revisions of them.
        """
        self.demand(scope, "write")
        self._joinable(subject), self._joinable(object_)
        account = self._account(label=label, meaning=meaning, context=context, perspective=perspective, standing=standing,
                                carries=carries, uses=tuple(uses), grounds=tuple(grounds))
        because, accounts = relationships.words(because, "because"), []
        if prior is not None:
            held = self._relationship(prior)
            if [subject.kind, subject.key, object_.kind, object_.key] != [*held["subject"][:2], *held["object"][:2]]:
                raise ContractViolation("A relationship keeps its ends. Another pair of things is another relationship.")
            accounts = [dict(row) for row in held["accounts"]]
        at = relationships.place(accounts, account["context"], account["perspective"])
        change = {"because": because, "did": "added" if at is None else "revised", "context": account["context"],
                  "perspective": account["perspective"]}
        if at is None:
            if len(accounts) == relationships.MAX_ACCOUNTS:
                raise Bounds("A relationship can have at most 16 accounts.")
            accounts.append(account)
        else:
            accounts[at] = account
        return self._keep_relationship(key, scope, subject, object_, accounts, change, "active", prior, portable)

    def withdraw_account(
        self, ref: Ref, *, because: str, context: str | None = None, perspective: str | None = None
    ) -> Ref:
        """Say that one account no longer holds. The words stay, and every other account is untouched."""
        held = self._relationship(ref)
        accounts = [dict(row) for row in held["accounts"]]
        at = relationships.place(accounts, context, perspective)
        if at is None or accounts[at]["standing"] == "withdrawn":
            raise ContractViolation("There is no such account that still holds.")
        accounts[at]["standing"] = "withdrawn"
        change = {"because": relationships.words(because, "because"), "did": "withdrew", "context": context, "perspective": perspective}
        return self._keep_relationship(ref.key, held["scope"], Ref(*held["subject"]), Ref(*held["object"]), accounts, change,
                                       "active", ref, held["portable"])

    def retire_relationship(self, ref: Ref, *, because: str) -> Ref:
        """Say that nothing joins these two things in this way any more. Its accounts stay, as history."""
        held = self._relationship(ref)
        change = {"because": relationships.words(because, "because"), "did": "retired", "context": None, "perspective": None}
        return self._keep_relationship(ref.key, held["scope"], Ref(*held["subject"]), Ref(*held["object"]), held["accounts"], change,
                                       "retired", ref, held["portable"])

    def _relationship(self, ref: Ref) -> dict:
        if not isinstance(ref, Ref) or ref.kind != "relationship":
            raise ValueError("Expected a relationship revision.")
        held = self.closure(ref)[ref]
        self.demand(held["scope"], "write")
        return held

    def _keep_relationship(self, key, scope, subject, object_, accounts, change, status, prior, portable) -> Ref:
        payload = {"subject": subject.data(), "object": object_.data(), "accounts": accounts, "change": change, "status": status}
        if prior is not None and prior.key != key:
            raise Conflict("The expected item revision does not match the current revision.")
        if ("relationship", key) in {(ref.kind, ref.key) for ref in self._dependencies(Ref("relationship", key, 1), payload)}:
            raise ContractViolation("A relationship cannot be about itself.")
        reached = {ref for dep in self._dependencies(Ref("relationship", key, 1), payload) for ref in self.closure(dep)}
        if len(reached) >= MAX_CLOSURE:
            raise Bounds("Transitive reference limit exceeded.")
        return self._append("relationship", key, scope, payload, prior=prior, portable=portable)

    def _lookup(self, ref: Ref) -> dict:
        return self.closure(ref)[ref]

    # --- Durable work records -------------------------------------------------
    # Generic pending/claimed/result records. Tirzah owns persistence, revision
    # checks and authority rechecks only: no scheduler, priority or cognitive
    # policy. Every transition is a new revision written by compare-and-set
    # against the exact prior revision, inside the caller's atomic transaction.

    def work(self, key: str, scope: str, payload: dict, *, trigger: Ref | None = None) -> Ref:
        """Record pending work. Receiving the same item again returns its current revision."""
        self.demand(scope, "write")
        body = _bounded_json(payload, "work payload")
        if trigger is not None:
            self.closure(trigger)
        versions = self.state["entries"].get("work", {}).get(key, ())
        if versions:
            current = Ref("work", key, len(versions))
            existing = self.closure(current)[current]
            if existing["scope"] != scope:
                raise Unavailable("Requested material is unavailable.")
            if versions[0]["payload"] == body and versions[0]["trigger"] == (trigger.data() if trigger else None):
                return current
            raise Conflict("A different work item already uses this key.")
        return self._append(
            "work",
            key,
            scope,
            {
                "status": "pending",
                "payload": body,
                "trigger": trigger.data() if trigger else None,
                "attempt": 0,
                "claimed_by": None,
                "result": None,
                "reason": None,
            },
            prior=None,
            portable=False,
        )

    def _work_transition(self, ref: Ref, allowed_from: set[str], **changes) -> Ref:
        if ref.kind != "work":
            raise ValueError("Expected a work revision.")
        current = self.closure(ref)[ref]
        self.demand(current["scope"], "write")
        if current["status"] not in allowed_from:
            raise Conflict("The work item is not in a state that allows this transition.")
        record = {
            name: current[name]
            for name in ("status", "payload", "trigger", "attempt", "claimed_by", "result", "reason")
        }
        record.update(changes)
        return self._append("work", ref.key, current["scope"], record, prior=ref, portable=False)

    def claim(self, ref: Ref) -> Ref:
        """Claim pending work at its exact revision. A concurrent claim raises Conflict."""
        current = self.closure(ref)[ref]
        return self._work_transition(
            ref, {"pending"}, status="claimed", claimed_by=self.principal, attempt=current["attempt"] + 1
        )

    def require_current(self, *refs: Ref) -> None:
        """Recheck explicit visible inputs before an atomic publication.

        The store compare-and-set also checks for changes after this read.
        Historical references are valid for other operations that do not
        request current-input preconditions.
        """
        _count(refs)
        for ref in refs:
            if any(
                (item == ref or item.kind != "contract") and not self.is_current(item, record)
                for item, record in self.closure(ref).items()
            ):
                raise Conflict("A revision the result relied on is no longer current.")

    def complete(self, ref: Ref, result: dict, *, expect_current: tuple[Ref, ...] = ()) -> Ref:
        """Publish a result for claimed work, rechecking authority and stated preconditions.

        ``expect_current`` lists exact revisions the result relied on. If any is
        no longer the latest revision of its key, the result is stale: Conflict.
        """
        current = self.closure(ref)[ref]
        if current["claimed_by"] != self.principal:
            raise Conflict("Only the claiming principal can complete this work.")
        for expected in expect_current:
            self.closure(expected)
            versions = self.state["entries"].get(expected.kind, {}).get(expected.key, ())
            if len(versions) != expected.revision:
                raise Conflict("A revision the result relied on is no longer current.")
        return self._work_transition(ref, {"claimed"}, status="done", result=_bounded_json(result, "work result"))

    def _require_claim_holder(self, ref: Ref) -> None:
        if ref.kind != "work":
            raise ValueError("Expected a work revision.")
        claim = self.closure(ref)[ref]
        if self.principal not in (claim["claimed_by"], self.administrator):
            raise Conflict("Only the claim holder or the administrator can release or fail this work.")

    def release(self, ref: Ref, reason: str) -> Ref:
        """Return claimed work to pending after an explicit holder or admin decision."""
        self._require_claim_holder(ref)
        return self._work_transition(ref, {"claimed"}, status="pending", claimed_by=None, reason=_text(reason))

    def fail(self, ref: Ref, reason: str) -> Ref:
        """Record failure as the claim holder or administrator."""
        self._require_claim_holder(ref)
        return self._work_transition(ref, {"claimed"}, status="failed", reason=_text(reason))

    def retry(self, ref: Ref) -> Ref:
        return self._work_transition(ref, {"failed"}, status="pending", claimed_by=None)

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

    def read_exact(
        self, principal: str, *refs: Ref, scopes: tuple[str, ...] = (), current: bool = False,
    ) -> tuple[dict, ...]:
        """Read exact records together, applying a single snapshot's grants.

        The whole read fails as unavailable if any dependency or requested
        scope is inaccessible. With current=True, a superseded input or
        dependency also fails. Exact referenced contract revisions remain
        valid. A mapping uses the separate scoped projection from read_mapping.
        """
        _count(refs)
        _count(scopes)
        if any(not isinstance(ref, Ref) or ref.kind == "mapping" for ref in refs):
            raise ValueError("Expected exact references other than mappings.")
        snapshot = self._snapshot(principal)
        for scope in scopes:
            _token(scope)
            if not snapshot.allowed(scope, "read"):
                raise Unavailable("Requested material is unavailable.")
        records = []
        for ref in refs:
            closure = snapshot.closure(ref)
            if current and any(
                (item == ref or item.kind != "contract") and not snapshot.is_current(item, record)
                for item, record in closure.items()
            ):
                raise Unavailable("Requested material is unavailable.")
            records.append(closure[ref])
        return tuple(records)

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
        self, principal: str, scope: str, kind: str, *, limit: int = MAX_REFERENCES, after: str | None = None
    ) -> tuple[Ref, ...]:
        """List a bounded prefix of the scoped, visible current reference keys."""
        return self.page_latest(principal, scope, kind, limit=limit, after=after)["refs"]

    def page_latest(
        self,
        principal: str,
        scope: str,
        kind: str,
        *,
        limit: int = MAX_REFERENCES,
        after: str | None = None,
        status: str | None = None,
    ) -> dict:
        """One page of visible latest references in ascending key order.

        Grants and the full dependency closure are checked before the bound is
        applied. ``next`` is the last returned key when the page was cut by the
        bound, else ``None``; pass it as ``after``. A later page reflects the
        store at the time it is read. ``status`` filters work records.
        """
        if type(limit) is not int or not 1 <= limit <= MAX_REFERENCES:
            raise Bounds("Discovery limit exceeds the experimental bounds.")
        _token(scope)
        if after is not None:
            _token(after)
        if status is not None and (kind != "work" or status not in WORK_STATES):
            raise ValueError("A status filter applies to work records only.")
        snapshot = self._snapshot(principal)
        versions_by_key = self._discoverable(snapshot, scope, kind)
        visible = []
        cut = False
        for key in sorted(versions_by_key):
            if after is not None and key <= after:
                continue
            entry = versions_by_key[key][-1]
            if entry["scope"] != scope or (status is not None and entry["status"] != status):
                continue
            ref = Ref(*entry["ref"])
            try:
                snapshot.closure(ref)
            except Unavailable:
                continue
            if len(visible) == limit:
                cut = True
                break
            visible.append(ref)
        return {"refs": tuple(visible), "next": visible[-1].key if cut else None}

    @staticmethod
    def _discoverable(snapshot: _Snapshot, scope: str, kind: str) -> dict:
        if kind not in DISCOVERABLE:
            raise ValueError("Discovery expects source, entity, contract, assertion, relationship or work.")
        if not snapshot.allowed(scope, "read"):
            return {}
        return snapshot.state["entries"].get(kind, {})

    def search_sources(
        self, principal: str, scope: str, query: str, *, limit: int = 5,
    ) -> tuple[Span, ...]:
        """Rank current sources in one authorised snapshot by exact token overlap.

        Returns at most five by default, with one bounded exact excerpt per source.
        This is candidate discovery. Consumers still verify current scope and
        evidence before using the returned references.
        """
        _token(scope)
        if type(limit) is not int or not 1 <= limit <= MAX_REFERENCES:
            raise Bounds("Discovery limit exceeds the experimental bounds.")
        if not isinstance(query, str) or len(query) > 1024:
            raise ValueError("Search requires a text query of at most 1024 characters.")
        words = re.compile(r"[^\W_]+")
        terms = {word.casefold() for word in words.findall(query) if len(word) >= 3}
        if not terms:
            return ()
        snapshot = self._snapshot(principal)
        matches = []
        for versions in self._discoverable(snapshot, scope, "source").values():
            source = versions[-1]
            if source["scope"] != scope:
                continue
            ref = Ref(*source["ref"])
            text = snapshot.closure(ref)[ref]["text"]
            relevant = [m for m in words.finditer(text) if m.group().casefold() in terms]
            if relevant:
                first = relevant[0].start()
                start = max(0, first - 60)
                excerpt = Span(ref, start, min(len(text), start + 280))
                score = len({m.group().casefold() for m in relevant})
                matches.append((-score, ref.key, excerpt))
        matches.sort()
        return tuple(candidate for _, _, candidate in matches[:limit])

    def related(
        self, principal: str, scope: str, ref: Ref, *, direction: str = "both",
        relation: str | None = None, depth: int = 1, limit: int = 5, fanout: int = 8,
        include_history: bool = False,
    ) -> tuple[dict, ...]:
        """Discover exact assertion paths within one authorised local snapshot.

        Direction follows subject to object, ground to assertion, and assertion
        to its endpoints. Inbound traversal reverses those links. Returns one
        shortest path per visible reference in breadth-first, stable order.
        Read the exact assertions to inspect their typed relation and grounds.
        """
        return self.related_many(
            principal, scope, (ref,), direction=direction, relation=relation,
            depth=depth, limit=limit, fanout=fanout, include_history=include_history,
        )[0]

    def related_many(
        self, principal: str, scope: str, roots: tuple[Ref, ...], *, direction: str = "both",
        relation: str | None = None, depth: int = 1, limit: int = 5, fanout: int = 8,
        include_history: bool = False,
    ) -> tuple[tuple[dict, ...], ...]:
        """Return one ordered path group per exact seed from a shared snapshot.

        Bounds apply per seed with at most eight supplied seeds. Authority and
        freshness are checked before selection. An unavailable seed withholds
        the whole batch.
        """
        _token(scope)
        if relation is not None:
            _token(relation)
        if direction not in ("both", "outgoing", "incoming") or type(include_history) is not bool:
            raise ValueError("Expected a traversal direction and a Boolean history option.")
        if not isinstance(roots, tuple) or not 1 <= len(roots) <= 8:
            raise Bounds("Supply one to eight traversal seeds.")
        if any(not isinstance(ref, Ref) or ref.kind not in ("source", "entity", "assertion") for ref in roots):
            raise ValueError("Traversal starts at a source, entity or assertion reference.")
        if len(set(roots)) != len(roots):
            raise ValueError("Traversal seeds must be distinct.")
        for value, maximum in ((depth, 4), (limit, MAX_REFERENCES), (fanout, MAX_REFERENCES)):
            if type(value) is not int or not 1 <= value <= maximum:
                raise Bounds("Traversal depth, result count or fan-out exceeds the experimental bounds.")
        snapshot = self._snapshot(principal)
        if not snapshot.allowed(scope, "read"):
            raise Unavailable("Requested material is unavailable.")
        for ref in roots:
            origin = snapshot.closure(ref)[ref]
            if not include_history and not snapshot.is_current(ref, origin):
                raise Unavailable("Requested material is unavailable.")
        edges = self._related_edges(snapshot, scope, direction, relation, include_history)
        return tuple(self._walk_relationships(ref, edges, depth, limit, fanout) for ref in roots)

    @staticmethod
    def _walk_relationships(ref, edges, depth, limit, fanout):
        seen, pending, found = {ref}, deque([(ref, ())]), []
        while pending and len(found) < limit:
            origin, path = pending.popleft()
            neighbours = sorted(edges.get(origin, ()), key=lambda edge: (edge[0].data(), edge[1].data()))
            added = 0
            for target, assertion, label in neighbours:
                if target in seen:
                    continue
                seen.add(target)
                hop = {"from": origin.data(), "to": target.data(),
                       "assertion": assertion.data(), "relation": label}
                reached = (*path, hop)
                found.append({"ref": target.data(), "path": list(reached)})
                added += 1
                if len(reached) < depth:
                    pending.append((target, reached))
                if added == fanout or len(found) == limit:
                    break
        return tuple(found)

    @staticmethod
    def _related_edges(snapshot: _Snapshot, scope, direction, relation, include_history):
        edges = defaultdict(list)
        for versions in snapshot.state["entries"].get("assertion", {}).values():
            for entry in versions if include_history else versions[-1:]:
                label = entry["relation"]
                if entry["scope"] != scope or entry["status"] != "active" or (relation and label != relation):
                    continue
                assertion = Ref(*entry["ref"])
                try:
                    closure = snapshot.closure(assertion)
                except Unavailable:
                    continue
                if not include_history and any(
                    item.kind != "contract" and not snapshot.is_current(item, record)
                    for item, record in closure.items()
                ):
                    continue
                subject, target = Ref(*entry["subject"]), Ref(*entry["object"])
                directed = [(subject, target), (assertion, subject), (assertion, target)]
                directed.extend(
                    (Ref(*ground["ref"]), assertion)
                    for group in entry["ground_groups"] for ground in group
                )
                for left, right in directed:
                    if direction != "incoming":
                        edges[left].append((right, assertion, label))
                    if direction != "outgoing":
                        edges[right].append((left, assertion, label))
        return edges

    # --- Relationships as things in themselves ------------------------------------

    def relationships_of(
        self, principal: str, scope: str, thing: Ref, *, role: str = "any", limit: int = MAX_REFERENCES,
        after: str | None = None, as_of: str | None = None, include_retired: bool = False,
    ) -> dict:
        """The relationships that one thing plays a part in, whatever revision of it they were said of.

        ``role`` is ``subject``, ``object``, ``cited`` (among its definitions or grounds) or ``any``. ``as_of`` is a UTC
        time, and gives each relationship as it stood then. An end that has a later revision by now is named in
        ``revised_since``, because nobody has said whether the relationship still holds of it.
        """
        if role not in ("any", "subject", "object", "cited"):
            raise ValueError("role must be any, subject, object or cited.")
        if type(limit) is not int or not 1 <= limit <= MAX_REFERENCES:
            raise Bounds("Discovery limit exceeds the experimental bounds.")
        snapshot = self._snapshot(principal)
        if not isinstance(thing, Ref) or thing.kind not in relationships.ENDPOINTS:
            raise ValueError("Expected a source, entity, assertion or relationship.")
        snapshot.closure(thing)
        found = []
        for entry, roles in self._touching(snapshot, scope, thing.kind, thing.key, as_of=as_of, include_retired=include_retired):
            key = entry["ref"][1]
            if (after is not None and key <= after) or role != "any" and role not in roles:
                continue
            if len(found) == limit:
                return {"relationships": found, "next": found[-1]["ref"][1]}
            revised = [side for side in ("subject", "object") if self._moved_on(snapshot, Ref(*entry[side]))]
            found.append({**deepcopy(entry), "roles": sorted(roles), "revised_since": revised})
        return {"relationships": found, "next": None}

    @staticmethod
    def _moved_on(snapshot: _Snapshot, ref: Ref) -> bool:
        return len(snapshot.state["entries"].get(ref.kind, {}).get(ref.key, ())) != ref.revision

    def _touching(self, snapshot, scope, kind, key, *, as_of=None, include_retired=False):
        """Visible relationships at one identity in key order, each with the parts that it plays."""
        _token(scope)
        if not snapshot.allowed(scope, "read"):
            raise Unavailable("Requested material is unavailable.")
        held = snapshot.state["entries"].get("relationship", {})
        for name in sorted(self._relationship_keys(snapshot, kind, key)):
            versions = held.get(name, ())
            if as_of is not None:
                versions = [entry for entry in versions if entry["recorded_at"] <= as_of]
            if not versions:
                continue
            entry = versions[-1]
            if entry["scope"] != scope or entry["status"] == "retired" and not include_retired:
                continue
            roles = {side for side in ("subject", "object") if entry[side][:2] == [kind, key]}
            live = [row for row in entry["accounts"] if row["standing"] != "withdrawn"]
            if any(ref[:2] == [kind, key] for row in live for ref in (*row["uses"], *(ground["ref"] for ground in row["grounds"]))):
                roles.add("cited")
            if not roles:
                continue
            try:
                snapshot.closure(Ref(*entry["ref"]))
            except Unavailable:
                continue
            yield entry, roles

    def _relationship_keys(self, snapshot, kind, key):
        """Keys of relationships that may ever have named this identity. A store with an index answers this without a scan."""
        return [name for name, versions in snapshot.state["entries"].get("relationship", {}).items()
                if any([kind, key] == ref.data()[:2] for entry in versions for ref in snapshot._dependencies(Ref(*entry["ref"]), entry))]

    def relationship_history(self, principal: str, ref: Ref, *, limit: int = MAX_REFERENCES) -> list[dict]:
        """What each revision changed in meaning, newest first."""
        if type(limit) is not int or not 1 <= limit <= MAX_REFERENCES:
            raise Bounds("Discovery limit exceeds the experimental bounds.")
        if ref.kind != "relationship":
            raise ValueError("Expected a relationship revision.")
        snapshot, found = self._snapshot(principal), []
        for number in range(ref.revision, max(0, ref.revision - limit), -1):
            at = Ref("relationship", ref.key, number)
            entry = snapshot.closure(at)[at]
            before = snapshot._entry(Ref("relationship", ref.key, number - 1)) if number > 1 else None
            found.append({"at": entry["recorded_at"], "did": entry["change"]["did"], **relationships.compare(before, entry)})
        return found

    def consequences(
        self, principal: str, scope: str, things: tuple[Ref, ...], *, depth: int = 4, limit: int = 64, fanout: int = 16,
    ) -> dict:
        """What a change to these things may bear on, with the way there, and whether anything was left out."""
        for value, maximum in ((depth, 8), (limit, 512), (fanout, 64)):
            if type(value) is not int or not 1 <= value <= maximum:
                raise Bounds("Traversal depth, result count or fan-out exceeds the experimental bounds.")
        if not isinstance(things, tuple) or not 1 <= len(things) <= MAX_REFERENCES:
            raise Bounds("Supply one to 32 things.")
        snapshot, held = self._snapshot(principal), {}
        for thing in things:
            if not isinstance(thing, Ref) or thing.kind not in relationships.ENDPOINTS:
                raise ValueError("Expected a source, entity, assertion or relationship.")
            snapshot.closure(thing)

        def touching(identity):
            if identity not in held:
                held[identity] = list(self._touching(snapshot, scope, *identity))
            return held[identity]

        def itself(identity):
            if identity[0] != "relationship":
                return None
            entry = snapshot.state["entries"]["relationship"][identity[1]][-1]
            return None if entry["status"] == "retired" else entry

        starts = tuple(dict.fromkeys((thing.kind, thing.key) for thing in things))
        return relationships.follow(starts, touching, itself, depth=depth, limit=limit, fanout=fanout)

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
