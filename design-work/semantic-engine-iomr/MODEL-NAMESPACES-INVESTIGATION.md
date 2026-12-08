# Linked model namespaces — investigation on API v1

8 December 2026. Responds to the owner addendum in [BUILD-NEXT.md](../../BUILD-NEXT.md)
and Abigail's `SEMANTIC-MATURATION-AND-QUIET-COGNITION.md` at
`e4ce29f979da48e23dca9150bf4acb67df77a286`. This is an architecture
investigation. It changes no engine behaviour and approves no rewrite or
migration. [Fixture](../../tests/test_semantic_model_namespaces_experiment.py)

## The question

The owner prefers Tirzah as the authoritative store for CUVs and their
relationships. The question is whether the engine can act as a configurable
relational store where consumers define their own models (entity types,
relation rules, constraints), keep several models side by side and link them,
with offline JSON still available. IOMR is one example of such a model, and a
CUV cluster is another.

Tirzah's part is the persisted identity, revisions, relationships, scope and
provenance. It does not decide what a CUV is worth or how it was derived
(Abigail), what a term means (Mahalath), or whether an IOMR model is approved
(SCL).

## What was tested

The fixture builds the smallest case the addendum asks for, on JSON and on a
real `mongod`:

- `cuv-model` holds two units and a `distinct_from` assertion grounded on an
  exact evidence span.
- `req-model` is a second specification. Its requirement `addresses` a unit in
  `cuv-model`. That cross-model link is grounded on the exact cluster
  assertion revision and the same span.
- Controls: the cluster assertion is retired after the link is made; an
  incompatible rule revision is offered to `req-model`; a reader and a writer
  hold grants on `req-model` only; a third, undeclared model reuses the type
  name `unit`.

The model, type and relation names are synthetic. None of them is a proposed
CUV or IOMR ontology.

```sh
python -m pytest -q tests/test_semantic_model_namespaces_experiment.py -rx
TIRZAH_NAMESPACE_BENCHMARK=1 python -m pytest -q -s tests/test_semantic_model_namespaces_experiment.py -k read_costs
```

Result on both backends: 6 passed, 8 strict expected failures (the gaps
below), benchmark skipped unless enabled.

## What v1 already supports

Treating one scope as one model works for the core of the request.

- **Exact historical grounds across models.** The link keeps the exact
  cluster revision it was grounded on. After the cluster assertion is retired
  and the store is reopened, the link's view still contains revision 1 with
  status `active`, and revision 2 does not leak into it.
- **Contract revisions are guarded.** A revised `req-model` contract that would
  invalidate the existing link is refused at adoption. The store is unchanged
  and the earlier contract stays active. Each assertion also records the exact
  contract revision it was checked against.
- **Scope rules hold across models.** A reader of `req-model` alone gets the
  same `Unavailable` error for the cross-model link as for something that was
  never recorded. Its active view silently omits the link and contains only
  `req-model` records. A writer in `req-model` alone cannot create a link to a
  unit it cannot read, and the store is left unchanged.

## Gaps

Each gap marked *pinned* is a strict expected failure in the fixture, so
closing it will turn that test red until the test is updated.

| Gap | Current behaviour | Pinned |
| --- | --- | --- |
| Implicit type equivalence | Entity types are bare tokens. A `req-model` rule for `unit` accepts a `unit` entity from any readable scope, including an undeclared third model. Two models that use the same name are treated as the same type. This is the "implied equivalence" the owner ruled out. | yes |
| No declared references | A contract cannot say which other models its relations may point into. The only limit on a cross-model link is the writer's read grant. | yes |
| G1 — no attributes | An entity is a key, a scope and one type token. It has no attributes, no attribute schema, and it cannot be revised (`entity()` takes no prior revision). | yes |
| G2 — no discovery | There is no listing or latest-revision lookup. Consumers must already know exact references. | yes |
| G3 — no attested speaker | `recorded_by` is the writing principal. Who said a dialogue turn is host metadata outside Tirzah. | no |
| No explicit model identity | A "model" is a scope plus its one active contract. Access scope and model identity cannot vary independently. | no |
| Entity types are not declared | Contracts declare relations only. Any token is accepted as an entity type. | no |
| One shape per relation name | A contract cannot declare `refines` for both `unit → unit` and `unit → assertion`. | no |

Bounds also apply to cross-model links in the same way as local ones: 32
members in a mapping, 128 records in a closure and 32 operations in a
transaction. The benchmark had to split entity creation into batches of 16 for
this reason.

