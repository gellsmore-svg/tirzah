"""Experimental segmented persistence: immutable segments behind one atomic manifest.

The whole-snapshot stores in ``semantic_store`` decode every retained revision
on every read. This prototype keeps the same ``load``/``commit`` contract but
splits persisted state in two:

- a small **manifest** with the header (revision, administrator, grants,
  contracts, selections), an index naming the segment that holds each record
  version, and the list of retained segments;
- immutable, content-addressed **segments** holding record versions.

A commit writes one new segment and then publishes a new manifest by one
compare-and-set: an atomic file replacement under a lock (JSON) or one
conditional single-document update (MongoDB). Until the manifest is
published the new segment is unreferenced, so an interrupted commit leaves the
previous revision intact. Segments never change after publication, so a
reader holding manifest N sees revision N while later commits are published.

``checkpoint`` gathers the exact closure of every active selection into one
segment and repoints the index. It does not
change the logical revision and deletes nothing.

Experimental and noncanonical: not part of consumer API v1, no automatic
migration, no deletion.
"""

from __future__ import annotations

import bisect
import hashlib
import json
import os
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

from .semantic_store import FORMAT as SNAPSHOT_FORMAT
from .semantic_store import MAX_STATE_BYTES, Bounds, Conflict

FORMAT = "tirzah-semantic-segmented-experiment-v2"
COMPATIBLE_FORMATS = {"tirzah-semantic-segmented-experiment-v1", FORMAT}
SEGMENT_FORMAT = "tirzah-semantic-segment-experiment-v1"
PAGE_FORMAT = "tirzah-semantic-page-experiment-v1"
MAX_MANIFEST_BYTES = MAX_STATE_BYTES
MAX_SEGMENT_BYTES = MAX_STATE_BYTES
PAGE_SIZE = 128
HEADER = ("revision", "administrator", "grants", "contracts", "selections")


def _dump(value, limit: int, what: str) -> bytes:
    payload = (
        json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
    ).encode("utf-8")
    if len(payload) > limit:
        raise Bounds(f"Experiment {what} exceeds its limit.")
    return payload


def _load(payload: bytes, limit: int, expected_format, what: str) -> dict:
    if len(payload) > limit:
        raise Bounds(f"Experiment {what} exceeds its limit.")
    value = json.loads(payload)
    formats = expected_format if isinstance(expected_format, (set, frozenset)) else {expected_format}
    if not isinstance(value, dict) or value.get("format") not in formats:
        raise ValueError(f"Unrecognised semantic experiment {what}.")
    return value


def _paged(items: list) -> dict:
    return {"pages": [], "tail": list(items)}


def empty_manifest() -> dict:
    return {
        "format": FORMAT,
        "generation": 0,
        "revision": 0,
        "administrator": None,
        "grants": {},
        "contracts": {},
        "selections": {},
        "index": {},
        "segments": _paged([]),
    }


def _normalise(manifest: dict) -> dict:
    """Present a v1 manifest (inline lists) in the v2 paged shape."""
    if manifest["format"] == FORMAT:
        return manifest
    return {
        **manifest,
        "format": FORMAT,
        "index": {kind: {key: _paged(v) for key, v in keys.items()} for kind, keys in manifest["index"].items()},
        "selections": {scope: _paged(v) for scope, v in manifest["selections"].items()},
        "segments": _paged(manifest["segments"]),
    }


# --- Paged immutable sequences -----------------------------------------------


class _Paged(Sequence):
    """A sequence held as immutable full pages plus a short tail in the manifest.

    ``pages`` entries are ``[name, count, *bounds]``. Pages are decoded on demand
    and cached for the life of one loaded state. Appends are kept separately until
    the store publishes them.
    """

    def __init__(self, paged: dict, read_page):
        self._pages = paged["pages"]
        self._tail = paged["tail"]
        self._read = read_page
        self._starts = []
        total = 0
        for page in self._pages:
            self._starts.append(total)
            total += page[1]
        self._paged_count = total
        self._cache: dict[int, list] = {}
        self.new: list = []

    def __len__(self) -> int:
        return self._paged_count + len(self._tail) + len(self.new)

    def __getitem__(self, index):
        if isinstance(index, slice):
            return [self[i] for i in range(*index.indices(len(self)))]
        if index < 0:
            index += len(self)
        if not 0 <= index < len(self):
            raise IndexError(index)
        if index >= self._paged_count:
            index -= self._paged_count
            return self._tail[index] if index < len(self._tail) else self.new[index - len(self._tail)]
        number = bisect.bisect_right(self._starts, index) - 1
        if number not in self._cache:
            self._cache[number] = self._read(self._pages[number][0])
        return self._cache[number][index - self._starts[number]]

    def __eq__(self, other):
        if isinstance(other, Sequence) and not isinstance(other, (str, bytes)):
            return list(self) == list(other)
        return NotImplemented

    __hash__ = None

    def append(self, item) -> None:
        self.new.append(item)


