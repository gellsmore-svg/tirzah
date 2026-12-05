# Local evidence pilot: search, read, cite

This pilot reuses Tirzah's ingestion, stable document IDs and lexical search.
It supplies exact source spans through a separate, opt-in Keturah stdio entry
point. It does not change the legacy MCP tools, configure authentication for
network callers, migrate old corpora, or activate the IOMR baseline.

## Operator setup

Use a disposable, trusted local Mongo database and one UTF-8 text corpus. Do
not give an untrusted agent shell or database access. Keep config and control
of the launched process with the operator.

1. Enable automatic capture in your local Tirzah config. Use the deterministic
   ingestion adapter (`mock`):

   ```yaml
   runtime:
     ingestion_adapter: mock
     local_evidence_at_ingestion: true
   ```

   Run `tirzah ingest-one source.md`, `tirzah ingest-folder`, or the existing
   inbox ingestion flow. Supported inputs are UTF-8 text and Markdown.
   `local_evidence.status: ready` in the per-file result confirms publication
   of the immutable snapshot. Keep the returned document ID.

2. Configure the local MCP client to launch the following as its stdio
   command, from the operator-controlled environment. Repeat the flag for
   each of the client's approved source IDs. No flags means no source scope.
   Scope is fixed for that process; restart it to change permissions.

   ```sh
   python -m tirzah.local_evidence serve --source-id SOURCE_ID
   ```

3. Call `tirzah.search_memory`, then pass a result's `reference` to
   `tirzah.read_memory` and follow its `continuation`. Cite the returned
   source ID, revision ID and span. Offsets are zero-based Unicode code points
   in the exact UTF-8 decoded revision, start inclusive and end exclusive.
   Search previews are not citations.

4. For a rename or change the operator explicitly identifies as continuing
   the same source, run `tirzah rebuild-document SOURCE_ID --source renamed.md`
   (optionally `--diff-only`). Selecting a path and existing document ID
   together records the association. Keep the replacement file available for
   future rebuilds. Otherwise ingest as a distinct document. Never infer
   continuity from a filename or checksum.

Parser-recorded coordinates distinguish repeated passages without substring
guessing. Source sections and paragraphs retain original Unicode and line
endings; generated root summaries have no citation span. Other formats and
model-transformed ingestion stay undiscoverable through this pilot when
verified parser spans are unavailable. A full or diff rebuild gets a fresh
revision even if it reuses the node, operator grouping epoch or source bytes.
Legacy manual registration remains available for earlier pilot ingestions
without automatic capture; it is not required or used by the new path.

The pilot supports up to 16 sources per process, 1 MiB and 2,000 nodes per
source, and 16,000 code points per read. A source is not discoverable while its
current ingestion has no published snapshot. Old revisions are retained
for staleness checks, not served as historical text. Normal local ingestion and
rebuild are not atomic with snapshot publication; perform operator writes
serially. If a graph write succeeds but evidence publication is unavailable,
rebuild the source to create a fresh verified snapshot. Legacy interfaces are outside this pilot, and a Mongo
administrator is outside its scope boundary. The pilot does not implement
production policy enforcement, audit, retention or checkpoint recovery.

## Verify

Set `TIRZAH_TEST_MONGO_URI` to a disposable local test MongoDB, then run:

```sh
pytest -q tests/test_local_evidence.py
```

The test creates and removes a random database and exercises the actual MCP
stdio entry point with distinct source scopes against full and diff rebuilds.
