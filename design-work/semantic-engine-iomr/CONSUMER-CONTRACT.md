# Tirzah experimental consumer contract

Use `tirzah.experimental.consumer` with `API_VERSION == 1` and pin the Git
revision supplied with the handoff. The documented imports, operations,
return fields and error categories form the experimental contract. Snapshot
layout, storage classes and implementation modules are private. This is
separate from the Tirzah package release version and the SCL product model.

## Run the example

From the pinned checkout with Python 3.11 or later:

```sh
PYTHONPATH=src python -S -m tirzah.experimental.consumer_example
python -m pytest -q tests/test_semantic_engine_experiment.py -k public_consumer_example
```

The first command runs against a fresh disposable POSIX JSON store with
standard-library imports. It needs no listener, database, SCL runtime or
model. The second runs the same consumer scenario on JSON and a real
temporary MongoDB instance when `mongod` and development dependencies are
available. The example returns current and historical views, exact source
spans after reopening, and the outcomes of a denied read and a stale edit.
The offline command ran with site packages disabled. The complete semantic
fixture passed 23 tests on Python 3.12.3, including 12 against MongoDB 8.0.28.

## Connect and write

- `open_json(path, administrator=...)` opens a local snapshot.
  `open_mongo(collection, administrator=..., namespace=...)` opens a snapshot
  in a dedicated PyMongo collection. The caller owns the Mongo client and
  its lifetime. Use the same path or collection and namespace to reopen.
  Both accept an optional callable `clock` returning an aware datetime.
- The trusted host supplies the administrator and caller identities.
  `revision(principal, scope)` returns the **store-wide** revision to a
  principal with write or configure access in that scope. Start a
  transaction with `with engine.edit(principal, expected) as change`.
  A normal exit with changes publishes them atomically at the next
  revision. Let errors escape the block to abort. Re-read and reconsider
  the intended change after a conflict.
- `change.grant(principal, scope, permissions)` replaces grants and requires
  the configured administrator. Allowed permissions are `read`, `write`,
  `configure` and `export`. A nonempty set must include `read`; an empty
  set revokes access. The administrator has local read/write/configure
  authority. Export also requires an explicit grant for the administrator.

| Transaction operation | Meaning |
| --- | --- |
| `source(key, scope, text, prior=None, portable=False)` | Create an immutable UTF-8 text revision and SHA-256 digest. Supply the exact current `prior` to revise. |
| `entity(key, scope, entity_type, portable=False)` | Create a persistent identity with a consumer-defined type. Reuse its reference across contexts. |
| `contract(key, scope, rules, prior=None, portable=False)` and `adopt_contract(scope, ref)` | Declare distinct `Rule(relation, subject_type, object_type, requires_grounds=True)` entries and explicitly adopt the revision in its scope. Adoption validates latest active assertions there. |
| `assertion(key, scope, relation, subject, object_, grounds, prior=None, portable=False)` | Record a typed relationship pinned to exact endpoint, contract and ground revisions. An assertion endpoint has type `assertion`. Each inner ground tuple is joint support; outer entries are alternatives. A ground is an exact assertion `Ref` or a `Span(source, start, end)`. |
| `retire_assertion(ref)` | Record retirement at the next assertion revision, preserving the earlier revision. |
| `mapping(key, scope, assertions, prior=None, portable=False)` and `select(scope, ref)` | Record a bounded selection of distinct exact assertion revisions, then explicitly activate a mapping revision for one scope. Mappings can coexist and an earlier one can be selected again. |

A `Ref(kind, key, revision)` is immutable and hashable. Its JSON form is
`[kind, key, revision]`; reconstruct it with `Ref(*value)`. Prefix keys
appropriately: `(kind, key)` identifies an item across the store and revisions
start at 1. Record revisions differ from the store revision used for
transactions and historical selections. Span offsets are zero-based Python
character indexes with an exclusive end. Record timestamps are UTC.

## Read with scope

| Engine operation | Returned data |
| --- | --- |
| `read(principal, ref)` | Exact accessible record. Common fields are `ref`, `scope`, `portable`, `recorded_at` and `recorded_by`. Source fields are `text` and `sha256`; entity field is `type`; contract field is `rules`; assertion fields are `contract`, `relation`, `subject`, `object`, `ground_groups` and `status`. Mapping references return a scoped mapping view. |
| `read_span(principal, span)` | `source`, `sha256`, `start`, `end` and `text` for one exact revision. |
| `read_mapping(principal, ref, limit=32)` | A view with exact `mapping`, visible root `assertions`, dependent `records`, and `status` of `complete` or `partial`. Ground entries carry `ref` and, for evidence, `span`. |
| `active(principal, scope, at_revision=None, limit=32)` | Same view for the latest selection in the scope at or before `at_revision`, or the current selection if omitted. The view uses one snapshot and today's grants. |
| `export_mapping(principal, ref)` | The mapping projection with portable designations and read/export grants checked throughout. Source records contain digests instead of text; record attribution and grants are omitted. |

