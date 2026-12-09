"""Investigation fixture: multiple consumer-defined models linked in one engine.

Owner addendum, 8 December 2026 (BUILD-NEXT.md). This file characterises what
API v1 already supports when two model specifications coexist and link to each
other, and pins the gaps as strict expected failures. It changes no engine
behaviour. The model names, types and relations are synthetic; they are not a
CUV or IOMR ontology.

- ``cuv-model``: a small cluster of conceptual units and the relations between them.
- ``req-model``: a second specification whose requirements address units in
  ``cuv-model``.
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from statistics import median

import pytest

from tirzah.experimental.semantic_engine import (
    ContractViolation,
    Ref,
    Rule,
    SemanticEngine,
    Span,
    Unavailable,
)

from . import test_semantic_engine_experiment as baseline

# Reuse the JSON and real-MongoDB backend fixtures of the baseline experiment.
backend = baseline.backend
mongo_server = baseline.mongo_server

NOW = datetime(2026, 12, 8, 21, 0, tzinfo=timezone.utc)
ADMIN = "ns-admin"
CUV = "cuv-model"
REQ = "req-model"
THIRD = "third-model"
REQ_READER = "req-reader"
REQ_WRITER = "req-writer"
TEXT = "Verified means the restore drill recovered the service, not only that the test passed."


def _engine(store_factory):
    return SemanticEngine(store_factory(), ADMIN, clock=lambda: NOW)


def _edit(service, principal=ADMIN):
    return service.edit(principal, service.store.load()["revision"])


def _seed(service):
    """Two coexisting models, a cluster in one and a cross-model link from the other."""
    refs = {}
    with _edit(service) as t:
        t.grant(REQ_READER, REQ, {"read"})
        t.grant(REQ_WRITER, REQ, {"read", "write"})
        refs["source"] = t.source("drill-note", CUV, TEXT)
        refs["req_source"] = t.source("req-note", REQ, "Restore depends on a current backup.")
        refs["passed"] = t.entity("u-test-passed", CUV, "unit")
        refs["recovered"] = t.entity("u-recovery-shown", CUV, "unit")
        refs["requirement"] = t.entity("r-restore", REQ, "requirement")
        refs["local"] = t.entity("r-backup", REQ, "requirement")
        refs["cuv_contract"] = t.contract("cuv-spec", CUV, (Rule("distinct_from", "unit", "unit"),))
        refs["req_contract"] = t.contract(
            "req-spec",
            REQ,
            (Rule("addresses", "requirement", "unit"), Rule("depends_on", "requirement", "requirement")),
        )
        t.adopt_contract(CUV, refs["cuv_contract"])
        t.adopt_contract(REQ, refs["req_contract"])
    span = Span(refs["source"], 0, 8)
    with _edit(service) as t:
        refs["cluster"] = t.assertion(
            "distinction", CUV, "distinct_from", refs["recovered"], refs["passed"], ((span,),)
        )
    with _edit(service) as t:
        # The cross-model link is grounded on the exact cluster revision and the exact span.
        refs["link"] = t.assertion(
            "restore-addresses-recovery",
            REQ,
            "addresses",
            refs["requirement"],
            refs["recovered"],
            ((refs["cluster"], span),),
        )
        refs["local_assertion"] = t.assertion(
            "restore-depends-on-backup",
            REQ,
            "depends_on",
            refs["requirement"],
            refs["local"],
            ((Span(refs["req_source"], 0, 7),),),
        )
    with _edit(service) as t:
        refs["mapping"] = t.mapping("req-view", REQ, (refs["link"], refs["local_assertion"]))
        t.select(REQ, refs["mapping"])
    return refs


# --- What v1 already supports by convention (scope = model) -----------------


def test_coexisting_models_link_with_exact_historical_grounds(backend):
    store_factory, _ = backend
    service = _engine(store_factory)
    refs = _seed(service)

    # The cluster is revised (retired) in its own model after the link was made.
    with _edit(service) as t:
        retired = t.retire_assertion(refs["cluster"])
    assert retired == Ref("assertion", "distinction", 2)

    # Reopen from storage: the link still names the exact earlier cluster revision.
    service = _engine(store_factory)
    view = service.active(ADMIN, REQ)
    assert view["status"] == "complete"
    by_ref = {tuple(record["ref"]): record for record in view["records"]}
    cluster = by_ref[("assertion", "distinction", 1)]
    assert cluster["status"] == "active" and cluster["scope"] == CUV
    assert ("assertion", "distinction", 2) not in by_ref
    link = by_ref[("assertion", "restore-addresses-recovery", 1)]
    assert link["contract"] == refs["req_contract"].data()
    assert link["ground_groups"] == [[{"ref": refs["cluster"].data()}, {"ref": refs["source"].data(), "span": [0, 8]}]]
    assert service.read_span(ADMIN, Span(refs["source"], 0, 8))["text"] == "Verified"


def test_incompatible_rule_revision_is_refused_and_prior_contract_stays_active(backend):
    store_factory, _ = backend
    service = _engine(store_factory)
    refs = _seed(service)

    with _edit(service) as t:
        narrowed = t.contract(
            "req-spec",
            REQ,
            (Rule("addresses", "requirement", "requirement"), Rule("depends_on", "requirement", "requirement")),
            prior=refs["req_contract"],
        )
    before = service.store.load()
    with pytest.raises(ContractViolation):
        with _edit(service) as t:
            t.adopt_contract(REQ, narrowed)
    after = service.store.load()
    assert after == before
    assert after["contracts"][REQ][-1] == refs["req_contract"].data()


def test_cross_model_denial_is_indistinguishable_from_absence(backend):
    store_factory, _ = backend
    service = _engine(store_factory)
    refs = _seed(service)

    def message(call):
        with pytest.raises(Unavailable) as caught:
            call()
        return str(caught.value)

    denied = message(lambda: service.read(REQ_READER, refs["link"]))
    absent = message(lambda: service.read(REQ_READER, Ref("assertion", "never-recorded", 1)))
    assert denied == absent

    # The reader's active view of its own model omits the cross-model link silently.
    view = service.active(REQ_READER, REQ)
    assert view["assertions"] == [refs["local_assertion"].data()]
    assert all(record["scope"] == REQ for record in view["records"])

    # A writer in req-model alone cannot link to a unit it cannot read.
    before = service.store.load()
    with pytest.raises(Unavailable):
        with _edit(service, REQ_WRITER) as t:
            t.assertion(
                "blind-link",
                REQ,
                "addresses",
                refs["requirement"],
                refs["passed"],
                ((Span(refs["source"], 0, 8),),),
            )
    assert service.store.load() == before


# --- Gaps pinned as strict expected failures ---------------------------------


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="v1 legacy contracts match type tokens by name; strict pinned contracts close this (test_semantic_m1_contracts_experiment)",
)
def test_type_names_from_an_undeclared_model_are_not_equivalent(backend):
    store_factory, _ = backend
    service = _engine(store_factory)
    refs = _seed(service)
    with _edit(service) as t:
        stranger = t.entity("u-elsewhere", THIRD, "unit")
    try:
        with _edit(service) as t:
            t.assertion(
                "stray-link",
                REQ,
                "addresses",
                refs["requirement"],
                stranger,
                ((Span(refs["source"], 0, 8),),),
            )
    except ContractViolation:
        return
    raise AssertionError("req-model linked to third-model's 'unit' without declaring that model")


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="v1 legacy contracts declare no references; strict contracts may pin them (test_semantic_m1_contracts_experiment)",
)
def test_contract_declares_its_referenced_models(backend):
    store_factory, _ = backend
    service = _engine(store_factory)
    refs = _seed(service)
    contract = service.read(ADMIN, refs["req_contract"])
    assert "references" in contract, "no declared cross-model references in the contract record"


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="G1 attributes need a strict contract schema; this fixture uses v1 legacy contracts (test_semantic_m1_contracts_experiment)",
)
def test_entities_carry_schema_checked_attributes(backend):
    store_factory, _ = backend
    service = _engine(store_factory)
    refs = _seed(service)
    entity = service.read(ADMIN, refs["recovered"])
    contract = service.read(ADMIN, refs["cuv_contract"])
    assert "attributes" in entity and "types" in contract, "entities have only a type token"


def test_consumer_can_find_latest_revision_without_knowing_it(backend):
    store_factory, _ = backend
    service = _engine(store_factory)
    refs = _seed(service)
    assert service.list_latest(REQ_READER, REQ, "assertion", limit=1) == (refs["local_assertion"],)
    for key in (refs["link"].key, "absent"):
        with pytest.raises(Unavailable, match="Requested material is unavailable"):
            service.latest(REQ_READER, REQ, "assertion", key)
    assert service.list_latest(REQ_READER, CUV, "source") == ()
    assert service.list_latest(REQ_READER, THIRD, "source") == ()
    with _edit(service) as t:
        updated = t.source("req-note", REQ, "Restore depends on a verified backup.", prior=refs["req_source"])
    service = _engine(store_factory)
    assert service.latest(REQ_READER, REQ, "source", "req-note") == updated
    assert service.read(REQ_READER, refs["req_source"])["text"] == "Restore depends on a current backup."
    with _edit(service) as t:
        t.grant(REQ_READER, REQ, set())
    assert service.list_latest(REQ_READER, REQ, "source") == ()
    with pytest.raises(Unavailable):
        service.latest(REQ_READER, REQ, "source", "req-note")


# --- Opt-in measurement -------------------------------------------------------


@pytest.mark.skipif(
    not os.environ.get("TIRZAH_NAMESPACE_BENCHMARK"),
    reason="set TIRZAH_NAMESPACE_BENCHMARK=1 to measure cross-model read costs",
)
def test_cross_model_read_costs(backend):
    """Compare mappings of local and cross-model links of equal size on one shared snapshot."""
    store_factory, config = backend
    backend_name = baseline._backend_name(config)
    service = _engine(store_factory)
    with _edit(service) as t:
        sources = {REQ: t.source("src-req", REQ, TEXT), CUV: t.source("src-cuv", CUV, TEXT)}
        contract = t.contract("req-spec", REQ, (Rule("addresses", "requirement", "unit"),))
        t.adopt_contract(REQ, contract)
    mappings = {}
    for size in (1, 8, 32):
        for shape, scope in (("local", REQ), ("cross-model", CUV)):
            tag = f"{shape[0]}{size}"
            with _edit(service) as t:
                subject = t.entity(f"s-{tag}", REQ, "requirement")
            targets, links = [], []
            for start in range(0, size, 16):
                with _edit(service) as t:
                    targets += [t.entity(f"t-{tag}-{i}", scope, "unit") for i in range(start, min(size, start + 16))]
            for start in range(0, size, 16):
                with _edit(service) as t:
                    for i in range(start, min(size, start + 16)):
                        ground = ((Span(sources[scope], 0, 8),),)
                        links.append(t.assertion(f"l-{tag}-{i}", REQ, "addresses", subject, targets[i], ground))
            with _edit(service) as t:
                mappings[size, shape] = t.mapping(f"m-{tag}", REQ, tuple(links))
    samples = {key: [] for key in mappings}
    views = {}
    for _ in range(25):
        # Alternate shapes so both see the same snapshot and similar cache state.
        for key, mapping in mappings.items():
            began = time.perf_counter()
            views[key] = service.read_mapping(ADMIN, mapping)
            samples[key].append((time.perf_counter() - began) * 1000)
    snapshot_bytes = baseline._persisted_bytes(service.store)
    print(
        f"\n{backend_name}: shared snapshot ~{snapshot_bytes} bytes encoded, revision {service.store.load()['revision']}"
    )
    for (size, shape), view in views.items():
        assert view["status"] == "complete" and len(view["assertions"]) == size
        scopes = ",".join(sorted({record["scope"] for record in view["records"]}))
        row = (backend_name, size, shape, len(view["records"]), scopes, median(samples[size, shape]))
        print("| {} | {} | {} | {} | {} | {:.3f} |".format(*row))
