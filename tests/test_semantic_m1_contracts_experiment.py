"""M1 (9 December 2026) Tirzah slice: discovery paging, typed attributes,
pinned cross-model references, attested speakers and durable work records.

Runs on JSON, real MongoDB and both segmented layouts. Expected outcomes are
stated in each test before the engine is exercised. No model calls: these are
deterministic storage and contract checks.
"""

from __future__ import annotations

import json

import pytest

from tirzah.experimental.semantic_engine import (
    Conflict,
    ContractViolation,
    Denied,
    Rule,
    SemanticEngine,
    Span,
    Unavailable,
)

from . import test_semantic_engine_experiment as baseline

backend = baseline.backend
mongo_server = baseline.mongo_server
ADMIN = "m1-admin"
HOST = "m1-host"
WORKER = "m1-worker"
OTHER_WORKER = "m1-other-worker"
READER = "m1-reader"
CUV, REQ, THIRD = "cuv-model", "req-model", "third-model"


def _engine(factory):
    return SemanticEngine(factory(), ADMIN, clock=lambda: baseline.NOW)


def _edit(service, principal=ADMIN):
    return service.edit(principal, service.store.load()["revision"])


UNIT = {"unit": {"attributes": {"label": {"type": "string", "required": True}, "weight": {"type": "number"}}}}


def _strict_models(service):
    """cuv-model declares units; req-model references cuv-model at an exact contract revision."""
    refs = {}
    with _edit(service) as t:
        for principal in (HOST, WORKER):
            for scope in (CUV, REQ):
                t.grant(principal, scope, {"read", "write"})
        t.grant(HOST, CUV, {"read", "write", "attest"})
        t.grant(READER, REQ, {"read"})
        refs["cuv_contract"] = t.contract("cuv-spec", CUV, (Rule("distinct_from", "unit", "unit"),), types=UNIT)
        t.adopt_contract(CUV, refs["cuv_contract"])
    with _edit(service) as t:
        refs["req_contract"] = t.contract(
            "req-spec",
            REQ,
            (Rule("addresses", "requirement", "unit", object_scope=CUV),),
            types={"requirement": {}},
            references={CUV: refs["cuv_contract"]},
        )
        t.adopt_contract(REQ, refs["req_contract"])
        refs["source"] = t.source("note", CUV, "Verified means the restore drill recovered service.")
        refs["unit"] = t.entity("u-recovered", CUV, "unit", attributes={"label": "recovery shown"})
        refs["requirement"] = t.entity("r-restore", REQ, "requirement")
    return refs


# --- G2 paging ---------------------------------------------------------------


def test_paging_is_ordered_bounded_and_applies_grants_before_the_bound(backend):
    factory, _ = backend
    service = _engine(factory)
    with _edit(service) as t:
        t.grant(READER, REQ, {"read"})
        for key in ("k05", "k01", "k03", "k02", "k04"):
            t.source(key, REQ, f"text {key}")
        hidden_source = t.source("k00", CUV, "outside the reader's grant")
        visible_source = t.source("k99", REQ, "inside the reader's grant")
        subject = t.entity("subject", REQ, "thing")
        target = t.entity("target", REQ, "thing")
        t.adopt_contract(REQ, t.contract("rules", REQ, (Rule("about", "thing", "thing"),)))
    with _edit(service) as t:
        # 'a0' sorts first but is grounded in a source the reader cannot read.
        t.assertion("a0", REQ, "about", subject, target, ((Span(hidden_source, 0, 4),),))
        a1 = t.assertion("a1", REQ, "about", subject, target, ((Span(visible_source, 0, 4),),))
        a2 = t.assertion("a2", REQ, "about", subject, target, ((Span(visible_source, 0, 6),),))

    pages, after = [], None
    while True:
        page = service.page_latest(READER, REQ, "source", limit=2, after=after)
        pages.append([ref.key for ref in page["refs"]])
        after = page["next"]
        if after is None:
            break
    assert pages == [["k01", "k02"], ["k03", "k04"], ["k05", "k99"]]

    # The denied root is removed before the bound, and never named by a cursor.
    first = service.page_latest(READER, REQ, "assertion", limit=1)
    assert first == {"refs": (a1,), "next": "a1"}
    assert service.page_latest(READER, REQ, "assertion", limit=1, after="a1") == {"refs": (a2,), "next": None}
    assert service.page_latest(ADMIN, REQ, "assertion", limit=1)["refs"][0].key == "a0"
    assert service.page_latest(READER, CUV, "source") == {"refs": (), "next": None}
    with pytest.raises(ValueError):
        service.page_latest(READER, REQ, "source", status="pending")


