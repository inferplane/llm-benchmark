"""Seoul drive: a 3-minute model-written video, Gwanghwamun → Lotte World Tower.

Hand-run media-art task (like ``bench.line_art``), outside ``model_extension``.
Each model receives one request for one complete HTML document that renders a
180-second Cybercab drive through Seoul with Three.js/WebGL and exposes the
time contract ``window.renderFrame(t)``. The recorder
(``tools/record_frames.cjs``) replaces the page's clock, calls
``renderFrame(i/30)`` for every frame, screenshots it and encodes H.264; the
180 s are split into chunks rendered by separate browsers and concatenated.

A generation (``seoul-drive-YYYYMMDD``) freezes ``results/seoul-drive/<gen>/
contract.json`` — prompt, roster settings and account routes, prices,
recording settings and the sha256 of this module, the recorder and the
runtime — before any paid call. **Editing this module invalidates every frozen
generation**; page changes belong in a separate publisher.

Policy: one attempt per model; only transport errors that
``run.failure_details`` marks retryable are requested again. A response that
is not a complete HTML document, is truncated, breaks the time contract or
fails to record is a recorded failure, never repaired or regenerated. The
published HTML and video are the model's first response unchanged.

    uv run python3 -m bench.seoul_drive freeze --generation seoul-drive-20261215
    uv run python3 -m bench.seoul_drive generate --generation seoul-drive-20261215 --max-usd 40
    uv run python3 -m bench.seoul_drive record --generation seoul-drive-20261215
    uv run python3 -m bench.seoul_drive selfcheck
"""
import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from bench import run

ROOT = Path(__file__).resolve().parent.parent
RECORDS = ROOT / "results" / "seoul-drive"
PROMPT = ROOT / "scenarios" / "seoul_drive" / "prompt.txt"
RECORDER = ROOT / "tools" / "record_frames.cjs"
RUNTIME = ROOT / "docs" / "lotte-tower" / "runtime"
RUNTIME_SRC = "../runtime/three-runtime.js"
PAGE = "seoul-drive/artwork.html"

MAX_OUTPUT_TOKENS = 65_536
REASONING_EFFORT = "high"
REQUEST_TIMEOUT_S = 3600
RECORDING = {"seconds": 180, "fps": 30, "width": 1280, "height": 720, "chunks": 6, "crf": 26,
             "frame_timeout_ms": 20_000, "renderer": "headless Chromium, SwiftShader WebGL (no GPU)"}

# The best-performing model of each company the user named. The account route
# is part of the contract: GPT-6.3 Astra and Kimi K3.1 have quota only on the
# `photo` profile; Claude Fable 5.2 runs on the default account.
ROSTER = {"gpt-6.3-astra": "photo", "claude-fable-5.2": None, "kimi-k3.1": "photo"}
UNAVAILABLE = {
    "glm-5.4": {
        "model_id": "zai.glm-5.4 (us./global. inference profiles)",
        "checked_at": "2026-12-14T23:20:00+00:00",
        "default_account": "Converse: 'The provided model identifier is invalid' (not listed in us-west-2/us-east-1); "
                           "GLM 5.4 CRIS/global TPM quota 0",
        "photo_profile": "listed, GetFoundationModelAvailability AVAILABLE/AUTHORIZED, 1M TPM quota, but every Converse "
                         "call returns AccessDeniedException 'zai.glm-5.4 is not available for this account ... contact "
                         "AWS Sales' (GLM 5.3 returns the same; GLM 5 works), an account-level gate",
    },
}


def now():
    return datetime.now(timezone.utc).isoformat()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def prompt_for(model):
    return PROMPT.read_text(encoding="utf-8").replace("{name}", model["name"]).replace("{model_id}", model["model_id"])


