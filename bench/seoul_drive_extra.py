"""Supplementary Seoul drive generations for models added after the parent runs.

``bench/seoul_drive.py`` and ``bench/seoul_drive_agent.py`` hash themselves into
every frozen contract, so their ``ROSTER`` cannot grow. This wrapper runs both
modules unchanged with the roster replaced in memory, under a supplement
generation ``<parent>-<suffix>`` with its own contract, after asserting that
everything except the roster equals the parent's contract (``SHARED``).
``bench.seoul_drive_pages`` merges supplements into the parent's pages under the
same assertion.

Two agent-edition differences are recorded in the supplement's contract and
shown on the page: Claude Code's safety stop (``--max-budget-usd``, $150 per run
in the parent) is lower, and ``harness_env`` declares the models' capabilities.
The pinned Claude Code 2.1.347 predates Claude 5.6 and silently drops
``--effort`` for models it does not recognize (captured 2026-12-22: no
output_config, a fixed thinking budget and a 32,000-token cap); with these
variables the same binary sends the fields it sends for Fable 5.2 (effort high,
adaptive thinking, 128,000).

One run and one recording per model: ``record`` refuses a model that already
has a ``recording.json``, successful or not.

    uv run python3 -m bench.seoul_drive_extra preflight --generation seoul-drive-20261215-c56
    uv run python3 -m bench.seoul_drive_extra generate --generation seoul-drive-20261215-c56 --max-usd 5
    uv run python3 -m bench.seoul_drive_extra record --generation seoul-drive-20261215-c56 --models claude-opus-5.6
    uv run python3 -m bench.seoul_drive_extra generate --generation seoul-drive-agent-20261215-c56   # agent run
    uv run python3 -m bench.seoul_drive_extra selfcheck
"""
import argparse
import asyncio
import json
import re

from bench import run
from bench import seoul_drive as sd
from bench import seoul_drive_agent as sda

# suffix → models. All run on the default account; Claude models use Claude Code, like Fable 5.2.
SUPPLEMENTS = {"c56": {"models": ("claude-opus-5.6", "claude-sonnet-5.6"), "claude_max_budget_usd": 18}}
CAPABILITIES = "effort,max_effort,xhigh_effort,adaptive_thinking,thinking,interleaved_thinking"
SHARED = {
    "single": ("prompt_sha256", "module_sha256", "recorder_sha256", "runtime_sha256", "recording", "attempt_policy"),
    "agent": ("kind", "sha256", "binaries_sha256", "recording", "effort", "wall_clock_seconds", "tools", "sandbox", "attempt_policy"),
}
SHARED_SETTINGS = {"single": ("reasoning_effort", "max_output_tokens", "stream"), "agent": ()}


def parse(generation):
    """'seoul-drive-agent-20261215-c56' → ('agent', 'seoul-drive-agent-20261215', 'c56')."""
    match = re.fullmatch(r"(seoul-drive(-agent)?-\d{8})-([a-z0-9]+)", generation)
    assert match and match[3] in SUPPLEMENTS, f"--generation <parent>-<{'|'.join(SUPPLEMENTS)}>"
    return ("agent" if match[2] else "single"), match[1], match[3]


def assert_shared(kind, parent, other, label=""):
    """Everything but the roster (and the disclosed safety stop) must equal the parent's contract."""
    for key in SHARED[kind]:
        assert other[key] == parent[key], f"{label}: {key} differs from the parent generation"
    settings = {tuple(m[k] for k in SHARED_SETTINGS[kind]) for i in (parent, other) for m in i["models"].values()}
    assert len(settings) == 1, f"{label}: request settings differ from the parent generation: {settings}"
    assert not set(parent["models"]) & set(other["models"]), f"{label}: a model is in both generations"


def harness_env(name, model_id):
    """Declare to the pinned Claude Code what a model it does not know supports."""
    tier = name.split("-")[1].upper()  # claude-opus-5.6 → OPUS
    return {f"ANTHROPIC_DEFAULT_{tier}_MODEL": model_id,
            f"ANTHROPIC_DEFAULT_{tier}_MODEL_SUPPORTED_CAPABILITIES": CAPABILITIES,
            "CLAUDE_CODE_MAX_OUTPUT_TOKENS": "128000"}


def use_supplement(suffix):
    """Replace the frozen modules' rosters in memory only."""
    spec = SUPPLEMENTS[suffix]
    by_name = {m["name"]: m for m in run.load_config()["models"]}
    sd.ROSTER = {name: None for name in spec["models"]}
    fable = sda.ROSTER["claude-fable-5.2"]
    sda.ROSTER = {name: {**fable, "harness_model": by_name[name]["model_id"]} for name in spec["models"]}
    sda.CLAUDE_MAX_BUDGET_USD = spec["claude_max_budget_usd"]
    env = {name: harness_env(name, by_name[name]["model_id"]) for name in spec["models"]}
    by_id = {by_name[name]["model_id"]: env[name] for name in spec["models"]}
    identity, sandbox = sda.identity, sda.sandbox

    def identity_with_env(cfg, generation):
        return {**identity(cfg, generation), "harness_env": env}

    def sandbox_with_env(ws, spec, argv):
        cmd = sandbox(ws, spec, argv)
        extra = [x for k, v in by_id[spec["harness_model"]].items() for x in ("--setenv", k, v)]
        at = cmd.index("--")
        return cmd[:at] + extra + cmd[at:]

    sda.identity, sda.sandbox = identity_with_env, sandbox_with_env