# --- G1 typed, revisioned attributes ----------------------------------------


def test_typed_attributes_are_schema_checked_and_revisioned(backend):
    factory, _ = backend
    service = _engine(factory)
    refs = _strict_models(service)
    for attributes, error in (
        ({}, ContractViolation),  # required label missing
        ({"label": 3}, ContractViolation),  # wrong type
        ({"label": "x", "colour": "red"}, ContractViolation),  # undeclared attribute
        ({"label": "x", "weight": float("nan")}, ContractViolation),  # non-finite number
    ):
        with pytest.raises(error):
            with _edit(service) as t:
                t.entity("bad", CUV, "unit", attributes=attributes)
    with pytest.raises(ContractViolation):
        with _edit(service) as t:
            t.entity("undeclared", CUV, "concept")
    with _edit(service) as t:
        revised = t.entity(
            "u-recovered", CUV, "unit", attributes={"label": "recovery demonstrated", "weight": 0.8}, prior=refs["unit"]
        )
    with pytest.raises(ContractViolation):
        with _edit(service) as t:
            t.entity("u-recovered", CUV, "concept", prior=revised)
    assert service.read(ADMIN, refs["unit"])["attributes"] == {"label": "recovery shown"}
    assert service.read(ADMIN, revised)["attributes"] == {"label": "recovery demonstrated", "weight": 0.8}
    assert service.latest(ADMIN, CUV, "entity", "u-recovered") == revised

    # Attributes are refused where no strict contract declares them.
    with _edit(service) as t:
        t.grant(WORKER, THIRD, {"read", "write"})
    with pytest.raises(ContractViolation):
        with _edit(service, WORKER) as t:
            t.entity("loose", THIRD, "unit", attributes={"label": "x"})
    # A strict contract cannot be adopted over an entity that violates it.
    with _edit(service) as t:
        stricter = t.contract(
            "cuv-spec",
            CUV,
            (Rule("distinct_from", "unit", "unit"),),
            types={
                "unit": {
                    "attributes": {
                        "label": {"type": "string", "required": True},
                        "rank": {"type": "integer", "required": True},
                    }
                }
            },
            prior=refs["cuv_contract"],
        )
    with pytest.raises(ContractViolation):
        with _edit(service) as t:
            t.adopt_contract(CUV, stricter)


# --- Pinned, explicit cross-model references ---------------------------------


def _link(service, principal, refs, target, key="link"):
    with _edit(service, principal) as t:
        return t.assertion(key, REQ, "addresses", refs["requirement"], target, ((Span(refs["source"], 0, 8),),))


def test_cross_model_links_need_a_declared_pinned_reference(backend):
    factory, _ = backend
    service = _engine(factory)
    refs = _strict_models(service)
    link = _link(service, WORKER, refs, refs["unit"])
    assert service.read(ADMIN, link)["contract"] == refs["req_contract"].data()

    # Same type name in an undeclared model: no name equivalence.
    with _edit(service) as t:
        stranger_contract = t.contract("third-spec", THIRD, (Rule("x", "unit", "unit"),), types=UNIT)
        t.adopt_contract(THIRD, stranger_contract)
        stranger = t.entity("u-elsewhere", THIRD, "unit", attributes={"label": "lookalike"})
    with pytest.raises(ContractViolation):
        _link(service, ADMIN, refs, stranger, key="stray")

    # Declaring a reference grants nothing: a writer without read on cuv-model cannot link.
    with _edit(service) as t:
        t.grant(OTHER_WORKER, REQ, {"read", "write"})
    with pytest.raises(Unavailable):
        _link(service, OTHER_WORKER, refs, refs["unit"], key="blind")

    # The pin is exact: cuv-model narrows its types, req-model keeps its pinned revision.
    with _edit(service) as t:
        narrowed = t.contract(
            "cuv-spec",
            CUV,
            (Rule("distinct_from", "concept", "concept"),),
            types={"concept": {}},
            prior=refs["cuv_contract"],
        )
    with _edit(service) as t:
        t.entity("u-second", CUV, "unit", attributes={"label": "second"})
    second = service.latest(ADMIN, CUV, "entity", "u-second")
    assert _link(service, WORKER, refs, second, key="still-pinned")
    # Re-pinning req-model to the narrowed revision is refused while links rely on 'unit'.
    with _edit(service) as t:
        repinned = t.contract(
            "req-spec",
            REQ,
            (Rule("addresses", "requirement", "unit", object_scope=CUV),),
            types={"requirement": {}},
            references={CUV: narrowed},
            prior=refs["req_contract"],
        )
    with pytest.raises(ContractViolation):
        with _edit(service) as t:
            t.adopt_contract(REQ, repinned)

    # Rules may not name a scope the contract does not reference.
    with pytest.raises(ContractViolation):
        with _edit(service) as t:
            t.contract(
                "bad", REQ, (Rule("addresses", "requirement", "unit", object_scope=THIRD),), types={"requirement": {}}
            )


