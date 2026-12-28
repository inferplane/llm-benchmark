"""One owner-approved Lotte Tower re-request per model at the documented 128K output maximum.

Claude Opus 5.6 and Sonnet 5.6 spent the shared 16,384-token cap without finishing
(2026-12-22). The approval covers one more request for these two cells only: same prompt
bytes, same effort, only the cap differs. The first attempts stay in ``attempts/``; this
appends one next to them through the unchanged collector, as earlier retries did.

The collector's Converse call is non-streaming with a 600 s read timeout, too short for
128,000 tokens, so ``run.call_bedrock`` is replaced in memory by a streaming call.

    uv run python3 -m tools.retry_lotte_max_output plan
    uv run python3 -m tools.retry_lotte_max_output run --model claude-sonnet-5.6
    uv run python3 -m tools.retry_lotte_max_output selfcheck
"""
import argparse
import asyncio
import hashlib
import json
import time

from bench import run
from tools import generate_lotte_towers as lotte
from tools import generate_self_portraits as collector

EPISODE = "lotte-tower-max-output-retry-20261224"
MODELS = ("claude-opus-5.6", "claude-sonnet-5.6")
MAX_OUTPUT_TOKENS = 128_000  # "128K" on both AWS model cards (docs/model-cards.json)
READ_TIMEOUT_S = 3600        # between stream events: thinking can be silent for minutes
PLAN = lotte.ROOT / "validation/model-tasks" / EPISODE / "plan.json"


def read(path):
    return json.loads(path.read_text())


def attempts(name):
    return sorted((lotte.RECORDS / name / "attempts").glob("*/record.json"))


def request_kwargs(model, prompt, effort):
    """The collector's Converse fields for a Claude model; no temperature."""
    assert model["model_id"] in run.BEDROCK_NO_TEMPERATURE
    return {"modelId": model["model_id"], "inferenceConfig": {"maxTokens": MAX_OUTPUT_TOKENS},
            "messages": [{"role": "user", "content": [{"text": prompt}]}],
            "additionalModelRequestFields": {"output_config": {"effort": effort}}}


def consume(response, started, log=print):
    """Collect a Converse stream; on an error keep the partial text on the exception."""
    result = {"text": "", "request_id": response["ResponseMetadata"].get("RequestId"), "finish_reason": None}
    text = []
    try:
        for event in response["stream"]:
            if "first_event_s" not in result:
                result["first_event_s"] = round(time.monotonic() - started, 3)
                log("STREAM_STARTED", flush=True)
            if "contentBlockDelta" in event and "text" in event["contentBlockDelta"]["delta"]:
                result.setdefault("first_text_s", round(time.monotonic() - started, 3))
                text.append(event["contentBlockDelta"]["delta"]["text"])
            elif "messageStop" in event:
                result["finish_reason"] = event["messageStop"].get("stopReason")
            elif "metadata" in event:
                usage = event["metadata"]["usage"]
                result.update(tokens_in=usage["inputTokens"], tokens_out=usage["outputTokens"],
                              cache_read_tokens=usage.get("cacheReadInputTokens", 0),
                              cache_write_tokens=usage.get("cacheWriteInputTokens", 0))
        if result["finish_reason"] is None or "tokens_out" not in result:
            raise RuntimeError("stream ended without a stop reason or usage")
    except Exception as error:
        error._failed_response = {**result, "text": "".join(text)}
        raise
    finally:
        result.update(text="".join(text), latency_s=round(time.monotonic() - started, 3))
    return result


def streaming_call(model, region):
    async def call(_client, model_id, prompt, effort=None, *, additional_fields_override=None, max_tokens=None):
        import boto3
        from botocore.config import Config
        assert model_id == model["model_id"] and additional_fields_override is None and max_tokens is None
        client = boto3.client("bedrock-runtime", region_name=region, config=Config(
            connect_timeout=15, read_timeout=READ_TIMEOUT_S, tcp_keepalive=True,
            retries={"total_max_attempts": 1, "mode": "standard"}))

        def invoke():
            started = time.monotonic()
            return consume(client.converse_stream(**request_kwargs(model, prompt, effort)), started)
        return await asyncio.to_thread(invoke)
    return call


def configured():
    cfg = run.load_config()
    run.register_temperature_omissions(cfg)
    return cfg, {model["name"]: model for model in cfg["models"] if model["name"] in MODELS}


def prompt_of(model):
    return lotte.PROMPT.read_text().replace("{name}", model["name"]).replace("{model_id}", model["model_id"])


def baseline(model):
    """The single first attempt, checked to be the capped failure this retry was approved for."""
    paths = attempts(model["name"])
    assert len(paths) == 1, f"{model['name']}: expected only the first attempt, found {len(paths)}"
    record = read(paths[0])
    assert (record["status"], record["finish_reason"], record["max_output_tokens"]) == ("failed", "max_tokens", 16384)
    assert hashlib.sha256(prompt_of(model).encode()).hexdigest() == record["prompt_sha256"], "prompt changed"
    assert record["bedrock_reasoning_effort"] == model["bedrock_reasoning_effort"] == "low"
    return paths[0], record


