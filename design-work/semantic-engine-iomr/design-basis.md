# Tirzah — constrained semantic memory engine

## Authority and scope
7 December 2026. Owner agreed to proceed with the clean-sheet modelling approach discussed in #87, following the mapping investigation #86 and Abigail #1. This draft proposes a new product definition independently of the previous architecture. It does not approve an implementation, retire or delete the prior product, or approve the model itself. Existing runtime main 92eb70d2a91bbeed3cfcc56a772c19ed6b0993ad and draft product model PR #82 at af25d1a06d40dcb2997be3b6bd633604cd3db6ed are preserved as comparative evidence. SCL development candidate 536abdd2a9bc4e43204615b1c3a22268dada039a / iomr-evolved 2.1.0 is experimental.

## Overarching intent
Enable independent consumers to preserve, inspect, navigate and evolve evidence and semantic relationships within explicit contextual, chronological, access and integrity constraints.

Tirzah provides semantically constrained memory and relationship operations; the consumer determines cognitive purpose, interpretation, pertinence, relevance and retrieval/consolidation strategy. The engine enforces structural and declared semantic contracts, not the truth of an interpretation. No embedded reasoning agent, database, language model, REM schedule, Abigail dependency or compulsory runtime SCL consultation is presumed.

## Refinements of purpose
- Preserve trustworthy and inspectable evidence: maintain source identity, original information, recorded revisions, location and provenance independently of interpretations.
- Enable semantically disciplined relationship evolution: create, inspect, revise, retire and navigate relationship assertions within declared constraints, distinguishing observed structure from inferred meaning, temporal succession from independent contextual alternatives, and evidence from truth claims.
- Sustain independent and coherent semantic mappings: enable coexisting current, candidate, historical and experimental views over shared evidence and assertions, with consumer-controlled scoped selection and recoverable transitions.
- Enable composable memory operations: allow independent consuming systems to efficiently assemble retrieval, navigation and change strategies from bounded, predictable primitives without compulsory cognitive orchestration or opaque relevance selection.
- Preserve integrity and authority: enforce contextual access, mutation authority, referential and revision integrity, transactional coherence, lifecycle constraints and operational limits across all operations.

## Consumer-configurable semantic enforcement

Owner clarification, 7 December 2026: Tirzah owns structural enforcement and enforcement of declared semantic constraints; consuming intelligence owns cognitive judgement, including whether an asserted relationship is actually warranted by evidence. Authorised consumers can configure the applicable semantic constraints rather than depend on a hardcoded domain-specific vocabulary or rules. Distinguish configuring a semantic contract from permission to change or bypass it. Universal engine integrity, source identity, access and authority constraints cannot be weakened by a consumer's semantic configuration.

The contract and applicable version must be identifiable and inspectable. Changes to a contract must not silently reinterpret existing assertions, alter another context or render a historical view falsely coherent. Consumers can propose changes and evaluate affected assertions/mappings within their authority. The first realisation should exercise two different consumer-declared contracts over a shared fixture, including a relationship permitted by one and rejected by the other, and a deliberate contract revision with explicit compatibility consequences. No general-purpose executable constraint language, SCL runtime dependency, particular syntax or unrestricted code execution is prescribed. Start with the smallest useful declarative constraint set and extend based on demonstrated need.

## Conceptual distinctions
Evidence identity is not relationship identity. Relationship assertions may share endpoints and type but differ in grounds, context, origin or interpretation. Revision/supersession expresses evolution of an assertion; alternative assertions may coexist. A map selects applicable assertions for a defined context; a map revision is not the same as a source revision. An active reference selects an applicable map revision, not truth and not necessarily latest. One default per authorised context, not globally. Consumer decides applicability within granted authority; service ensures selection is coherent. Preserve history, avoid silent rebinding, enforce access before ranking or traversal, including derived links and diagnostics. Historical/alternative retrieval remains subject to current authority. Physical erasure is a separately governed retention concern, not routine relationship deletion.

