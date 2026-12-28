"""Additive, opt-in features available under experimental consumer API v1.

``consumer.py`` publishes the pinned v1 contract and is left unchanged. Check
membership here rather than inferring support from a package version.
"""

from __future__ import annotations

API_FEATURES = frozenset(
    {
        "scoped-relational-discovery",  # SemanticEngine.related
        "multi-seed-relational-discovery",
        "current-exact-reads",
        "exact-batch-reads",  # SemanticEngine.read_exact
        "current-publication-preconditions",
        "scoped-source-search-1",  # SemanticEngine.search_sources
        "scoped-discovery",  # SemanticEngine.latest, list_latest
        "discovery-paging",  # page_latest with after/next and a work status filter
        "typed-attributes",  # strict contracts declare types; entities carry checked attributes
        "pinned-references",  # strict contracts pin other scopes' exact contract revisions
        "attested-speaker",  # Transaction.source(speaker=...) with an 'attest' grant
        "semantic-relationships-1",  # Transaction.relationship, relationships_of, relationship_history, consequences
        "work-records",  # Transaction.work/claim/complete/release/fail/retry
    }
)
