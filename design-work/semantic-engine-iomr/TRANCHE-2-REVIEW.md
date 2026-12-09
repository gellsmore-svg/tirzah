# Tranche 2: primitive contract, reuse and mapping experiment

Second modelling tranche for issue #89. The proposal was amended through
`update_proposal` and left `proposed`. Nothing here approves the model,
changes the runtime, retires behaviour, merges a pull request, or patches SCL.

## Tooling

SCL pin `536abdd2a9bc4e43204615b1c3a22268dada039a`, experimental
`iomr-evolved` 2.1.0. That commit is still `origin/main`. SCL pull requests
#80–#84, which address framework issues #75–#79, are open and were not
required for this read or this proposal update. The local SCL checkout is on
another branch and was not used.

`validate_model` on the repository still fails with one finding: open
questions are also listed in `docs/open-questions.md`. That is the known
whole-repository register scan. `docs/open-questions.md` was left in place.
Proposal validation is the check that passed.

## Proposal

| | |
|---|---|
| Proposal | `proposal-7eca459bd88e5bb430904a14` |
| State | `proposed`; one reviewer approval required; approval absent |
| Origin | `ai-inferred`; author claim `ChatGPT` (unchanged) |
| Previous proposal revision | `4f29257a425254abf396a7235c808a5d2bf111c206cfe3e215492ad5783acceb` |
| Proposal revision | `937971cd33abd25f77ed52083bc04eb93d31f2cbbd798ceb6ad74224f9d6f51d` |
| Base model revision | `63455f372f2b9dc91080243d2c26ade4a8d8cec8416666209e1f1dbed170cccb` |
| Candidate revision | `35569f1f6bb9be6a7b7a38ec1bc09d9e9adaf3bbdabded7f11ad0b518bdf9c9b` |
| Validation | `valid`, 0 findings |
| Changes | 135: 43 records, 80 relationships, 2 sources, 10 questions |
| Destructive changes | none |

Canonical `knowledge/nodes/records.json` and `knowledge/relationships/links.json`
are still empty arrays. `meta/open-questions.md` is still the header only.
The new evidence file is `design-work/semantic-engine-iomr/tranche-2-primitives.md`.
The submitted request is `tranche-2-update-request.json`.

The change list still has one `stated` record:
`decision-consumer-configurable-semantic-enforcement`. Every other record is
`inferred`. Preview of this `ai-inferred` proposal stores `basis: derived`
and `original_basis: inferred`, and moves `proposed` status to `planned`.
That rewrite is not in the change list. `commit_change` was not called.

## What the amendment adds

Cross-cutting requirements were reused. No second copy was added.

- `requirement-scope-before-discovery` now also specifies evidence, relationship, mapping and primitive-composition.
- `requirement-mutation-authority` now also specifies those four interactions.
- `requirement-bounded-consistent-operations` now also specifies those four interactions.
- `requirement-source-revision-integrity` now also specifies relationship evolution, mappings, primitive composition and memory integrity.
- `requirement-relationship-assertion-contract` now also specifies mappings, primitive composition and memory integrity.

New inferred records, all for review:

- `actor-local-authority` and `model-grant-scoped-authority` (human-system, serving `outcome-memory-integrity`).
- `requirement-explicit-scoped-grant`.
- `requirement-persistent-conceptual-identity`.
- `requirement-structured-grounds`.
- `requirement-mapping-selects-by-reference`.

Text staged on existing records, still inferred:

- Contract revisions are immutable, an assertion records the revision it was checked against, and adoption records an explicit compatible, incompatible or unchecked judgement.
- Lexical and vector scores stay separate, and the engine does not select a winning interpretation.
- `outcome-primitive-composition` and `requirement-independent-consumer-operation` treat a deterministic bounded run as product acceptance. The matched legacy and external-model comparison is transition evidence.

OQ-001 through OQ-008 stay open, with the candidate named in the question where this tranche staged one. OQ-009 is unchanged. OQ-010 is new and open: whether distinct ground references plus an ordinary declared relation are enough for joint premises and warrants.

## Traceability

Coverage was computed in memory with `apply_changes` and `intent_coverage`.
This pin cannot ask the service for coverage of an open proposal. The service
wrote nothing during that check.

All six intents are `product_ready`. The root is covered by its five
descendants. Each refinement is covered directly. There are no uncovered
leaves, untraced outcomes, or refinement cycles. The new grant model serves
`outcome-memory-integrity` and has a requirement.

`product_ready` is coverage readiness only. The service note says structural
conformance and fulfilment need their own validation and review. The flag
does not see OQ-001, OQ-002, OQ-003, OQ-006, OQ-007, OQ-008 or OQ-010, and it
does not see that every record is still proposed.

## Minimum primitive contract

Recommended candidate, in `tranche-2-primitives.md`:

| Primitive | Identity it keeps |
|---|---|
| Evidence | logical source, immutable revision, locatable span |
| Conceptual entity | stable across revisions, assertions and assessments |
| Assertion | its own identity, even when endpoints and type match another assertion |
| Ground | one reference to a span or to an assertion; many grounds stay separate |
| Warrant or other inference link | an ordinary consumer-declared relation |
| Declared relation | type, endpoint kinds, direction; cardinality and context only when declared |
| Mapping revision | a selection of existing assertion identities |
| Contract revision | immutable; adoption judgement is explicit |
| Scoped grant | principal, scope and context, recorded by a configured local principal in the fixture |

Alternatives set aside as the candidate, and still visible in the open questions:

- A single mutable contract. It can reinterpret stored assertions without a recorded decision.
- An executable constraint language or a server-side script. Out of this contract.
- A whole-graph copy per mapping view. Allowed as an implementation, not required.
- A consumer-held active pointer, with the engine storing maps and not the active reference. This remains OQ-007. The fixture candidate is a service-managed compare-and-set reference.
- An engine type specialised for warrants or for dissonance. OQ-010.

The consumer case from Abigail #2 fits this set: one entity, two contexts, several grounds, a warrant relation, a dependency, and a competing assertion grounded on new evidence. Tirzah checks the declared shape. It does not decide truth, worth, warrant, pertinence or the right decision.

## Reuse

