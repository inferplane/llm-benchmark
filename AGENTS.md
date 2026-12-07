<!-- generated-by: co-agent · source: CLAUDE.md · claude-md-sha: 968b63fdde3d · generated-at: 2026-12-07 · DO NOT EDIT — edit CLAUDE.md then run /co-agent sync-context -->

> You are an external reviewer for this repo — project context below, distilled from CLAUDE.md. This file is shared verbatim by the external review panel (not a per-AI copy).

# Project Context

Benchmark harness for financial-industry LLM selection (cost/quality per customer
scenario). Scenarios: Korean↔15-language financial translation (primary), FinQA-style
numerical QA (fixed dev subset + audited sample), TAT-QA (200-question official-rule
subset, vendored upstream evaluator, no LLM judge), plus hand-run media-art tasks
(WHOAMI, Lotte Tower, SVG one-stroke line art). Models: Bedrock (Converse), Bedrock
`bedrock-mantle` (OpenAI/xAI/Gemma via Responses API), and open-weight models on vLLM.

## Stack

- Python 3.12 via `uv`. No test framework; each pipeline has an offline `selfcheck`.
- Dashboard `docs/`: zero-build vanilla JS + Chart.js CDN, GitHub Pages serves `/docs`.
  `docs/**/*.json` is deliberately **not** LFS; `results/**/*.jsonl` **is** Git LFS.
- vLLM on the **shared** EKS cluster `fsi-demo-cluster` (ap-northeast-2, demo VPC
  `fsi-demo-vpc`), other tenants live there. This repo adds only a `gpu-bench`
  Karpenter NodePool/EC2NodeClass and the `llm-bench` namespace; raw manifests, no Helm/CDK.
