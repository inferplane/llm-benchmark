"""Owner-approved Lotte Tower repair requests for Claude Opus 5.6 (at most five).

Its 128K response (tools/retry_lotte_max_output.py) was complete but had one Warning more
than the publication gate allows. This follows the Amazon Ergo repair of 2026-12-03: the
unchanged collector's Korean repair prompt with the original brief, the model's own previous
complete response and one string per Critical/Warning finding, copied from the review.
Effort and the 128,000-token cap stay those of the previous request.

One round is: run -> browser evidence and independent review -> record-review. A round starts
only from a recorded non-PASS review, so it stops by itself once the gate is met.

    uv run python3 -m tools.repair_lotte_opus56 plan
    uv run python3 -m tools.repair_lotte_opus56 run
    uv run python3 -m tools.repair_lotte_opus56 record-review --review r.json --evidence e.json
    uv run python3 -m tools.repair_lotte_opus56 selfcheck
"""
import argparse
import asyncio
import json
import re
from decimal import Decimal
from pathlib import Path

from bench import run
from tools import generate_lotte_towers as lotte
from tools import generate_self_portraits as collector
from tools import retry_lotte_max_output as retry
from tools.self_portrait_costs import token_cost, usage_of

EPISODE = "lotte-tower-review-repair-20261228"
MODEL = "claude-opus-5.6"
MAX_REQUESTS = 5
MAX_USD = Decimal(10)
MAX_OUTPUT_TOKENS = retry.MAX_OUTPUT_TOKENS
FOLDER = lotte.ROOT / "validation/model-tasks" / EPISODE
PLAN = FOLDER / "plan.json"
REVIEWS = lotte.ROOT / "validation/model-tasks/lotte-review.json"
RECORDS = lotte.RECORDS / MODEL
GRADE = ("category_scores", "score", "verdict", "critical", "warnings", "task_requirements_complete",
         "findings", "original_response_bytes_verified")
read = retry.read


def configured():
    cfg = run.load_config()
    run.register_temperature_omissions(cfg)
    return cfg, next(model for model in cfg["models"] if model["name"] == MODEL)


def repairs():
    """This episode's attempts, oldest first (directory names are timestamps)."""
    return [(path, record) for path in retry.attempts(MODEL)
            if (record := read(path)).get("retry_episode") == EPISODE]


def review_row(reviews=None):
    return next(row for row in (reviews or read(REVIEWS))["artifacts"] if row["model"] == MODEL)


def passes(review):
    """The gate of tools/model_pages.py::task_page, unchanged."""
    return (review.get("verdict") == "PASS" and review.get("score", 0) >= 85 and review.get("critical") == 0
            and review.get("warnings", 999) <= 3 and review.get("task_requirements_complete") is True)


def last_complete():
    """Newest attempt that returned a whole document: what was reviewed and what gets repaired."""
    return next((path, record) for path in reversed(retry.attempts(MODEL))
                if (record := read(path))["status"] == "generated")


def feedback_of(review, last):
    items = [row["detail"] for row in review["findings"] if row["severity"] in ("Critical", "Warning")]
    assert items and len(items) == review["critical"] + review["warnings"]
    if last["status"] != "generated":
        items.append(f"직전 수정 요청은 완결된 HTML을 반환하지 못했습니다({last['reason']}). 문서 전체를 완결해 반환하세요.")
    return items


def ceiling(model, characters):
    """Worst case for one request: the whole output cap, and one input token per prompt character."""
    return token_cost(model, {"tokens_in": characters, "tokens_out": MAX_OUTPUT_TOKENS})


def spent(model):
    total = Decimal(0)
    for path, _ in repairs():
        response = next((path.with_name(name) for name in ("response.json", "incomplete-response.json")
                         if path.with_name(name).exists()), None)
        usage = usage_of(read(response)) if response else None
        # A request without returned usage may still be billed: count it at the ceiling.
        total += token_cost(model, usage) if usage else ceiling(model, len(path.with_name("prompt.txt").read_text()))
    return total


