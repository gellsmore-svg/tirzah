# Ledger

`tirzah.ledger` is a SQLite store for one or more isolated instances. It is
not the document-memory service, and it does not know what a consumer's
entities mean. The governing requirement is the unapproved record
`requirement-separate-semantic-ledger`. The engine, the digest, and the
table names are this realisation. They are not that requirement.

An instance has a config. Creating it again with the same config is a no-op.
A different config is a conflict. `has_instance` reports whether that instance
exists and does not create it. Entities are immutable. The same id and
payload can be written again. A different payload is a conflict. An assertion
has exactly one of an object id or a literal, an epistemic class, and a
status of `active`, `superseded`, or `retracted`. The classes are `observed`,
`derived`, `inferred`, `proposed`, `accepted`, and `alternative`. Observed
assertions cannot be superseded or retracted. A repeated assertion with the
same id and body is a no-op. A replacement uses a new id. The old row stays,
with status `superseded`. `retract` withdraws a non-observed assertion and
records the authority and provenance of that withdrawal. It does not write a
replacement claim. The old row stays, with status `retracted`.

Queries return a page with `total`, `offset`, `limit`, and `complete`.
`complete` means this page reaches the end of the filter. It is not a
confidence score. `subjects_matching` returns each subject that carries every
supplied assertion, once, ordered by subject id after the filter is read.
An ordered read of one subject's assertions uses an index that includes the
assertion id, so that read does not scan the instance. `literals_by_subject`
reads one predicate for many subjects from the subject index, in chunks, and
orders each chunk by assertion id afterwards. Ordering that read by assertion
id in SQL would follow the primary key and scan the instance. `traverse` follows
one predicate out from a subject or back from an object.

`reach` follows several predicates over several steps and returns each entity
once, nearest first, with one shortest path and every step that led to it. A
cycle ends. `limit` counts the starts as well. A result that was cut short says
which bound cut it, which starts had no room and where following ended, so it
is not mistaken for a whole impact analysis. The caller names the
predicates, because only the caller knows which of them mean that one thing
relies on another. `changes` returns what was written after a revision, so a
reader that kept something can take up only the difference, or notice that
evidence it relies on has a successor. Together they answer "what changed, and
what might it affect?". Whether anything has to be reconsidered is a judgement,
and it stays with the consumer.

A reader that keeps something derived from a record log keeps the log's
`position` with it, in the same save. The position is a revision and the
identity of the commit that made it. After an interruption the reader asks for
`changes` from that position and goes on. If the log was restored from a backup
and written to again, the revision number comes round a second time with other
content. Given the commit as well, `changes` refuses with `PositionLost`, and
the reader starts again from the whole. Logs written before this have no such
identity for their earlier commits, and are read as before.

Sequences are ordered entity ids. Rewriting a sequence with different members
is a conflict. Extension tables are named `x_...`, with `TEXT` or `INTEGER`
columns, and they are keyed by instance so two consumers do not see each
other's rows. They are for derived indexes. They are not evidence.

`backup` uses SQLite's backup API and refuses a destination that already
exists. `export_records` writes one JSON object per line and `import_records`
opens a new ledger from that file. The file is not one snapshot document and
has no collection-size limit. Extension rows are left out because they are
derived indexes. A consumer constraint is not in the file; register it again
after import. An interrupted file, one with no end marker, is refused and the
destination is removed.

`tirzah.record_log` is an append-only log of the same facts. The log is
authoritative. `index.sqlite` beside it is a derived index and is rebuilt
when the manifest does not match the log. Closing and opening the directory
needs no database server. A failure before the commit line is appended
leaves the index unchanged and appends nothing. The commit line is the
publication point: if the index commit fails after that line, the index is
rebuilt from the log and the write stands. Writers take an exclusive lock
and readers take a shared lock, so a rebuild does not replace an index
another process is reading. An open handle checks the index against
the log whenever it takes the lock, and reopens or rebuilds it if another
process rebuilt it or stopped after its commit line. An append that stops
part way is cut off and raised. `reading` holds one published state across
several queries, `verify` replays the log and compares it with the index, and
`rebuild` discards the index. This log does not replace document memory, and
it does not raise the experimental semantic snapshot limit. The unapproved
record is `requirement-ledger-record-interchange`.

`integrity` returns structural counts. A consumer may register a
constraint. The constraint sees the operation and the record. It does not
give the ledger a domain vocabulary.

The database uses WAL and enforces foreign keys. Blobs are stored by SHA-256.
The media type is the string the caller passed, stripped, at most 200
characters.

## What consumers have built on this, and where it belongs

Abigail M3.7 and Jethro both keep their records in a record log. This is what Abigail's adapter adds to it, and the judgement on each part.

| Abigail's part | Belongs in | Why |
|---|---|---|
| A saved list of what each change wrote, and reading on from it | Tirzah: `changes` | Every log already holds this. A consumer needs no `change:` records of its own |
| The revision its search index has reached | Tirzah: `position`, and `changes(commit=…)` | A bare revision number cannot show that a log was restored and written to again |
| Finding exact revisions that refer to one revision | Tirzah: `traverse`, `reach` | Already used, or replaceable |
| One entity for each revision, and a pointer to the current one | the consumer | Jethro keeps states as superseding assertions instead. Both are sound, and neither is general |
| Word, memory and recency index | the consumer | It decides what is worth recalling, which is Abigail's judgement |
| Policy, grants and closures | the consumer, through Tirzah's semantic engine | They follow that engine's contract, not the ledger's |
