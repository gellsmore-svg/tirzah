"""Bounded snapshot persistence for the semantic-engine experiment."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Protocol

# One segment, and the MongoDB document cap. A Mongo document is one snapshot,
# so it stays inside this bound. The segmented experiment uses the same figure
# for a manifest and a segment.
MAX_STATE_BYTES = 1024 * 1024
# Total JSON file. Per-source text, page size, transaction edits and closure
# stay in the engine. Those protect one operation. This cap is the file.
MAX_STORE_BYTES = 32 * 1024 * 1024
FORMAT = "tirzah-semantic-experiment-v1"


class Conflict(ValueError):
    """The expected store revision was stale."""


class Bounds(ValueError):
    """A declared experimental limit was exceeded."""


def empty_state() -> dict:
    return {
        "format": FORMAT,
        "revision": 0,
        "administrator": None,
        "entries": {},
        "grants": {},
        "contracts": {},
        "selections": {},
    }


def encode(state: dict, *, limit: int | None = None) -> bytes:
    serialized = json.dumps(state, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    payload = (serialized + "\n").encode("utf-8")
    cap = MAX_STORE_BYTES if limit is None else limit
    if len(payload) > cap:
        raise Bounds("Experiment store exceeds its snapshot limit.")
    return payload


def decode(payload: bytes, *, limit: int | None = None) -> dict:
    cap = MAX_STORE_BYTES if limit is None else limit
    if len(payload) > cap:
        raise Bounds("Experiment store exceeds its snapshot limit.")
    state = json.loads(payload)
    if not isinstance(state, dict) or state.get("format") != FORMAT:
        raise ValueError("Unrecognised semantic experiment store.")
    return state


class Store(Protocol):
    def load(self) -> dict: ...

    def commit(self, expected: int, state: dict) -> None: ...


class JsonStore:
    """Offline UTF-8 JSON with a process lock and atomic replacement on local POSIX storage."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock_path = self.path.with_name(self.path.name + ".lock")

    def load(self) -> dict:
        try:
            with self.path.open("rb") as handle:
                return decode(handle.read(MAX_STORE_BYTES + 1))
        except FileNotFoundError:
            return empty_state()

    def commit(self, expected: int, state: dict) -> None:
        import fcntl

        payload = encode(state)
        with self.lock_path.open("a+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if self.load()["revision"] != expected:
                raise Conflict("The store revision changed.")
            temp_path = None
            try:
                with tempfile.NamedTemporaryFile(dir=self.path.parent, prefix=".semantic-", delete=False) as handle:
                    temp_path = Path(handle.name)
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temp_path, self.path)
                fd = os.open(self.path.parent, os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            finally:
                if temp_path is not None:
                    temp_path.unlink(missing_ok=True)


class MongoStore:
    """One bounded snapshot in a dedicated experimental collection, updated by CAS."""

    def __init__(self, collection, namespace: str = "semantic-experiment"):
        from pymongo.errors import DuplicateKeyError
        from pymongo.write_concern import WriteConcern

        self.collection = collection.with_options(write_concern=WriteConcern(w="majority", j=True))
        self.namespace = namespace
        try:
            self.collection.update_one(
                {"_id": namespace},
                {"$setOnInsert": {"revision": 0, "payload": encode(empty_state()).decode("utf-8")}},
                upsert=True,
            )
        except DuplicateKeyError:
            # A concurrent initializer created the same namespace.
            if self.collection.find_one({"_id": namespace}, {"_id": 1}) is None:
                raise

    def load(self) -> dict:
        current = self.collection.find_one({"_id": self.namespace})
        if current is None:
            raise ValueError("The semantic experiment snapshot is unavailable.")
        state = decode(current["payload"].encode("utf-8"), limit=MAX_STATE_BYTES)
        if state["revision"] != current["revision"]:
            raise ValueError("The semantic experiment snapshot revision is inconsistent.")
        return state

    def commit(self, expected: int, state: dict) -> None:
        payload = encode(state, limit=MAX_STATE_BYTES).decode("utf-8")
        result = self.collection.update_one(
            {"_id": self.namespace, "revision": expected},
            {"$set": {"revision": state["revision"], "payload": payload}},
        )
        if result.matched_count != 1:
            raise Conflict("The store revision changed.")
