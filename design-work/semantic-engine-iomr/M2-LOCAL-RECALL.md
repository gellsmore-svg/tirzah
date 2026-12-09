# Local JSON recall and explicit claim recovery

`SemanticEngine.search_sources(principal, scope, query, limit=5)` is an opt-in v1
candidate API advertised as `scoped-source-search-1`. Query tokens match whole words.
The scope grant precedes ranking and selection. Each result is an exact bounded span
of a current source revision from one snapshot. The host rechecks the source after
selection. The API returns candidates without a global revision, score, or cursor.

In a local JSON trial with 192 short visible sources and 30 queries, median lookup
was 1.97 ms for four candidates. This measures the current complete snapshot scan.
The focused tests passed 44 cases with three Mongo-only skips. They cover different
scopes, irrelevant substrings, correction, historical reads, grant revocation and
interruption recovery with claimant or administrator release and stale-write CAS.

The view layer uses distinct stores for distinct local minds. The v1 generic store
still uses global keys within a store. Probing writes against an occupied inaccessible
key could yield a different outcome from creating a new key. A test of returned search
candidates does not address that write-side occupancy distinction. OQ-017 to OQ-019
remain open as applicable.

Existing proposal `d1d2da7b97e11235cba503b53f2e39fc64ca0405db70e66df38c19c90b037db1`
revalidated with zero SCL findings. The additions exercise existing scoped discovery
and work authority without changing the governed model.
