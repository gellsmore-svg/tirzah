# Tirzah dual-persistence experiment

The experiment is independently callable through
[`SemanticEngine`](../../src/tirzah/experimental/semantic_engine.py). It
uses a host-configured local administrator, explicit scope grants and a
storage-independent transaction and read contract. The two adapters live in
[`semantic_store.py`](../../src/tirzah/experimental/semantic_store.py).
The same deterministic fixture exercises both modes. [Build authorisation](../../BUILD-NEXT.md)

Abigail can use [the experimental consumer contract](CONSUMER-CONTRACT.md)
for the supported import path, a runnable example and the first-fixture gaps.
The [linked model namespaces investigation](MODEL-NAMESPACES-INVESTIGATION.md)
records what v1 supports when several consumer-defined models coexist and link.

- A logical source keeps immutable text revisions and exact spans. Conceptual
  entities, assertions and mappings have independent identities. A mapping
  retains exact assertion, contract and chained ground revisions. Ground
  groups preserve joint support and alternative support separately.
- Scoped contract adoption checks declared relation types, endpoint types and
  required grounds before changing the active revision. Retiring an
  assertion adds a recorded revision. An earlier active revision remains
  readable.
- Selection uses compare-and-set against the store revision. An active view
  is resolved from one loaded snapshot. Restoring an earlier mapping keeps
  the intervening selection available by its recorded store revision.
- Scope checks apply transitively to assertion endpoints and all ground
  groups, including evidence below an assertion ground. Git selection also
  requires explicit export grants and portable designation throughout the
  closure. That projection includes eligible graph and evidence-reference
  metadata and excludes raw source text, principal records and grants.

## Run the fixture

From the repository root with Tirzah's development dependencies installed:

```sh
python -m pytest -q tests/test_semantic_engine_experiment.py -m 'not real_mongo'
python -m pytest -q tests/test_semantic_engine_experiment.py -m real_mongo
python -m pytest -q tests/test_semantic_engine_experiment.py --durations=6
python -m pytest -q -s tests/test_semantic_engine_experiment.py -k snapshot_costs_and_capacity
```

The offline run uses the JSON file alone and checks reopen in a fresh
process. For the MongoDB cases, the fixture starts a separate `mongod`
with a temporary database directory and a loopback port. A clean parity
run includes twelve real MongoDB cases. The test reports a skip if the binary
is absent. The fixture source lists the expected results independently.
[Deterministic fixture](../../tests/test_semantic_engine_experiment.py)

## Observed results

The fixture was run with Python 3.12.3 and MongoDB 8.0.28. In the initial
run, the restart and interrupted-write controls took 0.14 s on JSON and
0.79 s on MongoDB, including fresh Python subprocesses. The direct parity
case took 0.04 s.

| Check | Result |
| --- | --- |
| Offline reopen and process interruption | Earlier state survived a process exit after temporary JSON was flushed and before replacement. A fresh process read the previous revision and a subsequent transaction succeeded. |
| MongoDB reopen and process interruption | Earlier state survived a process exit before compare-and-set. A fresh client process read the same selection and revision. |
| Competing writers | One of two concurrent writers committed from the same revision on each backend. The other received a conflict. |
| Concurrent readers | On each backend, readers of the current and historical mappings loaded their snapshots before a writer published a new selection and evidence revision. Both completed with their original views. A fresh reader saw the new selection, and the other context kept its view. |
| Snapshot capacity | Both backends rejected a transaction that would exceed 1 MiB. A fresh adapter read the previous store revision and selection. |
| Contract and scope enforcement | Incompatible adoption, a contract write without a configuration grant, invalid spans and ungrounded assertions were refused. Denied-ground and absent-ground stores produced the same visible views. |
| Portable selection | An auditor who could read restricted evidence still received the same portable result as the absent-input control. Export excluded the restricted reference chain. After revocation, a historical read also matched the absent-input control. |
| Large mapping revisions | Revising a valid mapping whose roots together exceeded the read closure limit failed on both adapters. The engine now checks each old root separately, as it does during selection. Revising a mapping with a denied old ground still fails, and the complete old identity and bounded read remain available in history. |
| Encoding compatibility | Both adapters reopened and committed to a snapshot written with the original spaced JSON encoding. The prior mapping and its exact grounds remained available by their recorded revision. |
| Repository regression | The non-Mongo suite passed 1,079 tests. The 17 MongoDB-marked tests passed against temporary services, including five legacy repository cases. Ruff passed across source and tests. |

