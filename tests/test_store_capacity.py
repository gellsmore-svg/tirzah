"""The JSON file cap is not the one-mebibyte segment cap."""

from __future__ import annotations

import pytest

from tirzah.experimental.semantic_store import (
    MAX_STATE_BYTES,
    MAX_STORE_BYTES,
    Bounds,
    JsonStore,
    decode,
    empty_state,
    encode,
)
from tirzah.experimental import semantic_store


def test_constants_keep_a_segment_inside_the_file():
    assert MAX_STATE_BYTES == 1024 * 1024
    assert MAX_STORE_BYTES > MAX_STATE_BYTES


def test_json_snapshot_may_pass_one_mebibyte(tmp_path):
    state = empty_state()
    state["revision"] = 1
    state["entries"] = {"source": {"big": [{"text": "x" * MAX_STATE_BYTES}]}}
    payload = encode(state)
    assert MAX_STATE_BYTES < len(payload) <= MAX_STORE_BYTES
    assert decode(payload)["entries"]["source"]["big"][0]["text"].startswith("x")
    store = JsonStore(tmp_path / "semantic.json")
    store.commit(0, state)
    assert store.load()["revision"] == 1
    assert store.path.stat().st_size > MAX_STATE_BYTES


def test_store_cap_rejects_the_file_and_keeps_the_previous_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(semantic_store, "MAX_STORE_BYTES", 4096)
    store = JsonStore(tmp_path / "semantic.json")
    small = empty_state()
    small["revision"] = 1
    store.commit(0, small)
    big = empty_state()
    big["revision"] = 2
    big["entries"] = {"source": {"big": [{"text": "z" * 5000}]}}
    with pytest.raises(Bounds, match="snapshot limit"):
        store.commit(1, big)
    assert store.load()["revision"] == 1
    assert "entries" not in store.load() or store.load()["entries"] == {}


def test_mongo_document_keeps_the_segment_cap():
    state = empty_state()
    state["entries"] = {"source": {"big": [{"text": "x" * MAX_STATE_BYTES}]}}
    with pytest.raises(Bounds, match="snapshot limit"):
        encode(state, limit=MAX_STATE_BYTES)
