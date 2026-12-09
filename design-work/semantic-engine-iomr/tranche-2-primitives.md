# Tirzah tranche 2 — primitive contract

7 December 2026. This is the evidence source for the second modelling tranche on issue #89. It amends the proposed model `proposal-7eca459bd88e5bb430904a14`. It does not approve that model, choose a storage engine, or retire running behaviour.

The SCL pin remains `536abdd2a9bc4e43204615b1c3a22268dada039a`, experimental `iomr-evolved` 2.1.0. That commit is still `origin/main`. SCL pull requests #80–#84 are open and were not used. The product repository still has `docs/open-questions.md`, so whole-model validation on this pin continues to report a question-register collision. Proposal validation is the check this tranche uses.

Abigail issue #2 was read as a consumer case: persistent conceptual entities, several contextual realisations of one entity, premises, grounds, warrants, dependencies, dissonance, and a new derived relation over unchanged evidence. No Abigail type, identifier, or ontology is a Tirzah record.

## What Tirzah judges

Tirzah checks declared structure. That check covers identities, declared types, endpoints, direction, a cardinality when one is declared, a context label, the contract revision an assertion was checked against, explicit grants, expected revisions, and stated bounds. Tirzah does not decide that an inference is true, that a conceptual entity is worthwhile, that a warrant is sound, that a question is pertinent, or that a decision is appropriate.

## Minimum primitives

The candidate vocabulary is the smallest set that can carry the consumer case without a new constraint language and without a mandatory SCL runtime. Names such as dependency, qualification, and dissonance are entries a consumer declares. They are not engine builtins.

### Evidence identity

A logical source, an immutable revision of that source, and a locatable span inside that revision are three identities. A later interpretation cites them. It does not rewrite them.

### Conceptual entity

A consumer-declared conceptual entity has a persistent identity. That identity stays put across source revisions, across assertions about the entity, and across contextual assessments. A new entity identity exists only when an authorised consumer states a new entity. A changed assessment is not a new entity. Tirzah does not score the entity's worth.

### Assertion identity

An assertion has its own identity. Sharing endpoints and a type does not make two assertions the same assertion. A changed interpretation is a revision of an assertion or a separate competing assertion. It is not a new source revision.

### Grounds and warrants

Each ground is its own reference to an evidence span or to another assertion. Several grounds of one assertion stay addressable one by one. A warrant, or any other inference link, is a consumer-declared typed relation with its own identity. Joint premises are that set of ground references together with the relation. Tirzah does not special-case a warrant type, and it does not judge whether the grounds support the assertion.

### Declared relations

A relation has a declared type, endpoints of declared kinds, and a direction. Optional cardinality and a context of applicability belong to the contract when the consumer declares them. Dissonance, dependency, and qualification are ordinary declared types in a fixture. The engine checks the declaration. It does not decide that a dissonance holds.

### Mapping by reference

A mapping revision is a selection of existing assertion identities for one context. Including an assertion does not copy its evidence and does not mint a new assertion identity. A change to the selection is a map revision. A change to grounds is an assertion change. A change to source bytes is a source revision. Map identity, map revision, assertion identity, and source revision stay distinct.

Two representations were compared. A selection by reference can coexist with other selections over the same assertions, and it does not require a whole-graph copy. A full copy of the graph for each view remains possible as an implementation and is not required. Who stores the single active reference for a context remains open: a service-managed compare-and-set reference is the candidate for the fixture, and a consumer-held pointer outside the engine is the alternative.

### Contract versions

A contract revision has its own immutable identity. An assertion records the contract revision it was checked against. Adopting a later revision records an explicit judgement of compatible, incompatible, or unchecked. The engine does not infer that judgement. A single mutable contract was set aside because it can reinterpret stored assertions without a recorded decision. An executable constraint language, and any arbitrary server-side script, stay outside this contract.

### Scoped grant

The fixture candidate uses one configured local owner or administrator as the principal who records grants. A grant names a consumer principal, a scope, and a context. Evidence disclosure, assertion mutation, mapping selection, and contract configuration are different scopes. A consumer identity is recorded on its own. It is not taken from a model provider, and it is not inferred from an assertion the consumer makes. Cognitive intent does not create a grant. This principal is a candidate for review. The owner has not chosen it.

### Acceptance split

Product acceptance for composable operation is a deterministic consumer completing the authorised fixture inside declared bounds, with an explicit complete, partial, denied, or unavailable result on each operation. A matched comparison of legacy retrieval and an external model is transition evidence for issue #86. It records coverage, exact citations, misses, calls, latency, and failures. It is not required for that product acceptance. No numeric performance budget is stated here.

### Separate scores

Lexical and vector scores, where a read offers them, stay separate components. An ordering, when the consumer requests one, still returns those components. The engine does not select a winning interpretation. Denied items are excluded before any ordering.

## Identity distinctions

A changed interpretation is an assertion revision or another assertion. A changed context or assessment is a mapping selection or an assertion context. A new source revision is a new immutable evidence revision. Those three events stay distinguishable in the records a consumer can read back.

## Bounded experiment

The fixture is synthetic and local. Evidence A says an automated check covers a listed set of failure modes. Evidence B states a limit on residual exposure. Evidence C, added later, says one listed mode sits outside the automated check. Two persistent entities, coverage and residual exposure, are stated once. One assertion grounds a coverage claim on a span of A. Another grounds an exposure claim on a span of B. A later assertion, grounded on a span of C, competes with the first and does not replace it. A warrant relation and a dependency relation are declared by the fixture contract and point at those assertions. Adding them leaves the bytes and revision of A, B, and C unchanged. A second authorised context keeps its previous selection. The candidate map in the first context changes by an expected-revision selection, and an explicit later selection restores the earlier map. History of the intervening selection remains readable. A concurrent reader receives one complete view or an explicit retry. A principal without a grant on C learns nothing about C through search, traversal, history, or a denial. A principal who may use a contract and may not configure it cannot publish a contract change. A contract change that would drop an access check is refused. A traversal that meets its bound returns a partial result, and that result is distinct from an empty result and from a denial.

A deterministic client drives the fixture. No engine language model is required. The independent check is structural: identities, unchanged evidence, an unaffected context, a non-disclosing denial, a refused bypass, and a partial result. A person may also read the two competing assertions and confirm that the engine did not mark either one true. Agreement with a generated answer is not the criterion.
