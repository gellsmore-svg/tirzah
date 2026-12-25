import pytest

from tirzah.experimental.consumer import Bounds, Conflict, Ref, Rule, Span, Unavailable, open_json


def seed(tmp_path):
    path = tmp_path / "mind.json"
    db = open_json(path, administrator="host")
    with db.edit("host", db.revision("host", "memory")) as tx:
        tx.grant("reader", "memory", {"read", "write"})
        tx.grant("reader", "restricted", {"read"})
        contract = tx.contract("memory-contract", "memory", (
            Rule("constrains", "position", "finding"),
            Rule("reopens", "finding", "position"),
        ), types={
            "position": {"attributes": {"assessment": {"type": "string"}}},
            "finding": {"attributes": {"detail": {"type": "string"}}},
        })
        tx.adopt_contract("memory", contract)
        query = tx.source("anchor", "memory", "The thermal run reported a valve signal.")
        observed = tx.source("actual", "memory", "An independent witness documented calibration drift.")
        hidden = tx.source("private", "restricted", "A restricted business development plan.")
        unrelated = tx.entity("unrelated", "memory", "finding")
        position = tx.entity("speculative", "memory", "position", attributes={"assessment": "inquiry-worthy"})
        finding = tx.entity("calibration", "memory", "finding", attributes={"detail": "repeat measurement"})
        private_target = tx.entity("aaa-protected-target", "memory", "finding")
        protected = tx.assertion("aaa-protected-path", "memory", "constrains", position, private_target,
                                 ((Span(query, 0, 7), Span(hidden, 0, 5)),))
        link = tx.assertion("verified-path", "memory", "constrains", position, finding,
                            ((Span(query, 0, 7), Span(observed, 0, 14)),))
        reverse = tx.assertion("cycle", "memory", "reopens", finding, position, ((link,),))
    return path, db, query, observed, position, finding, link, reverse, protected, private_target, unrelated


def test_relational_recall_finds_dissimilar_ground_with_exact_provenance(tmp_path):
    path, db, query, observed, position, finding, link, _, _, _, unrelated = seed(tmp_path)
    lexical = db.search_sources("reader", "memory", "thermal valve")
    assert [span.source for span in lexical] == [query]
    db = open_json(path, administrator="host")
    related = db.related("reader", "memory", lexical[0].source, relation="constrains", depth=2, limit=8)
    selected = {tuple(hit["ref"]): hit for hit in related}
    assert tuple(unrelated.data()) not in selected
    path = selected[tuple(observed.data())]["path"]
    assert [hop["assertion"] for hop in path] == [link.data(), link.data()]
    assert [hop["relation"] for hop in path] == ["constrains", "constrains"]
    assertion, source = db.read_exact("reader", link, observed)
    assert assertion["object"] == finding.data()
    assert assertion["subject"] == position.data()
    assert assertion["ground_groups"][0][1] == {"ref": source["ref"], "span": [0, 14]}


def test_grants_filter_transitive_closure_before_fanout_and_direction(tmp_path):
    _, db, query, _, position, finding, _, reverse, protected, private_target, _ = seed(tmp_path)
    before = db.related("reader", "memory", query, direction="outgoing", depth=1, fanout=1)
    assert before[0]["ref"] == protected.data()  # key sorts ahead of the readable path
    with db.edit("host", db.revision("host", "memory")) as tx:
        tx.grant("reader", "restricted", set())
    after = db.related("reader", "memory", query, direction="outgoing", depth=1, fanout=1)
    assert len(after) == 1 and after[0]["ref"][1] == "verified-path"
    assert all(hit["ref"] != private_target.data() for hit in db.related("reader", "memory", position, depth=4))
    assert db.related("reader", "memory", query, direction="incoming") == ()
    found = db.related("reader", "memory", finding, direction="outgoing", relation="reopens", depth=4)
    assert found == ({"ref": position.data(), "path": [
        {"from": finding.data(), "to": position.data(), "assertion": reverse.data(), "relation": "reopens"}
    ]},)
    for missing in (protected, Ref("assertion", "absent", 1)):
        with pytest.raises(Unavailable, match="Requested material is unavailable."):
            db.related("reader", "memory", missing, include_history=True)


