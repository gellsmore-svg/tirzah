# Start Tirzah development in Codex CLI

This development branch combines the [Tirzah Product Model candidate (#82)](https://github.com/gellsmore-svg/tirzah/pull/82) and the [opt-in local citation implementation (#84)](https://github.com/gellsmore-svg/tirzah/pull/84). Neither draft PR is merged into main. Use this as a starting point for a separate implementation branch and review; do not merge this combined branch as a substitute for those reviews.

The product model defines intended behaviour and acceptance. Tirzah Engine is the runtime. Code must not consult SCL, a model-approval service, an IOMR pointer or a checkpoint to serve memory. Runtime caller scope and source/revision integrity still apply. See [model identity and use](model-boundary.md) and [the local pilot](../local-evidence-pilot.md).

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
