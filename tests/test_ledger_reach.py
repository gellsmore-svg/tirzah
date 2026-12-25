"""What changed, and what it reaches. The ledger follows; it does not judge."""

from __future__ import annotations

import json
import random

import pytest

from tirzah.ledger import Ledger, LedgerError
from tirzah.record_log import PositionLost, RecordLog

BY = {"authority": "tester", "provenance": {"source": "fixture"}}


@pytest.fixture(params=["ledger", "record log"])
def held(tmp_path, request):
    if request.param == "ledger":
        store = Ledger(tmp_path / "ledger.sqlite")
    else:
        store = RecordLog.open(tmp_path / "log")
    store.create_instance("one", config={"consumer": "test"}, authority="tester")
    yield store
    store.close()


def _things(store, *names):
    for name in names:
        store.put_entity("one", name, "thing", {}, **BY)


def _link(store, name, subject, predicate, target):
    store.add_assertion("one", name, subject_id=subject, predicate=predicate, object_id=target,
                        epistemic_class="accepted", **BY)


def _ids(found):
    return [item["entity_id"] for item in found["items"]]


def test_a_change_reaches_unlike_things_through_the_named_relations(held):
    """Evidence, a belief, a decision, a requirement, a process and a task, in one consumer's own words."""
    _things(held, "evidence", "belief", "decision", "requirement", "process", "task", "aside")
    _link(held, "l1", "belief", "grounded_on", "evidence")
    _link(held, "l2", "decision", "rests_on", "belief")
    _link(held, "l3", "decision", "leads_to", "requirement")
    _link(held, "l4", "process", "rests_on", "requirement")
    _link(held, "l5", "task", "rests_on", "process")
    _link(held, "l6", "aside", "mentions", "belief")
    follow = [("grounded_on", "in"), ("rests_on", "in"), ("leads_to", "out")]
    found = held.reach("one", ["evidence"], follow)
    assert _ids(found) == ["evidence", "belief", "decision", "requirement", "process", "task"]
    assert found["complete"] is True
    by = {item["entity_id"]: item for item in found["items"]}
    path, at = [], "task"
    while by[at]["before"]:
        path.append(by[at]["before"]["assertion_id"])
        at = by[at]["before"]["entity_id"]
    assert path == ["l5", "l4", "l3", "l2", "l1"]
    assert _ids(held.reach("one", ["evidence"], follow, stop=["decision"])) == ["evidence", "belief"]


def test_cycles_end_second_paths_are_kept_and_limits_are_admitted(held):
    _things(held, "a", "b", "c", "d")
    for name, subject, target in (("l1", "b", "a"), ("l2", "c", "a"), ("l3", "d", "b"), ("l4", "d", "c"), ("l5", "a", "d")):
        _link(held, name, subject, "needs", target)
    found = held.reach("one", ["a"], [("needs", "in")])
    assert _ids(found) == ["a", "b", "c", "d"]
    assert [step["assertion_id"] for step in found["items"][3]["reached_from"]] == ["l3", "l4"]
    near = held.reach("one", ["a"], [("needs", "in")], max_depth=1)
    assert (_ids(near), near["complete"]) == (["a", "b", "c"], False)
    few = held.reach("one", ["a"], [("needs", "in")], limit=2)
    assert (_ids(few), few["complete"]) == (["a", "b"], False)
    held.retract("one", "l3", **BY)
    held.retract("one", "l4", **BY)
    assert _ids(held.reach("one", ["a"], [("needs", "in")])) == ["a", "b", "c"]
    for bad in ({"follow": []}, {"follow": [("needs", "both")]}, {"start_ids": ["nothing"]}, {"limit": 0}, {"max_depth": 0}):
        with pytest.raises(LedgerError):
            held.reach("one", **{"start_ids": ["a"], "follow": [("needs", "in")], **bad})