def roster(cfg):
    by_name = {m["name"]: m for m in cfg["models"]}
    missing = set(ROSTER) - set(by_name)
    assert not missing, f"not in config.toml: {sorted(missing)}"
    models = [by_name[n] for n in ROSTER]
    for m in models:
        assert m["api"] in ("bedrock", "bedrock_mantle") and not m.get("base_url"), m["name"]
    return models


def contract_path(generation):
    return RECORDS / generation / "contract.json"


def identity(cfg, generation):
    temperature_free = run.MANTLE_NO_TEMPERATURE | run.BEDROCK_NO_TEMPERATURE
    return {
        "generation": generation, "prompt_sha256": sha(PROMPT), "module_sha256": sha(__file__),
        "recorder_sha256": sha(RECORDER), "runtime_sha256": sha(RUNTIME / "three-runtime.js"),
        "recording": RECORDING,
        "models": {m["name"]: {"api": m["api"], "model_id": m["model_id"],
                               "region": m.get("mantle_region", "us-east-1") if m["api"] == "bedrock_mantle" else cfg["aws"]["region"],
                               "aws_profile": ROSTER[m["name"]] or "default",
                               "reasoning_effort": REASONING_EFFORT, "max_output_tokens": MAX_OUTPUT_TOKENS,
                               "temperature": None if m["model_id"] in temperature_free else 0, "stream": True,
                               "prices": {k: m.get(k) for k in ("price_in", "price_out", "price_cache_read", "price_cache_write")}}
                   for m in roster(cfg)},
        "unavailable_models": UNAVAILABLE,
        "attempt_policy": "one attempt per model; only transport errors marked retryable are requested again; "
                          "non-HTML, truncated, contract-breaking or unrecordable responses stay failures",
    }


def freeze(generation):
    cfg = run.load_config()
    run.register_temperature_omissions(cfg)
    current = json.loads(json.dumps(identity(cfg, generation)))
    path = contract_path(generation)
    if path.exists():
        assert read(path)["identity"] == current, "contract changed since freeze; use a new generation name"
        print(f"{generation}: contract unchanged")
        return current
    write_json(path, {"frozen_at": now(), "identity": current, "identity_sha256": digest(current)})
    print(f"froze {generation}: {', '.join(current['models'])}")
    return current


def cost_of(record, prices):
    if record.get("tokens_in") is None:
        return 0.0
    return ((record.get("tokens_in") or 0) * (prices.get("price_in") or 0)
            + (record.get("tokens_out") or 0) * (prices.get("price_out") or 0)
            + (record.get("cache_read_tokens") or 0) * (prices.get("price_cache_read") or prices.get("price_in") or 0)
            + (record.get("cache_write_tokens") or 0) * (prices.get("price_cache_write") or prices.get("price_in") or 0)) / 1e6


def model_dir(generation, name):
    return RECORDS / generation / "models" / name


def extract_html(text):
    """The model's complete document, byte-for-byte; only response framing is removed."""
    start = re.search(r"<!doctype\s+html\b|<html\b", text, re.I)
    end = list(re.finditer(r"</html\s*>", text, re.I))
    if not start or not end or end[-1].end() <= start.start():
        raise ValueError("response is not a complete HTML document")
    code = text[start.start():end[-1].end()]
    if not re.search(r"<body\b", code, re.I):
        raise ValueError("HTML document has no body")
    for tag in re.findall(r"<(?:script|iframe)\b[^>]*>", code, re.I):
        source = re.search(r"\bsrc\s*=\s*[\"']([^\"']+)[\"']", tag, re.I)
        if source and source[1] != RUNTIME_SRC:
            raise ValueError(f"external executable source not permitted: {source[1][:120]}")
    if not re.search(r"renderFrame", code):
        raise ValueError("time contract missing: window.renderFrame is never defined")
    return code