# --- Lazy entries presented to the engine ------------------------------------


class _Versions(Sequence):
    """Versions of one key; earlier versions are decoded from segments on demand."""

    def __init__(self, entries: _Entries, kind: str, key: str, located: Sequence):
        self._entries = entries
        self._kind = kind
        self._key = key
        self._located = located
        self._new: list[dict] = []

    def __len__(self) -> int:
        return len(self._located) + len(self._new)

    def __getitem__(self, index):
        if isinstance(index, slice):
            return [self[i] for i in range(*index.indices(len(self)))]
        if index < 0:
            index += len(self)
        if not 0 <= index < len(self):
            raise IndexError(index)
        if index >= len(self._located):
            return self._new[index - len(self._located)]
        segment = self._entries.segment(self._located[index])
        return segment["records"][self._kind][self._key][str(index + 1)]

    def __eq__(self, other):
        if isinstance(other, Sequence) and not isinstance(other, (str, bytes)):
            return list(self) == list(other)
        return NotImplemented

    __hash__ = None

    def append(self, record: dict) -> None:
        if not self._new:
            self._entries.touched.append(self)
        self._new.append(record)


class _Kind(Mapping):
    def __init__(self, entries: _Entries, kind: str, index: dict[str, dict]):
        self._entries = entries
        self._kind = kind
        self._index = index
        self._versions: dict[str, _Versions] = {}

    def __getitem__(self, key: str) -> _Versions:
        if key not in self._versions:
            if key not in self._index:
                raise KeyError(key)
            located = _Paged(self._index[key], self._entries.read_page)
            self._versions[key] = _Versions(self._entries, self._kind, key, located)
        return self._versions[key]

    def __iter__(self):
        return iter(self._index.keys() | self._versions.keys())

    def __len__(self) -> int:
        return len(self._index.keys() | self._versions.keys())

    def setdefault(self, key: str, default=None) -> _Versions:
        if key not in self._index and key not in self._versions:
            self._versions[key] = _Versions(self._entries, self._kind, key, [])
        return self[key]


class _Entries(Mapping):
    """The engine's ``state["entries"]`` view over a paged manifest index."""

    def __init__(self, index: dict, segment_names: Sequence, read_segment, read_page):
        self._index = index
        self._names = segment_names
        self._read = read_segment
        self.read_page = read_page
        self._cache: dict[int, dict] = {}
        self._kinds: dict[str, _Kind] = {}
        self.touched: list[_Versions] = []
        self.segments_read = 0

    def segment(self, number: int) -> dict:
        if number not in self._cache:
            self._cache[number] = self._read(self._names[number])
            self.segments_read += 1
        return self._cache[number]

    def __getitem__(self, kind: str) -> _Kind:
        if kind not in self._kinds:
            if kind not in self._index:
                raise KeyError(kind)
            self._kinds[kind] = _Kind(self, kind, self._index[kind])
        return self._kinds[kind]

    def __iter__(self):
        return iter(self._index.keys() | self._kinds.keys())

    def __len__(self) -> int:
        return len(self._index.keys() | self._kinds.keys())

    def setdefault(self, kind: str, default=None) -> _Kind:
        if kind not in self._index and kind not in self._kinds:
            self._kinds[kind] = _Kind(self, kind, {})
        return self[kind]

    def pending(self) -> dict:
        records: dict = {}
        for versions in self.touched:
            first = len(versions._located) + 1
            bucket = records.setdefault(versions._kind, {}).setdefault(versions._key, {})
            for offset, record in enumerate(versions._new):
                bucket[str(first + offset)] = record
        return records


def materialise(state: dict) -> dict:
    """Return an ordinary whole-snapshot state with every retained version decoded."""
    entries = {kind: {key: list(versions) for key, versions in keys.items()} for kind, keys in state["entries"].items()}
    header = {name: state[name] for name in HEADER}
    header["selections"] = {scope: list(history) for scope, history in state["selections"].items()}
    return {"format": SNAPSHOT_FORMAT, **header, "entries": entries}


# --- Shared manifest logic -----------------------------------------------------


