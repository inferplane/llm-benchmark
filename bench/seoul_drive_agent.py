"""Seoul drive, agent edition: the same 3-minute video built inside coding agents.

The single-request generation (``bench.seoul_drive``) asks each model for one
complete HTML document in one response. This edition gives each model its own
vendor's agent harness instead — Claude Fable 5.2 in Claude Code, GPT-6.3
Astra and Kimi K3.1 in Codex — with equal conditions:

- the same task prompt (``scenarios/seoul_drive/prompt.txt`` plus the agent
  appendix ``agent_prompt.txt``), effort ``high`` and a 60-minute wall clock;
- the same tools: shell, file read/write/edit and image viewing;
  no web search, browser, image generation, sub-agents, plugins, skills, MCP
  or hooks (Codex features listed in ``CODEX_FEATURES_OFF`` are disabled);
- the same workspace: ``/work/seoul-drive`` (writable), the pinned Three.js
  runtime at ``/work/runtime`` and a frame-preview helper at ``/work/tools``
  (``tools/agent_preview.cjs``) that renders frames exactly as the recorder
  does; each run is a bubblewrap sandbox in which ``/home`` and ``/tmp`` are
  empty, so no run can read another model's output, this repository or the
  user's configuration (only the needed binaries are mounted read-only);
- the same recorder and settings as the single-request generation
  (``seoul_drive.record_one``).

Kimi K3.1 is not on bedrock-mantle, so Codex reaches it through a local
LiteLLM proxy (Responses API → Bedrock Converse) whose launcher and config
are hashed into the contract; the launcher fixes one LiteLLM mapping so
``reasoning_effort`` reaches Kimi as ``additionalModelRequestFields``
(verified in the proxy's request log).

Policy: one run per model. Whatever ``artwork.html`` holds when the agent
finishes or the clock runs out is the output — never edited, never re-run.
A missing or invalid file, or one that fails to record, is a recorded failure.
A generation (``seoul-drive-agent-YYYYMMDD``) freezes
``results/seoul-drive/<gen>/contract.json`` before any run; editing this
module, the prompt files, the preview helper, the recorder or the proxy files
invalidates it.

    uv run python3 -m bench.seoul_drive_agent freeze --generation seoul-drive-agent-20261215
    uv run python3 -m bench.seoul_drive_agent run --generation seoul-drive-agent-20261215
    uv run python3 -m bench.seoul_drive_agent record --generation seoul-drive-agent-20261215
    uv run python3 -m bench.seoul_drive_agent selfcheck
"""
import argparse
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from bench import run
from bench import seoul_drive as sd

ROOT = sd.ROOT
AGENT_PROMPT = ROOT / "scenarios" / "seoul_drive" / "agent_prompt.txt"
PREVIEW = ROOT / "tools" / "agent_preview.cjs"
NETLESS = ROOT / "tools" / "agent_netless.sh"
HOME = Path.home()
WORK_ROOT = Path(os.environ.get("SEOUL_AGENT_WORK", HOME / ".tmp" / "seoul-agent"))
PROXY_DIR = ROOT / "tools" / "seoul_drive_proxy"
KIMI_INSTRUCTIONS = PROXY_DIR / "kimi-codex-instructions.md"
PROXY_STATE = WORK_ROOT / "litellm"  # master.key, proxy.log, calls.jsonl (never committed)

EFFORT = "high"
WALL_CLOCK_S = 3600
CLAUDE_MAX_BUDGET_USD = 150  # safety stop only; the wall clock is the real limit
CODEX_VERSION = "0.177.4"
CLAUDE_VERSION = "2.1.347"
CODEX_BIN = HOME / f".codex/packages/standalone/releases/{CODEX_VERSION}-aarch64-unknown-linux-musl/bin/codex"
CLAUDE_BIN = HOME / f".local/share/claude/versions/{CLAUDE_VERSION}"
NODE_DIR = HOME / ".nvm/versions/node/v22.23.1"
PLAYWRIGHT_MODULE = HOME / "claude-code-usage-dashboard/dashboard/web/node_modules/playwright-core"
CHROMIUM = HOME / ".cache/ms-playwright/chromium_headless_shell-1255/chrome-headless-shell-linux-arm64/chrome-headless-shell"
CODEX_CATALOG = HOME / ".codex/model-catalog-guardian-gpt6.json"
AWS_CONFIG = HOME / ".aws/config"