def plan():
    assert not PLAN.exists(), "plan already recorded"
    _, models = configured()
    rows = []
    for name in MODELS:
        path, record = baseline(models[name])
        response = path.with_name("response.json")
        rows.append({
            "model": name, "model_id": models[name]["model_id"], "output_cap": MAX_OUTPUT_TOKENS,
            "baseline_attempt": str(path.parent.relative_to(lotte.ROOT)),
            "baseline_record_sha256": lotte.sha(path), "baseline_response_sha256": lotte.sha(response),
            "baseline_tokens_out": record["tokens_out"], "baseline_response_characters": len(read(response)["text"]),
            "prompt_sha256": record["prompt_sha256"], "bedrock_reasoning_effort": record["bedrock_reasoning_effort"],
            "output_cost_ceiling_usd": round(MAX_OUTPUT_TOKENS * models[name]["price_out"] / 1e6, 4)})
    collector.write_json(PLAN, {
        "episode": EPISODE, "requested_at": collector.now(), "paid_calls_per_model": 1,
        "approval": "The repository owner approved one re-request at the model maximum for these two cells only.",
        "controlled_one_shot_comparison": False,
        "differences_from_first_request": ["max_output_tokens 16384 -> 128000",
                                           "converse -> converse_stream (transport only)"],
        "models": rows})
    print(PLAN.read_text())


def execute(name):
    cfg, models = configured()
    model = models[name]
    frozen = next(row for row in read(PLAN)["models"] if row["model"] == name)
    path, record = baseline(model)  # also refuses when a second attempt exists, even an interrupted one
    assert lotte.sha(path) == frozen["baseline_record_sha256"] and record["prompt_sha256"] == frozen["prompt_sha256"]
    collector.OUTPUT, collector.ARTIFACT_SUBDIR = lotte.MODELS, "lotte-tower"
    collector.RECORDS, collector.PROMPT, collector.GENERATION = lotte.RECORDS, lotte.PROMPT, lotte.GENERATION
    collector.extract_html = lotte.extract_html
    run.MAX_OUTPUT_TOKENS = MAX_OUTPUT_TOKENS
    run.call_bedrock = streaming_call(model, cfg["aws"]["region"])
    options = {**model, "_retry_episode": EPISODE, "_art_stream": True}
    asyncio.run(collector.generate_one(options, cfg["aws"]["region"], asyncio.Semaphore(1)))
    result = read(lotte.RECORDS / name / "record.json")
    print(json.dumps({key: result.get(key) for key in (
        "model", "status", "reason", "finish_reason", "tokens_in", "tokens_out", "first_text_s", "latency_s")}))


def selfcheck():
    meta = {"ResponseMetadata": {"RequestId": "r"}}
    usage = {"metadata": {"usage": {"inputTokens": 3, "outputTokens": 5}}}
    delta = [{"contentBlockDelta": {"delta": d}} for d in ({"reasoningContent": {"text": "x"}}, {"text": "a"}, {"text": "b"})]
    quiet = lambda *a, **k: None
    good = consume({**meta, "stream": [{"messageStart": {}}, *delta, {"messageStop": {"stopReason": "end_turn"}}, usage]},
                   time.monotonic(), quiet)
    assert (good["text"], good["tokens_out"], good["finish_reason"], good["cache_read_tokens"]) == ("ab", 5, "end_turn", 0)
    try:
        consume({**meta, "stream": delta}, time.monotonic(), quiet)
    except RuntimeError as error:
        assert error._failed_response["text"] == "ab" and "tokens_out" not in error._failed_response
    else:
        raise AssertionError("an incomplete stream was accepted")
    _, models = configured()
    for name in MODELS:
        kwargs = request_kwargs(models[name], prompt_of(models[name]), "low")
        assert "temperature" not in kwargs["inferenceConfig"] and kwargs["inferenceConfig"]["maxTokens"] == 128_000
        if PLAN.exists():  # the first attempts are untouched and at most one request was added
            row = next(r for r in read(PLAN)["models"] if r["model"] == name)
            first = lotte.ROOT / row["baseline_attempt"]
            assert lotte.sha(first / "record.json") == row["baseline_record_sha256"]
            assert lotte.sha(first / "response.json") == row["baseline_response_sha256"]
            # Later episodes (tools/repair_lotte_opus56.py) have their own checks.
            added = [r for p in attempts(name)[1:] if (r := read(p))["retry_episode"] == EPISODE]
            assert len(added) <= 1 and all(r["prompt_sha256"] == row["prompt_sha256"]
                                           and r["max_output_tokens"] == MAX_OUTPUT_TOKENS for r in added)
    print("retry_lotte_max_output selfcheck: ok")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "run", "selfcheck"))
    parser.add_argument("--model", choices=MODELS)
    args = parser.parse_args()
    if args.command == "run":
        assert args.model, "--model is required"
        execute(args.model)
    else:
        {"plan": plan, "selfcheck": selfcheck}[args.command]()


if __name__ == "__main__":
    main()