def test_several_starts_are_held_to_the_limit_and_the_rest_are_named(held):
    """Independently reported: with several starts, more entities came back than the limit allowed."""
    _things(held, *"abcdef")
    _link(held, "l1", "e", "needs", "a")
    _link(held, "l2", "f", "needs", "d")
    found = held.reach("one", ["a", "b", "c", "d"], [("needs", "in")], limit=2)
    assert _ids(found) == ["a", "b"]
    assert (found["complete"], found["cut_by"]) == (False, ["limit"])
    assert (found["starts_left_out"], found["unfollowed"]) == (["c", "d"], ["a"])
    for limit in range(1, 8):
        found = held.reach("one", ["a", "b", "c", "d"], [("needs", "in")], limit=limit)
        assert len(found["items"]) == min(limit, 6)
        assert found["complete"] is (limit >= 6)
    # Exactly at the limit, with nothing beyond, the result is whole.
    assert held.reach("one", ["b", "c"], [("needs", "in")], limit=2)["complete"] is True


def test_one_start_reached_from_another_keeps_that_path(held):
    _things(held, "a", "b", "c")
    _link(held, "l1", "b", "needs", "a")
    _link(held, "l2", "c", "needs", "b")
    _link(held, "l3", "a", "needs", "c")
    found = {item["entity_id"]: item for item in held.reach("one", ["a", "b"], [("needs", "in")])["items"]}
    assert [(found[name]["depth"], found[name]["before"]) for name in "ab"] == [(0, None), (0, None)]
    assert [step["assertion_id"] for step in found["b"]["reached_from"]] == ["l1"]
    assert [step["assertion_id"] for step in found["a"]["reached_from"]] == ["l3"]
    # Direction is kept: the other way round, other things are reached.
    assert _ids(held.reach("one", ["b"], [("needs", "out")], max_depth=1)) == ["b", "a"]


def test_an_incomplete_result_says_why_and_where(held):
    _things(held, "a", "b", "c", "d")
    for name, subject, target in (("l1", "b", "a"), ("l2", "c", "b"), ("l3", "d", "a")):
        _link(held, name, subject, "needs", target)
    near = held.reach("one", ["a"], [("needs", "in")], max_depth=1)
    assert (near["complete"], near["cut_by"], near["unfollowed"]) == (False, ["max_depth"], ["b"])
    kept_out = held.reach("one", ["a", "c"], [("needs", "in")], stop=["b", "c"])
    assert (_ids(kept_out), kept_out["complete"], kept_out["stopped_at"]) == (["a", "d"], True, ["b", "c"])
    assert held.reach("one", ["a"], [("needs", "in")], max_depth=2)["complete"] is True


def test_reach_agrees_with_a_plain_search_on_random_graphs(held):
    chance = random.Random(5)
    names = [f"n{number}" for number in range(500)]
    edges = [(chance.choice(names), chance.choice(names)) for _ in range(900)]
    with held.transaction():
        _things(held, *names)
        for number, (subject, target) in enumerate(edges):
            _link(held, f"l{number:04d}", subject, "needs", target)
    for start in chance.sample(names, 10):
        depth, frontier = {start: 0}, [start]
        while frontier:
            following = []
            for near in frontier:
                for subject, target in edges:
                    if target == near and subject not in depth:
                        depth[subject] = depth[near] + 1
                        following.append(subject)
            frontier = following
        found = held.reach("one", [start], [("needs", "in")])
        assert {item["entity_id"]: item["depth"] for item in found["items"]} == depth


def test_changes_lists_only_what_was_written_since(held):
    _things(held, "a", "b")
    seen = held.instance_revision("one")
    assert held.changes("one", seen)["entities"] == []
    held.add_assertion("one", "s1", subject_id="a", predicate="says", literal="first", epistemic_class="inferred", **BY)
    held.supersede("one", "s1", replacement_id="s2", literal="second", epistemic_class="inferred", **BY)
    _link(held, "l1", "b", "rests_on", "a")
    held.retract("one", "l1", **BY)
    found = held.changes("one", seen)
    assert [row["assertion_id"] for row in found["assertions"]] == ["s1", "s2", "l1"]
    assert found["assertions"][1]["supersedes"] == "s1"
    assert [row["assertion_id"] for row in found["retractions"]] == ["l1"]
    assert found["through"] == found["current"] == held.instance_revision("one")
    # In parts, nothing is missed and nothing is repeated.
    at, parts = seen, []
    while at < found["current"]:
        step = held.changes("one", at, through=at + 1)
        parts += [row["assertion_id"] for row in step["assertions"]]
        at = step["through"]
    assert parts == ["s1", "s2", "l1"]
    with pytest.raises(LedgerError):
        held.changes("one", 999)
    # A bound before the start would send the reader back over what it already took.
    with pytest.raises(LedgerError):
        held.changes("one", 3, through=1)
    assert held.changes("one", 3, through=3)["through"] == 3