The engine checks all chained dependencies before returning a record or
including a root in a view. A denied root is omitted before the visible
limit is applied, even when an alternative ground would be accessible.
`partial` indicates an output bound. `complete` describes the available
projection and does not attest completeness of the original mapping.

- `Unavailable` covers absent or inaccessible material, including missing
  selections. Callers receive the same result for direct denied and absent
  reads. `Denied` reports missing operation authority or a mismatched host
  administrator.
- `Conflict` covers stale store or item revisions. `ContractViolation`
  covers structural or adopted-rule failures. `Bounds` covers quota and
  traversal limits. Malformed syntax can raise `ValueError`; storage and
  driver failures retain their native exceptions.
- Bounds for this pin are 1 MiB encoded snapshot, 64 KiB UTF-8 per source,
  32 transaction operations, 32 members per mapping or contract, 32 total
  grounds per assertion and 128 records per closure. Keys and type tokens
  have up to 80 ASCII alphanumeric, underscore or hyphen characters and
  start with an alphanumeric. Capacity failures retain the earlier
  committed selection. There is no automatic history deletion.

## Relationships that have a meaning of their own

Feature `semantic-relationships-1`. An assertion states a relation that a contract declares. A `relationship` is a thing
in itself: it has an identity, joins two things for good, and says in words what joins them. Nothing has to be declared
first, and Tirzah holds no list of sorts of relationship.

| Transaction operation | What it records |
| --- | --- |
| `relationship(key, scope, subject, object, label=, meaning=, because=, ...)` | A relationship, or with `prior` a further or revised account of it. Its ends are sources, entities, assertions or relationships at exact revisions. |
| `withdraw_account(ref, because=, context=, perspective=)` | One account no longer holds. Its words stay, and the other accounts are untouched. |
| `retire_relationship(ref, because=)` | Nothing joins the two in this way any more. |

- **Accounts.** One account is held for each `context` and `perspective`, up to 16. The same relationship can so mean one
  thing in one context and another elsewhere, or be understood differently by two people. Revising one leaves the rest as
  they were, so nothing is replaced everywhere by accident.
- **Several between the same ends.** Two relationships between the same two things are two identities.
- **Meaning and sort are different.** `uses` names the exact definitions that an account's words rely on. What sort of
  relationship it is can be said by another relationship, from this one to whatever stands for the sort.
- **`carries`** (`neither`, `to_object`, `to_subject`, `both`) says whether a change at one end bears on the other. It is
  the only structural hint.
- **`standing`** is the consumer's own token, such as `stated` or `inferred`. `withdrawn` is Tirzah's.

| Engine operation | Returned data |
| --- | --- |
| `relationships_of(principal, scope, thing, role=, after=, as_of=, include_retired=)` | The relationships at one identity, whatever revision of it they were said of, with the `roles` it plays, and `revised_since` for ends that have a later revision. `as_of` gives the state at a UTC time. Pages have `next`. |
| `relationship_history(principal, ref)` | What each revision changed in meaning, newest first, with the words before and after. |
| `consequences(principal, scope, things, depth=, limit=, fanout=)` | What a change may bear on, nearest first, each with its path. `complete` is false if a bound left something out, and `not_followed` says where. |

A consequence is a reason to look again. It is not a finding that anything is wrong. Grants are checked for every
relationship with all that it names, and what may not be read is left out without a word. API version 1 and all earlier
records are unchanged. A Tirzah from before this feature refuses a `relationship` reference as invalid and reads
everything else as before. `related` follows assertions only. A store with an index can override `_relationship_keys` so
that finding them needs no scan.

## Abigail first fixture

Use a host-supplied, scoped list of candidate source references for A1–A3,
then resolve each through Tirzah before exposing data to cognition. V1 has
no evidence discovery or ranking API. The fixture can vary whether an
authorised source has been assimilated without varying its bytes, and can
compare an absent source with a denied source through the same read path.

Use a stable entity for each conceptual identity, typed grounded assertions
for its recorded meaning and consumer-chosen mappings for contextual views.
A corrected interpretation can create a new assertion revision while the
old view keeps its exact grounds. Independent recipient assessments can
use separate authorised scopes and mappings. V1 has no direct entity
revision operation or free-form attributes on entities. If Abigail needs
typed attributes that cannot be expressed by grounded relationships, that
is a follow-up contract question.

Attribution, premise and warrant assessment, CUV identity decisions,
recipient knowledge, autonomous enquiry and both pertinence tests belong
to Abigail and its evaluator. Tirzah supplies grounded records, validation,
scope and chronology. A caller must only pass the records returned for the
intended principal to cognition. Mongo credentials, JSON files, the
administrator and the engine object belong to the host trust boundary.