# ── requests ────────────────────────────────────────────────────────────────
def _bedrock_stream(client, model, prompt):
    """Converse stream (long generations exceed a single read timeout)."""
    fields = ({"output_config": {"effort": REASONING_EFFORT}} if model["model_id"].startswith(("us.anthropic.", "global.anthropic."))
              else {"reasoning": {"effort": REASONING_EFFORT}} if model["model_id"] in run.BEDROCK_REASONING_OBJECT
              else {"reasoning_effort": REASONING_EFFORT})
    inference = {"maxTokens": MAX_OUTPUT_TOKENS}
    if model["model_id"] not in run.BEDROCK_NO_TEMPERATURE:
        inference["temperature"] = 0
    started = datetime.now(timezone.utc)
    response = client.converse_stream(modelId=model["model_id"], inferenceConfig=inference,
                                      messages=[{"role": "user", "content": [{"text": prompt}]}],
                                      additionalModelRequestFields=fields)
    text, usage, stop = [], {}, None
    for event in response["stream"]:
        if "contentBlockDelta" in event:
            delta = event["contentBlockDelta"]["delta"]
            if "text" in delta:
                text.append(delta["text"])
        elif "messageStop" in event:
            stop = event["messageStop"].get("stopReason")
        elif "metadata" in event:
            usage = event["metadata"].get("usage", {})
        else:
            for key in ("internalServerException", "modelStreamErrorException", "throttlingException",
                        "validationException", "serviceUnavailableException"):
                if key in event:
                    raise RuntimeError(f"{key}: {event[key].get('message')}")
    return {"text": "".join(text), "tokens_in": usage.get("inputTokens"), "tokens_out": usage.get("outputTokens"),
            "cache_read_tokens": usage.get("cacheReadInputTokens", 0), "cache_write_tokens": usage.get("cacheWriteInputTokens", 0),
            "finish_reason": stop, "latency_s": (datetime.now(timezone.utc) - started).total_seconds()}


async def request(model, prompt, session, settings):
    from botocore.config import Config
    if model["api"] == "bedrock":
        client = session.client("bedrock-runtime", region_name=settings["region"],
                                config=Config(connect_timeout=15, read_timeout=REQUEST_TIMEOUT_S,
                                              retries={"total_max_attempts": 1, "mode": "standard"}))
        return await asyncio.to_thread(_bedrock_stream, client, model, prompt)
    run.MAX_OUTPUT_TOKENS, run.REQUEST_TIMEOUT_S = MAX_OUTPUT_TOKENS, REQUEST_TIMEOUT_S  # call_mantle reads these
    return await run.call_mantle(session, settings["region"], model["model_id"], prompt,
                                 reasoning_effort=REASONING_EFFORT, stream_response=True)


async def generate_one(model, contract, generation, budget):
    import boto3
    folder = model_dir(generation, model["name"])
    record_path = folder / "record.json"
    previous = read(record_path) if record_path.exists() else None
    if previous and previous["status"] in ("generated", "failed") and not previous.get("retryable"):
        print(f"{model['name']}: already {previous['status']}")
        return
    settings = contract["models"][model["name"]]
    if budget["spent"] >= budget["cap"]:
        print(f"budget reached; skipping {model['name']}")
        return
    prompt = prompt_for(model)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "prompt.txt").write_text(prompt, encoding="utf-8")
    session = boto3.Session(profile_name=ROSTER[model["name"]])
    caller = session.client("sts").get_caller_identity()["Arn"].split(":")[4]
    record = {"model": model["name"], "model_id": model["model_id"], "generation": generation, "requested_at": now(),
              "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(), **{k: v for k, v in settings.items() if k != "prices"},
              "account_route": settings["aws_profile"], "account_suffix": caller[-4:],
              "attempts": (previous or {}).get("attempts", 0) + 1}
    write_json(record_path, {**record, "status": "requesting"})
    try:
        result = await request(model, prompt, session, settings)
        record.update({k: v for k, v in result.items() if k != "text"})
        (folder / "response.txt").write_text(result["text"], encoding="utf-8")
        truncated = (result.get("finish_reason") in ("length", "max_tokens", "max_output_tokens")
                     or result.get("response_status") == "incomplete")
        record.update(status="generated", generated_at=now(), truncated=truncated)
        try:
            (folder / "artwork.html").write_text(extract_html(result["text"]), encoding="utf-8")
            record["html"] = "ok"
        except ValueError as error:
            record["html"] = f"invalid: {error}"
        print(f"{model['name']}: {result.get('tokens_out')} tokens out, html {record['html']}"
              + (" (truncated)" if truncated else ""), flush=True)
    except Exception as error:
        details = run.failure_details(error)
        failed = getattr(error, "_failed_response", None)
        if failed:
            write_json(folder / "incomplete-response.json", failed)
            usage = failed.get("usage") or {}
            record.update(tokens_in=usage.get("input_tokens"), tokens_out=usage.get("output_tokens"), truncated=True)
        record.update(status="failed", failed_at=now(), error=details, retryable=bool(details.get("retryable")))
        print(f"{model['name']}: failed {details.get('message')}", flush=True)
    finally:
        write_json(record_path, record)
        budget["spent"] += cost_of(record, settings["prices"])


