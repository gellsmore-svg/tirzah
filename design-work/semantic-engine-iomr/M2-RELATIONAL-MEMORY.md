# Scoped relational discovery and revisioned inquiry records

Tirzah main at `4d904b94aec080f9cdcadf3653f65f54e5a3a4ee` already included local source recall and explicit claim recovery. The additive implementation at `4c25816c052d074773f50a1d48b92f7eb6ca540c` retains the experimental consumer API v1 and JSON store format. It requires no migration. Consumers can detect `scoped-relational-discovery`, `exact-batch-reads` and `current-publication-preconditions` in `API_FEATURES`.

## Discovery and provenance

`related(principal, scope, ref, direction="both", relation=None, depth=1, limit=5, fanout=8, include_history=False)` returns one shortest path to each reached exact reference. Each hop reports its endpoints and the exact assertion revision and type. Read the assertion to inspect its pinned contract and ground groups. `read_exact(principal, *refs, scopes=(...))` checks all requested records, dependencies and explicit scope grants in one snapshot. Existing `read_span` supplies exact text and digest. Hosts recheck relevant material before invocation.

Edges follow subject to object, ground to assertion and assertion to its endpoints. An inbound edge reverses one of those directions. Depth is at most four and results and fan-out are each at most 32. The adjacency is built by scanning active assertions in the requested readable scope. All transitive grounds must be readable under current grants before an edge can enter selection, even when a different ground is public. Default traversal drops a stale dependency instead of substituting its newer revision. Historical traversal requires explicit selection and still applies present grants. Both modes use deterministic breadth-first ordering. Suitability to an inquiry remains with the consumer.

A 192-source, 33-assertion synthetic JSON store was reopened, then queried 30 measured times after two warmups. The median lexical scan took 1.734 ms and returned one matching source. Following its exact ground relations to depth two added 1.362 ms median and returned four records, including the useful evidence source without either lexical query term. Snapshot load and closure scanning are counted. This result is local and illustrative. Traversal currently materialises adjacency for the selected scope, so output bounds do not bound total scan time.

## Publication and history

Consumers use `change.require_current(*refs)` inside an existing edit transaction before a write when the publication relies on current inputs. Tirzah checks readable exact dependencies and current revisions, then atomically commits against the whole-store revision. Ground and endpoint changes or grant changes can therefore interrupt publication without persisting the new record. Historical reads and intentionally historical publications retain their exact references.

The focused test persists a consumer-defined position and finding, revokes access before publication completes, then publishes an explicitly authorised deferral and reopening relationship. Reopening the store recovers the original position and the revised one along with the exact new supporting assertion. The test observes an empty work list. Tirzah stores the generic graph and has no built-in policy to start work, accept a position or retire an inquiry because of that graph.

## Evidence and open questions

Run `python -m pytest -q tests/test_relational_discovery.py` in an installed Tirzah development environment. The fixtures cover non-lexical findings, irrelevant and denied alternatives, shortest bounded paths, cycles, current and historical exact references, correction, changed grants, interrupted publication and scope-sensitive batch reads. Tests of explicit claim recovery and replay from the preceding round remain intact. The new tests run on JSON. No new Mongo parity measurement was made.

Tested writes to known store-global keys can still distinguish a hidden occupied key from a fresh key. Scope-prefixed names reduce accidental collisions. Opaque host-assigned keys avoid taking an untrusted caller's key probe, and separate stores provide isolation where intentional scope sharing is unnecessary. Existing low-level explicit keys are unchanged. OQ-017 to OQ-019 remain open. The pending model records the explicit-key occupancy question as OQ-020. A production decision about scope-local keys, host grant expiry or leases is outside this increment.

The full Tirzah suite reported 1,200 passed, 33 skipped and 12 expected failures. The focused JSON tests account for four passes.

## Pending model revision

SCL main `596e51fce87e6326f17c8e33e3dc2a5fa569e08c` updated proposal `proposal-7eca459bd88e5bb430904a14`. Current base `63455f372f2b9dc91080243d2c26ade4a8d8cec8416666209e1f1dbed170cccb`. Previous proposal `d1d2da7b97e11235cba503b53f2e39fc64ca0405db70e66df38c19c90b037db1`. Revised proposal `17a3fb1d321a61898dfbd8393ca804e662ab724dce6eef14e9679e399a4e5b91`. Candidate `77751b015c4924893552c25a497cbaf6ccde61140484552ffc870f5456762ab6`.

The proposal enriches the existing scoped-discovery, composable-reads and mutation-authority acceptance checks and keeps their established intent traces. Canonical validation, proposal validation and preview returned valid with zero findings. Candidate coverage reported zero cycles. The proposal remains open and the candidate awaits approval.
