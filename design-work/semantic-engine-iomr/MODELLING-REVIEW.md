# Clean-sheet product IOMR: bootstrap and modelling review

First CLI tranche: model bootstrap, validation and review evidence only.
Nothing here is model approval, runtime work, retirement or a release. The
runtime (`main` 92eb70d) and the earlier product model (#82) are untouched.

## Tooling

SCL development candidate `536abdd2a9bc4e43204615b1c3a22268dada039a`,
`iomr-evolved` 2.1.0 (experimental). The service was run from that
checkout against this repository's root, through `python -m scl --root …
api …`, the same contract as MCP.

## Bootstrap (configuration only)

SCL has no supported bootstrap operation, so the scaffold was written as
reviewable configuration (see SCL finding 1):

- `imk.json`: `iomr-evolved` 2.1.0, model path `knowledge`, `model_id`
  `tirzah-semantic-engine`, no sources, no expectations.
- `knowledge/metamodel.json`: byte-identical copy of the shipped
  `src/schemas/iomr-metamodel-2.1.0.json` at `536abdd`.
- `knowledge/nodes/records.json` and `knowledge/relationships/links.json`:
  empty arrays.
- `meta/open-questions.md`: the required register header, with no entries.

The service accepted the empty scaffold: `get_context` reports model
`tirzah-semantic-engine`, metamodel 2.1.0, at model revision
`63455f372f2b9dc91080243d2c26ade4a8d8cec8416666209e1f1dbed170cccb`. No
canonical record was written directly.

## Proposal

| | |
|---|---|
| Proposal | `proposal-7eca459bd88e5bb430904a14` |
| State | `proposed`, not approved; one reviewer approval required |
| Proposal revision | `4f29257a425254abf396a7235c808a5d2bf111c206cfe3e215492ad5783acceb` |
| Base model revision | `63455f372f2b9dc91080243d2c26ade4a8d8cec8416666209e1f1dbed170cccb` (empty scaffold) |
| Candidate revision | `e525a5bdcfe21cac…` (from the preview payload) |
| Validation | `valid`, 0 findings |
| Changes | 93: the 80 changes of `iomr-proposal-request.json`, plus the amendments below |
| Destructive changes | none |

The request was submitted unchanged with `propose_change` (`valid`, 0
findings). Then it was amended once with `update_proposal`:

1. **The owner-stated decision is now distinguishable.** All 80 requested
   changes are `basis: inferred`, with one generic inference text, including
   the two requirements that carry the one decision the owner explicitly
   confirmed. The amendment adds
   `decision-consumer-configurable-semantic-enforcement` (Decision, basis
   `stated`, evidence `#Consumer-configurable semantic enforcement`). It
   constrains `model-relationship-evolution`,
   `requirement-relationship-assertion-contract` and
   `requirement-semantic-contract-evolution`. Those two requirements remain
   `inferred`; their inference now names the Decision they derive from. No
   other product meaning was changed.
2. **Nine open questions** (`add_question`, compiled into
   `meta/open-questions.md` on commit):

| ID | Risk | Question (short) | Blocks | Raised by |
|---|---|---|---|---|
| OQ-001 | High | Smallest declarative semantic contract, and its revision governance | relationship-assertion-contract | design basis |
| OQ-002 | High | Identity and sparse revision representation for coexisting mappings; coherent-read and compare-and-set contract | mapping-identity | design basis |
| OQ-003 | Medium | Search primitives, score components and measured bounds | composable-read-primitives | design basis |
| OQ-004 | Medium | Retain/adapt/retire/create and migration after review | baseline assessment | design basis |
| OQ-005 | Medium | Cross-product boundaries with Abigail and Mahalath before federation | federation links | design basis |
| OQ-006 | High | Who grants access scopes, mutation authority and contract-configuration rights; how consumer identity is established | mutation-authority, scope-before-discovery, assertion-contract | modelling review |
| OQ-007 | Medium | Ownership of the active mapping reference and its interface | scoped-map-selection | design basis |
| OQ-008 | Medium | Whether legacy/AI comparison belongs in product acceptance or in the #86 experiment | independent-consumer-operation, primitive-composition | modelling review |
| OQ-009 | Medium | Where retention and physical erasure are governed | assertion-lifecycle | design basis |

## Coverage and traceability

The candidate was inspected in memory with SCL's own `apply_changes` and
`intent_coverage`, writing nothing (see SCL finding 3):

- `intent-constrained-semantic-memory` is refined by five Intents, with no
  direct Outcome (coverage `descendant`). No redundant parent Outcome is
  needed in 2.1.0.
- Each refinement has one direct Outcome → Model (system-system, consumer
  and engine) → 3–5 Requirements, 18 in all. Every Outcome is traceable to
  a Requirement.
- There are no refinement cycles, uncovered leaves, declared gaps or
  untraced Outcomes.
- Every evidence anchor resolves in `design-basis.md`.

Coverage shows traceability, not that the purposes are fulfilled, and not
product readiness while High questions remain open.

## Semantic review findings (for the owner)

1. The model is faithful to `design-basis.md`. Each refinement, Outcome,
   interaction and Requirement corresponds to a stated paragraph. No
   storage, transport, reasoner or numeric threshold is modelled.
2. Authority is the material gap (OQ-006). Many requirements depend on an
   "authorised consumer", but no record or interaction states who grants
   authority, or how configuring a contract differs from permission to
   change or bypass it.
3. Product acceptance includes experiments (OQ-008). The comparative cost
   and legacy-retrieval measurements read as the #86 transition experiment.
4. Provenance is uniform. Every record carries the same generic inference
   text. Review may want record-specific reasons where wording goes beyond
   the design basis.
5. There is no Project record. SCL does not require one, but one would name
   the product when this model is later federated.
6. All Models are system-system. A human administrator or owner appears
   nowhere, which is consistent with the design basis but connected to
   OQ-006.

## SCL framework findings

1. **No bootstrap.** SCL offers no operation to create an empty project
   (`imk.json`, model directories, metamodel copy, register). It had to be
   written as configuration. The service accepted it, but a supported,
   validated bootstrap would remove hand-written setup.
2. **One question register per repository.** `validate_model` fails with
   `questions.central` because this repository already has its own
   `docs/open-questions.md`. SCL scans the whole repository for
   `open-questions*.md`. A product repository that adopts SCL alongside its
   own documents cannot pass whole-model validation without renaming
   unrelated files. Proposal validation is unaffected. Tirzah's file was
   left as it is.
3. **No coverage on a proposal.** `get_intent_coverage` reads only committed
   models, so a first proposal on an empty model cannot be checked for
   recursive coverage or readiness through the service.
4. **Readiness ignores questions and status.** `product_ready` considers
   coverage and traceability only. It is true here although High open
   questions block requirements in the tree and every record is `proposed`.
5. **Generated documents at the root.** On commit the service writes
   `TRACEABILITY.md` and six `docs/REQUIREMENTS-*.md` files at fixed paths.
   None collide now, but the locations are not configurable for a product
   repository.

## Recommended next steps

1. Owner review of `proposal-7eca459bd88e5bb430904a14`: the Intent
   decomposition, the five Outcomes and their measures, the 18 Requirements,
   the stated Decision, and OQ-006 and OQ-008 in particular. Approve with
   your own `approve_change`, or request changes through `update_proposal`.
2. Decide OQ-008 before committing, because it changes product acceptance.
3. After approval and commit, assess the baseline runtime and #82 against
   each requirement (retain/adapt/retire/create/unknown, conformance
   evidence apart from existence), and design the #86 same-corpus
   experiments, as in `CLI-MODELLING-PROMPT.md`.
4. The SCL findings are raised as gellsmore-svg/SCL#75 (bootstrap), #76
   (question register scope; it blocks clean whole-model validation here),
   #77 (coverage on a proposal), #78 (readiness blockers) and #79
   (generated document locations).
