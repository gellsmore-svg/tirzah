# Start Tirzah development in Codex CLI

This development branch combines the [Tirzah Product Model candidate (#82)](https://github.com/gellsmore-svg/tirzah/pull/82) and the [opt-in local citation implementation (#84)](https://github.com/gellsmore-svg/tirzah/pull/84). Neither draft PR is merged into main. Use this as a starting point for a separate implementation branch and review; do not merge this combined branch as a substitute for those reviews.

The product model defines intended behaviour and acceptance. Tirzah Engine is the runtime. Code must not consult SCL, a model-approval service, an IOMR pointer or a checkpoint to serve memory. Runtime caller scope and source/revision integrity still apply. See [model identity and use](model-boundary.md) and [the local pilot](../local-evidence-pilot.md).

## Traceability: Sam and Eve’s 24 November query-surface review

Sources: [joint review baseline](https://github.com/gellsmore-svg/tirzah/issues/81#issuecomment-7146888872) and [U-01 to U-03 design decisions](https://github.com/gellsmore-svg/tirzah/issues/81#issuecomment-7147242134). The issue body is the initial candidate, not an approved contract. The requirement numbers below refer to the current Product Model graph, not the original issue numbering.

| Joint direction | Current Product Model | Implementation status at the handoff |
| --- | --- | --- |
| Reuse the existing retrieval engine. Expose bounded, typed search and diagnostics rather than a free-form query DSL. | R07–R10 | Local evidence pilot exposes query and limit, not the proposed filters, hybrid/vector parity or query cursors. Start with one filter, not a storage redesign. |
| Resolve scope and eligibility before ranking and limiting. Trust and endorsement only order permitted evidence. Re-check scope independently on other paths. | R08, R13, R15, R18–R20, R30 | Pilot tests scoped local search/read; not proof for every adapter, graph, historical read or network deployment. Issue #18 remains a separate deployment gate. |
| Use stable logical source IDs, immutable revision IDs and exact offsets; preserve provenance and never redirect a stale reference to latest text. | U-01; R01–R06, R11–R13, R29 | The opt-in text/Markdown citation pilot exercises exact paged source reads, rebuilds and stale-reference rejection. A search preview is not a citation. |
| Navigate documents and graphs with typed filters and budgets; assemble multi-source context with source-specific evidence. | R14–R17, R20 | Not delivered by the local citation pilot. |
| Advertise compatible Keturah capability groups and exact per-tool fingerprints, pin session semantics, and tag portable references with their minimum requirements. | U-02; R24–R26 and the capability negotiation interaction | Modelled, not implemented by the local citation pilot. |
| Keep revision content, lifecycle, privileged inspection and deletion authority distinct; audit privileged reads and fail closed if mandatory audit cannot be persisted. | U-03; R21–R23, R29 | Ordinary stale-read refusal is not historical access, expiry or deletion. |

### Follow-up for model and test review

- **Preview projection:** the independent legacy MCP 400-character preview change is mentioned in [the review baseline](review-baseline.md), but has no explicit graph acceptance criterion. Propose a bounded, clearly labelled discovery preview with explicit truncation and an authorised exact-read reference where supported. A preview may be derived; do not present it as source truth. No unbounded responses and no arbitrary new length requirement.
- **Cross-document evidence:** R16 covers multiple documents in general. Make Eve’s “What did X say about Y across documents?” a named real-Mongo acceptance case. Include two eligible sources with distinct source/revision/span references, an ineligible distractor, exact follow-up reads, and permitted omissions diagnostics. Explicitly prove trust can reorder eligible hits but cannot expand eligibility; do not require every mode in the first lexical slice.
- **Do not infer cross-adapter parity from compatibility (R28):** the initial issue proposed this, but the graph does not explicitly require the same ordered authorised hit IDs, page boundaries and diagnostics for equivalent MCP, Python and permitted HTTP requests on the same snapshot. Propose this under R28/R29, with an explicit unsupported/degraded response where a mode cannot be offered. Check the original issue’s other candidate details separately: explicit origin-versus-ingestion date filter semantics, evidence text treated as inert data, and later-phase comparison of revisions/contradictions. None is a reason to widen this first slice.

These are review inputs for the next SCL/IOMR proposal, not edits to the canonical graph or an expansion of the current implementation task. The [superseded #83 draft](https://github.com/gellsmore-svg/tirzah/pull/83) is not a memory runtime requirement. [SCL #23](https://github.com/gellsmore-svg/SCL/issues/23) remains a separate candidate for reusable artefact attestation.

## Local setup (Linux or WSL)

From an existing Tirzah clone, keep your current checkout intact and start in a worktree:

```sh
git fetch origin
git worktree add --no-track -b dev/tirzah-next ../tirzah-next origin/codex/iomr-development
cd ../tirzah-next
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]' 'hoglah==0.10.4'
python -m pip install 'git+https://github.com/gellsmore-svg/SCL.git@739ce93db531e84b4692f6a4f5455c427917cdd5'
scl --root . api get_context --json '{}'
scl --root . api validate_model --json '{}'
```

Use a disposable loopback MongoDB. If you already have one, use its URI and do not start a competing server. Otherwise, Docker Compose can start just the Mongo service:

```sh
docker compose -p tirzah-codex-dev up -d mongo
export TIRZAH_TEST_MONGO_URI=mongodb://127.0.0.1:27017
python -m unittest tests.test_iomr_boundary
python -m pytest -q tests/test_local_evidence.py
codex
```

The evidence tests create and remove randomly named databases; using a separate local Mongo service protects normal corpora. Do not point this pilot at personal/production memory. A snapshot retains full source text even when the ordinary MCP read rejects stale references. The venv and SCL pin are development dependencies only. Codex should discover the repo-local `tirzah-iomr-boundary` skill; explicitly invoke it when starting this task.

## First suggested slice: one typed lexical filter

A useful next increment of `requirement-tirzah-07` is to let the scoped MCP lexical search **accept one typed `labels` filter** and reject unsupported filters explicitly. Reuse existing query behaviour where possible; make the precise intended matching semantics an explicit part of the slice. Apply scope and eligibility before ranking or taking the result limit (`requirement-tirzah-08`). Prove with an in-scope match and a stronger out-of-scope distractor. Preserve the returned source/revision/span contract and the stale-reference and direct-read tests.

Enabled and verified in the pilot: local UTF-8 text/Markdown ingestion and exact paged citations, operator-linked rebuilds, revision pinning, per-process scope and stale references. Not yet proven: all advertised retrieval modes or cross-adapter parity, deterministic search cursors, mixed-version negotiation, shared/network access, or privileged history and snapshot retention. Do not claim the full requirements implemented after the filter slice.

### Copy into Codex

> Use the repo's `tirzah-iomr-boundary` skill. Read `docs/iomr-alpha/codex-development.md` and run SCL `get_context`. Trace requirement-tirzah-07 and requirement-tirzah-08 to their model and outcome. Inspect current search and tests, then implement one typed lexical label filter on the opt-in local MCP path, with explicit errors for unsupported filters and real-Mongo acceptance tests. Do not widen caller scope or add a runtime model dependency. Keep the draft IOMR graph unchanged unless a real contract ambiguity needs a separate proposal. At the end, report what you implemented, what you actually tested, and which acceptance criteria are still unproven. Don't merge or deploy.

If working on another slice instead, replace the requirement IDs in the prompt and trace them first.