async def generate(generation, max_usd, names=None):
    cfg = run.load_config()
    run.register_temperature_omissions(cfg)
    contract = freeze(generation)
    models = [m for m in roster(cfg) if not names or m["name"] in names]
    spent = sum(cost_of(read(p), contract["models"][read(p)["model"]]["prices"])
                for p in (RECORDS / generation / "models").glob("*/record.json"))
    budget = {"spent": spent, "cap": max_usd}
    await asyncio.gather(*(generate_one(m, contract, generation, budget) for m in models))
    print(f"{generation}: generation spend ${budget['spent']:.2f} (cap ${max_usd})")


# ── recording ───────────────────────────────────────────────────────────────
def _env():
    env = dict(os.environ, FRAME_TIMEOUT_MS=str(RECORDING["frame_timeout_ms"]), CRF=str(RECORDING["crf"]))
    env.setdefault("PLAYWRIGHT_MODULE", "playwright-core")
    env.setdefault("FFMPEG", shutil.which("ffmpeg") or "ffmpeg")
    return env


def record_one(generation, name, chunks=None):
    folder = model_dir(generation, name)
    rec = read(folder / "record.json")
    if rec.get("html") != "ok":
        print(f"{name}: no recordable HTML ({rec.get('html') or rec['status']})")
        return None
    out = folder / "video.mp4"
    if (folder / "recording.json").exists() and out.exists():
        print(f"{name}: already recorded")
        return read(folder / "recording.json")
    chunks = chunks or RECORDING["chunks"]
    seconds, fps = RECORDING["seconds"], RECORDING["fps"]
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
        root = Path(tmp) / "site"
        (root / "seoul-drive").mkdir(parents=True)
        (root / "runtime").mkdir()
        shutil.copy2(folder / "artwork.html", root / PAGE)
        shutil.copy2(RUNTIME / "three-runtime.js", root / "runtime" / "three-runtime.js")
        bounds = [round(seconds * k / chunks * fps) / fps for k in range(chunks + 1)]
        parts = [Path(tmp) / f"part-{k:02d}.mp4" for k in range(chunks)]

        def render(k):
            cmd = ["node", str(RECORDER), str(root), PAGE, str(parts[k]), str(bounds[k]), str(bounds[k + 1]),
                   str(fps), str(RECORDING["width"]), str(RECORDING["height"])]
            proc = subprocess.run(cmd, env=_env(), capture_output=True, text=True)
            report_path = parts[k].with_name(parts[k].stem + "-recording.json")
            report = json.loads(report_path.read_text()) if report_path.exists() else None
            return {"chunk": k, "returncode": proc.returncode, "report": report, "stderr_tail": proc.stderr[-800:]}

        with ThreadPoolExecutor(max_workers=chunks) as pool:
            results = list(pool.map(render, range(chunks)))
        ok = all(r["returncode"] == 0 and r["report"] and r["report"]["frames_captured"] == r["report"]["frames_requested"]
                 for r in results)
        poster = Path(tmp) / f"part-{chunks // 2:02d}-first.jpg"
        for k in range(chunks):
            first = Path(tmp) / f"part-{k:02d}-first.jpg"
            if first.exists():
                shutil.copy2(first, folder / f"frame-{k:02d}.jpg")
        if ok:
            listing = Path(tmp) / "parts.txt"
            listing.write_text("".join(f"file '{p}'\n" for p in parts))
            subprocess.run([_env()["FFMPEG"], "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
                            "-c", "copy", "-movflags", "+faststart", str(out)], check=True)
            shutil.copy2(poster, folder / "poster.jpg")
    summary = {"recorded_at": now(), "settings": RECORDING, "recorder_sha256": sha(RECORDER),
               "artwork_sha256": sha(folder / "artwork.html"), "ok": ok, "chunks": results,
               "video_bytes": out.stat().st_size if ok else None,
               "video_sha256": sha(out) if ok else None,
               "errors": sum((r["report"] or {}).get("error_count", 0) for r in results),
               "blocked": sorted({u for r in results for u in (r["report"] or {}).get("blocked", [])})}
    write_json(folder / "recording.json", summary)
    print(f"{name}: recording {'ok' if ok else 'FAILED'}", flush=True)
    return summary