CASES = (
    # (case, target scope, target type token, writer can read target, expected accepted)
    ("declared model, declared type", CUV, "unit", True, True),
    ("undeclared model reusing the type name", THIRD, "unit", True, False),
    ("undeclared model copying the prefixed name", THIRD, "cuv-model_unit", True, False),
    ("declared model, type it does not declare", CUV, "concept", True, False),
    ("declared model without a read grant", CUV, "unit", False, False),
)


def _namespace_choice(factory, choice, case):
    """Run one independent case under choice A (prefixed tokens, legacy) or B (strict, pinned)."""
    _, target_scope, target_type, readable, _ = case
    service = _engine(factory)
    with _edit(service) as t:
        t.grant(WORKER, REQ, {"read", "write"})
        if readable:
            t.grant(WORKER, CUV, {"read"})
        t.grant(WORKER, THIRD, {"read"})
        src = t.source("s", REQ, "grounding text")
        if choice == "A":
            target_token = "cuv-model_unit" if target_type == "unit" and target_scope == CUV else target_type
            rules = (Rule("addresses", "requirement", "cuv-model_unit"),)
            t.adopt_contract(REQ, t.contract("req", REQ, rules))
        else:
            target_token = target_type
            cuv = t.contract("cuv", CUV, (Rule("r", "unit", "unit"),), types={"unit": {}, "concept-x": {}})
            t.adopt_contract(CUV, cuv)
            third = t.contract("third", THIRD, (Rule("r", "unit", "unit"),), types={"unit": {}, "cuv-model_unit": {}})
            t.adopt_contract(THIRD, third)
            rules = (Rule("addresses", "requirement", "unit", object_scope=CUV),)
            t.adopt_contract(REQ, t.contract("req", REQ, rules, types={"requirement": {}}, references={CUV: cuv}))
    with _edit(service) as t:
        if choice == "B" and target_scope == CUV and target_type == "concept":
            target = t.entity("target", target_scope, "concept-x")
        elif choice == "B" and target_scope in (CUV, THIRD):
            # Strict scopes only accept declared types; use the closest declared one.
            declared = {"unit": "unit", "cuv-model_unit": "cuv-model_unit"}.get(target_token, target_token)
            target = t.entity("target", target_scope, declared)
        else:
            target = t.entity("target", target_scope, target_token)
        subject = t.entity("subject", REQ, "requirement")
    try:
        with _edit(service, WORKER) as t:
            t.assertion("link", REQ, "addresses", subject, target, ((Span(src, 0, 9),),))
    except (ContractViolation, Unavailable):
        return False
    return True


def test_competing_namespace_choices_on_independent_cases(backend):
    factory, config = backend
    if baseline._segmented(config) or "uri" in config:
        # The comparison is about contract semantics; one backend suffices and keeps fixtures isolated.
        pytest.skip("namespace comparison runs on the JSON backend")
    rows = []
    for index, case in enumerate(CASES):
        outcomes = {}
        for choice in ("A", "B"):
            path = config["path"] + f".{choice}{index}"
            outcomes[choice] = _namespace_choice(lambda p=path: baseline.JsonStore(p), choice, case)
        rows.append((case[0], case[4], outcomes["A"], outcomes["B"]))
    print("\n| case | expected | A prefixed tokens | B pinned strict |")
    for row in rows:
        print("| {} | {} | {} | {} |".format(*row))
    assert all(b == expected for _, expected, _, b in rows)
    a_misses = [name for name, expected, a, _ in rows if a != expected]
    assert a_misses == ["undeclared model copying the prefixed name"]