class _SegmentedBase:
    def _state(self, manifest: dict) -> dict:
        manifest = _normalise(manifest)
        segments = _Paged(manifest["segments"], self._read_page)
        entries = _Entries(manifest["index"], segments, self._read_segment, self._read_page)
        selections = {scope: _Paged(paged, self._read_page) for scope, paged in manifest["selections"].items()}
        return {
            "format": SNAPSHOT_FORMAT,
            "revision": manifest["revision"],
            "administrator": manifest["administrator"],
            "grants": manifest["grants"],
            "contracts": manifest["contracts"],
            "selections": selections,
            "entries": entries,
            "_generation": manifest["generation"],
        }

    def load(self) -> dict:
        return self._state(self._read_manifest())

    def _page_out(self, paged: dict, extra: list, bounds=None) -> dict:
        """Append items; move each full tail of PAGE_SIZE items into an immutable page."""
        pages = [list(page) for page in paged["pages"]]
        tail = [*paged["tail"], *extra]
        while len(tail) >= PAGE_SIZE:
            chunk, tail = tail[:PAGE_SIZE], tail[PAGE_SIZE:]
            payload = _dump({"format": PAGE_FORMAT, "items": chunk}, MAX_SEGMENT_BYTES, "page")
            name = hashlib.sha256(payload).hexdigest()
            self._write_page(name, payload)
            pages.append([name, len(chunk), *(bounds(chunk) if bounds else ())])
        return {"pages": pages, "tail": tail}

    def _repage(self, items: list, bounds=None) -> dict:
        return self._page_out({"pages": [], "tail": []}, items, bounds)

    def _read_page(self, name: str) -> list:
        return self._load_page(name)["items"]

    def _next_manifest(self, current: dict, state: dict, segment_name: str | None, records: dict) -> dict:
        current = _normalise(current)
        index = {kind: dict(keys) for kind, keys in current["index"].items()}
        segments = current["segments"]
        if segment_name is not None:
            number = segments_total(segments)
            segments = self._page_out(segments, [segment_name])
            for kind, keys in records.items():
                for key, versions in keys.items():
                    located = index.setdefault(kind, {}).get(key, _paged([]))
                    if segments_total(located) + 1 != min(int(version) for version in versions):
                        raise Conflict("The store revision changed.")
                    index[kind][key] = self._page_out(located, [number] * len(versions))
        selections = dict(current["selections"])
        for scope, history in state["selections"].items():
            added = (
                history.new
                if isinstance(history, _Paged)
                else list(history)[segments_total(selections.get(scope, _paged([]))) :]
            )
            if added:
                selections[scope] = self._page_out(
                    selections.get(scope, _paged([])),
                    added,
                    lambda chunk: (chunk[0]["at_revision"], chunk[-1]["at_revision"]),
                )
        return {
            "format": FORMAT,
            "generation": current["generation"] + 1,
            "revision": state["revision"],
            "administrator": state["administrator"],
            "grants": state["grants"],
            "contracts": state["contracts"],
            "selections": selections,
            "index": index,
            "segments": segments,
        }

    def _segment_payload(self, state: dict, records: dict) -> tuple[str, bytes]:
        payload = _dump(
            {"format": SEGMENT_FORMAT, "revision": state["revision"], "records": records},
            MAX_SEGMENT_BYTES,
            "segment",
        )
        return hashlib.sha256(payload).hexdigest(), payload

    def commit(self, expected: int, state: dict) -> None:
        entries = state["entries"]
        if not isinstance(entries, _Entries):
            raise ValueError("Segmented stores commit states they loaded; use import_snapshot for others.")
        records = entries.pending()
        name = None
        if records:
            name, payload = self._segment_payload(state, records)
            self._write_segment(name, payload)
        self._publish(expected, lambda current: self._next_manifest(current, state, name, records))
        # The transaction's records are now published under the new manifest.
        entries.touched.clear()

    def import_snapshot(self, snapshot: dict) -> None:
        """Explicit, reversible experimental migration from a whole-snapshot state."""
        if snapshot.get("format") != SNAPSHOT_FORMAT:
            raise ValueError("Expected a whole-snapshot semantic experiment state.")
        records = {
            kind: {key: {str(i + 1): record for i, record in enumerate(versions)} for key, versions in keys.items()}
            for kind, keys in snapshot["entries"].items()
        }
        name = None
        if records:
            name, payload = self._segment_payload(snapshot, records)
            self._write_segment(name, payload)

        def build(current: dict) -> dict:
            if current["revision"] != 0 or segments_total(_normalise(current)["segments"]):
                raise Conflict("Import requires an empty segmented store.")
            return self._next_manifest(current, snapshot, name, records)

        self._publish(0, build)

    def export_snapshot(self) -> dict:
        """Reverse migration: an ordinary whole-snapshot state with identical content."""
        return materialise(self.load())

    def checkpoint(self) -> dict:
        """Gather the exact closures of active selections into one segment. Returns counts."""
        manifest = _normalise(self._read_manifest())
        state = self._state(manifest)
        entries: _Entries = state["entries"]
        # Only the exact closures of active selections: what a current view reads.
        chosen: dict = {}
        pending = []
        for history in state["selections"].values():
            if len(history):
                pending.append(tuple(history[-1]["mapping"]))
        seen = set()
        while pending:
            kind, key, version = pending.pop()
            if (kind, key, version) in seen:
                continue
            seen.add((kind, key, version))
            chosen.setdefault(kind, {}).setdefault(key, set()).add(version)
            record = entries[kind][key][version - 1]
            if kind == "assertion":
                pending += [tuple(record["contract"]), tuple(record["subject"]), tuple(record["object"])]
                pending += [tuple(ground["ref"]) for group in record["ground_groups"] for ground in group]
            elif kind == "mapping":
                pending += [tuple(item) for item in record["assertions"]]
            elif kind == "work" and record.get("trigger"):
                pending.append(tuple(record["trigger"]))
        records = {
            kind: {
                key: {str(version): entries[kind][key][version - 1] for version in sorted(versions)}
                for key, versions in keys.items()
            }
            for kind, keys in chosen.items()
        }
        name, payload = self._segment_payload(state, records)
        self._write_segment(name, payload)

        def build(current: dict) -> dict:
            current = _normalise(current)
            if current["generation"] != manifest["generation"]:
                raise Conflict("The store changed during the checkpoint.")
            number = segments_total(current["segments"])
            index = {kind: dict(keys) for kind, keys in current["index"].items()}
            for kind, keys in records.items():
                for key, versions in keys.items():
                    located = list(_Paged(index[kind][key], self._read_page))
                    for version in versions:
                        located[int(version) - 1] = number
                    index[kind][key] = self._repage(located)
            return {
                **current,
                "generation": current["generation"] + 1,
                "index": index,
                "segments": self._page_out(current["segments"], [name]),
            }

        self._publish(manifest["revision"], build)
        return {"records": sum(len(v) for keys in records.values() for v in keys.values()), "bytes": len(payload)}


