"""Version 1 of the local experimental semantic consumer contract."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from .semantic_engine import ContractViolation, Denied, Ref, Rule, SemanticEngine, Span, Transaction, Unavailable
from .semantic_store import Bounds, Conflict, JsonStore, MongoStore

if TYPE_CHECKING:
    from pymongo.collection import Collection

API_VERSION = 1

__all__ = [
    "API_VERSION",
    "Bounds",
    "Conflict",
    "ContractViolation",
    "Denied",
    "Ref",
    "Rule",
    "SemanticEngine",
    "Span",
    "Transaction",
    "Unavailable",
    "open_json",
    "open_mongo",
]


def open_json(path: str | Path, *, administrator: str, clock=None) -> SemanticEngine:
    """Open or initialise a semantic engine on a local POSIX filesystem."""
    return SemanticEngine(JsonStore(Path(path)), administrator, clock=clock)


def open_mongo(
    collection: Collection, *, administrator: str, namespace: str = "semantic-experiment", clock=None
) -> SemanticEngine:
    """Open or initialise a snapshot in a dedicated, caller-owned MongoDB collection."""
    return SemanticEngine(MongoStore(collection, namespace=namespace), administrator, clock=clock)
