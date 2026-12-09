# Owner amendment, 7 December 2026

Amendment of `proposal-7eca459bd88e5bb430904a14` through `update_proposal`.
Not an approval, not a commit into the canonical model, and not a runtime build.

## Service result

| | |
|---|---|
| Pin | SCL `43c0ba19fd7f52d96137dbcb00998533ba10b0fd` |
| State | `proposed`; reviewer approval required; approval absent |
| Proposal revision | `893d9405f7874be1f85defcacacc16bd9edde901c0d02f36e411309eee890a7f` |
| Previous revision | `937971cd33abd25f77ed52083bc04eb93d31f2cbbd798ceb6ad74224f9d6f51d` |
| Base model revision | `63455f372f2b9dc91080243d2c26ade4a8d8cec8416666209e1f1dbed170cccb` |
| Validation | `valid`, 0 findings, no destructive changes |
| Whole model | `validate_model` valid. The merged register fix no longer treats `docs/open-questions.md` as a second register. |
| Changes | 155: 46 records, 93 relationships, 3 sources, 13 questions |
| Coverage | `get_intent_coverage` on the proposal: candidate valid, every intent traceable, no cycles. `product_ready` is false. |

`product_ready` is false because the records are still uncommitted, and because OQ-009, OQ-011 and OQ-012 still name records. OQ-004, OQ-005 and OQ-013 stay open and do not name a record.

The 2.1.0 metamodel bytes are unchanged from `536abdd`. That earlier pin is where the proposal was first submitted. This amendment uses the merged main because the owner asked for whole-model validation on the reviewed register fix.

## What is stated

In the change list:

- `decision-consumer-configurable-semantic-enforcement` (unchanged)
- `decision-accepted-tranche-2-discipline` (comment 7488789774: the seven acceptances and the portable JSON mode)
- `requirement-portable-json-persistence` (the functional backend requirement, in the owner's terms)

Direct restatements are `derived`: chronological assertion revisions, joint grounds kept distinct from alternative grounds, service-managed selection, immutable contract revisions, the local fixture principal, and legacy comparison as transition evidence only.

Inferred, and still open: atomic stale-safe writes, separation of sensitive evidence, no chosen file layout (`requirement-portable-persistence-behaviour`, OQ-012), the missing measured bound (OQ-011), and the transitive-ground sentence on the access requirement. That last sentence comes from review 7488603399 and was not one of the seven named acceptances.

## Basis on commit

The proposal origin is still `ai-inferred`. In this SCL pin, applying that origin stores every new record as `basis: derived` with `original_basis: inferred`, and moves `proposed` to `planned`. The stated and derived labels above are in the change list the owner reviews. They are not preserved as stored basis by `commit_change`.

## Not done

No approval, no canonical write, no runtime file, no Mongo or JSON implementation, no retirement, no merge.