def segments_total(paged: dict) -> int:
    return sum(page[1] for page in paged["pages"]) + len(paged["tail"])


# --- JSON ----------------------------------------------------------------------


def _fsync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_atomic(path: Path, payload: bytes) -> None:
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".semantic-", delete=False) as handle:
            temp_path = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        _fsync_directory(path.parent)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


class SegmentedJsonStore(_SegmentedBase):
    """Offline directory: ``manifest.json``, immutable ``segments/`` and ``pages/`` by SHA-256."""

    def __init__(self, directory: Path):
        self.directory = Path(directory)
        self.segments = self.directory / "segments"
        self.segments.mkdir(parents=True, exist_ok=True)
        self.pages = self.directory / "pages"
        self.pages.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.directory / "manifest.json"
        self.lock_path = self.directory / "manifest.json.lock"

    def _read_manifest(self) -> dict:
        try:
            with self.manifest_path.open("rb") as handle:
                return _load(handle.read(MAX_MANIFEST_BYTES + 1), MAX_MANIFEST_BYTES, COMPATIBLE_FORMATS, "manifest")
        except FileNotFoundError:
            return empty_manifest()

    def _read_segment(self, name: str) -> dict:
        with (self.segments / f"{name}.json").open("rb") as handle:
            segment = _load(handle.read(MAX_SEGMENT_BYTES + 1), MAX_SEGMENT_BYTES, SEGMENT_FORMAT, "segment")
        return segment

    def _write_segment(self, name: str, payload: bytes) -> None:
        path = self.segments / f"{name}.json"
        if not path.exists():
            _write_atomic(path, payload)

    def _load_page(self, name: str) -> dict:
        with (self.pages / f"{name}.json").open("rb") as handle:
            return _load(handle.read(MAX_SEGMENT_BYTES + 1), MAX_SEGMENT_BYTES, PAGE_FORMAT, "page")

    def _write_page(self, name: str, payload: bytes) -> None:
        path = self.pages / f"{name}.json"
        if not path.exists():
            _write_atomic(path, payload)

    def _publish(self, expected: int, build) -> None:
        import fcntl

        with self.lock_path.open("a+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            current = self._read_manifest()
            if current["revision"] != expected:
                raise Conflict("The store revision changed.")
            _write_atomic(self.manifest_path, _dump(build(current), MAX_MANIFEST_BYTES, "manifest"))

    def bytes_on_disk(self) -> dict:
        segment_files = list(self.segments.glob("*.json"))
        page_files = list(self.pages.glob("*.json"))
        return {
            "manifest": self.manifest_path.stat().st_size if self.manifest_path.exists() else 0,
            "segments": sum(path.stat().st_size for path in segment_files),
            "segment_count": len(segment_files),
            "pages": sum(path.stat().st_size for path in page_files),
            "page_count": len(page_files),
        }


# --- MongoDB ---------------------------------------------------------------------


class SegmentedMongoStore(_SegmentedBase):
    """A manifest document updated by CAS plus immutable segment documents.

    Only the manifest update publishes. Segment documents are inserted first and
    are unreferenced until then, so no multi-document atomicity is assumed.
    """

    def __init__(self, collection, namespace: str = "semantic-segmented-experiment"):
        from pymongo.errors import DuplicateKeyError
        from pymongo.write_concern import WriteConcern

        self.collection = collection.with_options(write_concern=WriteConcern(w="majority", j=True))
        self.namespace = namespace
        try:
            self.collection.update_one(
                {"_id": namespace},
                {
                    "$setOnInsert": {
                        "revision": 0,
                        "generation": 0,
                        "payload": _dump(empty_manifest(), MAX_MANIFEST_BYTES, "manifest").decode("utf-8"),
                    }
                },
                upsert=True,
            )
        except DuplicateKeyError:
            if self.collection.find_one({"_id": namespace}, {"_id": 1}) is None:
                raise

    def _read_manifest(self) -> dict:
        current = self.collection.find_one({"_id": self.namespace})
        if current is None:
            raise ValueError("The semantic experiment manifest is unavailable.")
        manifest = _load(current["payload"].encode("utf-8"), MAX_MANIFEST_BYTES, COMPATIBLE_FORMATS, "manifest")
        if (manifest["revision"], manifest["generation"]) != (current["revision"], current["generation"]):
            raise ValueError("The semantic experiment manifest is inconsistent.")
        return manifest

    def _read_segment(self, name: str) -> dict:
        found = self.collection.find_one({"_id": f"{self.namespace}:segment:{name}"})
        if found is None:
            raise ValueError("A published segment is missing.")
        return _load(found["payload"].encode("utf-8"), MAX_SEGMENT_BYTES, SEGMENT_FORMAT, "segment")

    def _write_segment(self, name: str, payload: bytes) -> None:
        self.collection.update_one(
            {"_id": f"{self.namespace}:segment:{name}"},
            {"$setOnInsert": {"payload": payload.decode("utf-8")}},
            upsert=True,
        )

    def _load_page(self, name: str) -> dict:
        found = self.collection.find_one({"_id": f"{self.namespace}:page:{name}"})
        if found is None:
            raise ValueError("A published index page is missing.")
        return _load(found["payload"].encode("utf-8"), MAX_SEGMENT_BYTES, PAGE_FORMAT, "page")

    def _write_page(self, name: str, payload: bytes) -> None:
        self.collection.update_one(
            {"_id": f"{self.namespace}:page:{name}"},
            {"$setOnInsert": {"payload": payload.decode("utf-8")}},
            upsert=True,
        )

    def _publish(self, expected: int, build) -> None:
        # Retry only when a checkpoint moved the generation and the revision is unchanged.
        for _ in range(4):
            current = self._read_manifest()
            if current["revision"] != expected:
                raise Conflict("The store revision changed.")
            manifest = build(current)
            result = self.collection.update_one(
                {"_id": self.namespace, "revision": expected, "generation": current["generation"]},
                {
                    "$set": {
                        "revision": manifest["revision"],
                        "generation": manifest["generation"],
                        "payload": _dump(manifest, MAX_MANIFEST_BYTES, "manifest").decode("utf-8"),
                    }
                },
            )
            if result.matched_count == 1:
                return
        raise Conflict("The store revision changed.")

    def bytes_on_disk(self) -> dict:
        manifest = self.collection.find_one({"_id": self.namespace})
        segments = list(self.collection.find({"_id": {"$regex": f"^{self.namespace}:segment:"}}, {"payload": 1}))
        pages = list(self.collection.find({"_id": {"$regex": f"^{self.namespace}:page:"}}, {"payload": 1}))
        return {
            "manifest": len(manifest["payload"].encode("utf-8")) if manifest else 0,
            "segments": sum(len(doc["payload"].encode("utf-8")) for doc in segments),
            "segment_count": len(segments),
            "pages": sum(len(doc["payload"].encode("utf-8")) for doc in pages),
            "page_count": len(pages),
        }
