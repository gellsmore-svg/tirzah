# Tirzah owner decisions, 7 December 2026

This file records owner comment 7488789774 on issue #89, and the engineering detail inferred from it. It is evidence for an amendment of `proposal-7eca459bd88e5bb430904a14`. It does not approve the model and it does not authorise a runtime build.

The amendment is checked with SCL `43c0ba19fd7f52d96137dbcb00998533ba10b0fd`. That is `origin/main` after the merge of the framework fixes #75–#79 and the question-register scope fix #76. The 2.1.0 metamodel bytes are unchanged from `536abdd`, which remains the pin at which the proposal was first submitted. The product metamodel file was not replaced.

## Owner acceptance

Graham accepts all seven recommendations in approval-readiness review 7488603399. Immutable identifiable semantic contract revisions have an explicit compatibility judgement. A mapping selects by reference and resolves the chronological assertion revision. The active selection is service-managed and coherent, and the consumer chooses it. The first slice uses a simple explicit local authority. Performance budgets are grounded in measurement. A legacy comparison is transition evidence only. Joint premises and alternative grounds retain their meaning without engine reasoning.

Tirzah must support a portable JSON-backed mode in addition to MongoDB. It must be operable without a live listener or a database server. Selected material must be capable of Git storage where appropriate. This is a functional offline persistence backend, not an export, an import, or a Mongo dump. Git is not required. Semantic identity, access checks and history are the same across backends.

The owner asked for the stated requirement and the inferred detail to be recorded separately, for accepted questions to be resolved to the extent agreed, and for the remaining engineering uncertainties to stay open. No production migration and no runtime build are authorised. The exact proposal revision is what the owner will approve.

## Portable JSON persistence

Tirzah provides a portable JSON-backed persistence mode in addition to MongoDB. The mode operates with no live listener and no database server. Selected material can be stored in Git. The mode is a persistence backend. Git is not required. Identity, access and history do not depend on which mode is in use.

## Persistence behaviour

Writes are bounded and atomic in both modes. A write whose expected revision is stale is refused and changes nothing. Reopening the store with no listener returns the history the previous process recorded. Large or sensitive evidence is separable from semantic and configuration material that may be versioned. A selection placed in Git contains neither credentials nor restricted content. No file layout and no storage granularity is chosen before a feasibility fixture has compared the two modes on the same cases.

## Chronological assertion revisions

A mapping revision names assertion revisions. Resolving it returns those revisions, the grounds recorded on them, and the contract revision recorded on them. A later change of grounds is a new assertion revision. An earlier mapping revision does not follow that later change. Selecting a revision does not copy its evidence and does not mint a new assertion identity.

## Joint and alternative grounds

A joint group of grounds is a different structure from several independent alternative grounds. Both stay addressable. An ordinary consumer-declared relation may express either, provided the group is not flattened into independent supports. Tirzah does not judge which group supports an assertion.

## Service-managed selection

Each authorised context has one service-managed active mapping revision. A change names the expected revision. A stale change is refused. The consumer chooses the selection. The engine does not decide that one selection is the right interpretation. Another context is left unchanged, and an explicit later transition can restore an earlier selection while the intervening selection stays readable.

## Measured budgets

No numeric performance budget is an acceptance criterion of this model. A budget counts only after it has been measured. The matched legacy and external-model comparison remains transition evidence. It records coverage, citations, misses, calls, latency and failures, and it is not enduring conformance.

## Local fixture authority

The first slice uses one configured local owner or administrator. That principal records explicit grants. A consumer identity is not taken from a model provider, and it is not inferred from an assertion. Authority beyond this local fixture is not decided here.

## Transition evidence

Product acceptance of composable operation is a deterministic consumer completing the authorised fixture inside declared bounds, with an explicit complete, partial, denied or unavailable result. The legacy comparison described under Measured budgets is not that acceptance.

## Transitive access

Access is checked before discovery, ranking, traversal and disclosure, including a ground of a ground, and including historical and candidate views. This sentence is carried from review 7488603399. It was not one of the seven named acceptances. It remains an inference on the existing access requirement.

## Bounded experiment

The same synthetic fixture runs against MongoDB and against the portable mode. The portable run uses no listener and no database server. It is closed and reopened, and the history is the same. A stale writer is refused. A second context keeps its selection. Evidence bytes, assertion revisions and grants match across the two modes. The fixture does not choose a JSON file layout. Structural checks stay separate from a person's confirmation that neither competing assertion was marked true.
