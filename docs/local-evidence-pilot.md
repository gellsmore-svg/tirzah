# Local evidence pilot: search, read, cite

This pilot reuses Tirzah's ingestion, stable document IDs and lexical search.
It supplies exact source spans through a separate, opt-in Keturah stdio entry
point. It does not change the legacy MCP tools, configure authentication for
network callers, migrate old corpora, or activate the IOMR baseline.

## Operator setup

Use a disposable, trusted local Mongo database and one UTF-8 text corpus. Do
not give an untrusted agent shell or database access. Keep config and control
of the launched process with the operator.

1. Ingest the files with the existing Tirzah CLI. Obtain each logical document
   ID and keep the exact input bytes.
2. Register each current source with an explicit association note. The pilot
   checks the file checksum against ingestion and pins only exact,
   unambiguous search-node spans in that immutable text snapshot:

   ```sh
   python -m tirzah.local_evidence register SOURCE_ID source.txt \
     --association 'Initial operator registration of this source'
   ```

3. Configure the local MCP client to launch the following as its stdio
   command, from the operator-controlled environment. Repeat the flag for
   each of the client's approved source IDs. No flags means no source scope.
   Scope is fixed for that process; restart it to change permissions.

   ```sh
   python -m tirzah.local_evidence serve --source-id SOURCE_ID
   ```

4. Call `tirzah.search_memory`, then pass a result's `reference` to
   `tirzah.read_memory` and follow its `continuation`. Cite the returned
   source ID, revision ID and span. Offsets are zero-based Unicode code
   points in the exact UTF-8 decoded revision, start inclusive and end
   exclusive. Search previews are not citations.
5. When an operator explicitly identifies a renamed or changed file as the
   same source, rebuild that document with the existing rebuild path and
   register the new bytes against the same ID with a note recording the
   association. Otherwise ingest as a distinct document. Never infer
   continuity from a filename or checksum.

The pilot supports up to 16 sources per process, 1 MiB and 2,000 nodes per
source, and 16,000 code points per read. A source is not discoverable while its
current ingestion has no registered snapshot. Transformed nodes or ambiguous
repeated passages are not exposed as exact spans. Old revisions are retained
for staleness checks, not served as historical text. Normal local ingestion and
rebuild are not atomic with snapshot registration; perform operator writes and
registration serially. Legacy interfaces are outside this pilot, and a Mongo
administrator is outside its scope boundary. The pilot does not implement
production policy enforcement, audit, retention or checkpoint recovery.

## Verify

Set `TIRZAH_TEST_MONGO_URI` to a disposable local test MongoDB, then run:

```sh
pytest -q tests/test_local_evidence.py
```

The test creates and removes a random database and exercises the actual MCP
stdio entry point with distinct source scopes against full and diff rebuilds.
