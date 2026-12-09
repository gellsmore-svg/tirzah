# Tirzah M1 slice — results

9 December 2026. Tirzah's bounded slice of collective milestone M1
(persistent cognitive continuity), from the first CURRENT NEXT TRANCHE in
[BUILD-NEXT.md](../../BUILD-NEXT.md). Everything here is experimental,
additive under consumer API v1, and noncanonical. There is no default
switch, no garbage collection, no migration and no deployment.

Tirzah's part of M1 is durable memory and work substrate: the records,
revisions, scope and atomic publication that Abigail, Mahalath, Keturah and
Deborah build on. No model call is involved, so the frontier-model policy
has nothing to evaluate here. The cognitive parts of M1 belong to the
consumers.

## What was delivered

| Tranche item | Delivered | Where |
| --- | --- | --- |
| (1) G2 paging | `page_latest(..., after=, status=)` with ascending key order and a `next` cursor. Grants and the full closure are checked before the bound, so a denied key never takes a slot or becomes a cursor. `list_latest` gains `after`. | `semantic_engine.py`; `test_semantic_m1_contracts_experiment.py` |
| (2) G1 typed attributes | A strict contract declares `types` with attribute schemas (string, integer, number, boolean; required flag). Entity revisions carry checked attributes, and type is fixed per identity. | same |
| (2) Namespaces and pins | Under a strict contract, endpoints must be in their rule's declared scope. Cross-scope endpoints need a reference pinned to an exact contract revision that declares the type. No name equivalence, no implied permission. | same |
| (2) G3 attested speaker | `source(speaker=)` needs an `attest` grant. `attestation` is recorded separately from `recorded_by` and excluded from portable export. | same |
| (3) Durable work | Generic `work` records with `claim`, `complete(expect_current=)`, `release`, `fail` and `retry`. Exact-revision compare-and-set, idempotent duplicate receipt, claimer-only completion, authority recheck. Atomic with other edits in the same transaction. | same |
| (4) Paged index | Segment list, per-key version index and per-scope selection log held as immutable pages behind the same compare-and-set manifest. Selection lookup bisects. Checkpoints gather active closures only. v1 segmented manifests still load. | `segmented_store.py`; `test_semantic_segmented_store_experiment.py` |
| Acceptance example | `consumer_m1_example`: scoped discovery of pending work after a restart, then claim, a stale-result refusal, and completion with exact revisions, offline on JSON. Identical expected outcomes on all four backends. | `consumer_m1_example.py` |
| Capability flags | `tirzah.experimental.features.API_FEATURES`. The pinned `consumer.py` is unchanged. | `features.py` |

```sh
PYTHONPATH=src python -S -m tirzah.experimental.consumer_m1_example
python -m pytest -q tests/test_semantic_m1_contracts_experiment.py tests/test_semantic_segmented_store_experiment.py
TIRZAH_SCATTERED_BENCHMARK=1 python -m pytest -q -s tests/test_semantic_segmented_store_experiment.py -k scattered
TIRZAH_HISTORY_BENCHMARK=1 TIRZAH_HISTORY_PROFILE=1 python -m pytest -q -s tests/test_semantic_engine_experiment.py -k fixed_corpus_growing_history
```

Real MongoDB ran in every backend-parametrised test. The only skips are
the opt-in benchmarks, controls specific to one layout, and the namespace
comparison, which runs on JSON only.

## Competing namespace choices

The same five cases, each with its expected outcome written before the
run, were applied to two designs:

- **A:** legacy contracts with type names prefixed by model.
- **B:** strict contracts with exactly pinned references.

| Case | Expected | A (prefixed tokens) | B (pinned strict) |
| --- | --- | --- | --- |
| declared model, declared type | accept | accept | accept |
| undeclared model reusing the type name | refuse | refuse | refuse |
| undeclared model copying the prefixed name | refuse | **accept** | refuse |
| declared model, type it does not declare | refuse | refuse | refuse |
| declared model without a read grant | refuse | refuse | refuse |

B met all five cases. A missed the one where another model copied the
prefixed name, because convention alone cannot detect it. A separate
model record (alternative C in
[MODEL-NAMESPACES-INVESTIGATION.md](MODEL-NAMESPACES-INVESTIGATION.md)) was
not built. Whether access scope and model identity should differ remains
an owner question, and B can be extended into C without breaking its data.

## Storage measurements

Each table is one run on one machine. Medians are in milliseconds.

### Growing history (fixed graph, paged index)

| Layout | Changes | Stored bytes | Manifest bytes | Write | Current read | Oldest read | Peak read memory |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| JSON whole snapshot | 1,030 | 1,048,410 | — | 67.70 | 13.98 | 14.21 | 7,759 KiB |
| MongoDB whole snapshot | 1,030 | 1,048,410 | — | 93.93 | 29.38 | 29.06 | 8,778 KiB |
| JSON segmented, paged | 1,024 | 1,307,073 | 4,267 | 8.00 | 0.81 | 0.93 | 1,259 KiB |
| JSON segmented, paged | 4,096 | 5,255,481 | 13,267 | 9.32 | 1.18 | 1.22 | 1,421 KiB |
| MongoDB segmented, paged | 1,024 | 1,307,073 | 4,267 | 9.59 | 7.96 | 8.75 | 263 KiB |
| MongoDB segmented, paged | 4,096 | 5,255,481 | 13,267 | 9.07 | 9.06 | 9.44 | 420 KiB |

Paging removed the manifest as the linear term. Yesterday's unpaged
manifest reached 782,361 bytes at 4,096 changes. The paged manifest stayed
between about 1.6 and 13 KB, rising and falling as tails were paged out.
Writes no longer grow with history: about 8–9 ms on JSON and 9 ms on
MongoDB at 4,096 changes, against 36 and 62 ms unpaged. JSON reads stayed
around 1 ms. The whole-snapshot layout still rejects change 1,031 at its
1 MiB limit.

