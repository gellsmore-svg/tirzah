import pytest

from tirzah.experimental.consumer import Bounds, Conflict, Unavailable, open_json


def test_reopen_search_recheck_and_revoke(tmp_path):
    path = tmp_path / "mind.json"
    db = open_json(path, administrator="host")
    with db.edit("host", db.revision("host", "mind")) as tx:
        tx.grant("reader", "mind", {"read"})
        old = tx.source("release", "mind", "The runbook requires verified recovery.")
        tx.source("unrelated", "mind", "The canteen serves lunch.")
        tx.source("private", "restricted", "Verified recovery code is G-32.")
    db = open_json(path, administrator="host")
    assert db.search_sources("reader", "restricted", "verified recovery") == ()
    assert db.search_sources("reader", "absent", "verified recovery") == ()
    hit, = db.search_sources("reader", "mind", "verified recovery")
    assert db.read_span("reader", hit)["text"] == "The runbook requires verified recovery."
    revision = db.revision("host", "mind")
    with db.edit("host", revision) as tx:
        revised = tx.source("release", "mind", "Verified recovery requires a witnessed restore.", prior=old)
    assert db.search_sources("reader", "mind", "verified recovery")[0].source == revised
    assert db.read_span("reader", hit)["source"] == old.data()
    with pytest.raises(Conflict):
        with db.edit("host", revision):
            pass
    with db.edit("host", db.revision("host", "mind")) as tx:
        tx.grant("reader", "mind", set())
    assert db.search_sources("reader", "mind", "verified recovery") == ()
    with pytest.raises(Unavailable):
        db.read_span("reader", hit)
    with pytest.raises(Bounds):
        db.search_sources("reader", "mind", "recovery", limit=True)


def test_ranking_ignores_other_minds_and_substrings(tmp_path):
    db = open_json(tmp_path / "mind.json", administrator="host")
    with db.edit("host", db.revision("host", "mind")) as tx:
        tx.grant("reader", "mind", {"read"})
        tx.grant("reader", "other", {"read"})
        tx.source("more", "mind", "The verified recovery is witnessed.")
        tx.source("less", "mind", "Verified certification is a label.")
        tx.source("partial", "mind", "An unrecoverystatus label.")
        tx.source("adjacent", "other", "The verified recovery is witnessed.")
    hits = db.search_sources("reader", "mind", "Verified recovery", limit=2)
    assert [hit.source.key for hit in hits] == ["more", "less"]
