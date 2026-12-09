"""M1 consumer example: discovery, typed attributes, pinned references and durable work.

Runs offline on a disposable JSON store with standard-library imports:

    PYTHONPATH=src python -S -m tirzah.experimental.consumer_m1_example

The scenario is synthetic and generic. Tirzah stores identities, revisions,
attestations and work records; deciding what a unit means or whether it
should change belongs to the consumer.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from .consumer import API_VERSION, Conflict, Ref, Rule, SemanticEngine, Span, Unavailable, open_json
from .features import API_FEATURES

ADMIN = "m1-admin"
HOST = "m1-host"  # trusted host: records dialogue and attests speakers
WORKER = "m1-worker"  # performs deferred reconsideration
OUTSIDER = "m1-outsider"
UNITS = "m1-units"
DECISIONS = "m1-decisions"
UNIT_TYPES = {"unit": {"attributes": {"label": {"type": "string", "required": True}, "settled": {"type": "boolean"}}}}


def fixed_clock() -> datetime:
    return datetime(2026, 12, 9, tzinfo=timezone.utc)


def exercise(reopen: Callable[[], SemanticEngine]) -> dict:
    required = {"discovery-paging", "typed-attributes", "pinned-references", "attested-speaker", "work-records"}
    assert API_VERSION == 1 and required <= API_FEATURES
    engine = reopen()
    with engine.edit(ADMIN, engine.revision(ADMIN, UNITS)) as change:
        change.grant(HOST, UNITS, {"read", "write", "attest"})
        change.grant(WORKER, UNITS, {"read", "write"})
        change.grant(WORKER, DECISIONS, {"read", "write"})
        change.grant(OUTSIDER, DECISIONS, {"read"})
        units = change.contract("unit-spec", UNITS, (Rule("refines", "unit", "unit"),), types=UNIT_TYPES)
        change.adopt_contract(UNITS, units)
        decisions = change.contract(
            "decision-spec",
            DECISIONS,
            (Rule("relies_on", "decision", "unit", object_scope=UNITS),),
            types={"decision": {}},
            references={UNITS: units},
        )
        change.adopt_contract(DECISIONS, decisions)
    with engine.edit(HOST, engine.revision(HOST, UNITS)) as change:
        turn = change.source(
            "turn-1", UNITS, "Verified means the restore drill brought the service back.", speaker="participant-a"
        )
        unit = change.entity("verified-recovery", UNITS, "unit", attributes={"label": "verified: drill passed"})
    with engine.edit(WORKER, engine.revision(WORKER, DECISIONS)) as change:
        decision = change.entity("release-gate", DECISIONS, "decision")
        change.assertion("gate-relies", DECISIONS, "relies_on", decision, unit, ((Span(turn, 0, 8),),))

    # The meaning matures: a new unit revision and a durable reconsideration item, atomically.
    with engine.edit(HOST, engine.revision(HOST, UNITS)) as change:
        matured = change.entity(
            "verified-recovery", UNITS, "unit", attributes={"label": "verified: service recovered"}, prior=unit
        )
        item = change.work(
            "reconsider-verified-recovery-2",
            UNITS,
            {"operation": "reconsider", "change": "maturation"},
            trigger=matured,
        )
    # The same trigger delivered again (for example after a restart) writes nothing.
    before = engine.revision(HOST, UNITS)
    with engine.edit(HOST, before) as change:
        duplicate = change.work(
            "reconsider-verified-recovery-2",
            UNITS,
            {"operation": "reconsider", "change": "maturation"},
            trigger=matured,
        )
    duplicate_wrote_nothing = engine.revision(HOST, UNITS) == before

    # A fresh process discovers pending work by scope, without knowing its key.
    engine = reopen()
    pending = engine.page_latest(WORKER, UNITS, "work", status="pending", limit=8)
    claimable = pending["refs"][0]
    with engine.edit(WORKER, engine.revision(WORKER, UNITS)) as change:
        claimed = change.claim(claimable)
    stale_result = "accepted"
    try:
        with engine.edit(WORKER, engine.revision(WORKER, UNITS)) as change:
            change.complete(claimed, {"outcome": "no-change"}, expect_current=(unit,))
    except Conflict:
        stale_result = "conflict"
    with engine.edit(WORKER, engine.revision(WORKER, UNITS)) as change:
        done = change.complete(claimed, {"outcome": "no-change", "basis": "same meaning"}, expect_current=(matured,))

    latest_unit = engine.latest(WORKER, UNITS, "entity", "verified-recovery")
    try:
        engine.read(OUTSIDER, Ref("assertion", "gate-relies", 1))
        outsider = "visible"
    except Unavailable:
        outsider = "unavailable"
    return {
        "api": {"version": API_VERSION, "features": sorted(required)},
        "speaker": engine.read(HOST, turn)["attestation"],
        "unit_history": [engine.read(WORKER, ref)["attributes"]["label"] for ref in (unit, latest_unit)],
        "gate_relies_on": engine.read(WORKER, Ref("assertion", "gate-relies", 1))["object"],
        "duplicate_receipt": {
            "same_ref": duplicate == item,
            "store_revision_unchanged": duplicate_wrote_nothing,
        },
        "pending_discovered": [ref.data() for ref in pending["refs"]],
        "stale_result": stale_result,
        "work_result": engine.read(WORKER, done)["result"],
        "pending_after": [ref.data() for ref in engine.page_latest(WORKER, UNITS, "work", status="pending")["refs"]],
        "outsider_cross_model_link": outsider,
    }


def main() -> None:
    with TemporaryDirectory(prefix="tirzah-m1-consumer-") as directory:
        path = Path(directory) / "memory.json"
        result = exercise(lambda: open_json(path, administrator=ADMIN, clock=fixed_clock))
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