def record(generation, names=None):
    contract = freeze(generation)
    for name in contract["models"]:
        if not names or name in names:
            record_one(generation, name)


# ── selfcheck ───────────────────────────────────────────────────────────────
def selfcheck():
    good = '<!doctype html><html><body><script src="../runtime/three-runtime.js"></script><script>window.renderFrame=t=>0</script></body></html>'
    assert extract_html("Here:\n```html\n" + good + "\n```") == good
    for bad, why in (("<html><body></body>", "complete"),
                     (good.replace("../runtime/three-runtime.js", "https://cdn.example/three.js"), "external"),
                     (good.replace("renderFrame", "draw"), "time contract"),
                     ("<!doctype html><html><head></head></html>", "body")):
        try:
            extract_html(bad)
        except ValueError as error:
            assert why in str(error), (why, error)
        else:
            raise AssertionError(f"accepted: {why}")
    assert cost_of({"tokens_in": 1_000_000, "tokens_out": 1_000_000, "cache_read_tokens": 1_000_000},
                   {"price_in": 1, "price_out": 2, "price_cache_read": 0.1}) == 3.1
    assert cost_of({"tokens_in": None}, {"price_in": 1}) == 0.0
    cfg = run.load_config()
    run.register_temperature_omissions(cfg)
    ident = identity(cfg, "selfcheck")
    assert set(ident["models"]) == set(ROSTER) and "glm-5.4" in ident["unavailable_models"]
    assert all(m["max_output_tokens"] == MAX_OUTPUT_TOKENS and m["stream"] for m in ident["models"].values())
    assert RECORDING["seconds"] * RECORDING["fps"] % RECORDING["chunks"] == 0
    assert (RUNTIME / "three-runtime.js").exists() and RECORDER.exists()
    print("seoul_drive selfcheck ok")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("freeze", "generate", "record", "selfcheck"))
    parser.add_argument("--generation")
    parser.add_argument("--models", help="comma-separated subset of the frozen roster")
    parser.add_argument("--max-usd", type=float, default=40.0)
    args = parser.parse_args()
    names = set(args.models.split(",")) if args.models else None
    if args.command == "selfcheck":
        return selfcheck()
    assert args.generation and re.fullmatch(r"(seoul-drive|pilot)-[a-z0-9-]+", args.generation), "--generation seoul-drive-YYYYMMDD"
    if args.command == "freeze":
        freeze(args.generation)
    elif args.command == "generate":
        asyncio.run(generate(args.generation, args.max_usd, names))
    else:
        record(args.generation, names)


if __name__ == "__main__":
    main()