def test_history_stays_exact_after_a_correction_and_portable_publication_cas(tmp_path):
    path, db, query, observed, position, _, link, _, _, _, _ = seed(tmp_path)
    with db.edit("host", db.revision("host", "memory")) as tx:
        tx.grant("reader", "restricted", set())
        replacement = tx.source(observed.key, "memory", "The gauge was recalibrated.", prior=observed)
    assert db.related("reader", "memory", query) == ()
    with pytest.raises(Unavailable):
        db.related("reader", "memory", observed)
    historical = db.related("reader", "memory", observed, include_history=True)
    assert historical[0]["ref"] == link.data()
    assert replacement.data() not in [hit["ref"] for hit in historical]
    current = db.revision("reader", "memory")
    with pytest.raises(Conflict):
        with db.edit("reader", current) as tx:
            tx.require_current(link)
            tx.entity("stale-publication", "memory", "finding")
    with pytest.raises(Conflict):
        with db.edit("reader", current) as tx:
            tx.require_current(position, replacement)
            tx.entity(position.key, "memory", "position", prior=position, attributes={"assessment": "deferred"})
            other = open_json(path, administrator="host")
            with other.edit("host", other.revision("host", "memory")) as competing:
                competing.grant("reader", "memory", {"read"})
    assert db.latest("reader", "memory", "entity", position.key) == position
    with db.edit("host", db.revision("host", "memory")) as tx:
        tx.grant("reader", "memory", {"read", "write"})
    with db.edit("reader", db.revision("reader", "memory")) as tx:
        tx.require_current(position, replacement)
        deferred = tx.entity(position.key, "memory", "position", prior=position,
                             attributes={"assessment": "deferred; retain calibration finding"})
        finding = tx.entity("new-finding", "memory", "finding", attributes={"detail": "repeat when a witness is present"})
        reopening = tx.assertion("reopening-evidence", "memory", "reopens", finding, deferred, ((Span(replacement, 0, 9),),))
    db = open_json(path, administrator="host")
    assert db.read("reader", position)["attributes"]["assessment"] == "inquiry-worthy"
    assert db.read("reader", deferred)["attributes"]["assessment"] == "deferred; retain calibration finding"
    assert db.related("reader", "memory", finding, direction="outgoing")[0]["path"][0]["assertion"] == reopening.data()
    assert db.page_latest("reader", "memory", "work")["refs"] == ()
    with pytest.raises(Bounds):
        db.related("reader", "memory", query, depth=5)


def test_exact_batch_rechecks_authority_and_global_key_limit(tmp_path):
    _, db, query, _, _, _, _, _, _, _, _ = seed(tmp_path)
    hidden = Ref("source", "private", 1)
    with db.edit("host", db.revision("host", "memory")) as tx:
        tx.grant("reader", "restricted", set())
    with pytest.raises(Unavailable):
        db.read_exact("reader", query, hidden)
    with pytest.raises(Unavailable):
        db.read_exact("reader", query, scopes=("memory", "restricted"))
    with pytest.raises(Unavailable):
        with db.edit("reader", db.revision("reader", "memory")) as tx:
            tx.require_current(hidden)
    # Legacy explicit keys are global. A scope-owned input key avoids honest collisions;
    # callers should still use opaque host-allocated identities for untrusted inputs.
    with pytest.raises(Unavailable):
        with db.edit("reader", db.revision("reader", "memory")) as tx:
            tx.source("private", "memory", "A candidate with the same key.")
    with db.edit("reader", db.revision("reader", "memory")) as tx:
        assert tx.source("memory-private", "memory", "A separate scoped candidate.").key == "memory-private"


def test_multi_seed_uses_one_snapshot_and_atomically_rechecks_current_paths(tmp_path, monkeypatch):
    _, db, query, witness, _, _, link, _, protected, _, _ = seed(tmp_path)
    with db.edit("host", db.revision("host", "memory")) as tx:
        tx.grant("reader", "restricted", set())
    snapshots = []
    take_snapshot = db._snapshot

    def snapshot(principal):
        result = take_snapshot(principal)
        snapshots.append(result)
        return result

    monkeypatch.setattr(db, "_snapshot", snapshot)
    first, second = db.related_many("reader", "memory", (query, witness), depth=2)
    assert len(snapshots) == 1
    assert any(item["ref"] == witness.data() for item in first)
    assert any(item["ref"] == query.data() for item in second)
    assert all(item["ref"] != protected.data() for item in first)
    assert db.read_exact("reader", link, witness, current=True)
    with db.edit("host", db.revision("host", "memory")) as tx:
        tx.source(witness.key, "memory", "A corrected reading.", prior=witness)
    assert db.read_exact("reader", link, witness)[0]["ref"] == link.data()
    with pytest.raises(Unavailable):
        db.read_exact("reader", link, witness, current=True)
    with pytest.raises(Unavailable):
        db.related_many("reader", "memory", (query, witness))


def test_reasserted_relationship_uses_revised_source_and_retains_the_original(tmp_path):
    path, db, query, witness, position, finding, original, *_ = seed(tmp_path)
    with db.edit("host", db.revision("host", "memory")) as tx:
        revised = tx.source(query.key, "memory", "The thermal run now has separate checks.", prior=query)
        current = tx.assertion(original.key, "memory", "constrains", position, finding,
                               ((Span(revised, 0, 11), Span(witness, 0, 14)),), prior=original)
    fresh = open_json(path, administrator="host")
    hits, = fresh.related_many("reader", "memory", (revised,), relation="constrains", depth=2)
    hit = next(item for item in hits if item["ref"] == witness.data())
    assert all(hop["assertion"] == current.data() for hop in hit["path"])
    assert fresh.read_exact("reader", current, revised, witness, current=True)
    previous, = fresh.read_exact("reader", original)
    assert previous["ground_groups"][0][0] == {"ref": query.data(), "span": [0, 7]}
    with pytest.raises(Unavailable):
        fresh.read_exact("reader", original, current=True)
