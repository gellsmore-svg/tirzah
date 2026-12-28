# Changelog

All notable changes to Tirzah are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- The experimental semantic engine keeps relationships that have an identity and a meaning of their own (feature `semantic-relationships-1`). They are worded freely, can mean different things in different contexts and to different people at once, can be about other relationships, and keep every revision. `relationships_of`, `relationship_history` and `consequences` read them, and say what a bound left out. API version 1 and existing records are unchanged.
- `subjects_matching` keeps the count of each filter for the instance's write revision, so a broad filter (a role most rows share) is counted once rather than on every query. A stale count can only change which filter drives, never the answer. Ed's chapter view with its Hebrew went from 6.7 s to 0.6 s for Psalm 119.
- `Ledger.instance_revision` returns an instance's write revision, which increases with every committed entity, assertion, retraction or supersession. A reader that keeps something derived from the instance compares it to know that nothing has been written since (Ed's navigation now keys its citation cache on it).
- `Ledger.retract` withdraws a non-observed assertion without writing a replacement claim. The row stays with status `retracted`, and the authority and provenance of the withdrawal are kept. Observed evidence cannot be retracted. Export, import, and the record log carry the withdrawal. `subject_ids` lists the subjects of one predicate. `literals_by_subject` reads one predicate for many subjects in chunks.
- `Ledger.has_instance` reports whether an instance exists. It does not create the instance. A read of a Mahalath lexicon can therefore tell a missing instance from an empty one.
- `tirzah.ledger`: a SQLite store for instances, immutable entities, versioned assertions, sequences, consumer extension tables, and backup. It does not replace document memory, and it has no domain vocabulary. See `docs/ledger.md`. The governing record is the unapproved `requirement-separate-semantic-ledger`. The database engine is not that requirement.
- Ledger records can be exported and imported as one JSON object per line. Identities, assertions, superseded history, sequences, blobs, revisions and provenance survive. Derived extension rows are omitted. `tirzah.record_log` keeps an append-only log as the authoritative portable file and rebuilds its SQLite index from that log. The experimental 1 MiB semantic snapshot limit is unchanged.

### Fixed
- A lookup of one subject's assertions, ordered by assertion id, uses `idx_assert_subject_id`. It does not scan the instance. `subjects_matching` reads the predicate filter first and then orders the distinct subject ids. A subject that carries more than one matching assertion is returned once.
- `literals_by_subject` no longer orders its SQL read by assertion id. That order is the primary key, and a subject list then scanned every assertion in the instance. The subject index answers the chunk. Assertion id order is applied to the rows that come back.
- Codex CLI adds `sudo` only when `codex_sudo` is true. An unprivileged failure stays unprivileged.
- Web research connects to the address it checked, and refuses shared, multicast, and embedded non-public addresses.
- The outcome composer assigns field values in the DOM, and preview text is escaped.

