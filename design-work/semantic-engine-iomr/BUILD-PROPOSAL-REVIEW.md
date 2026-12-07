# Tirzah build proposal review

Graham authorised the isolated dual-persistence build and resolved the first
fixture dispositions. The amended product candidate remains proposed and
awaits review of this exact revision. [Owner instructions](https://github.com/gellsmore-svg/tirzah/issues/89#issuecomment-7489585898)

| Item | Value |
| --- | --- |
| SCL pin | `af21cc797dc93dc046f793e422248b99ee95f909` with experimental 2.1.0 |
| Base model revision | `63455f372f2b9dc91080243d2c26ade4a8d8cec8416666209e1f1dbed170cccb` |
| Proposal | `proposal-7eca459bd88e5bb430904a14` |
| Proposal revision | `7bb4bdc88ad0eb0bc8591f2e636cd8e15166beb84875c7aa9acae352373e47a6` |
| Candidate revision in the default preview | `c30d58003581dbd3164b154a5ec72862bf36c2980467ce9f225cf2bba1c8359e` |
| Findings | Zero in whole-model validation, proposal validation and preview |

The 159 changes cover 46 records, 93 relationships, four sources and 16
questions. The six Intents have coverage with zero cycles. All 24
Requirements trace to the root Intent. SCL's readiness report accounts for
the pending records.

`OQ-009`, `OQ-011` and `OQ-012` are resolved within the experimental
scope. Retirement retains history, the fixture uses safe explicit bounds,
and the two backends are compared through an executable experiment.
`OQ-014`–`OQ-016` retain the wider retention, measured-budget and storage
engineering questions. The revised proposal extends transitive access to
derived Git material and specifies exact chained assertion revisions
and their recorded grounds.

## Provenance before integration

The current pin reproduced the issue #90 signature in the actual proposal
preview. `decision-accepted-tranche-2-discipline` is `stated` in the
submitted change list. Its preview body becomes `basis: derived` with
`original_basis: inferred`. The owner evidence remains attached to the
change list. The distinct record basis requires a satisfactory provenance
resolution before canonical integration. Structural validation and the
owner's build authorisation support the separate noncanonical experiment.
[SCL #90](https://github.com/gellsmore-svg/SCL/issues/90)

For model integration, review the exact proposal revision above and repeat
validation on the approved SCL pin selected for integration. A genuine
reviewer can then record approval against the exact proposal and integrate
through SCL. Any semantic change requires review of the resulting revision.

## Revalidation after the provenance fix

SCL `89a44c2cde2594f5a8036c372a5b6222c925fea1` returned a complete, valid
whole-model check and zero findings in `validate_proposal` and
`preview_change`. The base and proposal revisions in the table are unchanged.
The new default preview candidate is
`39523ab3fd254621ab56e491c8feae1bf9d1b61ff1cc753546965820b785723d`.
Coverage reports six traceable Intents and zero cycles. The proposal remains
`proposed` with `approval_verified: false`.

| Previewed record | Effective basis | Original basis | Claimed basis |
| --- | --- | --- | --- |
| `decision-accepted-tranche-2-discipline` | `derived` | `inferred` | `stated` |
| `intent-constrained-semantic-memory` | `derived` | `inferred` | `inferred` |

The new provenance distinguishes the owner's statement carried by the
proposal from an inference in that same proposal. The owner evidence
references remain present. `claimed_basis` records what the proposal
submitted. The separate question of authenticated reviewer attestation
of that claim remains open. [SCL #90](https://github.com/gellsmore-svg/SCL/issues/90)

From the Tirzah project root with that SCL pin installed:

```sh
scl api validate_model
scl api validate_proposal --json '{"proposal_id":"proposal-7eca459bd88e5bb430904a14"}'
scl api preview_change --json '{"proposal_id":"proposal-7eca459bd88e5bb430904a14","limit":100}'
scl api get_intent_coverage --json '{"proposal_id":"proposal-7eca459bd88e5bb430904a14"}'
```

For formal integration, the authorised reviewer requests their own
`preview_change` with `reviewer` set to their identity and checks the
proposal revision and approval payload. Their host records approval
through `approve_change` with that identity, proposal ID, and the live base
model revision as `expected_revision`, using its configured signature
policy. Only then can `commit_change` verify and integrate it. This
revalidation invoked read-only operations through `ModelService`.
