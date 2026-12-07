# Tirzah dual-persistence experiment

The experiment is independently callable through
[`SemanticEngine`](../../src/tirzah/experimental/semantic_engine.py). It
uses a host-configured local administrator, explicit scope grants and a
storage-independent transaction and read contract. The two adapters live in
[`semantic_store.py`](../../src/tirzah/experimental/semantic_store.py).
The same deterministic fixture exercises both modes. [Build authorisation](../../BUILD-NEXT.md)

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
run includes eight real MongoDB cases. The test reports a skip if the binary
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
| Snapshot capacity | At 983,856 bytes, both backends rejected a transaction that would exceed 1 MiB. A fresh adapter read the previous store revision and selection. |
| Contract and scope enforcement | Incompatible adoption, a contract write without a configuration grant, invalid spans and ungrounded assertions were refused. Denied-ground and absent-ground stores produced the same visible views. |
| Portable selection | An auditor who could read restricted evidence still received the same portable result as the absent-input control. Export excluded the restricted reference chain. |
| Repository regression | The non-Mongo suite passed 1,075 tests. The 13 MongoDB-marked tests passed against temporary services, including five legacy repository cases. Ruff passed across source and tests. |

## Snapshot cost measurements

Each backend ran twelve selection switches at each corpus size. Each added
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

The measured cost rose with snapshot size while the selected graph stayed
small. The 1 MiB bound still applies to this experiment. Before changing the
layout, measure how longer selection history affects reads and commits with a
fixed source corpus.