def test_a_changed_source_leads_to_what_rests_on_it(held):
    """The two together: evidence gains a successor, and what relied on it is found with its path."""
    _things(held, "source", "reading", "plan")
    held.add_assertion("one", "v1", subject_id="source", predicate="content", literal="8 mm", epistemic_class="accepted", **BY)
    _link(held, "l1", "reading", "rests_on", "source")
    _link(held, "l2", "plan", "rests_on", "reading")
    seen = held.instance_revision("one")
    held.supersede("one", "v1", replacement_id="v2", literal="6 mm", epistemic_class="accepted", **BY)
    changed = {row["subject_id"] for row in held.changes("one", seen)["assertions"] if row["supersedes"]}
    assert _ids(held.reach("one", changed, [("rests_on", "in")])) == ["source", "reading", "plan"]
    # Following changes nothing.
    assert held.instance_revision("one") == seen + 1


def test_changes_since_a_revision_do_not_read_every_row(tmp_path):
    """The cost of taking up one change must not grow with everything written before it."""
    ledger = Ledger(tmp_path / "ledger.sqlite")
    asked = []
    ledger._conn.set_trace_callback(asked.append)
    ledger.create_instance("one", config={"consumer": "test"}, authority="tester")
    _things(ledger, "a", "b")
    asked.clear()
    ledger.changes("one", 1)
    ledger._conn.set_trace_callback(None)
    ranged = [sql for sql in asked if "revision >" in sql]
    assert len(ranged) == 3
    for sql in ranged:
        plan = [row[-1] for row in ledger._conn.execute(f"EXPLAIN QUERY PLAN {sql}")]
        assert any("revision>" in line for line in plan), plan
        assert not any("TEMP B-TREE" in line for line in plan), plan
    ledger.close()


def test_a_restored_log_is_not_taken_for_the_one_that_was_read(tmp_path):
    """The revision number alone cannot tell. Restored from a backup and written to again, it comes round once more."""
    log = RecordLog.open(tmp_path / "log")
    log.create_instance("one", config={"consumer": "test"}, authority="tester")
    log.create_instance("other", config={"consumer": "test"}, authority="tester")
    assert log.position("one") == {"revision": 0, "commit": None}
    _things(log, "a")
    backup = log.log_path.read_bytes()
    _things(log, "b")
    at = log.position("one")
    _things(log, "b")  # the same again changes nothing, so the position stands
    log.put_entity("other", "x", "thing", {}, **BY)
    assert log.position("one") == at
    _things(log, "c")
    found = log.changes("one", at["revision"], commit=at["commit"])
    assert [row["entity_id"] for row in found["entities"]] == ["c"]
    log.close()
    (tmp_path / "log" / "records.jsonl").write_bytes(backup)
    restored = RecordLog.open(tmp_path / "log")
    with pytest.raises(LedgerError):  # it has not got that far
        restored.changes("one", at["revision"], commit=at["commit"])
    _things(restored, "z", "c")
    assert [row["entity_id"] for row in restored.changes("one", at["revision"])["entities"]] == ["c"]  # "z" is missed
    with pytest.raises(PositionLost):
        restored.changes("one", at["revision"], commit=at["commit"])
    restored.close()


def test_a_log_written_before_commits_had_an_identity_is_still_read(tmp_path):
    log = RecordLog.open(tmp_path / "log")
    log.create_instance("one", config={"consumer": "test"}, authority="tester")
    _things(log, "a")
    log.close()
    path = tmp_path / "log" / "records.jsonl"
    old = [json.loads(line) for line in path.read_text().splitlines()]
    path.write_text("".join(json.dumps({k: v for k, v in row.items() if k not in {"id", "revisions"}}) + "\n" for row in old))
    log = RecordLog.open(tmp_path / "log")
    assert log.position("one") == {"revision": 1, "commit": None}
    _things(log, "b")
    assert log.position("one")["commit"]
    assert [row["entity_id"] for row in log.changes("one", 1)["entities"]] == ["b"]
    assert log.verify()["matches"]
    log.close()
