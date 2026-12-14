# Ledger

`tirzah.ledger` is a SQLite store for one or more isolated instances. It is
not the document-memory service, and it does not know what a consumer's
entities mean. The governing requirement is the unapproved record
`requirement-separate-semantic-ledger`. The engine, the digest, and the
table names are this realisation. They are not that requirement.

An instance has a config. Creating it again with the same config is a no-op.
A different config is a conflict. Entities are immutable. The same id and
payload can be written again. A different payload is a conflict. An assertion
has exactly one of an object id or a literal, an epistemic class, and a
status of `active` or `superseded`. The classes are `observed`, `derived`,
`inferred`, `proposed`, `accepted`, and `alternative`. Observed assertions
cannot be superseded. A repeated assertion with the same id and body is a
no-op. A replacement uses a new id. The old row stays, with status
`superseded`.

Queries return a page with `total`, `offset`, `limit`, and `complete`.
`complete` means this page reaches the end of the filter. It is not a
confidence score. `subjects_matching` returns subjects that carry every
supplied assertion. `traverse` follows one predicate out from a subject or
back from an object.

Sequences are ordered entity ids. Rewriting a sequence with different members
is a conflict. Extension tables are named `x_...`, with `TEXT` or `INTEGER`
columns, and they are keyed by instance so two consumers do not see each
other's rows. They are for derived indexes. They are not evidence.

`backup` uses SQLite's backup API and refuses a destination that already
exists. `integrity` returns structural counts. A consumer may register a
constraint. The constraint sees the operation and the record. It does not
give the ledger a domain vocabulary.

The database uses WAL and enforces foreign keys. Blobs are stored by SHA-256.
The media type is the string the caller passed, stripped, at most 200
characters.
