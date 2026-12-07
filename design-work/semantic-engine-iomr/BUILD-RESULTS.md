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
```

The offline run uses the JSON file alone and checks reopen in a fresh
process. For the MongoDB cases, the fixture starts a separate `mongod`
with a temporary database directory and a loopback port. A clean parity
run includes six real MongoDB cases. The test reports a skip if the binary
is absent. The fixture source lists the expected results independently.
[Deterministic fixture](../../tests/test_semantic_engine_experiment.py)

## Observed results

Python 3.12.3 and MongoDB 8.0.28 ran all 11 experiment tests in 2.06 s.
The restart and interrupted-write controls took 0.14 s on JSON and 0.79 s
on MongoDB, with fresh Python subprocesses included. The direct parity
case took 0.04 s. These are fixture timings on this machine.

| Check | Result |
| --- | --- |
| Offline reopen and process interruption | Earlier state survived a process exit after temporary JSON was flushed and before replacement. A fresh process read the previous revision and a subsequent transaction succeeded. |
| MongoDB reopen and process interruption | Earlier state survived a process exit before compare-and-set. A fresh client process read the same selection and revision. |
| Competing writers | One of two concurrent writers committed from the same revision on each backend. The other received a conflict. |
| Contract and scope enforcement | Incompatible adoption, a contract write without a configuration grant, invalid spans and ungrounded assertions were refused. Denied-ground and absent-ground stores produced the same visible views. |
| Portable selection | An auditor who could read restricted evidence still received the same portable result as the absent-input control. Export excluded the restricted reference chain. |
| Repository regression | The default non-Mongo suite passed 1,073 tests. The 11 marked MongoDB tests also passed against temporary services, including five existing repository cases. Ruff passed across source and tests. |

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

The next experiment can hold separate readers on current and recorded
mappings while a writer changes the scoped selection. Measure commit,
read and reopen costs over a larger synthetic corpus in each backend
before choosing a finer persistence layout.
