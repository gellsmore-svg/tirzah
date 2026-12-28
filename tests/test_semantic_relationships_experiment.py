"""Relationships as things with an identity and meanings of their own."""

from __future__ import annotations

import itertools
from datetime import datetime, timedelta, timezone

import pytest

from tirzah.experimental.consumer import open_json
from tirzah.experimental.features import API_FEATURES
from tirzah.experimental.semantic_engine import Bounds, Conflict, ContractViolation, Denied, Ref, Span, Unavailable

ADMIN, SCOPE, HIDDEN = "admin", "graph", "hidden"


@pytest.fixture
def engine(tmp_path):
    ticks = itertools.count()
    return open_json(tmp_path / "state.json", administrator=ADMIN,
                     clock=lambda: datetime(2026, 12, 28, tzinfo=timezone.utc) + timedelta(minutes=next(ticks)))


def edit(engine, act):
    with engine.edit(ADMIN, engine.revision(ADMIN, SCOPE)) as change:
        return act(change)


def things(engine, *names, scope=SCOPE):
    return edit(engine, lambda change: [change.source(name, scope, f"What {name} says.") for name in names])


def join(engine, key, a, b, label="bears on", **about):
    about = {"meaning": f"{label}, in full", "because": "It was noticed.", **about}
    return edit(engine, lambda change: change.relationship(key, SCOPE, a, b, label=label, **about))


def test_the_same_two_things_can_be_joined_in_several_ways_that_each_mean_something(engine):
    a, b = things(engine, "a", "b")
    one = join(engine, "r1", a, b, "explains", meaning="The first gives the mechanism of the second.")
    two = join(engine, "r2", a, b, "embarrasses", meaning="The first was denied by those who hold the second.")
    found = engine.relationships_of(ADMIN, SCOPE, a)["relationships"]
    assert [row["ref"] for row in found] == [one.data(), two.data()]
    assert {row["accounts"][0]["meaning"] for row in found} == {
        "The first gives the mechanism of the second.", "The first was denied by those who hold the second."}
    assert "semantic-relationships-1" in API_FEATURES


def test_a_meaning_evolves_in_one_context_and_stays_in_the_others(engine):
    a, b = things(engine, "a", "b")
    first = join(engine, "r", a, b, "is like", context="in mechanics", perspective="Ada")
    second = join(engine, "r", a, b, "is unlike", context="in ethics", perspective="Ada", prior=first)
    third = join(engine, "r", a, b, "shares a form with", context="in mechanics", perspective="Ada", prior=second, because="The likeness was only of form.")
    accounts = {row["context"]: row["label"] for row in engine.read(ADMIN, third)["accounts"]}
    assert accounts == {"in mechanics": "shares a form with", "in ethics": "is unlike"}
    assert engine.read(ADMIN, first)["accounts"][0]["label"] == "is like"  # nothing earlier was altered
    newest, middle, oldest = engine.relationship_history(ADMIN, third)
    assert newest["changed"][0]["context"] == "in mechanics" and newest["unchanged"] == 1
    assert newest["changed"][0]["changes"]["label"] == {"before": "is like", "after": "shares a form with"}
    assert newest["because"] == "The likeness was only of form."
    assert middle["added"][0]["label"] == "is unlike" and oldest["before"] is None


def test_two_people_can_understand_one_relationship_differently_and_one_can_withdraw(engine):
    a, b = things(engine, "a", "b")
    ada = join(engine, "r", a, b, "proves", perspective="Ada")
    both = join(engine, "r", a, b, "suggests", perspective="Ben", prior=ada)
    left = edit(engine, lambda change: change.withdraw_account(both, perspective="Ada", because="Ada saw a gap."))
    rows = {row["perspective"]: (row["label"], row["standing"]) for row in engine.read(ADMIN, left)["accounts"]}
    assert rows == {"Ada": ("proves", "withdrawn"), "Ben": ("suggests", "stated")}
    with pytest.raises(ContractViolation):
        edit(engine, lambda change: change.withdraw_account(left, perspective="Ada", because="Again."))


def test_a_relationship_can_be_about_a_relationship_and_be_classified_without_that_being_its_meaning(engine):
    a, b, sort, sense = things(engine, "a", "b", "analogy", "sense")
    r = join(engine, "r", a, b, "is mapped onto", uses=(sense,))
    kind = join(engine, "r-kind", r, sort, "is understood as", context="among the uses of comparison")
    doubt = join(engine, "r-doubt", b, r, "strains")
    found = engine.relationships_of(ADMIN, SCOPE, r)["relationships"]
    assert {tuple(row["ref"]) for row in found} == {tuple(kind.data()), tuple(doubt.data())}
    assert engine.read(ADMIN, r)["accounts"][0]["uses"] == [sense.data()]
    assert [row["ref"][1] for row in engine.relationships_of(ADMIN, SCOPE, sense, role="cited")["relationships"]] == ["r"]


def test_the_ends_are_kept_for_good_and_a_later_revision_of_an_end_is_disclosed(engine):
    a, b, c = things(engine, "a", "b", "c")
    r = join(engine, "r", a, b)
    with pytest.raises(ContractViolation, match="another relationship"):
        join(engine, "r", a, c, prior=r)
    later = edit(engine, lambda change: change.source("a", SCOPE, "Something else.", prior=a))
    row, = engine.relationships_of(ADMIN, SCOPE, later)["relationships"]
    assert row["revised_since"] == ["subject"] and row["subject"] == a.data()
    again = join(engine, "r", later, b, prior=r, because="It still holds of the new wording.")
    assert engine.relationships_of(ADMIN, SCOPE, later)["relationships"][0]["revised_since"] == []
    assert engine.relationship_history(ADMIN, again)[0]["ends_revised"] == {"subject": {"before": a.data(), "after": later.data()}}


