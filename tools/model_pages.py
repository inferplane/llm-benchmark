"""Publish model/task routes while preserving each actual author's source."""

import argparse
import hashlib
import html
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bench import run
from tools import generate_self_portraits as ui
from tools.self_portrait_costs import implementation_cost
from tools.generate_lotte_towers import RECORDS as LOTTE_RECORDS, RUNTIME
from tools.repair_lotte_opus56 import EPISODE as REVIEW_REPAIR
from tools.retry_lotte_max_output import EPISODE as MAX_OUTPUT_RETRY

MODELS = ROOT / "docs/models"
WHOAMI_RECORDS = ROOT / "results/model-self-portraits/generations/free-expression-20261012"
LABELS = {"generated": "모델 직접 작성", "pending": "작성 대기", "failed": "실패 · 생성 실패",
          "unavailable": "실행 불가", "not_generative": "코드 생성 없음",
          "review_failed": "실패 · 검수 실패", "task_failed": "실패 · 필수 기능 미충족",
          "review_required": "수정 필요", "review_pending": "검수 대기"}
TASKS = {"whoami": ("나는, 이런 모델입니다.", "각 모델이 직접 표현한 미디어아트 자기소개"),
         "lotte-tower": ("롯데월드타워를 모델링하다.", "각 모델이 직접 작성한 도면·설계 과정·완성 3D")}