- CI: `.github/workflows/bedrock-model-watch.yml` (daily What's New triage) →
  `model-benchmark.yml` (opens a PR; humans merge). AWS via OIDC role `llm-benchmark-gha`.

## Commands

```bash
uv sync
uv run python3 -m bench.run --models nova-lite --pairs ko-en,en-ko --limit 5
uv run python3 -m bench.judge --run-id <id>          # SigV4 with ambient AWS creds, no API key
uv run python3 -m bench.report --run-id <id>
python3 -m http.server 8000 -d docs                  # preview dashboard

# offline selfchecks — run the ones for the code touched
uv run python3 -m bench.report --selfcheck           # cost math, aggregation
uv run python3 -m bench.finqa selfcheck
uv run python3 -m bench.finqa_audited selfcheck
uv run python3 -m bench.finqa_compare --selfcheck
uv run python3 -m bench.tatqa --selfcheck
uv run python3 -m bench.rejudge selfcheck
uv run python3 -m bench.site_frame selfcheck
uv run python3 -m bench.kimi_benchmark selfcheck
uv run python3 -m bench.line_art selfcheck
uv run python3 -m bench.line_art_pages selfcheck
uv run python3 -m bench.model_extension verify --models <m> --tag <tag>   # frozen contract

# new models (one generic pipeline for every surface)
uv run python3 -m bench.model_extension estimate --models <m> --tag YYYYMMDD
uv run python3 -m bench.model_extension all --models <m> --tag YYYYMMDD --max-usd 400
```

`bench/judge.py`'s `parse_scores` / `build_rubric_prompt` are pure and checkable with a
`python3 -c` one-liner.

## Architecture boundaries

- **`config.toml` is the single source of truth for models**: one `[[models]]` table each,
  `api` = `bedrock` | `openai` | `bedrock_mantle`, plus pricing. vLLM = `api = "openai"` +
  `base_url`; the dashboard's provider label is derived from `api` + `base_url`, not `api`
  alone. `enabled = false` keeps a model configured but out of runs (and out of frozen
  contracts — e.g. kimi-k3.1 must stay disabled so the 20261110 contract still verifies).
- **Scenario = directory + config table + its own prompt builder**, not a plugin registry.
  FinQA/TAT-QA/line-art each have their own module and their own `results/<scenario>/`
  and `docs/` output; never mix them into the translation result index.
- **Stages compose via the filesystem**: dataset → `data/*.jsonl` → `bench/run.py` →
  `results/<run>/translations.jsonl` → judge → `judgments.jsonl` → report →
  `docs/results/<run>.json`. Caches are append-only JSONL keyed by `(model, id)`; **only a
  success marks a key done**, so dedupe to the last row with `bench.run.dedupe_latest`
  before aggregating.
- **`translation_error` and `judge_error` stay separate**. A translation whose judge call
  failed still counts as successful (cost/tokens intact, `judge_failures` +1); a segment not
  yet judged is `not_yet_judged`, not a failure. A `{**translation, **judgment}` merge once
  zeroed real cost data.
- **Frozen contracts / immutability.** New models go through `bench/model_extension.py`
  (tag `YYYYMMDD[letter]`), which freezes `validation/extensions/<tag>/contract.json`
  (models, bases, datasets, prompts, judges, collection-code hashes) before any paid call.
  `haiku_/luna_/terra_/kimi_benchmark.py` and `integrated_report.py` are frozen historical
  extensions — keep for replay, never extend. Collections resume only never-attempted
  inputs; **recorded failures stay failures**. Use a new run ID/tag whenever frozen code,
  data, prompt or settings change. Never regenerate model answers or change a token cap to
  make a report pass.
- **Hashed files must stay byte-identical**: `bench/judge.py` (in every extension contract)
  and `bench/line_art.py` (its own sha256 is in each line-art contract). Changes go in
  `bench/rejudge.py` and `bench/line_art_pages.py` respectively.
- **Default translation judge set** is `astra62-fable52` (gpt-6.2-astra + claude-fable-5.2,
  effort `low`), graded by `bench/rejudge.py` over recorded translations. Each judge skips
  its own model (those two are single-judged). `prepare` is append-only; judge-free fields
  and all cost/throughput must equal the base report (publish asserts it).
  `rejudge.parse_judge_text` parses strictly first, then only the single trailing JSON
  object, flagging `<judge>_json_extracted`.
- **FinQA**: primary metric is program-execution accuracy over all selected questions
  (failures/missing count). Never show answer/program/evidence annotations to candidates;
  never silently accept a 100x percentage mismatch (audited FinQA converts only via the
  model's own declared unit). **TAT-QA**: invalid/missing/failed/truncated score zero in
  the full 200 denominator; `--models` runs a subset of the frozen roster, never edits it.
- **Kimi K3**: rejects temperature, implicitly caches; keep uncached input, cache-read and
  cache-write tokens separate (each priced). Observed empty/capped outputs stay in the
  population (`bench/kimi_observed.py`).
- **Mantle models** (`openai.gpt-*`, `xai.grok-*`, `google.gemma-4-31b`): path
  `/openai/v1/responses` (plain `/v1/responses` 400s), Responses API only, SigV4 service
  `bedrock-mantle`. They never appear in `list-foundation-models`/`list-inference-profiles`
  — verify via the model-card page and a live `call_mantle`.
- **Decoding parity**: `temperature=0` and one `MAX_OUTPUT_TOKENS` set explicitly
  everywhere (Converse silently uses model defaults otherwise). Verified exceptions are
  declared, not hidden: `MANTLE_NO_TEMPERATURE`, `BEDROCK_NO_TEMPERATURE`, or
  `omit_temperature = true` in config; reasoning disabled/pinned via
  `mantle_reasoning_effort` / `bedrock_reasoning_effort` / `enable_thinking`; effort `low`
  roster-wide for new reasoning models. All recorded in the manifest
  (`temperature_omitted`, effort fields).
- **Manifest allowlists**: `bench/run.py::write_manifest` and `bench/report.py::run_config_of`
  are explicit allowlists — any new perf/decoding-affecting field (e.g. `extra_vllm_args`)
  must be added to both.
- **Cost/throughput only at whole-model level**, never per-pair/track (`by_pair`/`by_track`
  carry quality only). Primary cost metric is `cost_per_segment_usd`, not
  `usd_per_mtok_out` (rewards verbosity). Wall-clock starts at earliest
  `timestamp - latency_s`.
- **Contamination guard**: synthetic references are written by claude-sonnet-4.5 (a
  candidate) — the judge sees a reference and chrF is computed only when
  `ref_source != "llm"` (FLORES). `by_track` keeps flores/synthetic separate.
- **Model/media-art pages (`docs/models/`)**: don't regenerate wholesale with
  `tools/model_pages.py` (it no longer reproduces published pages). Page-wide changes are
  scripted edits mirroring the tool's template, and the tool is updated in the same change.
  FinQA detail pages get shared nav via `bench/site_frame.py` (idempotent).
- **Line art (`bench/line_art.py`)**: one request per model×subject at 8,192 tokens; only
  transport errors marked retryable by `run.failure_details` are re-requested; truncated or
  rule-breaking SVGs are recorded violations, never repaired. Supplements for disabled
  models run as `<gen>-<suffix>` via `bench/line_art_extra.py` (in-memory enable only); the
  gallery merges them only after asserting identical prompt/checker/rules/judges. SVGs are
  shown via `<img>` only. `publish` also writes `docs/models/<model>/line-art/` and an
  idempotent home card.

## Banned patterns

- Security groups open to `0.0.0.0/0` or `::/0`, internet-facing load balancers, public
  IPs/EIPs on compute. Only public entry is CloudFront → internal LB via VPC origin.
- Creating a VPC (CDK `new ec2.Vpc`, `AWS::EC2::VPC`, `aws_vpc`, eksctl without existing
  `vpc.id`). Look up existing VPCs by Name tag; never hardcode VPC IDs in code.
- Cognito `selfSignUpEnabled: true` (must be explicitly `false`).
- Secrets, account IDs of the secondary profile, or personal emails in committed/published
  files. Static access keys instead of role/profile credentials.
- `kubectl` without an explicit `--context` in `deploy/serve.sh` (shared kubeconfig).
- Removing `$INSTANCE_TYPE` from the vLLM pod `nodeSelector` (GPU count alone lets
  Karpenter pick a too-small GPU), `--max-model-len=8192`, the cluster GPU taint
  toleration, or `enableServiceLinks: false` (Service `vllm` → `VLLM_PORT` collision crash).
- Installing a second NVIDIA device plugin (cluster already runs one, selected by label
  `nvidia.com/device-plugin.config=default`).
- Switching GPU sizing to g7e (cluster Karpenter v1.4.0 can't schedule it); retrying
  `gemma-4-31b` on vLLM (documented dead end; use `gemma-4-31b-bedrock`).
- Per-model vLLM flags as hardcoded YAML instead of `extra_vllm_args` in `config.toml`.
- Flat `sorted(ids)[:n]` in `bench/report.py::build_samples` (must round-robin `doc_type`).
- Removing `cache: "no-store"` from `docs/app.js` fetches (stale `index.json` bug).
- Bumping `synthetic_per_pair` without invalidating existing runs' `synthetic-*` rows
  (the generator overwrites content under stable ids).
- Hand-editing generated files (`AGENTS.md`, framed pages, rendered indices) instead of
  their source; building/caching under `/tmp`; piping build/test output to `tail`/`head`.
- Merging PRs from automation — humans merge.

## Review checklist

- Touched code → the matching selfcheck(s) above still pass; new cost/timing paths get a
  hand-computed assertion in that selfcheck, not a new test framework.
- Any change to a hashed file (`bench/judge.py`, `bench/line_art.py`, frozen extension
  modules) or to a frozen contract's inputs is a blocker unless it ships under a new
  tag/generation.
- New model in `config.toml`: `model_id` and prices verified live (inference profiles,
  `aws pricing get-products`, or the model card verbatim), temperature/effort behavior
  probed live and declared; `enabled = false` if unverifiable.
- Failures/caps/empty outputs are preserved and counted, never retried away or
  filtered out of the denominator.
- Cost/quality fields keep their scope (model-level cost; subset-safe quality).
- Published numbers in docs/PR text trace to a command or file, not a guess.
- Deploy changes stay inside the `llm-bench` namespace and `gpu-bench` NodePool on the
  shared cluster.

## Known non-issues (don't flag)

- gpt-6.2-astra / claude-fable-5.2 single-judged (judges skip their own model); two-judge
  pass/risk metrics empty for them.
- Kimi K3 / Amazon Ergo routed through a separate AWS profile for specific runs (recorded
  in notes files); default-account quota/access is 0.
- Line-art checker strips one outer code fence though the prompt forbids fences —
  disclosed, frozen; fixed only in a future generation. Same for the known unbounded-
  coordinate sampling cost in the frozen checker.
- `--enforce-eager` on `exaone-3.5-32b` (throughput not CUDA-graph-accelerated) is a
  recorded caveat. Latency across providers is directional only (concurrency differs).
- Small-sample limits: bootstrap CIs can overlap; scaling samples is a user $ decision.
- A silent vLLM pod at "Loading model from scratch..." for 10+ min is usually a cold HF
  download (check cache growth/CPU before calling it hung).