### Fixed (2026-09-10 review, #32–#66)
- **CI/release:** `main` is green again, and tag releases now run the test
  suite before publishing to PyPI (#38, #39).
- **Rebuild integrity:** targeted rebuilds no longer delete human-reviewed
  edges; full rebuilds carry them onto new node ids. Node matching is
  content-first, so an endorsement stays with its text, and endorsement/usage
  reset when a node's content changes. Operator origin dates and their history
  survive rebuilds. The stored checksum names the current file. Regenerated
  summaries no longer claim operator provenance. Rollback is non-destructive,
  and out-of-order child nodes are linked (#32–#35, #47, #53, #55).
- **Ingestion fidelity:** HTML `<pre>` whitespace and marked-up headings are
  preserved; CSV cells past the header count are kept (as `column_N`) and large
  CSVs are chunked. The activity log now reports parser transformations in
  `source_analysis` (#36, #37, #48).
- **Trust ranking:** scores the stored node (not the serialized row), ranks
  before truncation, gives the seeded profile a real decay half-life, and
  keeps mixed hybrid/lexical pools on one scale (#40–#42, #56).
- **Retrieval plumbing:** Atlas `$vectorSearch` honours every query filter;
  origin-date bounds are normalised (the planner gets an instructional error
  for bad dates; CLI and web report ignored bounds); `origin_date` is indexed;
  search limits are clamped (#43, #46, #50, #66).
- **Prompt budgets:** budgets resolve against the model selected for the
  request, and deep mode packs its synthesis context under a budget and
  reports it. `tokenizer_fallback` is only true on a real fallback, and HTTP
  embedding refusals are reported instead of silently degrading (#45, #52,
  #54, #63).
- **Contradictions:** candidates now need disagreement evidence;
  `enqueue-contradiction-batch` previews by default (`--apply` to write);
  batch sweeps page via `after_node_id` (#44, #64, #65).
- **Graph explorer:** `branch_limit` is per node and drops are counted (#51).
- **Docs:** requirements documents reconciled with shipped behaviour (#57,
  #58, #59).

### Added
- **Definition drift:** `tirzah definition-drift --term T1 --term current`
  finds `contradicts` candidates where passages define the same term
  differently. The candidates join the existing review queue as
  `candidate_source: definition_drift`.
  - A deterministic pattern router extracts definitions: "X is / names /
    = / was reframed as ...", inverted "... is what we call X", and denials
    such as "the point is not that X is ...". A following "It no longer
    names ..." or "They are ..." counts as a definition of the same term,
    and "X is not A but B" denies A and asserts B. It sets aside
    definitions inside a hypothetical or reported frame: "a claim that X
    is ...", "Readers assume X is ...", "In conventional physics, X is
    ...", "X is often treated as ...", bullets under a lead-in such as
    "should no longer speak as though:", and sections headed "Comparator",
    "Objection", "Replaced assumption", "Guardrail" and the like, plus any
    matching `runtime.definition_frame_titles`. It separates qualifications
    ("not merely") from denials.
  - A bounded model second pass asks one closed question per term, and only
    about passages the patterns missed.
  - Pairs are ranked by explicit denial of the same content, revision
    markers, and differing definitions, weighted by how definitional each
    sentence is ("names", "is the ..." over "is stored ..." or a run-on
    transcript sentence). A denial
    that matches what the other sentence contrasts the term with ("X is
    not B" beside "X is A, not B") is agreement and never pairs. Copies
    collapse, no sentence fills more than six of a term's slots, and
    comparison includes pairs within one document.
  - The local model then answers a closed question per pair: do the two
    sentences give incompatible accounts of what the term is or names
    (`CONFLICT` / `SAME` / `UNRELATED`)? The general contradiction prompt
    rejected real redefinitions as "different aspects". The command
    previews by default; `--apply` writes. Settings: `runtime.definition_terms`,
    `definition_second_pass_enabled`, `definition_second_pass_limit`,
    `definition_frame_titles`, `definition_exclude_titles`.
  - `definition_exclude_titles` skips passages whose section **or document**
    title matches, for documents that borrow a term for another subject (a
    biochemistry route map using "field" for its own labels). The report
    counts skipped passages per term.
  - Pairs stating the same change collapse into one candidate carrying
    `group_size` and `supporting` (the other passage pairs), so a
    redefinition restated across the corpus is one review row, and the model
    confirms it once. With restatements grouped, the per-sentence slot cap is
    a backstop rather than the main defence, so it rises from 2 to 6: at 2 it
    was keeping real changes out of the selection.
  - `definition_confirmation_samples` (default 1) asks the confirmer that
    many times per pair and takes the majority, because a local model at
    these sizes disagrees with itself between runs (measured: 14% of
    identical pairs). It stops early once a label cannot be beaten, records
    the `votes`, and fails closed when there is no majority.
- **The definition confirmer is asked about claims, not passages.** It now
  sees "T1 names the primary material baseline" against "T1 is not the
  substrate baseline itself", instead of each defining sentence with the
  paragraph around it. Measured on mnemosyne_dev over the same 300
  candidates: 98 confirmed against 26, recovering the T1, T2, current and
  charge redefinitions that the passage form rejected. It costs precision —
  stripped of context, an editorial note ("electricity is no longer
  underweight") now reads as a definition — so candidates still need review.
- **Deterministic classification calls.** Confirmers and routers now pin
  Ollama's sampling (`classification_temperature`, default 0, and
  `classification_seed`, default 0) so the same pair judged twice gives the
  same verdict; answer generation keeps the model's own defaults. Measured on
  mnemosyne_dev, verdicts previously agreed on only 87% of identical pairs
  between runs, which is larger than the effect of most prompt or rule
  changes and made them unmeasurable. `ollama_temperature` and `ollama_seed`
  set the options for any Ollama call.
  - The confirmer and the second pass share one bounded model-call helper
    (a circuit breaker plus galeed `llm_calls` recording).
- **Contradiction confirmation:** a local model must confirm each rule-admitted
  contradiction pair before it is queued for review, in CLI and web, for single
  and batch runs, including dry-run previews. The lexical rule measured about
  0.25% precise on a real corpus. The check is on by default
  (`runtime.contradiction_confirmation_enabled`), with optional
  `contradiction_confirmation_adapter` / `_model` overrides. It fails closed: if
  the model is unavailable or unparseable, nothing is queued, and it stops
  calling after the first failure. Queued rows carry the verdict and the
  model's reason; previews list what the model rejected. Calls are recorded in
  galeed `llm_calls`. `--skip-confirmation` / `confirm: false` bypasses it for
  testing.
- **Graph neighborhood explorer:** `graph-explore` renders a one- or two-hop
  neighborhood as text or Mermaid (`--format mermaid`), including relation
  types, endorsement, dates, and provenance. Optional `--endorsement` and
  `--identity-id` filters. Web: `GET /graph` is a vanilla SVG viewer over
  `GET /api/graph/explore/{node_id}` (no extra JS libraries).
- **Contradiction candidates:** `contradicts` review candidates from embedding
  neighbors (similarity 0.6–0.97; the floor only bounds the scan) that show
  disagreement evidence: a negation/refutation term on one side only, over
  shared claim wording. Shared semantic labels and origin-date delta are
  tie-breakers only. Near-duplicates are excluded. Candidates stamp both nodes'
  dates and provenance and reuse `review-semantic-edge-candidate`. CLI:
  `contradiction-candidates`, `enqueue-contradiction-candidates`,
  `enqueue-contradiction-batch`. Web: `/api/review/contradiction-candidates` and
  `candidate_source: contradiction_signals`.
- **Trust ranking (opt-in):** `runtime.trust_ranking_enabled` applies a bounded
  trust/temporal boost after lexical/hybrid order. Override the profile per
  ask (`--trust-profile`, `/api/search?trust_profile=`) or session identity.
  Results include `rank_before`/`rank_after` and `trust_ranking` before/after
  scores. Default remains diagnostics-only.
- **Model-aware prompt budgets:** `retrieval.model_profiles` overrides token
  and char budgets per model or adapter. Optional `tiktoken` extra for real
  counts (`tokenizer: tiktoken`); otherwise a configurable chars-per-token
  approximation. `build-prompt` / answer traces expose tokenizer, profile,
  and skip/truncation counts.
- **Query reformulation:** near-match fallback now includes light stemming,
  1-edit typo candidates, and vocabulary-gated synonyms from a small interim
  table (overridable via `runtime.query_synonyms`). The table is a stand-in,
  not the REQ-SEM-04 semantic map, which is not built. Original vs
  reformulated query is recorded in query assembly and search-tool traces.
  Thresholds are configurable (`near_match_min_score`, `near_match_per_term`,
  `weak_match_fallback_score`).
- **Budget skip summaries:** when `render_context_document` omits records for
  char budget, it appends a provenance-tagged skip appendix using stored node
  summaries or a derived extractive fallback. `set-node-summary` /
  `POST /api/nodes/{id}/summary` let operators edit summaries with history.
- **Hybrid lexical + vector search:** `search_nodes` unions lexical hits with
  embedding-similar nodes (Mongo `$vectorSearch` when `vector_search_index` is
  set, otherwise a bounded cosine scan). Results expose `hybrid_score`,
  `embedding_similarity`, `lexical_score`, and `match_source`
  (`lexical`/`vector`/`hybrid`). CLI and `/api/search` pass a query embedding
  when a real embedder is configured. Degrades to lexical if embeddings are
  missing.
- **Additional source formats:** ingest HTML (heading outline; nav/footer and
  script/style omitted from the parsed tree and counted in the activity log),
  common code files (Python AST; JS/TS/Rust/Go/Java/Ruby declarations), and
  JSON/YAML/CSV while archiving the original bytes.
  Format labels such as `html_export` and `code_python` are applied automatically.
- **Chronological intelligence:** origin dates now stamp every ingested node
  with source and confidence; `search-nodes --origin-after/--origin-before`
  (and the memory-agent `search_nodes` tool / `/api/search`) filter on
  `origin_date`; recency is a secondary ranking signal and a trust diagnostic
  input. Operators can correct dates with provenance via `set-origin-date` or
  `POST /api/documents/{id}/origin-date`.
- **Targeted rebuilds:** `rebuild-document --diff-only` (and `rebuild-by-label`)
  patches only changed sections/chunks in the active tree, keeps node ids for
  content-matched nodes, and skips re-embedding unchanged text. `--compare` and
  `show-tree --compare` print the structural diff without applying it. Web:
  `GET /api/documents/{id}/rebuild-diff` and `POST /api/rebuild-document`
  with `mode=diff`. Nodes now stamp `content_sha256` at ingest.
- **LLM-assisted ingestion (review-gated):** `runtime.ingestion_adapter: llm`
  proposes `source_root` / `source_section` / `source_chunk` trees via a model
  while keeping the mock adapter as the default. Proposed trees commit as
  `ingestion_kind: llm_proposed` with `status: pending_review` and are excluded
  from retrieval until `tirzah promote-ingestion` (or the matching web review
  endpoints). Chunk text must be verbatim source; invalid or failed proposals
  fall back to the deterministic mock tree (`ingestion_fallback_to_mock`,
  default true).
- **External CLI answer adapters:** `kiro_cli`, `claude_cli` (`claude -p`),
  `codex_cli` (`codex exec`), `google_cli` / `gemini_cli` (`gemini -p`), and
  `grok_cli` (`grok --prompt-file`). Each is usable for `ask`/`chat` and as
  `ingestion_model_adapter` for review-gated LLM ingestion. Local Ollama
  remains the default generator. `tirzah init --runtime {kiro_cli,claude_cli,
  codex_cli,google_cli,grok_cli}` writes those defaults. Auth stays in the
  environment (`KIRO_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`,
  `GEMINI_API_KEY`, `XAI_API_KEY`) or each CLI's login. Codex may prefix
  `sudo -n -E` (`runtime.codex_sudo`, or automatic retry on sandbox
  EPERM) when the Linux sandbox needs elevation.

## [1.16.2] — 2026-08-08

### Fixed
- **Deep synthesis + planner instrumentation:** `synthesize_answer_result` and
  `run_deep_answer` preserve adapter `usage` / `duration_ms` (not wall-clock
  only). Deep process-trace steps and recursive planner `plan_r*` galeed rows
  now carry real Ollama/Hoglah token counts when the adapter reports them.

## [1.16.1] — 2026-08-08

### Fixed
- **LLM call instrumentation (Galeed F2 backlog):** Tirzah’s answer adapters now
  record `usage` and `duration_ms` on the process-trace step and pass them into
  Galeed `llm_calls`. `ollama_http` uses Ollama’s `prompt_eval_count` /
  `eval_count` / `total_duration`; `ollama_cli` records wall-clock duration;
  `hoglah` forwards job usage/duration when present; mock stamps estimated
  usage + duration. Memory-agent iterations and planner wraps get the same
  fields. New Tirzah calls no longer appear as zero-coverage producers on
  `galeed sessions`.

## [1.16.0] — 2026-08-08

**Action the 2026-08-08 functional/code review**
([docs/review-2026-08-08.md](docs/review-2026-08-08.md)).

### Security / defaults
- `web_localhost_only` defaults to **true** (fail closed for non-loopback API)
- Config models use `extra="forbid"` so typos cannot silently disable auth
- API token comparison uses `hmac.compare_digest`
- `/api/health/` is public; loopback setting documented as direct-bind only
- Docker Compose documents loopback host publish + `TIRZAH_WEB_LOCALHOST_ONLY`

### Trust boundary
- Primary answer / agentic envelopes mark retrieved corpus text as **untrusted
  evidence** (same spirit as the web-research rule)

### CLI / ops
- `tirzah ask` exits **1** when `ok` is false
- Every subcommand has `help=`; subcommand errors print **subcommand** usage
- Default `answer_adapter` is `ollama_http` (works when only the daemon is present)
- `ensure_indexes` gated by version marker (full rebuild on `migrate`)
- FastAPI lifespan joins startup backfill threads and closes the Mongo client

### Config bounds
- `memory_agent_max_iterations`, `deep_max_*`, and related retrieval fields
  require `ge=1` (and sane upper caps) instead of silently clamping

### Docs
- `docs/install.md` and `config.example.yaml` document API guardrails

## [1.15.4] — 2026-08-08

### Changed
- Require `deborah>=0.24.0` (case-sensitive constructs, exact allow-list, plan
  graph validation, multi-process narrative hierarchy).

## [1.15.3] — 2026-08-08

### Fixed
- CI ruff: pin rule set (`E4,E7,E9,F`) so unpinned ruff upgrades do not fail
  the suite with hundreds of style nits.
- Release packaging: build Mahlah UI into `tirzah.web.static` before
  `python -m build`; include `static/**/*` in package data so wheel/sdist
  smoke finds `index.html`.

## [1.15.2] — 2026-08-08

### Changed
- Require `hoglah>=0.10.4` (review-hardened queue: fair PROCESSING snapshot,
  exact tag filters, worker metrics exporter, CI transport coverage, and the
  0.10.3 classify_error / close-order / Kafka ingress fixes).

## [1.15.1] — 2026-08-08

### Added
- Activity log / plan summary flag framed Deborah execution
  (`Execution: framed (Deborah substrate) → <terminal>`)
- Config template + README notes for framed Deborah handoff
- Env override `TIRZAH_PLAN_DEBORAH_VALIDATE_PROFILE`

## [1.15.0] — 2026-08-08

### Added
- **Deborah bridge** (`tirzah.planning.deborah_bridge`):
  - `to_deborah_plan` / `validate_against_deborah` — plan shape seal
  - `is_framed_substrate_plan` — detect crystallised critique graphs
  - `run_framed_plan` → Deborah `run_substrate_slice` (shared tracer + OQ Mongo)
  - `compose_estate_dispatch` — tirzah + milcah + mahalath + deborah.infer
- Runtime flags: `plan_framed_execution_enabled` (default on),
  `plan_require_deborah_conformance`, `plan_deborah_validate_profile`
- Soft Deborah validate on every `plan_from_payload`; process path records
  `deborah_conformance_errors` and routes framed plans to Deborah

### Changed
- Dependency pins: `deborah>=0.23.3`, `galeed>=0.3.2`, `keturah>=0.4.0`
  (envelope fields required by the coherence/manifest seam),
  `hoglah>=0.9.0` (`SessionPriorityQueue` for background memory work)

## [1.14.1] — 2026-08-07

### Added
- Retrieve observe product marks every evidence item ``trust.level=untrusted``
  (prompt-injection boundary for downstream LLM steps)

## [1.14.0] — 2026-08-07

### Added
- `tirzah.open_questions` — Mongo store for Deborah residual open questions
  (`deborah_open_questions` collection, indexes, list/record helpers)
- `tirzah.deborah.prepare_live_estate` / `try_live_db` for live Deborah slice

## [1.13.0] — 2026-08-07

### Changed
- Core dependencies pin **PyPI** releases (`hoglah`, `galeed`, `deborah`,
  `keturah`) instead of git URLs so the wheel is index-publishable.

### Added
- **Deborah estate adapter** (`tirzah.deborah`): `retrieve` / `search_memory`
  dispatch for Deborah's thin PLAN interpreter — maps graph-memory search onto
  a COGNITION **observe** product (evidence with provenance). Injectable search
  for offline tests; fail-soft when Mongo is unreachable.
- Manifest capability **`retrieve`** — Deborah ASSUMES/CALL name (`tirzah.retrieve`)
  for the same surface as `search_memory`.
- MCP handlers expose `retrieve` / `tirzah.retrieve` (observe-shaped results).

### Added (prior unreleased)
- MCP tool discovery/execution now align: the manifest declares a `search_memory`
  capability, and the Milcah handler is registered under the already-declared
  `coherence_check` tool (query/context args) — both appear in the MCP `tools/list`
  and dispatch on `tools/call`.
- `tirzah.mcp_handlers` now also exposes a `review` MCP tool — a Milcah
  coherence pressure-test of a diff/design/claim for coding agents (guarded;
  no Milcah → structured error).
- `tirzah.mcp_handlers.build_handlers()` — Tirzah's MCP tool handlers (the
  "memory in" seam for coding agents). Ships a `search_memory` tool (graph-memory
  search over `search_nodes`) for Keturah's stdio MCP server to dispatch to.
  Defensive: importing never needs a live DB; a call with no reachable Mongo
  returns a structured error instead of raising into the agent. Part of the
  Codex-CLI integration (see `Noa/docs/codex-integration-plan.md`).
- Outcomes-validation loop: Milcah judgement tier. `validate_outcomes` gained a
  generic `judge` callable ((outcomes, work_text) → {id: status}); a loop with
  `judge: "milcah"` frames each outcome as a claim, pressure-tests it via Milcah
  coherence, and maps the verdict (objections + confidence + terminal_reason) to
  met/partial/unmet (`make_milcah_judge` / `verdict_to_status`). Best-effort:
  falls back to the deterministic floor when Milcah is unavailable, and the gate
  still requires the floor to agree.
- Outcomes-validation loop, phase 3 (authoring surfaces + judgement tier): a
  single-file authoring composer at `GET /process/outcomes` (author outcomes +
  loop, preview drift against a sample answer, save to a template); process API
  routes (`GET`/`PUT /api/process/templates/{id}/outcomes`,
  `POST /api/process/instances/{id}/outcomes/validate`,
  `POST /api/process/outcomes/preview`); a `tirzah process outcomes
  show|set|validate` CLI; and an authorable `judge` field on the loop
  (`deterministic` default, or `llm` to wire the model judgement tier from the
  process `default_ask`, best-effort with the deterministic floor as fallback).
- Outcomes-validation loop, phase 2 (live enforcement): the recursive planner now
  drives an armed outcomes loop. `planning/outcomes_control.py` validates the
  accumulated work after each execution and, on drift, **re-anchors** the next
  revision (names the drifted outcomes back to the planner) and **gates**
  premature completion — when a revision proposes complete/stabilise while the
  work still drifts, it raises a human gate (resolved with the ordinary process
  gate approve/reject; approve accepts despite drift) and sets
  `result["outcomes_gate"]`. The gate fires only when the deterministic floor
  also finds an outcome unmet (never on a model judgement alone). Fully guarded:
  no change to the planner path unless a template author armed a loop.
- Outcomes-validation loop, phase 1 (the pure engine): process templates and
  instances can declare structured `outcomes` (+ an `outcomes_loop` cadence /
  drift-threshold / on-drift config), frozen into the instance at bind time.
  `process.validate_outcomes` scores accumulated work against them with a
  deterministic keyword-coverage floor plus an optional model judgement tier
  (Milcah/LLM), returning per-outcome status and a drift score;
  `render_reanchor_constraint` names drifted outcomes for the planner. Not yet
  wired into the live revise loop (phase 2). Backward-compatible: no outcomes ⇒
  no loop. Design: `docs/outcomes-loop-design.md`.

### Fixed
- Closed the v1.4.0 review bugs around QUEUE normalization, specialist tool
  dispatch, process gate resume wiring, plan persistence warnings, Mahalath and
  Milcah failure visibility, retry-safe retrieval effects, ITERATE blocked
  propagation, runtime capability drift, web API guardrails, and migration
  coverage.

## [1.4.0] - 2026-07-06

### Added
- **Human-defined Processes** (`tirzah/process/`): versioned plain-text process
  templates (history preserved), instances that bind a template version to a
  task (process body frozen at bind time), and three seeded presets
  (Governed / Fluid / Emergency). The active process conditions the interpretive
  planner as its top-level guide; gates pause the instance (resumable),
  deviations are flagged for approval, emergency override requires a
  justification. Retrospectives, usage metrics, and similar-task history.
  Surfaced via `/api/process/*` routes, a `tirzah process` CLI, and Mahlah's
  process bar. Process actions emit onto the Galeed spine.
- **Process authoring + selection assistants**: `review_process`
  (structural + optional LLM findings, clarifying questions, suggested
  rewrite), `trial_process` (dry-run a draft against a sample task), and
  `suggest_process` (recommend a process from task risk/scope/urgency, with an
  optional LLM re-rank) — via `/api/process/{review,trial,suggest}`, the
  `tirzah process {review,trial,suggest}` CLI, and the process bar (auto-suggest
  on open, "Review with Tirzah").
- **Template auto-evolution**: `analyze_template_evolution` / `propose_evolution`
  mine a template's instances (recurring approved deviations, gate rejections,
  override/abandonment rates) and propose a revised body with rationale;
  `apply_evolution` lands it as a new version with provenance on human approval
  (active instances unaffected). Via `/api/process/templates/{id}/evolution|evolve`
  and `tirzah process evolve <id> [--apply]`.

### Added
- **Interpretive Cairn plan execution (SPEC §4.6)** — gated by
  `TIRZAH_PLAN_INTERPRETIVE_EXECUTION_ENABLED`: the recursive planner's machine
  plan is walked step-by-step (dependency order, allowed_tools gating) with the
  full construct set — ITERATE, DECISION, PARALLEL/MERGE (isolated or shared
  scopes, CONCURRENT threads), RETRY with backoff, ERROR fallback recovery,
  AWAIT/SERVICE, BREAK/CONTINUE — plus **mid-step revision**
  (`plan_mid_revision_enabled`, default on): the plan adapts after each
  completed call. Executions persist for resume (`plan_executions`;
  `/api/plan-executions`, `tirzah plan-executions`).
- **Live plan streaming** — with the request tracer attached, every plan trace
  entry publishes to the bus the moment it happens; Mahlah's process panel
  shows the running plan (construct badges) live, auto-expanding on the first
  plan event.
- **LLM debugging capture** — every `answer_adapter` step records its COMPLETE
  prompt and answer into galeed's `llm_calls` (deep mode included via
  `build_synthesis_prompt`), correlated to the live trace/session. Viewable in
  `galeed trace` / Mizpah's LLM Calls tab.
- **Answer pipeline phases** — retrieval and synthesis split
  (`sessions/answer_phases.py`) so plans can drive them as separate steps.

### Changed
- Analytics helpers moved out of `web/app.py` into `adapters/discovery.py` and
  `ingestion/status.py` (no behaviour change).
- Depends on **cairn-lang** (renamed distribution; `import cairn` unchanged).

### Fixed
- Three live-Mongo defects in the plan path: pymongo Database truth-testing,
  PosixPath in persisted runtime config (bson), and the interpretive result
  overwriting the phases' trace (which dropped the answer capture).

### Changed
- **Web UI moved to a `tirzah[web]` extra** — `fastapi`/`uvicorn` are no longer core
  dependencies, so library/CLI installs stay lean and never import the web stack
  unless serving. `tirzah serve` prints a clear hint if the extra isn't installed.
  (A precursor to splitting the UI out once the HTTP API is a versioned contract.)
- The Mahalath seam is now configurable from the environment
  (`MAHALATH_ENABLED` / `MAHALATH_MONGO_URI` / `MAHALATH_MONGO_DB` /
  `MAHALATH_STRICT`), so a missing config file can no longer silently disable it.
- `mahalath_strict` now defaults to **true** (drop fuzzy approximations; keep only
  confident label/exact/alias matches) — precision-grade by default.

### Added
- **`tirzah config-status`** + an adapter **capability registry** (`tirzah/capabilities.py`):
  reports the resolved runtime — active config file, selected adapters and their
  capabilities (`can_embed`/`can_answer`/`uses_mock`/`requires_hoglah`/
  `can_resolve_mpl`/…), models, embedding dims, and the Mahalath seam state, with
  explicit warnings (mock embeddings, Mahalath off, worker required). The same
  snapshot is folded into `memory-health`. Would have made the CBO mock-embeddings /
  disabled-resolver situation obvious at a glance.
- `tirzah migrate` — a consolidated, ordered, **idempotent** schema-migration
  command with a `schema_migrations` ledger (mirrors Mahalath's), gathering the
  scattered `backfill-*` one-shots; migration 1 stamps `schema_version` on legacy
  documents/trees/nodes. Supports `--status` and `--dry-run`.

## [1.3.0] - 2026-06-22

The first release after a long unversioned stretch on `main` (v1.2.0 had shipped
while `pyproject` stayed at 1.2.0). All additions are backward-compatible.

### Added
- **Tirzah→Mahalath semantic-precision seam** (`tirzah/semantic.py`): during
  retrieval, resolve the key terms of the query + context to Mahalath **MPL labels
  and senses**, inject a "Semantic Precision (MPL)" block so the answer is
  conditioned on the precise sense, and surface an "interpreted as …" line in `ask`
  output. Off by default (`mahalath_enabled`); optional, fail-soft. Symbolic labels
  only. Optional `mahalath` extra for co-install.
- **Deep retrieval mode** (ADR-020): plan → execute → triage → synthesise, with a
  real planner/triager over the answer adapter and deterministic stop signals;
  selectable as a retrieval mode.
- **Hybrid lexical + vector ranking** (ADR-020): on by default (real-corpus
  validated); wired into the direct, agentic, and deep retrieval paths.
- **Semantic search** for free-text queries.
- **Hoglah messaging transports** (Kafka / RabbitMQ / Redis) and embedding-adapter
  CLI exposure; decoupled submitter/daemon topology for answers + embeddings.
- **Session continuity**: persist prompt iterations (CLI + web), capture
  considered-but-skipped chunks, and a `.restart.md` renderer.
- **Portable configuration**: env overrides (`OLLAMA_BASE_URL`,
  `OLLAMA_EXECUTABLE`, `TIRZAH_MONGO_URI/DB`) applied even with no config file, and
  `TIRZAH_CONFIG` to set the config location independent of the working directory.

### Fixed
- `ollama_executable` now defaults to a PATH-resolved `ollama` instead of a
  hardcoded WSL path, so a fresh install is portable.
- `__version__` is now derived from package metadata, ending the
  `pyproject` vs `__init__` version mismatch.

## [1.2.0] - 2026-06-13

### Added
- Decoupled Hoglah topology for answers + embeddings (ADR-019): Tirzah is a pure
  submitter into a shared queue, with a separate worker daemon executing jobs.

## [1.1.1] - 2026-06-13
### Changed
- Same-day refinements over 1.1.0.

## [1.1.0] - 2026-06-13
### Added
- Early post-1.0.0 iteration.

## [1.0.0] - 2026-06-13
### Added
- Initial public release: local graph-based memory and retrieval for LLM
  interactions (MongoDB store, Ollama adapters, FastAPI + CLI surfaces).

[Unreleased]: https://github.com/gellsmore-svg/tirzah/compare/v1.16.2...HEAD
[1.16.2]: https://github.com/gellsmore-svg/tirzah/compare/v1.16.1...v1.16.2
[1.16.1]: https://github.com/gellsmore-svg/tirzah/compare/v1.16.0...v1.16.1
[1.16.0]: https://github.com/gellsmore-svg/tirzah/compare/v1.15.4...v1.16.0
[1.15.4]: https://github.com/gellsmore-svg/tirzah/compare/v1.15.3...v1.15.4
[1.15.3]: https://github.com/gellsmore-svg/tirzah/compare/v1.15.2...v1.15.3
[1.15.2]: https://github.com/gellsmore-svg/tirzah/compare/v1.15.1...v1.15.2
[1.15.1]: https://github.com/gellsmore-svg/tirzah/compare/v1.15.0...v1.15.1
[1.15.0]: https://github.com/gellsmore-svg/tirzah/compare/v1.14.1...v1.15.0
[1.14.1]: https://github.com/gellsmore-svg/tirzah/compare/v1.14.0...v1.14.1
[1.14.0]: https://github.com/gellsmore-svg/tirzah/compare/v1.13.0...v1.14.0
[1.13.0]: https://github.com/gellsmore-svg/tirzah/compare/v1.12.0...v1.13.0
[1.4.0]: https://github.com/gellsmore-svg/tirzah/compare/v1.3.0...v1.4.0
[1.3.0]: https://github.com/gellsmore-svg/tirzah/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/gellsmore-svg/tirzah/compare/v1.1.1...v1.2.0
[1.1.1]: https://github.com/gellsmore-svg/tirzah/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/gellsmore-svg/tirzah/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/gellsmore-svg/tirzah/releases/tag/v1.0.0