def plan():
    assert not PLAN.exists(), "plan already recorded"
    _, model = configured()
    path, record = last_complete()
    review = review_row()
    assert record["retry_episode"] == retry.EPISODE and review["artwork_sha256"] == record["artwork_sha256"]
    assert not passes(review) and not repairs()
    collector.write_json(PLAN, {
        "episode": EPISODE, "requested_at": collector.now(), "model": MODEL, "model_id": model["model_id"],
        "approval": "The repository owner approved up to five repair requests for this cell, "
                    "stopping at the first one that passes the existing publication review.",
        "max_requests": MAX_REQUESTS, "max_usd": float(MAX_USD), "output_cap": MAX_OUTPUT_TOKENS,
        "bedrock_reasoning_effort": model["bedrock_reasoning_effort"], "repair_prompt_language": "ko",
        "fresh_rebuild": False, "controlled_one_shot_comparison": False,
        "baseline_attempts": [{"attempt": str(item.parent.relative_to(lotte.ROOT)), "record_sha256": lotte.sha(item),
                               "response_sha256": lotte.sha(item.with_name("response.json"))}
                              for item in retry.attempts(MODEL)],
        "baseline_artwork_sha256": record["artwork_sha256"],
        "baseline_review": {key: review[key] for key in ("score", "verdict", "critical", "warnings")},
        "differences_from_other_models": [
            "Output cap 128,000; other Claude models' follow-up requests used 8,192 or 16,384.",
            "Claude Opus 5.5's five follow-ups were re-requests after incomplete or interrupted responses, "
            "none carried content-review findings; its first complete response passed.",
            "Findings-based repairs of October 2026 stopped after at most three re-reviews; five is this approval's limit.",
        ]})
    print(PLAN.read_text())


def execute():
    cfg, model = configured()
    frozen, done, review = read(PLAN), repairs(), review_row()
    path, complete = last_complete()
    assert len(done) < MAX_REQUESTS, "all approved requests were used"
    assert all(record["status"] != "requesting" for _, record in done), "a request is unfinished"
    assert review["artwork_sha256"] == complete["artwork_sha256"], "review the latest response first"
    assert not passes(review), "the latest response already passed"
    assert model["bedrock_reasoning_effort"] == frozen["bedrock_reasoning_effort"] == "low"
    previous = read(path.with_name("response.json"))["text"]
    feedback = feedback_of(review, read(retry.attempts(MODEL)[-1]))
    used = spent(model)
    worst = ceiling(model, len(previous) + len(json.dumps(feedback, ensure_ascii=False)) + 5000)
    assert used + worst <= MAX_USD, f"budget: spent ${used:.4f}, next request may cost ${worst:.4f}"
    number = len(done) + 1
    collector.write_json(FOLDER / f"feedback-{number}.json", {MODEL: feedback})
    print(f"REPAIR {number}/{MAX_REQUESTS} spent=${used:.4f} ceiling=${worst:.4f} findings={len(feedback)}", flush=True)
    # The collector embeds response.txt, which a truncated response would have replaced.
    (RECORDS / "response.txt").write_text(previous)
    collector.OUTPUT, collector.ARTIFACT_SUBDIR = lotte.MODELS, "lotte-tower"
    collector.RECORDS, collector.PROMPT, collector.GENERATION = lotte.RECORDS, lotte.PROMPT, lotte.GENERATION
    collector.extract_html = lotte.extract_html
    run.MAX_OUTPUT_TOKENS = MAX_OUTPUT_TOKENS
    run.call_bedrock = retry.streaming_call(model, cfg["aws"]["region"])
    options = {**model, "_retry_episode": EPISODE, "_art_stream": True, "_feedback": feedback,
               "_fresh_repair": False, "_feedback_language": "ko"}
    asyncio.run(collector.generate_one(options, cfg["aws"]["region"], asyncio.Semaphore(1)))
    result = read(RECORDS / "record.json")
    print(json.dumps({**{key: result.get(key) for key in (
        "status", "reason", "finish_reason", "tokens_in", "tokens_out", "latency_s", "artwork_sha256")},
        "episode_spent_usd": float(spent(model))}, ensure_ascii=False))