On MongoDB, paging is a trade-off. At 4,096 changes reads improved from
14.79 ms (unpaged, yesterday) to 9.06 ms. At 1,024 changes they worsened
from 4.96 ms to 7.96 ms, because each index, selection or segment-name
page a read touches is another database round trip. Fetching the pages a
read needs in one batched query would address this, but it was not
built.

### Scattered graph

A mapping of 32 roots, each written in its own commit with 24 unrelated
commits between them (802 store revisions).

| Layout | Stored bytes | Write | Read | First read after reopen | Peak read memory |
| --- | ---: | ---: | ---: | ---: | ---: |
| JSON whole snapshot | 242,062 | 8.27 | 1.87 | 1.95 | 1,355 KiB |
| MongoDB whole snapshot | 242,062 | 8.73 | 5.43 | 5.94 | 1,587 KiB |
| JSON segmented | 405,582 | 9.63 | 3.20 | 3.40 | 1,701 KiB |
| JSON segmented + checkpoint | 430,204 | 9.63 | 1.62 | 1.56 | 1,395 KiB |
| MongoDB segmented | 405,582 | 7.21 | 27.55 | 28.57 | 683 KiB |
| MongoDB segmented + checkpoint | 430,204 | 7.21 | 3.45 | 4.39 | 572 KiB |

Without a checkpoint, a scattered view on segmented MongoDB costs one
database round trip per segment, which made it about five times slower
than the whole snapshot. A closure-only checkpoint restored it to faster
than the whole snapshot at a cost of 25 KB. The first version of the
checkpoint copied the latest version of every key (245 KB here, with
higher peak memory) and was narrowed to active closures. Batched segment
fetching on MongoDB is a possible alternative to checkpoints that was
not built.

## Robustness controls (all four backends unless stated)

- **Work records:** concurrent claims publish exactly one. Stale item and
  store revisions conflict. A duplicate receipt writes nothing. Completion
  by a non-claimer, or relying on a superseded revision, is refused.
  Revoked write blocks completion, and revoked read hides the record.
  Explicit release, fail and retry work as specified. A semantic change
  and a work result publish atomically, including when the transaction
  aborts. A process killed during a claim leaves the item pending and
  claimable after restart.
- **Paged layout** (with the page size forced to 4): every view at every
  revision, for two principals, equals a whole-snapshot reference after
  reopen and after a checkpoint, and export equals the reference
  snapshot. A process killed after writing pages but before publication
  leaves the previous revision intact. A v1 segmented manifest loads and
  upgrades on its next commit.

## Limits and open questions

- Attribute types are scalar only, with no nested values, enumerations or
  references in attributes. Whether attributes should appear in portable
  export, and whether attestation should, are open owner questions.
- Work records have no leases or time-based expiry. An interrupted claim
  stays claimed until an explicit `release`. Who owns quiet-period
  scheduling, and what counts as quiet, remain with the consumers and the
  owner.
- Discovery scans the bounded loaded key set in order. There is no
  secondary index, ranking or search.
- Work keys share the store-wide key space, so a key already used in an
  unreadable scope returns `Unavailable` on creation. This is the same
  non-disclosure behaviour as other kinds, but it shows that the key is
  taken.
- `consumer.py`, `consumer_example.py` and `CONSUMER-CONTRACT.md` are
  root-owned in this checkout and were left unchanged. The additive
  contract is documented in this file and in `features.py`.
- Single runs on one machine with a local WSL2 filesystem and a standalone
  `mongod`. Replica sets, power loss and other filesystems were not
  tested.

## IOMR amendment through SCL

The pending product proposal was amended through the SCL service
(`update_proposal`), running SCL `a84347d` (main, containing the reviewed
`13f11014`, with no source changes since). The canonical model files were
not edited.

| Item | Value |
| --- | --- |
| Base model revision | `63455f372f2b9dc91080243d2c26ade4a8d8cec8416666209e1f1dbed170cccb` (unchanged) |
| Proposal | `proposal-7eca459bd88e5bb430904a14` |
| Previous proposal revision | `7bb4bdc88ad0eb0bc8591f2e636cd8e15166beb84875c7aa9acae352373e47a6` |
| New proposal revision | `d1d2da7b97e11235cba503b53f2e39fc64ca0405db70e66df38c19c90b037db1` |
| Approval payload proposal digest | `797ed45ae3315a00dad1baba43bc1aa2c3cd5c930fcba2327ab76a2423cf09d9` |
| Validation | `validate_model` valid with 0 findings; `validate_proposal` and `preview_change` valid with 0 findings; coverage shows 0 cycles |
| State | `proposed`, `approval_verified: false`. No approval was recorded or implied. |

The amendment kept all 159 earlier changes and added 18:

- **Two sources:** `tirzah-m1-tranche` (BUILD-NEXT.md at `fe862c3`) and
  `tirzah-m1-results` (this file at `4d3fcc2`).
- **Five requirements, with `specifies` links:** scoped paged discovery,
  typed revisioned entity attributes, explicit pinned cross-model
  references, host-attested speaker, and durable generic work records.
  Each is `stated` from the tranche, with its implementation choices
  recorded as inference.
- **OQ-016** gains the measured storage evidence and stays open.
- **Three new open questions:** OQ-017 (model identity versus access
  scope), OQ-018 (attributes and attestation in portable export) and OQ-019
  (leases and scheduling ownership for work records).

To integrate, a genuine reviewer previews with their own identity, then
calls `approve_change` against the live base revision, then
`commit_change`.
