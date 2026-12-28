"""Relationships that have an identity and a meaning of their own.

An ``assertion`` says that a declared relation holds between two typed things. A ``relationship`` is a thing in itself.
It joins two things for good, and what it means is said in words, as an account. It may have several accounts at once,
because it can mean one thing in one context and another in the next, or be understood differently by two people.
Revising one account leaves the others as they were. Every revision is kept.

Nothing here holds a vocabulary. What sort of relationship it is can be said by another relationship, from this one to
whatever stands for that sort. ``uses`` names the exact definitions that the words of an account rely on, which is a
different statement from classifying it.

``carries`` is the only structural hint. It says whether a change at one end bears on the other, so that consequences
can be followed without anyone having to know every sort of relationship in advance.
"""

from __future__ import annotations

from collections import deque

from .semantic_store import Bounds

MAX_ACCOUNTS = 16
ENDPOINTS = ("source", "entity", "assertion", "relationship")
CARRIES = ("neither", "to_object", "to_subject", "both")
LIMITS = {"label": 240, "meaning": 8000, "context": 1000, "perspective": 200, "because": 2000}
SAID = ("label", "meaning", "standing", "carries", "uses", "grounds")


def words(value, name: str, *, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"A relationship's {name} must be said in words.")
    if len(value) > LIMITS[name]:
        raise Bounds(f"A relationship's {name} may have at most {LIMITS[name]} characters.")
    return value.strip()


def held_in(account: dict) -> tuple[str | None, str | None]:
    """What tells one account from another: the context it holds in, and whose understanding it is."""
    return account["context"], account["perspective"]


def place(accounts: list[dict], context: str | None, perspective: str | None) -> int | None:
    return next((at for at, row in enumerate(accounts) if held_in(row) == (context, perspective)), None)


def compare(before: dict | None, after: dict) -> dict:
    """What differs in meaning between two revisions of one relationship. Nothing is inferred from the wording."""
    earlier = {held_in(row): row for row in (before or {"accounts": []})["accounts"]}
    later = {held_in(row): row for row in after["accounts"]}

    def named(key):
        return {"context": key[0], "perspective": key[1]}

    changed = []
    for key, row in later.items():
        if key in earlier and (parts := {part: {"before": earlier[key][part], "after": row[part]}
                                         for part in SAID if earlier[key][part] != row[part]}):
            changed.append({**named(key), "changes": parts})
    found = {
        "before": before["ref"] if before else None, "after": after["ref"], "because": after["change"]["because"],
        "added": [{**named(key), "label": row["label"], "meaning": row["meaning"]} for key, row in later.items() if key not in earlier],
        "changed": changed,
        "unchanged": sum(earlier.get(key) is not None and all(earlier[key][part] == row[part] for part in SAID) for key, row in later.items()),
    }
    ends = {side: {"before": before[side], "after": after[side]} for side in ("subject", "object") if before and before[side] != after[side]}
    if ends:  # the same things, looked at again in a later revision
        found["ends_revised"] = ends
    if before and before["status"] != after["status"]:
        found["status"] = {"before": before["status"], "after": after["status"]}
    return found


def bearing(account: dict) -> set[str]:
    """The ends that a change to the other end bears on."""
    return {"to_object": {"object"}, "to_subject": {"subject"}, "both": {"subject", "object"}}.get(account["carries"], set())


def _next(at, rows, own):
    """The things that a change at one identity bears on directly, each with how, and the account that says so."""
    for entry, roles in rows:
        yield ("relationship", entry["ref"][1]), "is said of it" if roles & {"subject", "object"} else "relies on it", None
    for entry, ends in [*((entry, roles) for entry, roles in rows), *([(own, None)] if own else [])]:
        for account in entry["accounts"]:
            if account["standing"] == "withdrawn":
                continue
            for end in sorted(bearing(account)):
                # Across a relationship from its other end, or from the relationship itself, whose meaning is what carries.
                if ends is None or ("object" if end == "subject" else "subject") in ends:
                    yield tuple(entry[end][:2]), "bears on", {
                        "relationship": entry["ref"], "label": account["label"], "context": account["context"], "perspective": account["perspective"]}


def follow(starts, touching, itself, *, depth: int, limit: int, fanout: int) -> dict:
    """What a change to some things may bear on, nearest first, each with the way there.

    ``touching`` gives, for one identity, the current relationships it plays a part in, as ``(entry, roles)``, and ``itself``
    the current record of a relationship. A change to a thing always bears on a relationship about it, since that was said
    of the thing as it was. It bears on the other end only where an account that still holds says that it carries.
    ``complete`` is false when a bound left something out, and ``not_followed`` says where.
    """
    seen, pending, items, cut = set(starts), deque((start, ()) for start in starts), [], []
    while pending:
        at, way = pending.popleft()
        added = 0
        for target, how, by in _next(at, touching(at), itself(at)):
            if target in seen:
                continue
            why = "depth" if len(way) == depth else "limit" if len(items) == limit else "fanout" if added == fanout else None
            if why:
                cut.append({"thing": list(at), "why": why})
                break
            step = {"from": list(at), "to": list(target), "as": how, **({"through": by} if by else {})}
            seen.add(target)
            items.append({"thing": list(target), "depth": len(way) + 1, "path": [*way, step]})
            pending.append((target, (*way, step)))
            added += 1
    return {"complete": not cut, "items": items, "not_followed": cut[:32]}