# --- G3 host-attested speaker ------------------------------------------------


def test_speaker_is_host_attested_and_distinct_from_the_recording_principal(backend):
    factory, _ = backend
    service = _engine(factory)
    _strict_models(service)
    with _edit(service, HOST) as t:
        turn = t.source("turn-1", CUV, "I think verified means the drill passed.", speaker="participant-a")
    record = service.read(HOST, turn)
    assert record["attestation"] == {"speaker": "participant-a", "attested_by": HOST}
    assert record["recorded_by"] == HOST
    with pytest.raises(Denied):
        with _edit(service, WORKER) as t:
            t.source("turn-2", CUV, "Unattested claim of a speaker.", speaker="participant-a")
    # The portable projection does not carry attestation (open owner question).
    assert "attestation" not in baseline.semantic_engine._portable_record("source", record)


# --- Durable work records ------------------------------------------------------


def _work_setup(service):
    refs = _strict_models(service)
    with _edit(service) as t:
        trigger = t.entity("u-recovered", CUV, "unit", attributes={"label": "matured"}, prior=refs["unit"])
    with _edit(service, HOST) as t:
        item = t.work(
            "reconsider-u-recovered-2", CUV, {"operation": "reconsider", "why": "maturation"}, trigger=trigger
        )
    return refs, trigger, item


def test_work_record_lifecycle_duplicates_and_conflicts(backend):
    factory, _ = backend
    service = _engine(factory)
    refs, trigger, item = _work_setup(service)
    revision = service.store.load()["revision"]

    # Duplicate receipt: same key, payload and trigger returns the current revision and writes nothing.
    with _edit(service, HOST) as t:
        again = t.work(
            "reconsider-u-recovered-2", CUV, {"why": "maturation", "operation": "reconsider"}, trigger=trigger
        )
    assert again == item and service.store.load()["revision"] == revision
    with pytest.raises(Conflict):
        with _edit(service, HOST) as t:
            t.work("reconsider-u-recovered-2", CUV, {"operation": "something else"}, trigger=trigger)

    pending = service.page_latest(WORKER, CUV, "work", status="pending")
    assert pending["refs"] == (item,)

    # Two workers load the same revision; only one claim is published.
    first = _engine(factory)
    second = _engine(factory)
    expected = first.store.load()["revision"]
    with first.edit(WORKER, expected) as t:
        claimed = t.claim(item)
    with pytest.raises(Conflict):
        with second.edit(HOST, expected) as t:
            t.claim(item)
    # A stale claim on the old revision also fails at the item level.
    with pytest.raises(Conflict):
        with _edit(service, HOST) as t:
            t.claim(item)
    record = service.read(WORKER, claimed)
    assert (record["status"], record["claimed_by"], record["attempt"]) == ("claimed", WORKER, 1)

    # Only the claimer completes; results relying on a superseded revision are stale.
    with pytest.raises(Conflict):
        with _edit(service, HOST) as t:
            t.complete(claimed, {"outcome": "no-change"})
    with pytest.raises(Conflict):
        with _edit(service, WORKER) as t:
            t.complete(claimed, {"outcome": "no-change"}, expect_current=(refs["unit"],))
    with _edit(service, WORKER) as t:
        done = t.complete(claimed, {"outcome": "no-change"}, expect_current=(trigger,))
    assert service.read(WORKER, done)["result"] == {"outcome": "no-change"}
    assert service.page_latest(WORKER, CUV, "work", status="pending")["refs"] == ()
    with pytest.raises(Conflict):
        with _edit(service, WORKER) as t:
            t.claim(done)