## First realisation
A synthetic corpus with stable logical source identities and exact locatable evidence A, B and C. Ingestion establishes an initial assertion; later information C supports a revised or competing interpretation. A client composes primitive operations to discover and read evidence, create assertions, construct and compare an alternative mapping, then switch selection under expected revision and inspect earlier states. A second scoped client provides negative controls. Demonstrate coherent reads while candidate changes, promotion and rollback; no performance or zero-downtime claim before measurement. Use the same fixture, model and bounded resource budget to compare existing retrieval against external AI composing primitives; exact citation, evidence coverage, misses, calls/latency/token cost and security. Include a deterministic non-LLM client to establish independent usefulness.

Proposed outcomes:
1. A consumer can retrieve the exact authorised evidence with stable identity, revision, position and provenance; changing a source never silently changes a previously issued reference.
2. A consumer can construct and evolve meaningful relationship assertions, retain grounds and history, and distinguish unsupported, conflicting, superseded and context-specific meaning; invalid operations are refused.
3. Independently identifiable mapping views coexist; consumer can prepare and inspect candidate while current view remains coherent, switch and restore scoped selection, inspect history and avoid unrelated changes.
4. A consumer can compose bounded, efficient primitives to discover, read, navigate and mutate authorised memory without a mandatory engine-owned reasoning or retrieval plan. Measure usefulness and cost, not just API existence.
5. Access, authority, integrity and operational bounds hold across direct, indirect, historical and alternative operations; negative controls distinguish unavailable from empty and never expose denied information.

## Interaction models
- Consumer records source evidence, obtains stable revision-specific references, and locates/reads exact evidence; a later revision preserves old identity and makes stale handling explicit.
- Consumer proposes a typed relationship assertion with context and grounds, queries it and revises/retires it; engine validates declared constraints and records history without deciding cognitive truth.
- Consumer creates/derives a candidate mapping, compares with active mapping, validates changes and requests scoped selection transition using expected revision; engine publishes coherent selection and allows earlier view/explicit restoration.
- Consumer composes a query or script against constrained API/SDK using indexed filters, search candidates, adjacency, traversal, pagination and batch reads or changes; engine returns explicit scoped results and diagnostics. No arbitrary script execution as a memory primitive or direct database access; script runs in consuming environment.
- Consumer attempts authorised and unauthorised operations; engine checks rights before data disclosure, ranking or traversal and mutation, applies resource bounds and returns typed failures; changes are atomic or explicitly rejected.

## Modelling and experiment decisions
The first candidate deliberately models no specific storage architecture, physical graph copies, numeric score thresholds, API transport, obligatory semantic reasoner or named snapshots. Scope is independent of ABI, persistence and model provider. Provide no raw database or credentials to AI code; authority is enforced in the engine. Preserve exact evidence identity/access guarantees demonstrated in #84 as design needs, not automatic inheritance of every old requirement. Existing retrieval may remain a useful optional convenience, baseline or producer pending comparative evaluation. Existing source ingestion can remain an optional producer. Source evidence and cognitive changes are not product IOMR edits. Consumer governs cognitive intent and choice of mapping, not Tirzah; exact active-reference ownership and interface mechanism remain for review.

## Open questions
- Resolved: semantic constraints are consumer-configurable and enforced by Tirzah; cognitive judgement remains with the consumer. Open: the smallest expressive declarative contract, including typed endpoints, direction, contextual applicability, cardinality, vocabulary and lifecycle where justified, and how contract revisions are evaluated and governed. Investigate #86.
- What identities and sparse revision representation support coexisting mappings, revisions, contextual assertions and historical retrieval without whole graph copying? What is the minimal coherent-read and compare-and-set transition contract?
- Which candidate search primitives and explicit score components enable effective external reasoning? Determine bounds and latency/quality acceptance with same-corpus comparative evidence.
- Which existing behaviours should be retained, adapted, retired or created after the new model is reviewed? How is old evidence migrated if required? No migration or destructive retirement in this modelling stage.
- Which interpretation/authority boundaries need cross-product agreement with Abigail and Mahalath? No guessed federation identifiers or supplier edits.

## Acceptance of product redefinition
First establish and review the new IOMR independently. Only then compare legacy implementation against it using source inspection and executed behavioural evidence. Classify retain/adapt/retire/create with traced requirements and explicit unknowns. Preserve historical model baseline and legacy evidence, including failed experiments. Confirm owner acceptance before marking old product superseded. SCL validation establishes model conformance, not runtime behaviour or product approval.
