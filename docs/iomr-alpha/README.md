# TIRZAH — SCL/IOMR memory-engine specification (draft)

**Status:** Initial consumer-model candidate for review by Graham and Eve. It defines intended behaviour and acceptance criteria, not claims of implementation or approval.

## Why this exists
TIRZAH already has extensive prose requirements, architecture decisions and code. This is the first **structured candidate** using SCL's `iomr-evolved` 2.0.0 record and relationship types, so future changes can be governed by SCL's semantic proposal API rather than a second informal specification. The baseline models both the existing product and the proposed agent-facing improvements from [issue #81](https://github.com/gellsmore-svg/tirzah/issues/81).

## Model identity and use

See the [product model boundary and preflight](model-boundary.md) for the naming convention and the authoring-time check.

## Files and coverage
- `imk.json`: consumer project declaration and pinned source pointers.
- `meta/iomr-model/metamodel.json`: SCL `iomr-evolved` 2.0.0 identity and relationship rules.
- `meta/iomr-model/nodes/records.json`: project, 3 intents, 9 measurable outcomes, 11 interaction models, 30 acceptance-bearing requirements, actors/systems, two policies and three proposed Decisions.
- `meta/iomr-model/relationships/links.json`: `delivers`, `serves`, `specifies`, `involves`, `constrains` and `belongs_to` links.
- `docs/iomr-alpha/review-baseline.md`: snapshot of the agreed U-01/U-02/U-03 design.

## Trust and provenance
All requirements are **desired behavioural constraints**, not statements that existing code passes. `metadata.basis=derived` expresses interpretation of the linked in-repository evidence. All records remain `status=proposed`; nothing is promoted to implemented based on prose alone. The issue-derived decisions are jointly agreed **in principle**, not approved SCL graph transitions. Some existing implementation choices are intentionally described in requirements but their actual conformance must be audited.

IOMR/SCL defines Tirzah’s intended behaviour and guides implementation, validation and review. Any approval or pinning of an IOMR revision belongs to the build or release process. Tirzah does not consult SCL, Git, an active-model pointer or an independent checkpoint to decide whether to run. At runtime it enforces its own evidence rules: caller scope, source provenance, revision-pinned reads and explicit stale-reference handling.

## First local slice: search → read → cite (pilot only)

**Outcome:** An authorised local agent can cite the exact text of a search hit, including the source and revision it came from. Re-ingestion never changes what an existing reference means. This is a test of the evidence contract, not a release or an authority transition.

| In the current product or draft | This slice must prove |
|---|---|
| Mainline already ingests, stores and searches source text with provenance. | Search emits a bounded evidence reference that identifies a logical source, immutable revision and location. |
| Draft PR #79 proposes paged verbatim reads by node ID. | Every page uses the same pinned revision, checks the caller's scope before returning anything, and carries citation-ready provenance. Node ID alone is not enough. |
| Re-ingestion records a new epoch. | A changed source gets a different revision. An authorised caller presenting the old reference gets `stale_version` in this ordinary current-only slice. No silent fallback or historical read. |

### Decisions accepted for the pilot

- **Source continuity:** paths are not identities. Use an opaque logical source ID. Treat a rename as continuity only on an explicit, recorded association to that ID. Where continuity is unknown, do not attach a replacement automatically to the old source. A content hash can support integrity, not identity.
- **Offsets:** use zero-based Unicode code-point offsets in the agreed canonical revision text; ranges are start-inclusive and end-exclusive. Never count UTF-8 bytes, UTF-16 units or display glyphs. Freeze the canonical text and mapping for each revision; do not normalise, trim or rewrite on read. Preserve raw provenance separately and do not claim raw byte offsets where no mapping exists.
- **Read contract:** each hit and continuation pins source, revision and location. Recheck the caller's effective scope on every read, even when the reference is known. Return no text or revision-existence detail to an unauthorised caller. Only an authorised and eligible caller can receive a stale-version diagnostic. Successful pages include the pinned identity, exact returned span, provenance and bounded continuation.

### Acceptance: one real-Mongo corpus through the local MCP path

1. Ingest a small trusted corpus, including a long passage with an astral Unicode character and a combining sequence. Find the passage through search, read it across page boundaries and reconstruct the canonical span exactly. The citation identifies source, revision and range, and distinguishes verbatim text from previews.
2. Re-ingest changed content as the same explicitly identified source. The old hit **and** continuation return `stale_version` to the authorised caller without any newer text. A fresh search names the new revision. A second caller without scope to that source cannot read it from a known reference or distinguish a stale reference from unavailable evidence.
3. Record the observed results, any storage or adapter changes required and any contract change they justify. Feed the evidence back into this candidate before freezing it for official validation.

**Model trace:** `outcome-source-fidelity` and `outcome-continuous-evidence`; `model-search`, `model-evidence-read`, `model-revisions`, `model-access` and `model-conformance`. Refines requirements 04–06 (identity and staleness), 11–13 (read, provenance and access) and 29 (real-Mongo rebuild test), under `decision-u01-revision-pinning`. The pilot acceptance details are recorded on those existing requirements. Runtime evidence is separate from model validation or approval.

**Pilot observations:** The [tested implementation](https://github.com/gellsmore-svg/tirzah/tree/71a75b96581cb8707be1d0c11957541c441165e1) exercised the actual MCP stdio entry point against MongoDB 7.0.24. Both full and diff rebuild tests passed: the paged Unicode text reconstructed exactly; both old references returned `stale_version`; and an independently scoped caller received no source or revision information. The full suite passed (1,075 tests). This is runtime evidence for the scoped pilot only.

**What the slice taught us:** Existing document IDs and search ranking can be reused. Existing node text does not by itself establish an exact source location. The pilot therefore checksum-verifies the original UTF-8 bytes, preserves an immutable snapshot and only cites node text whose exact span can be located unambiguously. The operator explicitly registers each revision against its source ID. That manual registration was a stepping stone, not the intended ingest contract.

**Ingestion follow-up evidence:** The [second pilot slice](https://github.com/gellsmore-svg/tirzah/tree/4d6356f4d5b567b019cd492f66d9afd58bcd9e20) records positions during deterministic UTF-8 text/Markdown parsing and publishes a checksum-verified snapshot automatically when opted in. Separate occurrences of identical text receive distinct offsets. Real-Mongo CLI/MCP tests covered both rebuild modes (including a diff that retained the node ID), reuse of the same grouping epoch and input bytes, compare-only without publication, inbox capture, and unavailable exact evidence on a transformed format. The full suite passed (1,079 tests). Snapshot publication remains separate from the graph write; a missing verified snapshot leaves the current source undiscoverable in the pilot. This is not a rollout, production storage guarantee or approval of the canonical baseline.

## Scope decision

The proposed runtime IOMR checkpoint in [PR #83](https://github.com/gellsmore-svg/tirzah/pull/83) is out of scope. The associated outcome, interaction model, policy, participants and requirements 31–35 were removed from this candidate. Do not introduce a runtime dependency on model approval, checkpoint availability or external checkpoint custody. This does not remove or weaken memory access control, evidence lifecycle or the existing ingestion and retrieval requirements.

## How to validate and review
1. Check out this draft branch in a clean workspace and install a pinned version of [SCL](https://github.com/gellsmore-svg/SCL) compatible with `iomr-evolved 2.0.0`.
2. Run the SCL product-model validator (`imk api validate_model --json '{}'` or the corresponding installed `scl` API operation). Review **all** findings, including evidence anchors, source integrity, participant links, model coverage and traces. A clean validator result checks the specification; it is not human approval or proof of runtime conformance.
3. Walk the Intent → Outcome → Model → Requirement chains and Decision → `constrains` → Requirement links. Confirm that requirements 04–06/11–13/29 are constrained by U-01, 07/09/11/24–26/30 by U-02, and 13/15/18/20–23/29 by U-03.
4. Challenge current/target status, scope and overreach. In particular, resolve the source-association rule, revision offset unit and migration, capability group/individual fingerprint format, deletion retention policies, privacy/error semantics and actual actor trust boundary.
5. Review and agree the initial product specification through the build/release workflow. Use SCL’s governed model-change process for subsequent changes; none of those steps is a dependency of a running memory engine.

## Review gates
- No network exposure before issue #18 authentication/scope controls.
- PR #79 is not made merge-ready by this specification; revision-pinning and read-path authorization remain delivery gates.
- Keep 400-character search previews as a separate adapter backlog item.
- Do not silently broaden ACL or treat metadata trust scores as eligibility.
- Validate against **real MongoDB** and cross-adapter agent scenarios before announcing conformance.

**Primary review questions for Eve:** Is the Intent/Outcome breakdown truly product-wide? Are the interaction participants meaningful? Do the 30 proposed requirements correctly distinguish existing behaviour, target changes and policy gaps? Are U-01/U-02/U-03 decisions constraining the right requirements without copying Keturah's own contract? What is missing from lifecycle/security/operational acceptance?