CLAUDE_TOOLS = "Bash,Read,Write,Edit,Glob,Grep"
CODEX_FEATURES_OFF = (
    "apps", "browser_use", "browser_use_external", "browser_use_full_cdp_access", "browser_annotation_api",
    "computer_use", "image_generation", "in_app_browser", "plugins", "remote_plugin", "hooks",
    "goals", "tool_suggest", "realtime_conversation", "worktrees", "skill_mcp_dependency_install",
)
KIMI_CONTEXT_WINDOW = 868_928  # Bedrock max input for us.moonshotai.kimi-k3.1 (LiteLLM 1.113.4 catalog)

ROSTER = {
    "claude-fable-5.2": {"harness": "claude-code", "harness_version": CLAUDE_VERSION,
                         "harness_model": "us.anthropic.claude-fable-5-2", "aws_profile": "default",
                         "region": "us-west-2", "route": "Claude Code → Bedrock (InvokeModelWithResponseStream)"},
    "gpt-6.3-astra": {"harness": "codex", "harness_version": CODEX_VERSION,
                      "harness_model": "openai.gpt-6.3-astra", "aws_profile": "photo",
                      "region": "us-east-1", "route": "Codex amazon-bedrock provider → bedrock-mantle Responses API"},
    "kimi-k3.1": {"harness": "codex", "harness_version": CODEX_VERSION,
                  "harness_model": "kimi-k3.1", "aws_profile": "photo", "region": "us-west-2",
                  "route": "Codex → local LiteLLM 1.113.4 proxy (Responses) → Bedrock Converse us.moonshotai.kimi-k3.1"},
}
HARNESS_LABEL = {"claude-code": "Claude Code", "codex": "Codex CLI"}