def test_work_retry_is_explicit_and_authority_is_rechecked(backend):
    factory, _ = backend
    service = _engine(factory)
    _, trigger, item = _work_setup(service)
    with _edit(service, WORKER) as t:
        claimed = t.claim(item)
    with _edit(service, WORKER) as t:
        released = t.release(claimed, "worker interrupted before a result")
    with _edit(service, WORKER) as t:
        claimed = t.claim(released)
    assert service.read(WORKER, claimed)["attempt"] == 2
    with _edit(service, WORKER) as t:
        failed = t.fail(claimed, "model unavailable")
    with pytest.raises(Conflict):
        with _edit(service, WORKER) as t:
            t.claim(failed)
    with _edit(service, WORKER) as t:
        claimed = t.claim(t.retry(failed))

    # Revoking the worker's write grant blocks completion.
    with _edit(service) as t:
        t.grant(WORKER, CUV, {"read"})
    with pytest.raises(Denied):
        with _edit(service, WORKER) as t:
            t.complete(claimed, {"outcome": "late"})
    # Revoking read on the trigger's scope makes the work unavailable altogether.
    with _edit(service) as t:
        t.grant(WORKER, CUV, set())
    with pytest.raises((Unavailable, Denied)):
        service.read(WORKER, claimed)


def test_work_result_and_semantic_change_publish_atomically(backend):
    factory, _ = backend
    service = _engine(factory)
    refs, trigger, item = _work_setup(service)
    with _edit(service, WORKER) as t:
        claimed = t.claim(item)
    before = service.store.load()
    with pytest.raises(ContractViolation):
        with _edit(service, WORKER) as t:
            t.complete(claimed, {"outcome": "revised"}, expect_current=(trigger,))
            t.entity("u-recovered", CUV, "unit", attributes={}, prior=trigger)  # invalid: label required
    assert service.store.load() == before


def test_work_survives_process_interruption_and_restart(backend):
    factory, config = backend
    service = _engine(factory)
    _, _, item = _work_setup(service)
    config = {**config}
    patch = (
        "import os\nimport tirzah.experimental.semantic_store as persistence\n"
        "store.commit = lambda *a: os._exit(73)\n"
        "if hasattr(store, '_publish'):\n    store._publish = lambda *a: os._exit(73)\n"
    )
    killed = baseline._process(
        config,
        patch
        + f"""
from tirzah.experimental.semantic_engine import Ref, SemanticEngine
svc = SemanticEngine(store, "{ADMIN}")
with svc.edit("{WORKER}", svc.store.load()["revision"]) as tx:
    tx.claim(Ref("work", "{item.key}", {item.revision}))
""",
    )
    assert killed.returncode == 73, killed.stderr
    reopened = _engine(factory)
    assert reopened.latest(WORKER, CUV, "work", item.key) == item
    assert reopened.read(WORKER, item)["status"] == "pending"
    with _edit(reopened, WORKER) as t:
        assert t.claim(item).revision == 2


def test_work_payloads_are_bounded_plain_json(backend):
    factory, _ = backend
    service = _engine(factory)
    _strict_models(service)
    for payload in ({"x": float("inf")}, {"x": object()}, {"x": "y" * (17 * 1024)}, ["not", "an", "object"]):
        with pytest.raises((ValueError, baseline.Bounds)):
            with _edit(service, HOST) as t:
                t.work("bad", CUV, payload)
    assert json.dumps(service.page_latest(HOST, CUV, "work")) == json.dumps({"refs": [], "next": None})


# --- Pinned consumer example on every backend ------------------------------------

EXPECTED_EXAMPLE = {
    "speaker": {"attested_by": "m1-host", "speaker": "participant-a"},
    "unit_history": ["verified: drill passed", "verified: service recovered"],
    "gate_relies_on": ["entity", "verified-recovery", 1],
    "duplicate_receipt": {"same_ref": True, "store_revision_unchanged": True},
    "pending_discovered": [["work", "reconsider-verified-recovery-2", 1]],
    "stale_result": "conflict",
    "work_result": {"basis": "same meaning", "outcome": "no-change"},
    "pending_after": [],
    "outsider_cross_model_link": "unavailable",
}


def test_m1_consumer_example_on_every_backend(backend):
    from tirzah.experimental import consumer_m1_example as example

    factory, _ = backend
    result = example.exercise(lambda: SemanticEngine(factory(), example.ADMIN, clock=example.fixed_clock))
    assert {key: result[key] for key in EXPECTED_EXAMPLE} == EXPECTED_EXAMPLE