def test_an_earlier_state_of_the_graph_can_be_read(engine):
    a, b = things(engine, "a", "b")
    r = join(engine, "r", a, b, "supports")
    then = engine.read(ADMIN, r)["recorded_at"]
    changed = join(engine, "r", a, b, "undermines", prior=r)
    edit(engine, lambda change: change.retire_relationship(changed, because="They turned out to be unrelated."))
    assert engine.relationships_of(ADMIN, SCOPE, a)["relationships"] == []
    assert engine.relationships_of(ADMIN, SCOPE, a, as_of=then)["relationships"][0]["accounts"][0]["label"] == "supports"
    assert engine.relationships_of(ADMIN, SCOPE, a, include_retired=True)["relationships"][0]["status"] == "retired"
    assert engine.relationships_of(ADMIN, SCOPE, a, as_of="2020")["relationships"] == []


def test_consequences_follow_what_carries_and_disclose_what_was_left_out(engine):
    premise, claim, further, aside = things(engine, "premise", "claim", "further", "aside")
    join(engine, "r1", premise, claim, "underlies", carries="to_object")
    r2 = join(engine, "r2", claim, further, "leads to", carries="to_object")
    join(engine, "r3", claim, aside, "was said beside")
    join(engine, "r4", aside, r2, "comments on")
    found = engine.consequences(ADMIN, SCOPE, (premise,))
    reached = {item["thing"][1]: item for item in found["items"]}
    assert found["complete"] and set(reached) == {"r1", "claim", "r2", "r3", "further", "r4"}  # not "aside", which nothing carries to
    assert [step["to"][1] for step in reached["further"]["path"]] == ["claim", "further"]
    assert reached["claim"]["path"][0]["through"]["label"] == "underlies"
    assert engine.consequences(ADMIN, SCOPE, (further,))["items"][0]["thing"] == ["relationship", "r2"]
    short = engine.consequences(ADMIN, SCOPE, (premise,), depth=1)
    assert not short["complete"] and {row["why"] for row in short["not_followed"]} == {"depth"}
    for bound in ({"limit": 2}, {"fanout": 1}):
        assert not engine.consequences(ADMIN, SCOPE, (premise,), **bound)["complete"]


def test_a_changed_relationship_or_definition_bears_on_what_it_carries_to(engine):
    a, b, sense = things(engine, "a", "b", "sense")
    r = join(engine, "r", a, b, carries="to_object", uses=(sense,))
    assert [item["thing"][1] for item in engine.consequences(ADMIN, SCOPE, (r,))["items"]] == ["b"]
    assert [item["thing"][1] for item in engine.consequences(ADMIN, SCOPE, (sense,))["items"]] == ["r", "b"]
    edit(engine, lambda change: change.withdraw_account(r, because="It no longer holds."))
    assert engine.consequences(ADMIN, SCOPE, (sense,))["items"] == []


def test_loops_end(engine):
    a, b = things(engine, "a", "b")
    join(engine, "r1", a, b, carries="both")
    join(engine, "r2", b, a, carries="both")
    found = engine.consequences(ADMIN, SCOPE, (a,), depth=8)
    assert found["complete"] and {item["thing"][1] for item in found["items"]} == {"b", "r1", "r2"}


def test_what_may_not_be_read_is_not_disclosed(engine):
    a, b = things(engine, "a", "b")
    hidden, = things(engine, "secret", scope=HIDDEN)
    join(engine, "open", a, b)
    join(engine, "closed", a, hidden, carries="to_object")

    def grant(change):
        change.grant("reader", SCOPE, {"read"})
    edit(engine, grant)
    assert [row["ref"][1] for row in engine.relationships_of("reader", SCOPE, a)["relationships"]] == ["open"]
    assert [item["thing"][1] for item in engine.consequences("reader", SCOPE, (a,))["items"]] == ["open"]
    with pytest.raises(Unavailable):
        engine.relationships_of("reader", SCOPE, hidden)
    with pytest.raises(Denied), engine.edit("reader", engine.revision(ADMIN, SCOPE)):
        pass


def test_unclear_or_oversized_relationships_are_refused(engine):
    a, b = things(engine, "a", "b")
    r = join(engine, "r", a, b)
    for wrong, about in ((ValueError, {"meaning": " "}), (ValueError, {"because": ""}), (ValueError, {"carries": "sideways"}),
                         (ValueError, {"standing": "withdrawn"}), (Bounds, {"label": "x" * 241}), (Conflict, {}),
                         (ContractViolation, {"grounds": (Span(a, 0, 999),)}), (ContractViolation, {"uses": ("a",)})):
        with pytest.raises(wrong):
            join(engine, "r", a, b, **about)
    with pytest.raises(ContractViolation, match="itself"):
        join(engine, "r", a, b, prior=r, grounds=(r,))
    now = r
    for number in range(15):
        now = join(engine, "r", a, b, context=f"case {number}", prior=now)
    with pytest.raises(Bounds):
        join(engine, "r", a, b, context="one more", prior=now)
    assert engine.list_latest(ADMIN, SCOPE, "relationship") == (now,)
    assert engine.read(ADMIN, now)["status"] == "active" and Ref("relationship", "r", 16) == now


def test_paging_covers_every_relationship_once(engine):
    a, *rest = things(engine, "a", *(f"b{number}" for number in range(5)))
    for number, other in enumerate(rest):
        join(engine, f"r{number}", a, other)
    seen, after = [], None
    while True:
        page = engine.relationships_of(ADMIN, SCOPE, a, limit=2, after=after)
        seen += [row["ref"][1] for row in page["relationships"]]
        if (after := page["next"]) is None:
            break
    assert seen == ["r0", "r1", "r2", "r3", "r4"]