def read(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def request_conditions(model, directory, record):
    attempts = []
    for path in (directory / "attempts").glob("*/record.json"):
        row = read(path)
        attempts.append((row.get("requested_at", ""), path, row))
    if not attempts:
        return None
    _, first_path, first = min(attempts, key=lambda item: item[0])
    text = first_path.with_name("prompt.txt").read_text()
    normalized = text.replace(model["model_id"], "{model_id}").replace(model["name"], "{name}")
    return {
        "initial_prompt_normalized_sha256": hashlib.sha256(normalized.encode()).hexdigest(),
        "initial_max_output_tokens": first.get("max_output_tokens"),
        "latest_max_output_tokens": record.get("max_output_tokens"),
        "initial_temperature": first.get("temperature"),
        "latest_temperature": record.get("temperature"),
        "initial_reasoning_effort": first.get("bedrock_reasoning_effort"),
        "recorded_requests": len(attempts),
        "followup_requests": max(0, len(attempts) - 1),
        "final_outputs_are_controlled_one_shot_comparison": False,
    }


def cap_outcome(record, characters):
    """What a response that spent its whole output cap left behind."""
    return (f"출력 한도 {record['max_output_tokens']:,} 토큰을 모두 써서 "
            + (f"응답이 {characters:,}자에서 잘렸습니다." if characters else "응답 본문이 나오기 전에 끝났습니다."))


def retry_label(entry):
    """Short card label for a cell re-requested at the model's maximum output, else ''."""
    if entry.get("retry_episode") == REVIEW_REPAIR:
        repairs = sum(row["episode"] == REVIEW_REPAIR for row in entry["request_log"])
        return f" · 최대 한도 {entry['max_output_tokens']:,} 토큰 · 수정 요청 {repairs}회"
    return (f" · 최대 한도 {entry['max_output_tokens']:,} 토큰 재요청"
            if entry.get("retry_episode") == MAX_OUTPUT_RETRY else "")


def request_log(directory, cost, review):
    """Every recorded request with its cap, usage, cost and the grade of what it returned."""
    grades = {row["artwork_sha256"]: row for row in [*(review or {}).get("review_history", []), *([review] if review else [])]}
    rows = []
    for path, paid in zip(sorted((directory / "attempts").glob("*/record.json")), cost["attempts"], strict=True):
        record = read(path)
        assert record["requested_at"] == paid["requested_at"]
        grade = grades.get(record.get("artwork_sha256"))
        response = path.with_name("response.json")
        rows.append({
            "requested_at": record["requested_at"], "episode": record.get("retry_episode"),
            **{key: record.get(key) for key in ("status", "reason", "finish_reason", "max_output_tokens",
                                                "tokens_in", "tokens_out", "latency_s")},
            "response_characters": len(read(response)["text"]) if response.exists() else None,
            "estimated_cost_usd": paid["estimated_cost_usd"],
            "review": {key: grade[key] for key in ("score", "verdict", "critical", "warnings")} if grade else None,
        })
    return rows


def repair_notice(log):
    """Always-visible note for a cell repaired from review findings, with every request listed."""
    esc = ui.escape
    kinds = {None: "첫 요청", MAX_OUTPUT_RETRY: "최대 한도 재요청"}
    verdicts = {"FAIL": "실패", "REVIEW": "수정 필요", "PASS": "통과"}
    rows, repairs = [], 0
    for row in log:
        repairs += row["episode"] == REVIEW_REPAIR
        if row["status"] == "generated":
            grade = row["review"]
            outcome = (f"완성 · 검수 {verdicts[grade['verdict']]} {grade['score']:g}점, 치명적 문제 {grade['critical']}개, "
                       f"경고 {grade['warnings']}개" if grade else "완성 · 검수 대기")
        else:
            outcome = "실패 · " + (cap_outcome(row, row["response_characters"]) if row["finish_reason"] == "max_tokens"
                                 else row["reason"])
        count = lambda value: f"{value:,}" if value is not None else "미확인"
        cells = (kinds.get(row["episode"], f"수정 요청 {repairs}"), row["requested_at"][:10], count(row["max_output_tokens"]),
                 count(row["tokens_in"]), count(row["tokens_out"]), ui.usd(row["estimated_cost_usd"]), outcome)
        rows.append("<tr>" + "".join(f"<td>{esc(cell)}</td>" for cell in cells) + "</tr>")
    failed = sum(row["status"] != "generated" for row in log)
    return (
        '<aside class="retry-notice" aria-label="수정 요청 조건">'
        f"<p><strong>모델 최대 한도 {log[-1]['max_output_tokens']:,} 토큰 · 검수 지적 수정 요청 {repairs}회</strong> · "
        "출력 한도와 수정 횟수가 다른 모델과 다릅니다.</p>"
        f"<details><summary>전체 요청 {len(log)}회 기록(실패 {failed}회)</summary>"
        '<div class="cost-table"><table><thead><tr><th>요청</th><th>날짜(UTC)</th><th>출력 한도</th><th>입력 토큰</th>'
        "<th>출력 토큰</th><th>추정 USD</th><th>결과</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>"
        "<p>수정 요청에는 최초 요청, 모델 자신의 이전 코드, 검수 지적 원문을 보냈습니다. 코드는 사람이 고치지 않았습니다.</p>"
        "</details></aside>"
    )


def retry_notice(directory, record):
    """Always-visible note: this result's cap differs, and what the first request did."""
    if record.get("retry_episode") != MAX_OUTPUT_RETRY:
        return ""
    path = min((directory / "attempts").glob("*/record.json"), key=lambda item: read(item)["requested_at"])
    first = read(path)
    minutes, seconds = divmod(round(record["latency_s"]), 60) if record.get("latency_s") else (None, None)
    measured = (f" 출력 {record['tokens_out']:,} 토큰, {minutes}분 {seconds}초."
                if minutes is not None and record.get("tokens_out") is not None else "")
    return (
        '<aside class="retry-notice" aria-label="재요청 조건">'
        f"<p><strong>모델 최대 한도 {record['max_output_tokens']:,} 토큰 재요청</strong> · "
        f"다른 모델과 출력 한도가 다릅니다.{measured}</p>"
        f"<p>첫 요청({first['requested_at'][:10]}) 실패: "
        f"{cap_outcome(first, len(read(path.with_name('response.json'))['text']))} "
        "같은 프롬프트로 한 번만 재요청했습니다.</p></aside>"
    )


def rejected_status(record, review, task):
    """Distinguish an evidenced failure from a pending or repairable review."""
    if not review or review.get("artwork_sha256") != record.get("artwork_sha256"):
        return "review_pending"
    if review.get("verdict") == "FAIL" or review.get("critical", 0) > 0:
        return "review_failed"
    if task == "lotte-tower" and review.get("task_requirements_complete") is False:
        return "task_failed"
    return "review_required"


def status_panel(name, task, status, record, review):
    """Explain the current publication state using matching review evidence."""
    esc = ui.escape
    message = record.get("reason", "작성 모델의 원본 또는 독립 검수를 기다리고 있습니다.")
    details = ""
    if status == "failed":
        message = "최신 요청에서 완결된 HTML을 생성하지 못했습니다. 공개할 수 있는 최신 구현이 없습니다."
        if record.get("finish_reason") in ("length", "max_tokens"):
            response = (WHOAMI_RECORDS if task == "whoami" else LOTTE_RECORDS) / name / "response.txt"
            size = len(response.read_text()) if response.exists() else 0
            message += " " + cap_outcome(record, size) + {
                MAX_OUTPUT_RETRY: " 추가 요청은 하지 않았습니다.", REVIEW_REPAIR: "",
            }.get(record.get("retry_episode"), " 한도를 바꾸거나 다시 요청하지 않았습니다.")
    elif status in {"review_failed", "task_failed", "review_required", "review_pending"}:
        if review and review.get("artwork_sha256") == record.get("artwork_sha256"):
            message = {
                "review_failed": "모델이 작성한 구현은 독립 검수에서 실패했습니다. 실패한 결과는 공개하지 않습니다.",
                "task_failed": "모델이 필수 기능을 구현하지 못해 작업에 실패했습니다. 품질 검수 점수와 별개로 실패한 결과입니다.",
                "review_required": "모델의 구현은 생성됐지만 공개 기준을 충족하려면 수정이 필요합니다.",
                "review_pending": "모델의 구현은 생성됐습니다. 독립 검수 결과를 기다리고 있습니다.",
            }[status]
            findings = review.get("findings", [])
            if any(
                row.get("severity") == "Critical" and "THREE.Geometry" in row.get("quote", "")
                for row in findings
            ):
                message += " 제공된 3D 실행 환경에서 지원하지 않는 THREE.Geometry를 사용해 화면 초기화에 실패했습니다."
            verdicts = {"FAIL": "실패", "REVIEW": "수정 필요", "PASS": "통과"}
            verdict = verdicts.get(review.get("verdict"), review.get("verdict", "미확인"))
            verdict_label = "품질 검수" if review.get("verdict") == "PASS" else "검수 결과"
            details = (
                f'<p>{verdict_label}: {esc(verdict)} · 치명적 문제 {esc(review.get("critical", 0))}개 · '
                f'경고 {esc(review.get("warnings", 0))}개.</p>'
            )
            if task == "lotte-tower" and review.get("task_requirements_complete") is False:
                details += "<p>도면·설계 과정·완성 3D의 필수 요구사항도 충족하지 못했습니다.</p>"
            if findings:
                severity = {"Critical": "치명적 문제", "Warning": "경고", "Suggestion": "개선 제안", "Info": "참고"}
                details += (
                    '<details class="review-findings"><summary>검수 지적 사항 원문</summary>'
                    '<p>실제 검수 기록의 원문입니다. 각 항목은 현재 생성된 코드에 대한 지적입니다.</p><ul>'
                    + "".join(
                        f'<li><strong>{esc(severity.get(row.get("severity"), row.get("severity", "")))}</strong>'
                        + (f'<p lang="en">{esc(row["problem"])}</p></li>' if "problem" in row  # rows since 202611 use Korean `detail`
                           else f'<p>{esc(row.get("detail", ""))}</p></li>')
                        for row in findings
                    )
                    + "</ul></details>"
                )
            details += '<p>프롬프트와 비용은 상단에서, 전체 검수 기록은 <a href="provenance.json">작성 기록 원문</a>에서 확인할 수 있습니다.</p>'
        else:
            message = "모델의 구현은 생성됐습니다. 현재 원본과 일치하는 독립 검수 결과를 기다리고 있습니다."
    return (
        f'<main class="unavailable review-status"><h1>{esc(name)}</h1><h2>{esc(TASKS[task][0])}</h2>'
        f'<p>{esc(LABELS.get(status, status))}</p><p>{esc(message)}</p>{details}</main>'
    )


def task_page(model, task, reviews):
    name = model["name"]
    directory = MODELS / name / task
    directory.mkdir(parents=True, exist_ok=True)
    records = WHOAMI_RECORDS if task == "whoami" else LOTTE_RECORDS
    record_path = records / name / "record.json"
    record = read(record_path) if record_path.exists() else {"status": "pending"}
    if not model.get("enabled", True):
        record = {**record, "status": "unavailable", "reason": "기존 GPU 메모리 제약으로 비활성인 모델입니다."}
    if model["api"] == "translate":
        record = {**record, "status": "not_generative", "reason": "번역 서비스이며 HTML을 작성하는 모델이 아닙니다."}
    if task == "whoami":
        # The old raw-source URLs remain valid; copied bytes aren't regenerated.
        for filename in ("artwork.html", "preview.jpg"):
            source = MODELS / name / filename
            if source.exists() and not (directory / filename).exists():
                shutil.copy2(source, directory / filename)
    status = record["status"]
    artifact = directory / "artwork.html"
    review = reviews.get(name) if reviews is not None else None
    if review and (status != "generated" or review.get("artwork_sha256") != record.get("artwork_sha256")):
        review = None
    if status == "generated":
        if reviews is not None and not (
            review and review.get("verdict") == "PASS" and review.get("score", 0) >= 85
            and review.get("critical") == 0 and review.get("warnings", 999) <= 3
            and review.get("artwork_sha256") == record["artwork_sha256"]
            and (task != "lotte-tower" or review.get("task_requirements_complete") is True)
        ):
            status = rejected_status(record, review, task)
        if artifact.exists():
            assert sha(artifact) == record["artwork_sha256"], name
        elif status == "generated":
            raise AssertionError(f"Approved original is missing: {name}/{task}")
    ui.RECORDS = records
    prompts = ui.recorded_prompts(name, record)
    active = {row["file"] for row in prompts}
    for filename in ("prompt.txt", "initial-prompt.txt"):
        if filename not in active:
            (directory / filename).unlink(missing_ok=True)
    for row in prompts:
        (directory / row["file"]).write_text(row["text"])
    generation = record.get("generation", records.name)
    cost = implementation_cost(model, records / name, generation) if record_path.exists() else {
        "kind": "not_measured", "generation": generation, "estimated_total_usd": None, "recorded_attempts": 0}
    provenance = {
        "model": name, "task": task, "requested_model_id": model["model_id"],
        "provider": "vllm" if model.get("base_url") else model["api"], "family": ui.family(model),
        "generation": generation, "source_records": str((records / name).relative_to(ROOT)),
        "status": status, "generation_status": record["status"],
        "artwork_sha256": record.get("artwork_sha256"), "content_review": review,
        "prompt_sha256": record.get("prompt_sha256"),
        "initial_prompt_sha256": prompts[0]["sha256"] if prompts else None,
        "implementation_cost": cost,
        **{key: record[key] for key in (
            "request_id", "response_id", "requested_at", "generated_at", "reported_model",
            "tokens_in", "tokens_out", "max_output_tokens", "temperature", "temperature_sent",
            "bedrock_reasoning_effort", "reported_reasoning", "finish_reason", "retry_episode",
            "latency_s") if key in record},
    }
    conditions = request_conditions(model, records / name, record) if task == "lotte-tower" else None
    if conditions:
        provenance["request_conditions"] = conditions
    if record.get("retry_episode") == REVIEW_REPAIR:
        provenance["request_log"] = request_log(records / name, cost, reviews.get(name) if reviews else None)
    imported = records / name / "import-provenance.json"
    if imported.exists():
        history = read(imported)
        provenance["imported_history"] = history
        provenance["current_response_reused"] = (
            sha(record_path) == history.get("original_record_sha256")
            and record.get("status") == "generated"
        )
    for filename, value in (("provenance.json", provenance), ("implementation-cost.json", cost)):
        ui.write_json(directory / filename, value)
    esc = ui.escape
    panel = (
        f'<iframe title="{esc(name)} · {esc(task)} 원본 구현" data-artwork="artwork.html" sandbox="allow-scripts" '
        'allow="autoplay \'none\'; camera \'none\'; microphone \'none\'; geolocation \'none\'"></iframe>'
        if status == "generated" else
        status_panel(name, task, status, record, review)
    )
    note = (
        "도면·형상은 공개 자료 기반의 개념 재구성이며 공식 시공 도면이 아닙니다."
        if task == "lotte-tower" else
        "작품은 해당 모델의 실제 응답입니다." if status == "generated" else
        "현재 이 페이지는 모델의 작성·검수 상태를 안내합니다."
    )
    fee = '<button type="button" data-open-cost>구현 비용 내역</button>' if cost["kind"] != "not_measured" else ""
    original = '<a href="artwork.html" target="_blank" rel="noopener">원본 구현 ↗</a>' if status == "generated" else ""
    notice = (
        "" if task != "lotte-tower" else
        repair_notice(provenance["request_log"]) if "request_log" in provenance else
        retry_notice(records / name, record))
    condition_note = (
        f'<p>최초 출력 한도: {conditions["initial_max_output_tokens"]:,} 토큰 · '
        f'최신 요청 한도: {conditions["latest_max_output_tokens"]:,} 토큰 · '
        f'추가 요청: {conditions["followup_requests"]}회.<br>'
        '최초 요청 본문은 공통이며, 이후 수정 요청과 출력 한도는 모델별로 다릅니다. '
        '최종본은 동일 조건의 일회성 성능 비교 결과로 해석할 수 없습니다.</p>'
        if conditions else ""
    )
    directory.joinpath("index.html").write_text(
        '<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{esc(name)} · {esc(task)}</title><link rel="icon" href="../../../favicon.svg">'
        '<link rel="stylesheet" href="../../portraits.css"><link rel="stylesheet" href="../../readability.css">'
        '<script src="../../viewer.js" defer></script></head><body class="viewer"><header class="viewer-bar">'
        f'<a href="../">← 모델 홈</a><span><strong>{esc(name)} · {esc(task)}</strong>'
        f'<small>{esc(LABELS.get(status, status))}</small><small>{esc(ui.cost_summary(cost))}</small></span>'
        '<div class="viewer-actions">' + ('<button type="button" data-open-prompts>프롬프트</button>' if prompts else "")
        + f'<details><summary>작성 기록</summary><section><p>{esc(model["model_id"])}</p><p>{note}</p>{condition_note}'
        + (f'<p>재시도 기록: {esc(record["retry_episode"])}</p>' if record.get("retry_episode") else "")
        + fee + f'<a href="provenance.json" target="_blank" rel="noopener">작성자·응답 기록</a>{original}'
        + '</section></details></div></header>' + notice + panel
        + ui.prompt_dialog(prompts, name, initial_first=task == "lotte-tower")
        + ui.cost_dialog(cost, name) + '</body></html>'
    )
    return provenance


def model_home(model, tasks):
    esc = ui.escape
    name = model["name"]
    cards = []
    for task, item in tasks.items():
        directory = MODELS / name / task
        preview = (
            f'<img src="{task}/preview.jpg" alt="{esc(name)}의 {esc(task)} 실제 화면" loading="lazy">'
            if (directory / "preview.jpg").exists() and item["status"] == "generated"
            else f'<div class="placeholder"><span>{task.upper()}</span><strong>{esc(TASKS[task][0])}</strong></div>'
        )
        cards.append(f'<a class="portrait-card" href="{task}/"><div class="preview">{preview}</div>'
                     f'<div class="caption"><small>{task.upper()}</small><h2>{esc(TASKS[task][0])}</h2>'
                     f'<p>{esc(TASKS[task][1])}</p><span>{esc(LABELS.get(item["status"], item["status"]) + retry_label(item))} ↗</span>'
                     f'<p class="implementation-cost">{esc(ui.cost_summary(item["implementation_cost"]))}</p></div></a>')
    from bench import line_art_pages  # the SVG line-art card (bench/line_art_pages.py), if this model has pieces
    line_art = line_art_pages.home_card_for(name)
    if line_art:
        cards.append(line_art)
    count_en, count_ko = {1: ("ONE", "한"), 2: ("TWO", "두"), 3: ("THREE", "세"), 4: ("FOUR", "네")}[len(cards)]
    (MODELS / name / "index.html").write_text(
        '<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{esc(name)} · 모델 홈</title><link rel="stylesheet" href="../portraits.css">'
        '<link rel="stylesheet" href="../readability.css"></head><body class="catalog">' + site_nav("../../", "true") +
        f'<header><a href="../">← 전체 모델</a><span>{esc(ui.family(model))}</span></header>'
        f'<main><section class="intro"><p>ONE MODEL · {count_en} EXPERIENCES</p><h1>{esc(name)}</h1>'
        f'<div>{esc(model["model_id"])}<br>이 모델의 {count_ko} 가지 항목과 작성 상태를 확인하세요. 실제 결과가 있는 항목에서 원본·프롬프트·비용을 볼 수 있습니다.</div></section>'
        '<section class="portrait-grid" style="grid-template-columns:repeat(auto-fit,minmax(min(320px,100%),1fr))">'
        + "".join(cards) + '</section></main></body></html>'
    )


def model_alias(model, target):
    """Preserve old URLs while directing visitors to the configured model."""
    assert not model.get("enabled", True), "Only inactive entries can be page aliases"
    assert target.get("enabled", True) and target["api"] in {"bedrock", "bedrock_mantle"}
    name = model["name"]
    redirects = {}
    for task in ("", *TASKS):
        directory = MODELS / name / task
        directory.mkdir(parents=True, exist_ok=True)
        relative = ("../" if not task else "../../") + target["name"] + "/"
        if task:
            relative += task + "/"
        esc = ui.escape
        directory.joinpath("index.html").write_text(
            '<!doctype html><html lang="ko"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta http-equiv="refresh" content="0;url={esc(relative)}">'
            f'<title>{esc(target["name"])} · Bedrock</title>'
            '<style>body{margin:0;padding:32px;background:#111310;color:#ece8de;'
            'font:19px/1.7 system-ui,sans-serif}a{color:#d7eb98}</style></head><body>'
            '<p>Gemma의 Bedrock 결과 페이지로 이동합니다.</p>'
            f'<a href="{esc(relative)}">{esc(target["name"])} 결과 보기</a></body></html>'
        )
        redirects[task or "home"] = relative
    entry = {
        "alias": name, "target_model": target["name"],
        "requested_model_id": target["model_id"], "provider": target["api"],
        "redirects": redirects,
    }
    ui.write_json(MODELS / name / "model.json", entry)
    return entry


def site_nav(root: str, current: str = "page") -> str:
    """The navigation bar every benchmark tab shares (docs/site.css). Model
    homes sit inside the media-art section, so they pass current="true"
    (the hub link is the current section, not the current page)."""
    links = (("index.html", "번역 품질"), ("finqa.html", "FinQA · 감사 20문항"),
             ("tatqa.html", "TAT-QA · 200문항"), ("models/", "모델이 만든 미디어아트"))
    items = "".join(f'<a href="{root}{href}"{f' aria-current="{current}"' if href == "models/" else ""}>{label}</a>'
                    for href, label in links)
    return (f'<nav class="site-nav" aria-label="벤치마크"><div class="site-nav-inner">'
            f'<a class="site-nav-brand" href="{root}index.html">LLM 벤치마크</a>'
            f'<div class="site-nav-links">{items}</div></div></nav>')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lotte-review")
    parser.add_argument("--models", help="refresh only these model/task pages, retaining all other published records")
    args = parser.parse_args(argv)
    cfg = run.load_config()
    whoami = {row["model"]: row for row in read(ROOT / "validation/self-portraits/free-expression-review.json")["artifacts"]}
    lotte = {row["model"]: row for row in read(Path(args.lotte_review))["artifacts"]} if args.lotte_review else None
    entries, cards, aliases = [], [], []
    configured = {model["name"]: model for model in cfg["models"]}
    selected = {name.strip() for name in args.models.split(",")} if args.models is not None else None
    if selected is not None and ("" in selected or not selected <= configured.keys()):
        parser.error("--models requires nonempty configured model names")
    retained = {entry["model"]: entry for entry in read(MODELS / "catalog.json")} if selected is not None else {}
    retained_aliases = {entry["alias"]: entry for entry in read(MODELS / "aliases.json")} if selected is not None else {}
    for model in cfg["models"]:
        name = model["name"]
        if selected is not None and name not in selected:
            published = retained_aliases if model.get("page_alias") else retained
            if name not in published:
                if (MODELS / name / "model.json").exists():
                    parser.error(f"Missing retained record for published model: {name}")
                continue  # Configured candidate with no published model page yet.
        if model.get("page_alias"):
            aliases.append(retained_aliases[model["name"]] if selected is not None and model["name"] not in selected
                           else model_alias(model, configured[model["page_alias"]]))
            continue
        if selected is not None and model["name"] not in selected:
            entry = retained[model["name"]]
            tasks = entry["tasks"]
        else:
            tasks = {task: task_page(model, task, whoami if task == "whoami" else lotte) for task in TASKS}
            model_home(model, tasks)
            entry = {"model": model["name"], "requested_model_id": model["model_id"], "family": ui.family(model), "tasks": tasks}
            ui.write_json(MODELS / model["name"] / "model.json", entry)
        entries.append(entry)
        esc = ui.escape
        preview_file = MODELS / model["name"] / "whoami/preview.jpg"
        preview = (
            f'<img src="{esc(model["name"])}/whoami/preview.jpg" alt="{esc(model["name"])}의 WHOAMI 실제 화면" loading="lazy">'
            if preview_file.exists() and tasks["whoami"]["status"] == "generated" else
            f'<div class="placeholder"><span>{esc(ui.family(model))}</span><strong>{esc(model["name"])}</strong></div>'
        )
        cards.append(f'<a class="portrait-card" href="{esc(model["name"])}/" data-family="{esc(ui.family(model))}" '
                     f'data-name="{esc(model["name"])}"><div class="preview">{preview}</div><div class="caption">'
                     f'<h2>{esc(model["name"])}</h2><p>WHOAMI · {esc(LABELS.get(tasks["whoami"]["status"], tasks["whoami"]["status"]))}</p>'
                     f'<p>LOTTE TOWER · {esc(LABELS.get(tasks["lotte-tower"]["status"], tasks["lotte-tower"]["status"]) + retry_label(tasks["lotte-tower"]))}</p></div></a>')
    ui.write_json(MODELS / "catalog.json", entries)
    ui.write_json(MODELS / "aliases.json", aliases)
    shutil.copy2(ROOT / "tools/lotte_tower_prompt.txt", MODELS / "lotte-tower-initial-prompt.txt")
    families = sorted({entry["family"] for entry in entries})
    lotte_entries = [entry for entry in entries if entry["tasks"]["lotte-tower"]["status"] != "not_generative"]
    failures = [entry for entry in lotte_entries if entry["tasks"]["lotte-tower"]["status"] in
                {"failed", "review_failed", "task_failed"}]
    ready_count = sum(entry["tasks"]["lotte-tower"]["status"] == "generated" for entry in lotte_entries)
    repair_count = sum(entry["tasks"]["lotte-tower"]["status"] == "review_required" for entry in lotte_entries)
    pending_count = sum(entry["tasks"]["lotte-tower"]["status"] in {"pending", "review_pending"} for entry in lotte_entries)
    unavailable_count = sum(entry["tasks"]["lotte-tower"]["status"] == "unavailable" for entry in lotte_entries)
    outcome_summary = (
        '<section class="task-outcomes" aria-label="롯데타워 구현 결과">'
        f'<p>롯데타워 {len(lotte_entries)}개 모델 · 성공 {ready_count}개 · 실패 {len(failures)}개 · '
        f'수정 필요 {repair_count}개 · 대기 {pending_count}개 · 실행 불가 {unavailable_count}개.</p>'
        '<p>생성 실패, 검수 실패, 필수 기능 미충족은 실패로 분류합니다. 실패한 결과의 프롬프트·비용·원인은 기록에 남깁니다.</p>'
        + (
            '<details><summary>실패 모델과 원인 보기</summary><ul>'
            + "".join(
                f'<li><a href="{ui.escape(entry["model"])}/lotte-tower/">{ui.escape(entry["model"])}</a>'
                f' · {ui.escape(LABELS[entry["tasks"]["lotte-tower"]["status"]])}'
                + (" (출력 한도 도달)" if entry["tasks"]["lotte-tower"]["status"] == "failed"
                   and entry["tasks"]["lotte-tower"].get("finish_reason") in ("length", "max_tokens") else "")
                + ui.escape(retry_label(entry["tasks"]["lotte-tower"])) + '</li>'
                for entry in failures
            ) + '</ul></details>' if failures else ""
        ) + '</section>'
    )
    filters = '<button type="button" data-family="all" class="active" aria-pressed="true">전체</button>' + "".join(
        f'<button type="button" data-family="{ui.escape(value)}" aria-pressed="false">{ui.escape(value)}</button>'
        for value in families
    )
    (MODELS / "index.html").write_text(
        '<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>모델별 구현 · WHOAMI / LOTTE TOWER</title><link rel="stylesheet" href="portraits.css">'
        '<link rel="stylesheet" href="readability.css"><script src="catalog.js" defer></script></head><body class="catalog">' + site_nav("../") + '<main><section class="intro"><p>MODEL / EXPERIENCE</p>'
        '<h1>하나의 모델,<br>여러 개의 화면.</h1><div>모델을 선택하고 WHOAMI 자기소개, LOTTE TOWER 3D 모델링, SVG 한 붓 라인아트(API 모델)를 확인하세요.'
        '<br>각 모델의 원본 코드·프롬프트·작성 비용을 항목별로 분리했습니다.</div>'
        '<div>롯데타워의 최초 요청 본문은 공통입니다. 최종본에는 모델별 추가 수정과 서로 다른 출력 한도가 적용됐습니다.'
        ' 최초 결과·수정본의 조건은 각 페이지의 작성 기록에서 확인하세요. '
        '<a href="lotte-tower-initial-prompt.txt">공통 최초 프롬프트 ↗</a></div>'
        '<div class="line-art-link"><strong>새 과제 · SVG 한 붓 라인아트.</strong> API 모델 34개에 세 주제를 펜을 떼지 않고 path 하나로 그리게 했습니다. <a href="line-art/">라인아트 갤러리 ↗</a></div><div class="line-art-link"><strong>새 과제 · 서울 주행 3분 영상.</strong> 각 회사의 최상위 모델과 Claude Opus 5.6·Sonnet 5.6에게 광화문에서 잠실 롯데월드타워까지 사이버캡으로 달리는 180초 영상을 그리는 코드를 쓰게 하고, 완성된 코드를 녹화했습니다. 한 번의 요청으로 받은 버전(5개 모델 중 2개 완성)과, 코딩 에이전트(Claude Code·Codex CLI)로 최대 60분 작업한 버전(5개 모두 녹화 완료)이 있습니다. <a href="seoul-drive/">한 번의 요청 ↗</a> · <a href="seoul-drive/agent/">에이전트 버전 ↗</a></div></section>'
        + outcome_summary +
        '<section class="toolbar"><label class="search"><span>모델 검색</span><input id="search" type="search" '
        'placeholder="모델 이름 검색" autocomplete="off"></label><div class="filters" aria-label="모델 계열 필터">'
        + filters + '</div></section><section class="portrait-grid">'
        + "".join(cards) + '</section><p id="empty" hidden>검색 조건에 맞는 모델이 없습니다.</p></main></body></html>'
    )
    print("Model/task pages built:", len(entries), "models,", len(TASKS), "tasks;",
          len(aliases), "compatibility aliases")


if __name__ == "__main__":
    main()
