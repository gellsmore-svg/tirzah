# Segmented storage experiment

8 December 2026. Responds to the storage experiment in
[BUILD-NEXT.md](../../BUILD-NEXT.md): immutable checkpoints and retained
history segments behind one atomic compare-and-set manifest, compared with
the whole-snapshot layout on JSON and real MongoDB. Experimental and
noncanonical. The whole-snapshot layout remains the one in use, nothing is
migrated, and nothing is deleted.
[Implementation](../../src/tirzah/experimental/segmented_store.py) ·
[Controls](../../tests/test_semantic_segmented_store_experiment.py)

## Why this layout

The [history profile](BUILD-RESULTS.md#history-cost-by-phase) showed that
loading and decoding the whole snapshot accounted for 84% (JSON) and 93%
(MongoDB) of a current read near capacity, while finding the selection cost
almost nothing. The fix therefore had to reduce the bytes decoded for a small
view. It also had to keep one atomic publication boundary, because current
state and retained history cannot be published by independent writes.

## How it works

The engine and consumer API v1 are unchanged. The segmented stores implement
the same `load`/`commit` contract as the whole-snapshot stores.

- **Manifest.** The header (revision, administrator, grants, contracts,
  selections), an index naming the segment that holds each record version,
  and the list of retained segments. Publishing a manifest is the only
  commit point: one atomic replacement under a file lock on JSON, and one
  conditional update of a single document on MongoDB. Multi-document
  atomicity is not assumed.
- **Segments.** Immutable, content-addressed record batches, one per
  transaction, written and synced before the manifest that names them. A
  reader decodes only the segments its view touches. Because segments never
  change, a reader holding manifest N keeps a coherent revision N while
  later manifests are published.
- **Checkpoint.** An explicit operation. It copies the latest version of
  every key and the exact closure of every active selection into one
  segment and repoints the index. It does not change the logical revision,
  and earlier segments are retained.
- **Compatibility.** A separate format in its own directory (JSON) or
  namespace (MongoDB). `import_snapshot` and `export_snapshot` give an
  explicit, reversible experimental migration. Import refuses a store that
  is not empty.

## Parity and robustness evidence

The existing behavioural suite runs unchanged on `json-segmented` and
`mongo-segmented` (a real `mongod`). That covers the public consumer example,
shared primitives and historical selection, denied versus absent and export,
contract adoption, stale writers, concurrent readers across a selection
switch, and actual process interruption and restart. Only the two tests
about whole-snapshot encoding and capacity are skipped for the segmented
layout. The linked-model fixture also runs on both segmented backends.

Additional controls, on both segmented backends unless stated:

| Control | Result |
| --- | --- |
| Process killed after the segment is written, before the manifest is published | Previous revision and every historical view intact. The orphan segment is present but unreferenced. The next commit publishes normally. |
| Process killed immediately after publication | The new revision is visible after restart. |
| Checkpoint | Every view at every revision, for two principals, is unchanged. Revision unchanged. All earlier segments retained. A current view then decodes one segment. |
| Writer that loaded before a checkpoint | Commits successfully, with the checkpointed index kept. |
| Grant revoked after history exists (all four backends) | Historical views are denied to the revoked principal and unchanged for others. |
| A referenced segment is missing | The read fails with an error. No partial view is returned. |
| Reversible migration from a whole-snapshot JSON store | Every historical view reproduced for two principals. Export equals the original snapshot. |

Full Tirzah suite after the change: 1,142 passed, 20 skipped, 16 xfailed.

## Measurements

Fixed selected graph and evidence corpus with growing history, from the
existing benchmark. Each change revises a grounded assertion pair and the
selected mapping. Medians in milliseconds over the last twelve writes and
twelve reads, on one machine, in one run each.

```sh
TIRZAH_HISTORY_BENCHMARK=1 TIRZAH_HISTORY_PROFILE=1 python -m pytest -q -s tests/test_semantic_engine_experiment.py -k fixed_corpus_growing_history
# add TIRZAH_HISTORY_CHECKPOINT=1 to checkpoint before each measurement
```

| Layout | Changes | Stored bytes | Write | Current read | Oldest read |
| --- | ---: | ---: | ---: | ---: | ---: |
| JSON whole snapshot | 512 | 522,421 | 27.78 | 4.59 | 4.66 |
| JSON whole snapshot | 1,030 | 1,048,410 | 66.86 | 13.97 | 14.35 |
| JSON segmented | 512 | 656,228 | 10.88 | 0.75 | 0.75 |
| JSON segmented | 1,024 | 1,310,406 | 13.49 | 1.19 | 1.25 |
| JSON segmented | 4,096 | 5,276,358 | 35.70 | 4.54 | 4.92 |
| MongoDB whole snapshot | 512 | 522,421 | 42.39 | 12.53 | 12.06 |
| MongoDB whole snapshot | 1,030 | 1,048,410 | 85.16 | 30.69 | 32.15 |
| MongoDB segmented | 512 | 656,228 | 12.94 | 3.57 | 3.55 |
| MongoDB segmented | 1,024 | 1,310,406 | 20.20 | 4.96 | 4.99 |
| MongoDB segmented | 4,096 | 5,276,358 | 61.98 | 14.79 | 15.03 |

The whole-snapshot layout rejected change 1,031 at its 1 MiB limit on both
backends. The segmented layout accepted all 4,096 changes.

- **Reads.** At the whole-snapshot capacity, segmented reads were about
  10–12× faster on JSON and about 6× faster on MongoDB. Oldest-revision
  reads cost the same as current reads in both layouts.
- **Writes.** About 5× faster on JSON and 4× on MongoDB at the same point,
  because a commit writes one small segment and a manifest rather than the
  whole history.
- **Bytes.** The segmented layout stores about 26% more (28% with
  checkpoints), because of the index and per-segment framing. It creates one
  file or document per transaction (4,104 segments at 4,096 changes in the
  checkpoint run).

### The remaining linear cost is the manifest

Reads and writes still grow with history. The phase profile places the time
in `load`, which for the segmented layout reads and parses the manifest
alone: 4.47 of 5.18 ms per JSON read and 12.42 of 15.22 ms per MongoDB read
at 4,096 changes. The manifest carries the whole selection log and one index
entry per record version. It grew by about 190 bytes per change, to 192,403
bytes at 1,024 changes and 782,361 at 4,096. Extrapolated, it would reach its
1 MiB limit at roughly 5,500 changes, which is about five times the
whole-snapshot capacity but still bounded by history.

(The profile's segmented "decode" median mixes one manifest parse with
several small segment parses, so it reflects a segment and is not a measure
of the manifest.)

### Checkpoints did not matter for this workload

With a checkpoint before each measurement, the figures were within run
variation of those without: at 1,024 changes, JSON current reads took 1.29 ms
against 1.19 ms and MongoDB 4.03 ms against 4.96 ms. In this workload a
current view's records are already in the most recent segment and the seed
segment. A checkpoint would matter only when a view's records are scattered
across many transactions. This benchmark does not produce that shape, so the
benefit of checkpoints is unmeasured rather than shown to be absent.

## Recommendation

Parity and atomicity were demonstrated on both backends within the tested
environment, and the measured bottleneck moved from snapshot decoding to the
manifest. The whole-snapshot layout stays in use until the owner decides
otherwise.

The next smallest slice addresses the measured bottleneck: move the selection
log and the per-version index out of the manifest into immutable, paged
index segments, leaving the manifest with page references and the latest
selection per scope. That would make the manifest roughly constant in size,
with the single publication boundary unchanged.

## Decisions needed from the owner

1. Should new experimental stores default to the segmented layout, with the
   whole-snapshot layout kept for compatibility?
2. Orphan segments from interrupted commits, and segments superseded by a
   checkpoint, are retained indefinitely. Is a separate, explicit
   garbage-collection operation acceptable, given the rule against automatic
   deletion?
3. One file per transaction affects backups, filesystem limits and any
   Git-adjacent handling of the JSON directory. Is periodic packing into
   larger immutable segments wanted?
4. When should checkpoints run: on demand only, or by a quiet-period policy
   (which links to the open question of quiet-period work ownership)?

## Limits

- One machine, one run per configuration, on a local WSL2 filesystem. Power loss, other filesystems and MongoDB replica-set failover
  were not tested.
- Interruption was simulated by process exit at chosen points, not by
  killing the operating system.
- The workload revises a small selected graph. Views spread across many old
  transactions, where checkpoints would matter, were not measured.
- Readers cache segments within one load only. Caching across loads is safe
  because segments are immutable, but it was not enabled, so that the
  comparison with the uncached baseline stays fair.