Inspection covered `main` at `92eb70d` (this branch's runtime parent), draft #82 at `proposal/iomr-alpha-baseline`, and the unmerged exact-evidence pilot #84 at `origin/feat/local-evidence-citation`. Tests named below were read. They were not re-run in this tranche. Existence of a function is not conformance.

| Requirement | Class | Evidence and gap |
|---|---|---|
| requirement-stable-evidence-identity | adapt | Main keys a document by checksum (`indexes.py`, `source.checksum_sha256` unique) and supersedes trees by epoch. A logical source distinct from a revision is on #84 (`local_evidence.py` `source_id` / `revision_id`), not on main. |
| requirement-exact-evidence-read | adapt | #84 pages a revision-pinned span and can reconstruct it (`tests/test_local_evidence.py`). Main reads node text. #84's own description says this is not the #79 read contract. |
| requirement-source-revision-integrity | adapt | #32 keeps reviewed edges across rebuild (`test_targeted_noop_rebuild_keeps_reviewed_edges`, `test_full_rebuild_carries_reviewed_edges_onto_new_node_ids`). Semantic edge writes do not rewrite the document checksum. Main retrieval hides superseded nodes (`is_superseded_node`) instead of returning a historical or stale result. #84 returns `stale_version`. |
| requirement-relationship-assertion-contract | create | Relation types are free strings. `contradicts` is hardcoded (`retrieval/contradictions.py`). There is no inspectable contract revision. |
| requirement-assertion-identity-and-alternatives | create | `graph_edges` and `semantic_edge_candidates` are unique on `(source, target, type)`. `create_reviewed_semantic_edge` returns `duplicate_edge` (`test_repositories.py`). Two grounded readings of the same pair cannot both be stored. |
| requirement-assertion-provenance | adapt | `relation_edge_doc` stores adapter, raw relation, weight and confidence. Reviewed edges add a reviewer and a note. Grounds are not a set of span or assertion references, and a warrant has no identity of its own. |
| requirement-assertion-lifecycle | adapt | Reviewed edges are preserved and can be flagged `needs_review` when endpoint text changes. Machine edges are deleted and regenerated on rebuild. There is no retire operation that keeps the earlier assertion readable as history. |
| requirement-mapping-identity | create | One edge collection. No mapping identity or mapping revision. |
| requirement-mapping-resolution | create | Reads use the active-node filter. No candidate, historical or alternative map view. |
| requirement-scoped-map-selection | create | No per-context active reference and no compare-and-set selection. |
| requirement-mapping-reader-coherence | unknown | There is no mapping switch to observe. Concurrent coherence of a selection is unmeasured. |
| requirement-composable-read-primitives | adapt | `search_nodes`, `graph_neighborhood`, pagination limits and vector candidates exist. `hybrid_rank` combines scores. That is useful and is not yet the separate-score contract. |
| requirement-composable-mutation-primitives | adapt | Ingestion and `create_reviewed_semantic_edge` mutate through functions and the CLI. They do not offer expected-revision atomic multi-operation changes, and the unique triple rejects a competing assertion. |
| requirement-independent-consumer-operation | adapt | CLI and MCP can be called by another program. `sessions/interaction.py` also runs an agent tool loop, and contradiction confirmation can call a model. Those paths can stay available. They are a retire-candidate only as a mandatory product path, after the transition measurement. They are not removed. |
| requirement-scope-before-discovery | adapt | #84 checks `source_scope` before revealing text or staleness. Main `filter_nodes_for_identity` excludes labels and documents after candidates can already have been loaded. The web API token is one shared token. |
| requirement-mutation-authority | unknown | A reviewer string is stored on a reviewed edge and is not checked against a grant. No expected revision is required to create an edge. `agent_identities` and `governance_policies` are stored. This tranche did not find an enforcement gate on the edge write. |
| requirement-bounded-consistent-operations | adapt | Search and graph exploration take limits. `retrieval/budget.py` counts tokens for an answer budget. Operations do not share one complete / partial / denied / unavailable result. |
| requirement-semantic-contract-evolution | create | `label_definitions` is a unique key and description list used as prompt context. It is not a versioned contract with an explicit compatibility judgement. |
| requirement-explicit-scoped-grant | create | No grant record. The #84 scope is an operator-assigned source set for one process. |
| requirement-persistent-conceptual-identity | create | Nodes are document chunks keyed by tree and `node_key`. A rebuild mints new node ids. That is not a conceptual entity stable across assessments. |
| requirement-structured-grounds | create | Provenance is one object on the edge. Joint grounds and a warrant relation are not stored as separate identities. |
| requirement-mapping-selects-by-reference | create | No selection of shared assertion identities. |

Retain as comparative behaviour, and do not treat it as already meeting the new requirements:

- Checksummed document bytes, node text, ingestion epoch and superseded status.
- Preservation of human-reviewed edges across rebuild, including the #32 tests.
- Structural `contains` edges distinguished from inferred relations by provenance.
- Lexical and vector candidate generation, adjacency listing, and explicit similarity fields.
- The #84 source, revision, span, `stale_version` and source-scope behaviour, as the evidence-read design to adapt. The pull request stays unmerged.
- Stored agent-identity rows, as a place a principal could later be recorded.

Retire-candidates, none of which are retired:

- The unique `(source, target, type)` identity, because it blocks a second grounded reading.
- Engine-owned retrieval planning and the contradiction-confirmation model call, as the required way to read memory.
- Hiding every superseded node from every read, because a historical view then cannot be requested.
- `contradicts` as a built-in dissonance type. A fixture may declare that type. The engine need not own it.

Draft #82 remains the earlier 2.0.0 model (`intent-preserve-source-memory`, `intent-augment-reasoning`, `intent-govern-memory`, and the revision-pinning, contract and audited-history decisions). It was not imported, edited or superseded.

## Bounded experiment

Specified in `tranche-2-primitives.md` under "Bounded experiment". Not implemented.

Synthetic evidence A, B and C. Two persistent entities. A coverage assertion grounded on A, an exposure assertion grounded on B, and a later competing assertion grounded on C that does not replace the first. A fixture-declared warrant and a fixture-declared dependency point at those assertions and leave A, B and C byte-for-byte unchanged. A second context keeps its selection. The first context switches with an expected revision and later restores the earlier selection, with the intervening selection still readable. A concurrent reader gets one view or an explicit retry.

Negative controls, applied before ranking, traversal or disclosure: a principal without a grant on C learns nothing of C; a use grant cannot publish a contract change; a contract change that drops an access check is refused; a bounded traversal returns partial, which is distinct from empty and from denied.

Two checks stay independent. The structural check covers identities, unchanged evidence, the unaffected context, the non-disclosing denial, the refused bypass and the partial result. A person may read both competing assertions and confirm that neither was marked true. Agreement with a generated answer is not a pass. The matched legacy and external-model run records coverage, exact citations, misses, calls, latency and failures, and it is not this product acceptance.

## Decisions the owner still needs to make

- OQ-001. Accept, narrow or replace the immutable contract revision and the explicit compatibility judgement.
- OQ-002 and OQ-007. Accept selection-by-reference, and choose a service-managed active reference or a consumer-held pointer.
- OQ-003. Leave numeric budgets unmodelled until a measured run, or set a budget from evidence.
- OQ-006. Accept or replace the configured local owner or administrator as the fixture principal. Identity, grant scope and contract configuration stay unauthorised until then.
- OQ-008. Accept or reject moving the matched comparison out of product acceptance.
- OQ-010. Confirm that an ordinary declared relation is enough for a warrant and for joint premises.
- OQ-004 and OQ-009 stay open. This classification is not a migration plan, and retention is still unmodelled.
- OQ-005 stays open. No federation link was added.

## Not done

The proposal is not approved and not committed into the canonical model.
No runtime file was edited. No function was retired. PR #82, PR #84, PR #88's
merge, and Abigail were not changed. SCL was not patched. The next step is
owner review of the new requirements, the amended acceptance text, and
OQ-001, OQ-002, OQ-006, OQ-007, OQ-008 and OQ-010.