def check_against_parent(kind, parent, generation):
    cfg = run.load_config()
    run.register_temperature_omissions(cfg)
    current = json.loads(json.dumps((sda if kind == "agent" else sd).identity(cfg, generation)))
    assert_shared(kind, sd.read(sd.contract_path(parent))["identity"], current, generation)


def preflight(generation):
    """One tiny paid request per model in the exact request shape (stream, effort, cap)."""
    import boto3
    path = sd.RECORDS / generation / "preflight.json"
    assert not path.exists(), f"{path} exists"
    cfg = run.load_config()
    run.register_temperature_omissions(cfg)
    rows = []
    for model in sd.roster(cfg):
        client = boto3.Session().client("bedrock-runtime", region_name=cfg["aws"]["region"])
        result = sd._bedrock_stream(client, model, "Reply with the single word OK.")
        rows.append({"model": model["name"], "model_id": model["model_id"], **result, "cost_usd": sd.cost_of(result, model)})
        print(rows[-1])
    sd.write_json(path, {"checked_at": sd.now(), "request": "converse_stream, same fields as the generation", "models": rows})


def record(kind, parent, generation, names):
    """Record from the saved contract, checking only the files recording uses: the pinned agent
    binaries may be gone by then (Claude Code's updater deletes old versions)."""
    contract = sd.read(sd.contract_path(generation))["identity"]
    assert_shared(kind, sd.read(sd.contract_path(parent))["identity"], contract, generation)
    frozen = (contract["sha256"] if kind == "agent" else
              {"single_request_module": contract["module_sha256"], "recorder": contract["recorder_sha256"], "runtime": contract["runtime_sha256"]})
    for key, path in (("single_request_module", sd.__file__), ("recorder", sd.RECORDER), ("runtime", sd.RUNTIME / "three-runtime.js")):
        assert sd.sha(path) == frozen[key], f"{key} changed since freeze"
    assert contract["recording"] == json.loads(json.dumps(sd.RECORDING)), "recording settings changed since freeze"
    for name in contract["models"]:
        if names and name not in names:
            continue
        done = sd.model_dir(generation, name) / "recording.json"
        if done.exists():
            print(f"{name}: already recorded once (ok={sd.read(done)['ok']}); not recording again")
            continue
        artwork, run_record = sd.model_dir(generation, name) / "artwork.html", sd.read(sd.model_dir(generation, name) / "record.json")
        assert not artwork.exists() or run_record.get("artwork_sha256") in (None, sd.sha(artwork)), f"{name}: artwork changed since the run"
        sd.record_one(generation, name)


def selfcheck():
    assert parse("seoul-drive-20261215-c56") == ("single", "seoul-drive-20261215", "c56")
    assert parse("seoul-drive-agent-20261215-c56") == ("agent", "seoul-drive-agent-20261215", "c56")
    for bad in ("seoul-drive-20261215", "seoul-drive-20261215-nope"):
        try:
            parse(bad)
        except AssertionError:
            continue
        raise AssertionError(f"accepted {bad}")
    parent = {**{k: 1 for k in SHARED["single"]}, "models": {"a": {"reasoning_effort": "high", "max_output_tokens": 1, "stream": True}}}
    good = {**parent, "models": {"b": parent["models"]["a"]}}
    assert_shared("single", parent, good)
    for bad in ({**good, "recording": 2}, parent, {**good, "models": {"b": {**parent["models"]["a"], "max_output_tokens": 2}}}):
        try:
            assert_shared("single", parent, bad)
        except AssertionError:
            continue
        raise AssertionError("accepted a supplement that differs from its parent")
    for suffix in SUPPLEMENTS:
        for parent_gen in ("seoul-drive-20261215", "seoul-drive-agent-20261215"):
            generation = f"{parent_gen}-{suffix}"
            if sd.contract_path(generation).exists():
                assert_shared(parse(generation)[0], sd.read(sd.contract_path(parent_gen))["identity"],
                              sd.read(sd.contract_path(generation))["identity"], generation)
    print("seoul_drive_extra selfcheck ok")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("preflight", "freeze", "generate", "record", "selfcheck"))
    parser.add_argument("--generation")
    parser.add_argument("--models", help="comma-separated subset of the supplement")
    parser.add_argument("--max-usd", type=float, default=5.0, help="single-request generation only")
    args = parser.parse_args()
    if args.command == "selfcheck":
        return selfcheck()
    kind, parent, suffix = parse(args.generation or "")
    names = set(args.models.split(",")) if args.models else None
    if args.command == "record":
        return record(kind, parent, args.generation, names)
    use_supplement(suffix)
    check_against_parent(kind, parent, args.generation)
    if args.command == "preflight":
        preflight(args.generation)
    elif args.command == "freeze":
        (sda if kind == "agent" else sd).freeze(args.generation)
    elif kind == "agent":
        sda.run_all(args.generation, names)
    else:
        asyncio.run(sd.generate(args.generation, args.max_usd, names))


if __name__ == "__main__":
    main()