def record_review(review_path, evidence_path):
    """Replace the graded row by the new review; the superseded grade moves to review_history."""
    review, evidence, reviews = read(Path(review_path)), read(Path(evidence_path)), read(REVIEWS)
    _, record = last_complete()
    old = review_row(reviews)
    assert record["retry_episode"] == EPISODE and old["artwork_sha256"] != record["artwork_sha256"]
    assert review["artwork_sha256"] == evidence["artwork_sha256"] == record["artwork_sha256"]
    assert abs(sum(review["category_scores"].values()) - review["score"]) < 1e-6
    for severity, key in (("Critical", "critical"), ("Warning", "warnings")):
        assert sum(row["severity"] == severity for row in review["findings"]) == review[key]
    assert (review["verdict"] == "PASS") == passes(review), "verdict differs from the gate"
    history = old.get("review_history", [])
    number = next(i for i, (_, row) in enumerate(repairs(), 1) if row["requested_at"] == record["requested_at"])
    row = {
        **{key: old[key] for key in ("model", "model_id", "initial_prompt_sha256", "generation")},
        "artwork_sha256": record["artwork_sha256"], "requested_at": record["requested_at"],
        "retry_episode": EPISODE, "repair_request_number": number, "reviewed_at": collector.now(),
        "browser_evidence": f"validation/model-tasks/{EPISODE}/artwork-browser.json",
        **{key: review[key] for key in GRADE}, "notes": review["notes"],
        "resolved_previous_findings": review["resolved_previous_findings"], "new_findings": review["new_findings"],
        "re_review_number": len(history) + 1,
        "review_history": [*history, {
            "round": len(history) + 1, **{key: old[key] for key in (
                "artwork_sha256", "requested_at", "retry_episode", "reviewed_at", "browser_evidence", *GRADE, "notes")}}]}
    evidence_file = FOLDER / "artwork-browser.json"
    collected = read(evidence_file) if evidence_file.exists() else {
        "_method": read(lotte.ROOT / old["browser_evidence"])["_method"]}
    collected[f"repair-{number}"] = evidence
    published = json.dumps([row, evidence], ensure_ascii=False)
    assert "/home/" not in published and not re.search(r"\b\d{12}\b", published), "local path or account id"
    reviews["artifacts"] = [item for item in reviews["artifacts"] if item["model"] != MODEL] + [row]
    collector.write_json(evidence_file, collected)
    REVIEWS.write_text(json.dumps(reviews, ensure_ascii=False, indent=2) + "\n")
    print(number, row["verdict"], row["score"], "warnings", row["warnings"], "gate", passes(row))


def selfcheck():
    _, model = configured()
    good = {"verdict": "PASS", "score": 85, "critical": 0, "warnings": 3, "task_requirements_complete": True}
    assert passes(good) and not any(passes({**good, **bad}) for bad in (
        {"warnings": 4}, {"critical": 1}, {"score": 84.5}, {"verdict": "REVIEW"}, {"task_requirements_complete": False}))
    review = {"critical": 0, "warnings": 1, "findings": [{"severity": "Warning", "detail": "w"}, {"severity": "Info", "detail": "i"}]}
    assert feedback_of(review, {"status": "generated"}) == ["w"]
    assert len(feedback_of(review, {"status": "failed", "reason": "r"})) == 2
    assert ceiling(model, 1_000_000) == Decimal("4.4") + Decimal("2.816")
    if PLAN.exists():  # earlier attempts are untouched; every repair used the approved settings
        frozen = read(PLAN)
        for row in frozen["baseline_attempts"]:
            folder = lotte.ROOT / row["attempt"]
            assert lotte.sha(folder / "record.json") == row["record_sha256"]
            assert lotte.sha(folder / "response.json") == row["response_sha256"]
        done = repairs()
        assert len(done) <= MAX_REQUESTS and len(retry.attempts(MODEL)) == len(frozen["baseline_attempts"]) + len(done)
        assert spent(model) <= MAX_USD
        for number, (path, record) in enumerate(done, 1):
            assert record["max_output_tokens"] == MAX_OUTPUT_TOKENS and record["bedrock_reasoning_effort"] == "low"
            sent = path.with_name("prompt.txt").read_text()
            assert json.dumps(read(FOLDER / f"feedback-{number}.json")[MODEL], ensure_ascii=False) in sent
    print("repair_lotte_opus56 selfcheck: ok")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "run", "record-review", "selfcheck"))
    parser.add_argument("--review")
    parser.add_argument("--evidence")
    args = parser.parse_args()
    if args.command == "record-review":
        record_review(args.review, args.evidence)
    else:
        {"plan": plan, "run": execute, "selfcheck": selfcheck}[args.command]()


if __name__ == "__main__":
    main()