## Snapshot cost measurements

The initial fixture ran twelve selection switches at each corpus size on
each backend, using the original spaced JSON encoding. Each added
source held 4 KiB of ASCII text. A switch includes reading the store
revision, editing and committing. The read resolves the active selection
and its references. Reopen creates a fresh engine and adapter in the same
process before resolving the active selection, with the MongoDB client
reused. Both backends kept the same mapping sizes across all three
corpora. Values are local medians in milliseconds. Snapshot bytes count the
encoded JSON payload used by both adapters.

| Backend | Added sources | Snapshot bytes | Select and commit | Active read | Reopen and read |
| --- | ---: | ---: | ---: | ---: | ---: |
| JSON | 16 | 74,880 | 4.79 | 0.34 | 0.36 |
| JSON | 128 | 564,156 | 9.60 | 1.44 | 1.16 |
| JSON | 224 | 983,856 | 12.23 | 2.11 | 1.55 |
| MongoDB | 16 | 74,880 | 5.54 | 1.72 | 2.52 |
| MongoDB | 128 | 564,156 | 21.52 | 6.41 | 7.69 |
| MongoDB | 224 | 983,856 | 34.40 | 10.38 | 11.81 |

The first repository-wide run applied Mongo environment overrides to the
configuration tests and failed two database-default assertions. Separate
runs passed with the overrides scoped to the MongoDB-marked suite.

## Fixed-corpus history benchmark