## Measured evidence

Six mappings were built in one store (snapshot 47,653 bytes encoded, store
revision 29). Each pair has the same number of links, either all inside
`req-model` or all pointing into `cuv-model`. The timing is the median of 25
`read_mapping` calls, with the shapes alternated so both see the same
snapshot. The figures are medians in milliseconds from three separate runs on
this machine, shown as the range across runs.

| Backend | Links | Closure records | Local (ms) | Cross-model (ms) |
| --- | ---: | ---: | --- | --- |
| JSON | 1 | 5 | 0.82–1.73 | 0.81–1.58 |
| JSON | 8 | 19 | 1.00–1.68 | 0.99–1.74 |
| JSON | 32 | 67 | 1.55–2.42 | 1.44–3.00 |
| MongoDB | 1 | 5 | 2.93–5.65 | 2.73–5.54 |
| MongoDB | 8 | 19 | 3.01–5.99 | 2.97–5.77 |
| MongoDB | 32 | 67 | 3.55–6.69 | 3.88–6.47 |

Linking across models did not change the closure size, and it made no
consistent difference to read time. The one exception was JSON at 32 links,
where cross-model reads were slower in two runs (2.94–3.00 ms against
2.31–2.42 ms) and faster in the third. That is within run-to-run variation at
this scale. As in the earlier history profile, the cost is dominated by
loading the whole snapshot, not by how many models a view crosses.

An earlier version of this benchmark built each pair in sequence on a growing
store, so the cross-model mapping was always read from a larger snapshot. That
ordering produced an apparent cross-model overhead which disappeared once the
pairs were read from the same snapshot.

## Alternatives

**A. Convention only (no engine change).** Consumers prefix type tokens with
the model name and keep one model per scope. This costs nothing today, but the
engine still cannot detect accidental equivalence or undeclared links, so the
owner's rule rests on consumer discipline. It does nothing for G1 or G2.

**B. Extend contracts, keeping scope as model (recommended next slice).**
Additive and compatible with API v1:

- A contract revision may declare its entity `types`, each with an optional
  attribute schema.
- It may declare `references`: the other scopes its relations may point into,
  and the type names it uses from each.
- Endpoint types are checked against the scope that owns the entity. A
  cross-scope endpoint must be in a declared reference and must have a type
  declared by that scope's contract.
- Entities gain revisions carrying attributes validated against their type's
  schema. Each assertion keeps recording the exact contract revision used.
- Contracts without these fields keep today's behaviour, so existing data and
  consumers are unaffected.

This closes the type-equivalence gap, declared references and G1, and makes
the other model's schema an explicit, versioned dependency. G2 can follow as a
bounded, scoped `latest(kind, key)` and a paged listing over records the
caller can read.

**C. A separate model record.** Introduce a `model` kind with its own identity
and contract chain, and let scopes govern access only. This allows several
models in one scope, or one model across scopes. It is the larger change and
touches adoption, selection and export. It is worth doing only if a consumer
needs access scope and model identity to differ. B can be extended into C
later without breaking its data.

**Not considered:** a consumer-side overlay in Abigail, because the owner wants
Tirzah to be authoritative; and copying SCL's governance or approval model
into Tirzah, which the addendum excludes.

## Decisions needed from the owner

1. Should model identity stay the same as access scope (B), or should it be
   separate (C)?
2. When one model references another, should it pin an exact contract revision
   of the referenced model, or follow whatever revision that model currently
   has adopted? Pinning is stricter. Following means a referenced model can
   change its types under existing links, so adoption checks would have to
   span models.
3. Who may declare a reference into another model: the referencing model's
   configurer alone, or only with a grant from the referenced model as well?
4. For G3, should Tirzah record an attested speaker field, and on whose
   authority (the host's statement or a principal's own record)?
5. For semantic evolution, Tirzah can offer both "revise this identity"
   (maturation) and "new identity with a recorded relation to the old one"
   (a shift in meaning). Which applies in a given case is decided outside
   Tirzah. Is that division right?

The question of who owns the lifecycle of quiet-period work remains open.
Under B, pending-work records could be an ordinary consumer-defined model
rather than queue infrastructure. That is an observation, not a proposal.

## Limits of this investigation

- One machine, a 47 KB snapshot and small sizes. The figures show that the
  shape of a link does not matter, not how the engine scales.
- Tested on a standalone `mongod`; replica sets were not tested.
- The gap tests check that a capability is absent. They do not test a
  proposed design.
- No consumer has yet reviewed alternatives B or C.