def prompt_for(model, harness):
    base = sd.prompt_for(model)
    extra = AGENT_PROMPT.read_text(encoding="utf-8").replace("{harness}", f"{HARNESS_LABEL[harness]}") \
        .replace("{minutes}", str(WALL_CLOCK_S // 60))
    return base.rstrip("\n") + "\n" + extra


def models(cfg):
    by_name = {m["name"]: m for m in cfg["models"]}
    missing = set(ROSTER) - set(by_name)
    assert not missing, f"not in config.toml: {sorted(missing)}"
    return [by_name[n] for n in ROSTER]


def identity(cfg, generation):
    files = {"module": Path(__file__), "single_request_module": Path(sd.__file__), "prompt": sd.PROMPT,
             "agent_prompt": AGENT_PROMPT, "preview": PREVIEW, "netless": NETLESS, "recorder": sd.RECORDER,
             "runtime": sd.RUNTIME / "three-runtime.js",
             "proxy_launcher": PROXY_DIR / "run_proxy.py", "proxy_config": PROXY_DIR / "config.yaml",
             "proxy_start": PROXY_DIR / "start.sh", "proxy_usage_log": PROXY_DIR / "usage_log.py",
             "kimi_codex_instructions": KIMI_INSTRUCTIONS}
    return {
        "generation": generation, "kind": "agent-harness",
        "sha256": {k: sd.sha(p) for k, p in files.items()},
        "binaries_sha256": {"codex": sd.sha(CODEX_BIN), "claude": sd.sha(CLAUDE_BIN)},
        "recording": sd.RECORDING, "effort": EFFORT, "wall_clock_seconds": WALL_CLOCK_S,
        "claude_max_budget_usd": CLAUDE_MAX_BUDGET_USD,
        "tools": {"claude-code": {"requested": CLAUDE_TOOLS.split(","),
                                  "observed_in_pilot": ["Bash", "Edit", "Glob", "Grep", "Read", "Write"]},
                  "codex": {"config": "web_search disabled, sub-agents off ([agents] enabled=false), features off: "
                                      + ", ".join(CODEX_FEATURES_OFF),
                            "observed_in_pilot": {
                                "gpt-6.3-astra": ["exec_command", "write_stdin", "apply_patch", "view_image", "clock",
                                                  "code-mode exec/wait", "request_user_input", "MCP resource listing (no servers)"],
                                "kimi-k3.1": ["exec_command", "write_stdin", "apply_patch", "view_image",
                                              "request_user_input", "multi_tool_use.parallel"]}},
                  "preview": "node /work/tools/preview.cjs <t...>: a queue client; the renderer daemon runs in the "
                             "same bwrap sandbox outside the harness command sandbox (identical for every harness)",
                  "image_check": "pilot: all three read a random 4-digit number from a PNG with their image tool"},
        "sandbox": "bubblewrap: system dirs read-only, empty /home and /tmp, /work = workspace, cleared environment; "
                   "commands run without network: Codex by its workspace-write sandbox, Claude Code's Bash through "
                   "CLAUDE_CODE_SHELL_PREFIX=tools/agent_netless.sh (a fresh network namespace)",
        "models": {m["name"]: {**ROSTER[m["name"]], "model_id": m["model_id"],
                               "prompt_sha256": hashlib.sha256(prompt_for(m, ROSTER[m["name"]]["harness"]).encode()).hexdigest(),
                               "prices": {k: m.get(k) for k in ("price_in", "price_out", "price_cache_read", "price_cache_write")}}
                   for m in models(cfg)},
        "unavailable_models": sd.UNAVAILABLE,
        "attempt_policy": "one run per model; the artwork.html present when the agent ends or the wall clock "
                          "expires is recorded unchanged; invalid or unrecordable output stays a failure",
    }


def contract_path(generation):
    return sd.RECORDS / generation / "contract.json"


def freeze(generation):
    cfg = run.load_config()
    current = json.loads(json.dumps(identity(cfg, generation)))
    path = contract_path(generation)
    if path.exists():
        assert sd.read(path)["identity"] == current, "contract changed since freeze; use a new generation name"
        print(f"{generation}: contract unchanged")
        return current
    sd.write_json(path, {"frozen_at": sd.now(), "identity": current, "identity_sha256": sd.digest(current)})
    print(f"froze {generation}: {', '.join(current['models'])}")
    return current


# ── workspace and sandbox ───────────────────────────────────────────────────
def workspace(generation, name):
    return WORK_ROOT / "runs" / generation / name


def prepare(generation, name):
    ws = workspace(generation, name)
    assert not ws.exists(), f"{ws} exists: one run per model"
    (ws / "work" / "seoul-drive").mkdir(parents=True)
    (ws / "work" / "runtime").mkdir()
    (ws / "work" / "tools").mkdir()
    shutil.copy2(sd.RUNTIME / "three-runtime.js", ws / "work" / "runtime" / "three-runtime.js")
    shutil.copy2(PREVIEW, ws / "work" / "tools" / "preview.cjs")
    if generation.startswith("pilot-agent") and os.environ.get("SEOUL_AGENT_PILOT_IMAGE"):
        shutil.copy2(os.environ["SEOUL_AGENT_PILOT_IMAGE"], ws / "work" / "seoul-drive" / "mystery.png")
    (ws / "sys").mkdir()
    shutil.copy2(NETLESS, ws / "sys" / "netless.sh")
    home = ws / "home"
    (home / "bin").mkdir(parents=True)
    (home / ".aws").mkdir()
    (home / ".aws" / "config").touch()  # mount point for the read-only AWS config
    spec = ROSTER[name]
    if spec["harness"] == "codex":
        codex_home = home / ".codex"
        codex_home.mkdir()
        lines = [f'model = "{spec["harness_model"]}"', f'model_reasoning_effort = "{EFFORT}"',
                 'sandbox_mode = "workspace-write"', 'approval_policy = "never"', 'web_search = "disabled"',
                 "check_for_update_on_startup = false"]
        catalog = json.loads(CODEX_CATALOG.read_text())
        if name == "kimi-k3.1":
            catalog = {"models": [kimi_catalog_entry(catalog)]}
            lines += ['model_provider = "kimiproxy"']
        else:
            lines += ['model_provider = "amazon-bedrock"']
        (codex_home / "model-catalog.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=1))
        lines += ['model_catalog_json = "/home/agent/.codex/model-catalog.json"']
        lines += ["", "[features]"] + [f"{f} = false" for f in CODEX_FEATURES_OFF] + ["", "[agents]", "enabled = false"]
        if name == "kimi-k3.1":
            lines += ["", "[model_providers.kimiproxy]", 'name = "kimiproxy"', 'base_url = "http://127.0.0.1:4011/v1"',
                      'env_key = "KIMI_PROXY_KEY"', 'wire_api = "responses"', "supports_websockets = false"]
        else:
            lines += ["", "[model_providers.amazon-bedrock.aws]", f'region = "{spec["region"]}"', f'profile = "{spec["aws_profile"]}"']
        (codex_home / "config.toml").write_text("\n".join(lines) + "\n")
        (home / "bin" / "codex").symlink_to(CODEX_BIN)
    else:
        (home / ".claude").mkdir()
        (home / "bin" / "claude").symlink_to(CLAUDE_BIN)
    return ws


def kimi_catalog_entry(catalog):
    """Codex has no metadata for Kimi. Use the catalog's entry without code_mode (gpt-6-luna) for the
    tool settings, Kimi's limits (apply_patch stays freeform; LiteLLM forwards it and Kimi used it
    in the pilot) and Codex's own model-neutral fallback instructions (captured from a
    pilot rollout, ``kimi-codex-instructions.md``) instead of luna's "You are Codex, based on GPT-6"."""
    base = next(m for m in catalog["models"] if m["slug"] == "openai.gpt-6-luna")
    entry = json.loads(json.dumps(base))
    entry.update({"slug": "kimi-k3.1", "display_name": "Kimi K3.1", "description": "Kimi K3.1 on Amazon Bedrock (via local proxy)",
                  "context_window": KIMI_CONTEXT_WINDOW, "max_context_window": KIMI_CONTEXT_WINDOW,
                  "supports_search_tool": False, "experimental_supported_tools": [],
                  "service_tiers": [], "additional_speed_tiers": [], "input_modalities": ["text", "image"],
                  "base_instructions": KIMI_INSTRUCTIONS.read_text(encoding="utf-8")})
    entry.pop("auto_review_model_override", None)
    return entry


def sandbox(ws, spec, argv):
    ro = [NODE_DIR, PLAYWRIGHT_MODULE, CHROMIUM.parent.parent, CODEX_BIN.parent, CLAUDE_BIN]
    # New root is an empty tmpfs; only system directories are mounted (read-only).
    cmd = ["bwrap", "--ro-bind", "/usr", "/usr", "--ro-bind", "/etc", "/etc", "--ro-bind", "/opt", "/opt",
           "--ro-bind", "/var", "/var", "--ro-bind", "/sys", "/sys",
           "--symlink", "usr/bin", "/bin", "--symlink", "usr/sbin", "/sbin",
           "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
           "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--tmpfs", "/dev/shm", "--tmpfs", "/home",
           "--tmpfs", "/run", "--ro-bind", "/run/systemd/resolve", "/run/systemd/resolve"]
    for p in ro:
        cmd += ["--ro-bind", str(p), str(p)]
    cmd += ["--bind", str(ws / "work"), "/work",
            "--ro-bind", str(ws / "work" / "runtime"), "/work/runtime",
            "--ro-bind", str(ws / "work" / "tools"), "/work/tools",
            "--bind", str(ws / "home"), "/home/agent",
            "--ro-bind", str(ws / "sys"), "/agent-sys",
            "--ro-bind", str(AWS_CONFIG), "/home/agent/.aws/config",
            "--unshare-pid", "--unshare-ipc", "--die-with-parent", "--chdir", "/work/seoul-drive", "--clearenv"]
    env = {"HOME": "/home/agent", "USER": "agent", "LANG": "C.UTF-8", "TERM": "dumb", "TMPDIR": "/tmp",
           "PATH": f"/home/agent/bin:{NODE_DIR}/bin:/usr/local/bin:/usr/bin:/bin",
           "AWS_CONFIG_FILE": "/home/agent/.aws/config", "AWS_SHARED_CREDENTIALS_FILE": "/dev/null",
           "AWS_PROFILE": spec["aws_profile"], "AWS_REGION": spec["region"], "AWS_DEFAULT_REGION": spec["region"],
           "PLAYWRIGHT_MODULE": str(PLAYWRIGHT_MODULE), "CHROMIUM_PATH": str(CHROMIUM)}
    if spec["harness"] == "codex":
        env["CODEX_HOME"] = "/home/agent/.codex"
        if spec["harness_model"] == "kimi-k3.1":
            env["KIMI_PROXY_KEY"] = (PROXY_STATE / "master.key").read_text().strip()
    else:
        env.update({"CLAUDE_CONFIG_DIR": "/home/agent/.claude", "CLAUDE_CODE_USE_BEDROCK": "1",
                    "DISABLE_AUTOUPDATER": "1",
                    "CLAUDE_CODE_SHELL_PREFIX": "/agent-sys/netless.sh", "DISABLE_TELEMETRY": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"})
    for k, v in env.items():
        cmd += ["--setenv", k, v]
    # The preview renderer runs beside the harness, outside the harness's own command sandbox
    # (Codex's seccomp filter forbids syscalls Chromium needs); preview.cjs clients queue files.
    boot = 'node /work/tools/preview.cjs --serve > /home/agent/preview-daemon.log 2>&1 & exec "$@"'
    return cmd + ["--", "/bin/bash", "-c", boot, "agent"] + argv


def harness_argv(name, prompt):
    spec = ROSTER[name]
    if spec["harness"] == "codex":
        return ["codex", "exec", "--json", "--skip-git-repo-check", "-C", "/work/seoul-drive", "-s", "workspace-write",
                "-o", "/home/agent/last-message.txt", prompt]
    # Not --bare: bare mode reduces the tools to Bash/Read/Edit. The empty CLAUDE_CONFIG_DIR already
    # means no CLAUDE.md, hooks, plugins, skills or MCP servers.
    return ["claude", "-p", "--strict-mcp-config", "--model", spec["harness_model"], "--effort", EFFORT, "--tools", CLAUDE_TOOLS,
            "--permission-mode", "bypassPermissions", "--max-budget-usd", str(CLAUDE_MAX_BUDGET_USD),
            "--output-format", "stream-json", "--verbose", prompt]


# ── usage accounting ────────────────────────────────────────────────────────
def usage_claude(events):
    result = next((e for e in reversed(events) if e.get("type") == "result"), None)
    if result and result.get("modelUsage"):
        u = next(iter(result["modelUsage"].values()))
        return {"tokens_in": u["inputTokens"], "tokens_out": u["outputTokens"], "cache_read_tokens": u["cacheReadInputTokens"],
                "cache_write_tokens": u["cacheCreationInputTokens"], "source": "claude result.modelUsage",
                "turns": result.get("num_turns")}
    seen = {}
    for e in events:  # killed before the result event: sum the last usage of each assistant message
        if e.get("type") == "assistant" and e.get("message", {}).get("usage"):
            seen[e["message"]["id"]] = e["message"]["usage"]
    return {"tokens_in": sum(u.get("input_tokens", 0) for u in seen.values()),
            "tokens_out": sum(u.get("output_tokens", 0) for u in seen.values()),
            "cache_read_tokens": sum(u.get("cache_read_input_tokens", 0) for u in seen.values()),
            "cache_write_tokens": sum(u.get("cache_creation_input_tokens", 0) for u in seen.values()),
            "source": "sum of assistant message usage (no result event)", "turns": len(seen)}


def usage_codex(ws):
    last = None
    for f in sorted((ws / "home" / ".codex" / "sessions").rglob("*.jsonl")):
        for line in f.read_text().splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            info = (e.get("payload") or {}).get("info") if (e.get("payload") or {}).get("type") == "token_count" else None
            if info and info.get("total_token_usage"):
                last = info["total_token_usage"]
    if not last:
        return {"tokens_in": None, "source": "no token_count event"}
    cached, written = last.get("cached_input_tokens", 0), last.get("cache_write_input_tokens", 0)
    return {"tokens_in": last["input_tokens"] - cached - written, "tokens_out": last["output_tokens"], "cache_read_tokens": cached,
            "cache_write_tokens": written, "reasoning_tokens": last.get("reasoning_output_tokens"),
            "source": "codex rollout total_token_usage (input includes cache read/write; split here)"}


def usage_proxy(started_unix, ended_unix):
    """Kimi's billed usage from the proxy's per-call log: every Converse call in the run window,
    including streams the client discarded (e.g. a degenerate response cut by a Bedrock error)."""
    calls = []
    path = PROXY_STATE / "calls.jsonl"
    for line in (path.read_text().splitlines() if path.exists() else []):
        row = json.loads(line)
        if started_unix <= row["logged_at"] <= ended_unix + 60:
            calls.append(row)
    def get(row, *keys):
        value = row.get("usage") or {}
        for k in keys:
            value = (value or {}).get(k)
        return value or 0
    read = sum(get(r, "cache_read_input_tokens") or get(r, "prompt_tokens_details", "cached_tokens") for r in calls)
    write = sum(get(r, "cache_creation_input_tokens") or get(r, "prompt_tokens_details", "cache_write_tokens") for r in calls)
    prompt = sum(r.get("prompt_tokens") or 0 for r in calls)
    return {"tokens_in": max(prompt - read - write, 0), "tokens_out": sum(r.get("completion_tokens") or 0 for r in calls),
            "cache_read_tokens": read, "cache_write_tokens": write,
            "reasoning_tokens": sum(get(r, "completion_tokens_details", "reasoning_tokens") for r in calls),
            "proxy_calls": len(calls), "proxy_failures": sum(r["status"] != "success" for r in calls),
            "proxy_reasoning_efforts": sorted({str(r.get("reasoning_effort")) for r in calls}),
            "source": "proxy per-call usage log (prompt_tokens includes cache read/write; split here)"}


# ── run ─────────────────────────────────────────────────────────────────────
def run_one(generation, name, contract):
    folder = sd.model_dir(generation, name)
    if (folder / "record.json").exists():
        print(f"{name}: already run")
        return
    cfg = run.load_config()
    model = next(m for m in models(cfg) if m["name"] == name)
    spec = ROSTER[name]
    prompt = prompt_for(model, spec["harness"])
    if generation.startswith("pilot-agent") and os.environ.get("SEOUL_AGENT_PILOT_PROMPT"):
        prompt = os.environ["SEOUL_AGENT_PILOT_PROMPT"]  # sandbox/harness smoke test only, never published
    else:
        assert hashlib.sha256(prompt.encode()).hexdigest() == contract["models"][name]["prompt_sha256"]
    ws = prepare(generation, name)
    log = ws / "events.jsonl"
    started, t0, started_unix = sd.now(), time.monotonic(), time.time()
    with open(log, "w") as out, open(ws / "stderr.log", "w") as err:
        proc = subprocess.Popen(sandbox(ws, spec, harness_argv(name, prompt)), stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                start_new_session=True)
        timed_out = False
        try:
            proc.wait(timeout=WALL_CLOCK_S)
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(proc.pid, 15)
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, 9)
                proc.wait()
    elapsed = time.monotonic() - t0
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "prompt.txt").write_text(prompt, encoding="utf-8")
    events = [json.loads(l) for l in log.read_text().splitlines() if l.startswith("{")]
    if spec["harness"] == "claude-code":
        usage = usage_claude(events)
    elif name == "kimi-k3.1":
        usage = {**usage_proxy(started_unix, time.time()), "codex_reported": usage_codex(ws)}
    else:
        usage = usage_codex(ws)
    art = ws / "work" / "seoul-drive" / "artwork.html"
    html_status = "missing"
    if art.exists():
        text = art.read_text(encoding="utf-8", errors="replace")
        try:
            sd.extract_html(text)
            html_status = "ok"
            shutil.copy2(art, folder / "artwork.html")
        except ValueError as error:
            html_status = str(error)
            shutil.copy2(art, folder / "artwork.invalid.html")
    with gzip.open(folder / "transcript.jsonl.gz", "wt") as z:
        z.write(log.read_text())
    if spec["harness"] == "codex":
        with gzip.open(folder / "codex-rollout.jsonl.gz", "wt") as z:
            for f in sorted((ws / "home" / ".codex" / "sessions").rglob("*.jsonl")):
                z.write(f.read_text())
    final = ws / "home" / "last-message.txt"
    summary = final.read_text() if final.exists() else next(
        (e.get("result") for e in reversed(events) if e.get("type") == "result"), None)
    record = {"model": name, "harness": spec["harness"], "harness_version": spec["harness_version"],
              "route": spec["route"], "requested_at": started, "generated_at": sd.now(),
              "wall_clock_seconds": round(elapsed, 1), "timed_out": timed_out, "exit_code": proc.returncode,
              "status": "ok" if html_status == "ok" else "failed", "html": html_status,
              "artwork_sha256": sd.sha(folder / "artwork.html") if html_status == "ok" else None,
              "artwork_bytes": (folder / "artwork.html").stat().st_size if html_status == "ok" else None,
              "final_message": (summary or "")[:4000], **usage,
              "workspace_files": sorted(str(p.relative_to(ws / "work" / "seoul-drive"))
                                        for p in (ws / "work" / "seoul-drive").rglob("*")
                                        if p.is_file() and ".preview-queue" not in p.parts)[:200]}
    record["cost_usd"] = round(sd.cost_of(record, contract["models"][name]["prices"]), 4)
    sd.write_json(folder / "record.json", record)
    print(f"{name}: {record['status']} ({html_status}) in {elapsed / 60:.1f} min, ${record['cost_usd']}", flush=True)


def proxy_up():
    import urllib.request
    try:
        urllib.request.urlopen("http://127.0.0.1:4011/health/liveliness", timeout=5)
        return True
    except Exception:
        return False


def run_all(generation, names=None):
    contract = freeze(generation)
    todo = [n for n in contract["models"] if not names or n in names]
    if "kimi-k3.1" in todo:
        assert proxy_up(), f"start the Kimi proxy first: {PROXY_DIR / 'start.sh'} {PROXY_STATE}"
    threads = [threading.Thread(target=run_one, args=(generation, n, contract)) for n in todo]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


def record(generation, names=None):
    contract = freeze(generation)
    for name in contract["models"]:
        if not names or name in names:
            sd.record_one(generation, name)


# ── selfcheck ───────────────────────────────────────────────────────────────
def selfcheck():
    init = re.compile(r"const INIT = `(.*?)`;", re.S)
    assert init.search(PREVIEW.read_text())[1] == init.search(sd.RECORDER.read_text())[1], "preview INIT differs from recorder"
    cfg = run.load_config()
    for m in models(cfg):
        p = prompt_for(m, ROSTER[m["name"]]["harness"])
        assert m["name"] in p and "/work/seoul-drive/artwork.html" in p and "{" not in p.split("에이전트 작업 환경")[1]
    assert prompt_for(models(cfg)[0], "claude-code").startswith(sd.prompt_for(models(cfg)[0]).rstrip("\n"))
    cmd = sandbox(Path("/x"), ROSTER["gpt-6.3-astra"], ["true"])
    assert "--clearenv" in cmd and cmd[cmd.index("--tmpfs") + 1] == "/tmp" and "/home" in cmd
    assert usage_claude([{"type": "assistant", "message": {"id": "a", "usage": {"input_tokens": 3, "output_tokens": 5}}},
                         {"type": "assistant", "message": {"id": "a", "usage": {"input_tokens": 3, "output_tokens": 7}}}])["tokens_out"] == 7
    for p in (CODEX_BIN, CLAUDE_BIN, NODE_DIR, PLAYWRIGHT_MODULE, CHROMIUM, CODEX_CATALOG, AWS_CONFIG):
        assert Path(p).exists(), p
    print("seoul_drive_agent selfcheck ok")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("freeze", "run", "record", "selfcheck"))
    parser.add_argument("--generation")
    parser.add_argument("--models", help="comma-separated subset of the frozen roster")
    args = parser.parse_args()
    names = set(args.models.split(",")) if args.models else None
    if args.command == "selfcheck":
        return selfcheck()
    assert args.generation and re.fullmatch(r"(seoul-drive-agent|pilot-agent)-[a-z0-9-]+", args.generation), \
        "--generation seoul-drive-agent-YYYYMMDD"
    if args.command == "freeze":
        freeze(args.generation)
    elif args.command == "run":
        run_all(args.generation, names)
    else:
        record(args.generation, names)


if __name__ == "__main__":
    main()
