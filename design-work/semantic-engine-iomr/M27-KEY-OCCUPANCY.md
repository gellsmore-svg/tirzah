# M2.7: key occupancy in real single-mind use

10 December 2026. This is a proportionate engineering assessment under the
owner direction (one mind; no speculative identity or namespace
architecture).

## What happens

Tirzah source and entity keys are global across a store. Writing a key
that already exists in another scope is refused (`Unavailable`). As
recorded in M26-RECALL, that lets a writer tell that a key is occupied even
when the existing record is unreadable.

## Observed in real use (Abigail M2.7 retention)

Abigail's automatic retention first stored the recallable text and the
structured record under the same key in two scopes, `memory` and
`understanding`. The second write was refused. A one-line convention, a
`-record` suffix for the structured record, removed the problem. This is
the only occurrence seen while building and running M2.7: 38 Abigail tests
and a native multi-speaker session. Mahalath uses scope prefixes for the
same reason.

## Can anyone exploit the occupancy signal in current use?

| Principal in Abigail | Can write | Chooses keys? | Can probe another scope's keys? |
| --- | --- | --- | --- |
| Host (`host`, administrator) | all scopes | yes | No need: it already reads everything |
| Interactive reader (MCP) | `proposals` only | no: keys are `proposal-<sha256 of content>` | **No** |
| Retention (`retain`, writes as the host) | `memory`, `understanding` | derived from content (`u-<hash>`) | No: not caller-chosen |

No principal in present single-mind use both lacks read access to a scope
and can choose arbitrary keys. The occupancy signal therefore reveals
nothing to anyone who could not already read the data.

## Decision taken (reversible)

Document and defer. No host-assigned identifiers, no scoped identity
migration, and no change to the engine's key rules. Consumers keep
prefixing or deriving keys, as Abigail and Mahalath already do.

**Reopen OQ-020 when** a principal is granted write access with
caller-chosen keys in a store that holds scopes it cannot read. For
example: a second, independently authorised writer, or keys exposed
through a tool that accepts free-form names. At that point, the simplest
remedy to measure first is scope-qualified keys for new writes only,
keeping legacy keys readable.