[Issue #90](https://github.com/gellsmore-svg/tirzah/issues/90) extends the
fixture by growing history while holding evidence, entity identities,
contracts and the size of each selected graph fixed. Run to capacity with
both adapters from the repository root. The second command reproduces the
original spaced JSON encoding with the same workload and bounds.

```sh
TIRZAH_HISTORY_BENCHMARK=1 python -m pytest -q -s tests/test_semantic_engine_experiment.py -k fixed_corpus_growing_history
TIRZAH_HISTORY_BENCHMARK=spaced python -m pytest -q -s tests/test_semantic_engine_experiment.py -k fixed_corpus_growing_history
```

Each committed change writes an assertion grounded in one of two existing
source spans, a derived assertion referring to that exact revision, a new
revision of the same mapping and a scoped selection of it. The short
regression run checks sixteen changes and reads every recorded selection
through a fresh adapter. The full run samples the oldest, middle and last
accepted selections after capacity rejection and confirms that the failed
selection and store revision were never published. The evidence corpus and
an independent scope are checked after both runs.

Write times include the revision lookup, validation and durable commit. Each
row reports the median of the last twelve accepted writes and twelve reads
each of the current and oldest benchmark selections. Both views resolve the
full chain to its pinned source span. Sizes count the same encoded payload
for both adapters. Measurements use warm, local adapters on a POSIX
filesystem and a standalone MongoDB instance. The compact encoding keeps
the existing document structure, format identifier and compare-and-set
protocol. Opening an old snapshot reads it as saved. The next successful
commit writes the same data and any new revisions with compact separators.

| Encoding | Accepted changes | Payload bytes | JSON write | JSON current | JSON oldest | MongoDB write | MongoDB current | MongoDB oldest |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Spaced | 16 | 21,365 | 4.29 | 0.25 | 0.25 | 3.81 | 1.02 | 1.12 |
| Spaced | 128 | 144,882 | 9.80 | 1.25 | 1.29 | 12.32 | 3.66 | 3.77 |
| Spaced | 512 | 570,354 | 40.29 | 5.15 | 6.07 | 45.17 | 21.39 | 22.58 |
| Spaced | 943 | 1,047,902 | 83.11 | 16.32 | 18.05 | 101.59 | 36.99 | 38.61 |
| Compact | 16 | 19,560 | 4.42 | 0.22 | 0.22 | 5.25 | 1.26 | 1.27 |
| Compact | 128 | 132,661 | 9.50 | 1.21 | 1.21 | 18.38 | 4.69 | 4.75 |
| Compact | 512 | 522,421 | 39.54 | 6.18 | 5.37 | 43.53 | 12.95 | 13.01 |
| Compact | 943 | 959,886 | 83.80 | 19.17 | 19.40 | 80.72 | 26.37 | 26.20 |
| Compact | 1,024 | 1,042,278 | 89.50 | 27.41 | 26.27 | 89.45 | 31.62 | 32.88 |
| Compact | 1,030 | 1,048,410 | 116.59 | 30.05 | 30.98 | 91.79 | 31.18 | 30.97 |

Latencies are in milliseconds. Both adapters rejected change 944 with
spaced encoding and change 1,031 with compact encoding. Compaction saved
88,016 bytes (8.4%) at 943 changes and retained 87 more changes (9.2%) under
the same cap. The oldest, middle and latest accepted selections still
resolved to their recorded mappings and exact grounds after reopening.

Read and commit costs still grew with the snapshot despite a fixed selected
graph. The timing runs show a capacity gain from compaction, with mixed
latency changes at matching history sizes.

## History cost by phase

```sh
TIRZAH_HISTORY_BENCHMARK=1 TIRZAH_HISTORY_PROFILE=1 python -m pytest -q -s tests/test_semantic_engine_experiment.py -k fixed_corpus_growing_history
```

The opt-in profiler ran the same compact workload to rejection on JSON and
real MongoDB. At each checkpoint it sampled twelve current and twelve
oldest reads and reported the preceding twelve successful adapter commits.
The table shows local medians in milliseconds. Decode is part of load,
which includes the file or database read. Commit starts after transaction
validation and includes encoding and durable publication. JSON commit also
checks the current store revision under the file lock.

| Backend | Changes | Current read | Current load | Current decode | Oldest read | Oldest load | Oldest decode | Oldest lookup | Adapter commit |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| JSON | 16 | 0.233 | 0.171 | 0.113 | 0.234 | 0.170 | 0.113 | 0.002 | 3.565 |
| JSON | 512 | 5.023 | 4.348 | 3.970 | 5.053 | 4.342 | 3.934 | 0.026 | 18.919 |
| JSON | 1,030 | 17.169 | 14.347 | 13.612 | 14.772 | 12.749 | 12.000 | 0.055 | 39.359 |
| MongoDB | 16 | 1.103 | 1.012 | 0.154 | 1.236 | 1.155 | 0.164 | 0.003 | 1.162 |
| MongoDB | 512 | 13.899 | 13.017 | 7.599 | 13.841 | 12.786 | 7.367 | 0.044 | 12.064 |
| MongoDB | 1,030 | 27.019 | 25.250 | 15.040 | 27.004 | 25.312 | 15.267 | 0.074 | 26.896 |

Near capacity, load accounted for about 84% of current-read time on JSON and
93% on MongoDB. The oldest-selection lookup stayed below 0.13 ms at all
measured checkpoints. The profile supports reducing the bytes loaded for a
small view. Optimising the selection scan would address little of the cost.

A current-state projection would need to retain the entire exact dependency
closure of active mappings as well as current grants, which also govern
historical reads. Current state and retained history would need one atomic
publication boundary. Independent file replacements could expose mixed
revisions, and ordinary multi-document writes on standalone MongoDB do not
provide that boundary. The current layout therefore stays in use. A next
comparison can time an immutable checkpoint and history segments behind a
single compare-and-set manifest, with interruption before and after
publication, restart, concurrent readers, stale writers and denial against
both revised and historical views. The phase profile measured the existing
layout only.

That comparison has now been run. See the
[segmented storage results](SEGMENTED-STORAGE-RESULTS.md).

## Bounds and remaining experiments

The fixture limits snapshots to 1 MiB, source revisions to 64 KiB, writes
to 32 operations, individual reference lists to 32 entries and a read
closure to 128 records. The JSON implementation uses a POSIX file lock,
a synced temporary file and atomic replacement. The MongoDB implementation
stores one snapshot document and uses a journalled conditional update.
Both serialize writes at the store revision. A local snapshot can contain
restricted source material. The portable projection is the Git-compatible
output.

The fixture verifies process interruption before publication. Power loss,
filesystem portability beyond the tested POSIX environment, replica-set
failover and larger workloads remain open. The host supplies local principal
identities. The fixture tests grant enforcement within that trust boundary.

The model proposal remains pending exact revision review. The current SCL
pin reproduced the record-basis discrepancy in preview, which remains a
canonical-integration dependency. [SCL review](BUILD-PROPOSAL-REVIEW.md)
