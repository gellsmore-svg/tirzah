"""Run the public consumer contract against a fresh offline snapshot."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from .consumer import API_VERSION, Conflict, Rule, SemanticEngine, Span, Unavailable, open_json

ADMIN = "example-admin"
READER = "example-reader"
WORK = "example-work"
RESTRICTED = "example-restricted"


def fixed_clock() -> datetime:
    return datetime(2026, 12, 7, tzinfo=timezone.utc)


def exercise(reopen: Callable[[], SemanticEngine]) -> dict:
    engine = reopen()
    initial = engine.revision(ADMIN, WORK)
    with engine.edit(ADMIN, initial) as change:
        change.grant(READER, WORK, {"read"})
        procedure = change.source("procedure", WORK, "Measure the final count.")
        observation = change.source("observation", WORK, "Count: 2")
        audit = change.source("audit", WORK, "Audit: 2")
        private = change.source("private-observation", RESTRICTED, "Withheld trial note.")
        claim = change.entity("trial-count", WORK, "claim")
        trial = change.entity("example-trial", WORK, "trial")
        contract = change.contract(
            "verification", WORK, (Rule("reports", "claim", "trial"), Rule("qualifies", "claim", "assertion"))
        )
        change.adopt_contract(WORK, contract)
        reported = change.assertion(
            "reported-count",
            WORK,
            "reports",
            claim,
            trial,
            ((Span(observation, 0, 8), Span(procedure, 0, 7)), (Span(audit, 0, 8),)),
        )
        interpretation = change.assertion("interpretation", WORK, "qualifies", claim, reported, ((reported,),))
        first = change.mapping("verification-view", WORK, (interpretation,))
        change.select(WORK, first)

    first_revision = engine.revision(ADMIN, WORK)
    with engine.edit(ADMIN, first_revision) as change:
        corrected = change.source("observation", WORK, "Count: 1", prior=observation)
        revised_report = change.assertion(
            reported.key,
            WORK,
            "reports",
            claim,
            trial,
            ((Span(corrected, 0, 8), Span(procedure, 0, 7)),),
            prior=reported,
        )
        revised = change.assertion(
            interpretation.key,
            WORK,
            "qualifies",
            claim,
            revised_report,
            ((revised_report,),),
            prior=interpretation,
        )
        restricted_ground = change.assertion("private-report", WORK, "reports", claim, trial, ((Span(private, 0, 8),),))
        restricted = change.assertion(
            "private-interpretation", WORK, "qualifies", claim, restricted_ground, ((restricted_ground,),)
        )
        current = change.mapping(first.key, WORK, (revised, restricted), prior=first)
        change.select(WORK, current)

    engine = reopen()
    historical = engine.active(READER, WORK, at_revision=first_revision)
    active = engine.active(READER, WORK)
    try:
        engine.read(READER, restricted)
    except Unavailable as error:
        denied_result = type(error).__name__
    else:
        raise RuntimeError("A restricted interpretation was readable.")
    try:
        with engine.edit(ADMIN, first_revision):
            raise RuntimeError("A stale write was accepted.")
    except Conflict as error:
        conflict_result = type(error).__name__

    return {
        "api_version": API_VERSION,
        "historical": historical,
        "current": active,
        "evidence": [engine.read_span(READER, Span(ref, 0, 8)) for ref in (observation, corrected)],
        "denied_read": denied_result,
        "stale_edit": conflict_result,
    }


def main() -> None:
    with TemporaryDirectory(prefix="tirzah-consumer-") as directory:
        path = Path(directory) / "example.json"
        result = exercise(lambda: open_json(path, administrator=ADMIN, clock=fixed_clock))
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
