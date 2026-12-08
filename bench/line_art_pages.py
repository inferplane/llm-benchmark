"""Publish an SVG line-art generation as a static gallery.

Kept apart from `bench/line_art.py` because that file's hash is frozen into
each generation's contract (`checker_sha256`); page changes must not touch it.
Reads only the recorded files under `results/line-art/<generation>/`:
`contract.json`, `evaluation.json`, `judgments.jsonl` and each piece's
`response.txt` / `artwork.svg`. Nothing is re-checked or re-judged here.

    uv run python3 -m bench.line_art publish --generation line-art-20261204
    uv run python3 -m bench.line_art_pages selfcheck   # published gallery vs. records
"""
import html
import re
import json
import shutil
import sys
from pathlib import Path

from bench import line_art

ROOT = line_art.ROOT
MODELS = ROOT / "docs" / "models"
OUT = MODELS / "line-art"
CATALOG = MODELS / "catalog.json"
CSS_VERSION = "20261207"

VIOLATIONS = {
    "empty_response": "빈 응답", "too_large": "40KB 초과", "not_a_single_svg_document": "SVG 문서 하나가 아님",
    "doctype_entity_or_processing_instruction": "DOCTYPE·ENTITY 사용", "invalid_xml": "XML 파싱 실패",
    "missing_svg_namespace": "SVG 네임스페이스 없음", "stray_text": "SVG 밖 텍스트",
    "viewbox_must_be_0_0_800_800": "viewBox가 0 0 800 800이 아님", "korean_title_required": "한국어 title 없음",
    "exactly_one_path_required": "path가 하나가 아님", "fill_must_be_none": "fill이 none이 아님",
    "stroke_must_be_hex_or_basic_named_color": "stroke 색 규칙 위반", "stroke_width_must_be_1_to_6": "선 굵기 1–6 위반",
    "invalid_path_data": "path 데이터 오류", "pen_lifted_more_than_one_moveto": "펜을 뗌(moveto 2회 이상)",
    "too_many_segments": "세그먼트 3,000개 초과", "outside_canvas": "캔버스 밖 좌표",
    "line_too_short": "선 길이 800 미만", "ink_coverage_out_of_range": "잉크 비율 범위 밖",
    "truncated": "출력 한도에서 잘림", "failed": "호출 실패", "missing": "생성 기록 없음", "requesting": "응답 없음",
}
AXIS_LABELS = {"line_flow": "선의 흐름", "form": "형태", "composition": "구도", "constraint_use": "한 붓 활용"}


def esc(value):
    return html.escape(str(value), quote=True)


def has_final(word):
    """Whether the last Hangul syllable has a final consonant other than ㄹ (→ 으로)."""
    for ch in reversed(word):
        if "가" <= ch <= "힣":
            final = (ord(ch) - 0xAC00) % 28
            return final not in (0, 8)
        if ch.isalnum():
            return ch.isdigit() and ch in "036"
    return False


def ro(word):
    word = re.sub(r"\s*\([^()]*\)\s*$", "", word)  # the particle follows the word before a parenthetical
    return "으로" if has_final(word) else "로"


def fixed(value, digits=2):
    """Round half up, as readers expect (3.125 → 3.13), not Python's banker-style float rounding."""
    from decimal import ROUND_HALF_UP, Decimal
    return str(Decimal(str(value)).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP))


def violation_label(code):
    head, _, detail = code.partition(":")
    if head in ("element_not_allowed", "attribute_not_allowed"):
        return ("허용되지 않은 요소 " if head == "element_not_allowed" else "허용되지 않은 속성 ") + detail
    if head.startswith("invalid_"):
        return VIOLATIONS.get(code, f"{head[8:]} 값 오류")
    if head.endswith("_has_children") or head.startswith("text_in_"):
        return f"{code} (구조 위반)"
    return VIOLATIONS.get(code, code)


def latest_judgments(generation):
    """Last successful row per (model, subject, judge, kind); failed attempts are counted separately."""
    path = line_art.judgments_path(generation)
    best, failed = {}, 0
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row.get("error") is None:
                best[(row["model"], row["subject"], row["judge"], row["kind"])] = row
            else:
                failed += 1
    return best, failed


def families(models):
    """The media-art hub's family labels (catalog first, then the same model_id rule)."""
    from tools.generate_self_portraits import family
    catalog = ({entry["model"]: entry.get("family") for entry in json.loads(CATALOG.read_text(encoding="utf-8"))}
               if CATALOG.exists() else {})
    return {name: catalog.get(name) or family(m) for name, m in models.items()}


def judge_label(judge):
    """A judge's own model name (each judge skips exactly its own model)."""
    return (judge.get("skip_for_models") or [judge["name"]])[0]


SHARED = ("prompt_sha256", "checker_sha256", "subjects", "options", "rules", "judges")


def supplements_of(generation):
    """Supplementary generations (`bench.line_art_extra`): `<generation>-<suffix>` with a contract."""
    return sorted(p.parent.name for p in line_art.RECORDS.glob(f"{generation}-*/contract.json"))


def collect(generation):
    contract = line_art.read(line_art.contract_path(generation))
    identity = contract["identity"]
    generations = [generation] + supplements_of(generation)
    evaluated, judgments, judge_failures, all_models = {}, {}, 0, {}
    for gen in generations:
        other = line_art.read(line_art.contract_path(gen))["identity"]
        assert all(other[k] == identity[k] for k in SHARED), f"{gen}: prompt/checker/rules/judges differ from {generation}"
        evaluated[gen] = line_art.read(line_art.RECORDS / gen / "evaluation.json")
        best, failed = latest_judgments(gen)
        judgments.update({(gen, *k): v for k, v in best.items()})
        judge_failures += failed
        overlap = set(all_models) & set(other["models"])
        assert not overlap, f"{gen}: models already in another generation: {sorted(overlap)}"
        all_models.update(other["models"])
    evaluation = evaluated[generation]
    judges = identity["judges"]
    family = families(all_models)
    pieces, models = [], {}
    for gen, row in ((g, r) for g in generations for r in evaluated[g]["rows"]):
        model, subject = row["model"], row["subject"]
        applicable = [j["name"] for j in judges if model not in (j.get("skip_for_models") or ())]
        piece = {**{k: row.get(k) for k in ("model", "subject", "status", "passed", "violations", "cost_usd",
                                            "tokens_out", "truncated")},
                 "metrics": row.get("metrics") or {}, "judges": {}, "error_code": None, "generation": gen}
        if row["status"] == "failed":
            record = line_art.read(line_art.piece_dir(gen, model, subject) / "record.json")
            piece["error_code"] = (record.get("error") or {}).get("code") or (record.get("error") or {}).get("type")
        for judge in applicable:
            rec = judgments.get((gen, model, subject, judge, "recognition"))
            rub = judgments.get((gen, model, subject, judge, "rubric"))
            piece["judges"][judge] = {"choice": rec and rec["choice"], "correct": rec and rec["correct"],
                                      "scores": rub and rub["scores"]}
        means = [sum(s.values()) / len(s) for s in (v["scores"] for v in piece["judges"].values()) if s]
        piece["rubric_mean"] = round(sum(means) / len(means), 3) if means else None
        pieces.append(piece)
        m = models.setdefault(model, {"model": model, "family": family.get(model, ""), "passed": 0, "pieces": 0,
                                      "recognized": 0, "recognition_possible": 0, "recognition_judged": 0,
                                      "rubric": [], "cost_usd": 0.0, "tokens_out": 0, "judges": applicable,
                                      "generation": gen})
        m["pieces"] += 1
        m["passed"] += bool(piece["passed"])
        m["cost_usd"] += piece["cost_usd"] or 0
        m["tokens_out"] += piece["tokens_out"] or 0
        m["recognition_possible"] += len(applicable)
        for verdict in piece["judges"].values():
            if verdict["correct"] is not None:
                m["recognition_judged"] += 1
                m["recognized"] += bool(verdict["correct"])
        if piece["rubric_mean"] is not None:
            m["rubric"].append(piece["rubric_mean"])
    for m in models.values():
        scores = m.pop("rubric")
        m["rubric_mean"] = round(sum(scores) / len(scores), 3) if scores else None
        m["rubric_pieces"] = len(scores)
        m["recognition_rate"] = round(m["recognized"] / m["recognition_possible"], 4) if m["recognition_possible"] else None
        m["cost_usd"] = round(m["cost_usd"], 6)
    responded = {p["model"] for p in pieces if p["status"] == "generated"}
    ranked = sorted(models.values(), key=lambda m: (m["model"] not in responded, -m["passed"], -(m["recognition_rate"] or 0),
                                                    -(m["rubric_mean"] or 0), m["cost_usd"], m["model"]))
    notes_path = line_art.RECORDS / generation / "notes.json"
    notes = line_art.read(notes_path)["models"] if notes_path.exists() else {}
    for m in models.values():
        m["note"] = notes.get(m["model"])
    cfg = line_art.run.load_config()
    judge_cost = sum(line_art.judge_spent(g, line_art.rejudge.judges_of(cfg)) for g in generations)
    return {
        "generation": generation, "supplements": generations[1:], "frozen_at": contract["frozen_at"], "identity_sha256": contract["identity_sha256"],
        "evaluated_at": evaluation["evaluated_at"], "subjects": identity["subjects"], "options": identity["options"],
        "rules": identity["rules"], "judges": judges, "excluded_models": identity["excluded_models"],
        "totals": {"models": len(models), "pieces": len(pieces), "passed": sum(p["passed"] for p in pieces),
                   "fenced": sum(bool(p["metrics"].get("fence_stripped")) for p in pieces),
                   "fenced_passed": sum(bool(p["metrics"].get("fence_stripped")) and bool(p["passed"]) for p in pieces),
                   "generation_cost_usd": round(sum(m["cost_usd"] for m in models.values()), 4),
                   "judge_cost_usd": round(judge_cost, 4), "judge_failed_attempts": judge_failures,
                   "judgments_missing": sum(1 for p in pieces if p["passed"] for v in p["judges"].values()
                                            if v["correct"] is None or v["scores"] is None)},
        "models": ranked, "pieces": pieces,
    }


def agreement(data):
    """How the two judges compare on pieces both of them graded (none if only one judge)."""
    import statistics
    names = [j["name"] for j in data["judges"]]
    if len(names) != 2:
        return None
    a, b = names
    both = [p for p in data["pieces"] if p["passed"] and all((p["judges"].get(n) or {}).get("scores") for n in names)]
    if len(both) < 3:
        return None
    mean = lambda p, n: sum(p["judges"][n]["scores"].values()) / len(line_art.AXES)
    family = {m["model"]: m["family"] for m in data["models"]}
    gaps = {}
    for p in both:
        gaps.setdefault(family[p["model"]], []).append(mean(p, a) - mean(p, b))
    return {"judges": [a, b], "pieces": len(both),
            "recognition_agree": sum(p["judges"][a]["correct"] == p["judges"][b]["correct"] for p in both),
            "rubric_mean": [round(statistics.mean(mean(p, n) for p in both), 3) for n in names],
            "rubric_pearson": round(statistics.correlation([mean(p, a) for p in both], [mean(p, b) for p in both]), 3),
            "gap_by_family": {k: {"pieces": len(v), "mean_gap": round(statistics.mean(v), 3)} for k, v in sorted(gaps.items())}}


def nav(root="../../"):
    links = (("index.html", "번역 품질"), ("finqa.html", "FinQA · 감사 20문항"),
             ("tatqa.html", "TAT-QA · 200문항"), ("models/", "모델이 만든 미디어아트"))
    current = ' aria-current="true"'
    items = "".join(f'<a href="{root}{href}"{current if href == "models/" else ""}>{label}</a>'
                    for href, label in links)
    return ('<nav class="site-nav" aria-label="벤치마크"><div class="site-nav-inner">'
            f'<a class="site-nav-brand" href="{root}index.html">LLM 벤치마크</a>'
            f'<div class="site-nav-links">{items}</div></div></nav>')


def pct(value):
    return "—" if value is None else f"{value * 100:.0f}%"


def scoreboard(data):
    rows = []
    for rank, m in enumerate(data["models"], 1):
        rank, cost = (rank, f'${m["cost_usd"]:.4f}') if m["tokens_out"] else ("—", "—")
        rubric = "—" if m["rubric_mean"] is None else fixed(m["rubric_mean"])
        remark = " · ".join(part for part in (
            "" if len(m["judges"]) == len(data["judges"]) else "단일 판정",
            '<a href="#notes">실행 기록</a>' if m.get("note") else "") if part)
        rows.append(
            f'<tr><td>{rank}</td><th scope="row">{esc(m["model"])}</th><td>{esc(m["family"])}</td>'
            f'<td>{m["passed"]}/{m["pieces"]}</td>'
            f'<td>{m["recognized"]}/{m["recognition_possible"]} <small>({pct(m["recognition_rate"])})</small></td>'
            f'<td>{rubric} <small>(n={m["rubric_pieces"]})</small></td>'
            f'<td>{cost}</td><td>{m["tokens_out"]:,}</td>'
            f'<td>{remark}</td></tr>')
    return ('<div class="scroll"><table class="board"><caption>응답한 모델 먼저, 규칙 통과 → 주제 인식률 → 루브릭 평균 → 생성 비용 낮은 순</caption>'
            '<thead><tr><th>#</th><th>모델</th><th>계열</th><th>규칙 통과</th><th>주제 인식</th>'
            '<th>루브릭 평균(1–5)</th><th>생성 비용</th><th>출력 토큰</th><th>비고</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>')


def piece_card(piece, subject, judge_names, labels, prefix="", card_heading=None):
    """One artwork card; `prefix` reaches the gallery's pieces/ from another page, `card_heading` replaces the model name."""
    model, key = piece["model"], piece["subject"]
    base = f'{prefix}pieces/{esc(model)}/{esc(key)}'
    raw = (f' · <a href="{base}.txt">원본 응답</a>' if piece["status"] == "generated" else "")
    usage = (f'${fixed(piece["cost_usd"], 4)} · 출력 {piece["tokens_out"]:,} 토큰' if piece["tokens_out"]
             else "응답 없음 · 비용 —")
    if piece["passed"]:
        title = piece["metrics"].get("title") or ""
        visual = (f'<img src="{base}.svg" width="800" height="800" loading="lazy" '
                  f'alt="{esc(model)}의 {esc(subject["title"])} 라인아트. 모델이 붙인 제목: {esc(title)}">')
        lines = []
        for judge in judge_names:
            verdict = piece["judges"].get(judge)
            if verdict is None:
                lines.append(f'<li>{esc(labels[judge])} · 자기 모델이라 판정 제외</li>')
                continue
            mark = "—" if verdict["correct"] is None else ("✓ 인식" if verdict["correct"] else f'✗ “{esc(verdict["choice"])}”{ro(verdict["choice"])} 봄')
            scores = verdict["scores"]
            score_text = " · ".join(f'{AXIS_LABELS[a]} {scores[a]}' for a in line_art.AXES) if scores else "루브릭 없음"
            lines.append(f'<li>{esc(labels[judge])} · {mark}<br><small>{score_text}</small></li>')
        fence = ('<p><small>코드 펜스로 감싼 응답(프롬프트 위반, 검사기는 펜스를 벗겨 검사)</small></p>'
                 if piece["metrics"].get("fence_stripped") else "")
        detail = (f'<p class="la-title">“{esc(title)}”</p>{fence}<ul class="la-judges">{"".join(lines)}</ul>'
                  f'<p><small>선 길이 {int(fixed(piece["metrics"].get("length", 0), 0)):,} · 세그먼트 {piece["metrics"].get("segments")}'
                  f' · 잉크 {fixed(piece["metrics"].get("ink", 0) * 100, 1)}%</small></p>')
    else:
        reasons = "".join(f"<li>{esc(violation_label(v))}</li>" for v in piece["violations"])
        if piece["metrics"].get("fence_stripped"):
            reasons += "<li>코드 펜스로 감싼 응답(프롬프트 위반, 검사기는 펜스를 벗겨 검사)</li>"
        if piece.get("error_code"):
            reasons += f"<li><code>{esc(piece['error_code'])}</code></li>"
        heading = "규칙 위반" if piece["status"] == "generated" and not piece["truncated"] else "생성 실패"
        visual = f'<div class="la-violation"><span>{heading}</span><ul>{reasons}</ul></div>'
        detail = ""
    return (f'<article class="la-card{" la-failed" if not piece["passed"] else ""}" data-model="{esc(model)}">'
            f'<div class="la-art">{visual}</div><div class="caption"><h3>{esc(card_heading or model)}</h3>{detail}'
            f'<p><small>{usage}{raw}</small></p></div></article>')


def judge_failure_text(totals):
    failed, missing = totals["judge_failed_attempts"], totals["judgments_missing"]
    if not failed and not missing:
        return "판정 실패·누락은 없습니다."
    return f"판정 호출 실패 {failed}건은 재시도로 채웠고, 남은 누락 판정은 {missing}건입니다."


def agreement_item(data, labels):
    agr = data.get("agreement")
    if not agr:
        return ""
    a, b = agr["judges"]
    gaps = " · ".join(f'{esc(k)} {"+" if v["mean_gap"] >= 0 else "−"}{fixed(abs(v["mean_gap"]))}(n={v["pieces"]})' for k, v in agr["gap_by_family"].items())
    return (f'<li><strong>판정 모델 간 일치.</strong> 두 모델이 모두 판정한 작품 {agr["pieces"]}개 중 '
            f'{agr["recognition_agree"]}개에서 주제 인식 결과가 일치했고, 루브릭 평균은 {esc(labels[a])} {fixed(agr["rubric_mean"][0])} · '
            f'{esc(labels[b])} {fixed(agr["rubric_mean"][1])}, 피어슨 상관 {fixed(agr["rubric_pearson"], 3)}입니다. '
            f'계열별 점수 차({esc(labels[a])} − {esc(labels[b])}): {gaps}. 판정 모델과 같은 계열 후보에 유리한 편향은 '
            '보정하지 않았으니 근소한 순위 차는 해석에 주의하세요.</li>')


def notes_section(data):
    items = "".join(f'<li><strong>{esc(m["model"])}.</strong> {esc(m["note"])}</li>' for m in data["models"] if m.get("note"))
    if not items:
        return ""
    return ('<section class="la-method" id="notes"><h2>실행 기록</h2>'
            '<p>게시 전에 기록한 실패 원인과 계정 경로입니다. 받은 응답은 다시 요청하거나 고치지 않았고, '
            '응답을 받지 못한 요청만 다시 보냈습니다.</p>'
            f'<ul>{items}</ul></section>')


def page(data):
    totals = data["totals"]
    judge_names = [j["name"] for j in data["judges"]]
    labels = {j["name"]: judge_label(j) for j in data["judges"]}
    order = {m["model"]: i for i, m in enumerate(data["models"])}
    sections = []
    for key, subject in data["subjects"].items():
        pieces = sorted((p for p in data["pieces"] if p["subject"] == key),
                        key=lambda p: (not p["passed"], order[p["model"]]))
        passed = sum(p["passed"] for p in pieces)
        sections.append(
            f'<section class="la-subject" id="{esc(key)}"><h2>{esc(subject["title"])}</h2>'
            f'<p>요청: “{esc(subject["brief"])}” · 규칙 통과 {passed}/{len(pieces)}</p>'
            f'<div class="la-grid">{"".join(piece_card(p, subject, judge_names, labels) for p in pieces)}</div></section>')
    rules = data["rules"]
    toc = " · ".join(f'<a href="#{esc(k)}">{esc(s["title"])}</a>' for k, s in data["subjects"].items())
    options = ", ".join(esc(o) for o in data["options"])
    return (
        '<!doctype html><html lang="ko"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>한 붓 라인아트 · 모델이 만든 미디어아트</title><link rel="icon" href="../../favicon.svg">'
        f'<link rel="stylesheet" href="../portraits.css?v={CSS_VERSION}"><link rel="stylesheet" href="../readability.css">'
        f'<link rel="stylesheet" href="line-art.css?v={CSS_VERSION}"></head><body class="catalog">{nav()}<main>'
        '<p class="la-crumb"><a href="../">← 모델이 만든 미디어아트</a></p>'
        '<section class="intro"><p>SVG / ONE STROKE</p><h1>펜을 떼지 않고,<br>세 장면을 그리다.</h1>'
        f'<div>{totals["models"]}개 모델에 같은 한국어 프롬프트로 세 주제를 요청했습니다. 응답은 path 하나, '
        f'moveto 하나뿐인 SVG여야 하며, 규칙을 어긴 응답은 고치지 않고 위반으로 남겼습니다. '
        f'단, 프롬프트는 코드 펜스를 금지했지만 검사기는 응답 전체를 감싼 펜스 하나와 XML 선언을 벗겨 내고 검사합니다'
        f'(펜스를 쓴 응답 {totals["fenced"]}개, 그중 통과 {totals["fenced_passed"]}개). '
        f'모델×주제마다 한 번 생성했고, 응답을 받지 못한 전송 오류(throttling 등)만 다시 요청했습니다. <a href="prompt.txt">공통 프롬프트 ↗</a> · '
        f'<a href="results.json">전체 결과 JSON ↗</a></div>'
        f'<div>작품 {totals["pieces"]}개 중 {totals["passed"]}개 규칙 통과 · 생성 비용 ${totals["generation_cost_usd"]:.2f}'
        f' · 판정 비용 ${totals["judge_cost_usd"]:.2f} · 주제: {toc}</div></section>'
        '<section class="la-method"><h2>평가 방법</h2><ul>'
        f'<li><strong>규칙 검사(결정적).</strong> 캔버스 viewBox 0 0 {rules["canvas"]} {rules["canvas"]}, '
        'svg·g·path·title·desc 요소만 허용, 한국어 title, fill none, 단색 stroke, '
        f'선 굵기 {rules["stroke_range"][0]:g}–{rules["stroke_range"][1]:g}, 세그먼트 {rules["max_segments"]:,}개 이하, '
        f'{rules["max_bytes"] // 1000}KB 이하, 선 길이 {rules["min_length"]:g} 이상, '
        f'잉크 비율 {rules["ink_range"][0] * 100:g}–{rules["ink_range"][1] * 100:g}%.</li>'
        f'<li><strong>주제 인식.</strong> 판정 모델에게 렌더링한 PNG와 보기 8개({options})를 섞어 보여 주고 하나를 고르게 했습니다. '
        '무작위로 고르면 12.5%입니다. 규칙 위반 작품은 인식 실패로 셉니다.</li>'
        '<li><strong>루브릭.</strong> 선의 흐름, 형태, 구도, 한 붓 활용을 1–5점으로 매겼습니다. '
        '평균은 규칙을 통과한 작품만으로 내며, 작품 수(n)를 함께 표시합니다.</li>'
        f'<li><strong>판정 모델.</strong> {", ".join(esc(labels[n]) for n in judge_names)}(추론 effort low). 작가 이름은 보여 주지 않았고, '
        '각 판정 모델은 자기 작품을 판정하지 않습니다. 그래서 두 판정 모델의 작품은 상대 모델 하나만 판정했습니다(“단일 판정”).</li>'
        '<li><strong>이 페이지의 그림은 모델이 쓴 SVG 원본</strong>이고, 판정 모델은 같은 path를 벤치마크 자체 래스터라이저로 그린 '
        'PNG를 봤습니다. 선 굵기와 곡선 근사가 브라우저 렌더와 미세하게 다를 수 있습니다.</li>'
        + agreement_item(data, labels) +
        '<li><strong>한계.</strong> 주제 3개, 모델당 1회 생성이라 표본이 작습니다. 루브릭은 LLM 판정이며 사람 평가가 아닙니다. '
        + judge_failure_text(totals) + '</li>'
        '</ul></section>'
        f'<section><h2>모델별 결과</h2>{scoreboard(data)}</section>' + notes_section(data) + "".join(sections)
        + f'<p class="la-foot">실행 {esc(data["generation"])}'
          + "".join(f" · 보충 실행 {esc(g)}" for g in data["supplements"])
          + f' · contract {esc(data["identity_sha256"][:12])} · '
          f'평가 {esc(data["evaluated_at"])}</p></main></body></html>')


CSS = """/* SVG line-art gallery (bench/line_art_pages.py). Shares the media-art hub's
   portraits.css; only the square artwork cards and the scoreboard are new. */
.la-crumb { margin: 18px 0 0; }
.la-crumb a, .la-card a, .la-method a { color: var(--accent); text-decoration: underline; text-underline-offset: 4px; }
.la-method { border-top: 1px solid var(--line); padding: 8px 0 12px; }
.la-method li { margin: 6px 0; color: var(--muted); }
.la-method strong { color: var(--ink); }
.scroll { overflow: auto; margin: 16px 0 36px; }
.board { border-collapse: collapse; background: var(--site-surface); min-width: 860px; width: 100%; }
.board caption { text-align: left; color: var(--muted); padding: 0 0 8px; }
.board th, .board td { padding: 9px 12px; border: 1px solid var(--line); text-align: left; font-variant-numeric: tabular-nums; }
.board thead th { background: var(--site-soft); }
.board small { color: var(--muted); font-size: inherit; }
.la-subject { border-top: 1px solid var(--line); padding-top: 8px; margin-top: 28px; }
.la-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 24px 20px; margin-top: 18px; }
.la-card { background: var(--site-surface); border: 1px solid var(--line); border-radius: var(--site-radius); overflow: hidden; }
.la-art { aspect-ratio: 1; background: #fff; border-bottom: 1px solid var(--line); }
.la-art img { display: block; width: 100%; height: 100%; }
.la-violation { height: 100%; padding: 22px; background: var(--site-soft); overflow: auto; }
.la-violation code { overflow-wrap: anywhere; }
.la-violation span { letter-spacing: .08em; color: var(--accent); font-weight: 650; }
.la-card h3 { margin: 4px 0; font-size: 21px; overflow-wrap: anywhere; }
.la-title { color: var(--ink); }
.la-judges { list-style: none; padding: 0; margin: 6px 0; }
.la-judges li { margin: 4px 0; }
.la-card small { color: var(--muted); font-size: inherit; }
.la-foot { color: var(--muted); margin-top: 40px; }
.la-stats { list-style: none; padding: 0; margin: 4px 0 0; color: var(--muted); line-height: 1.8; max-width: 900px; }
.la-stats strong { color: var(--ink); }
.la-stats small { font-size: inherit; }
@media (max-width: 900px) { .la-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 560px) { .la-grid { grid-template-columns: 1fr; } }
"""


CARD_MARK = 'data-task="line-art"'
HOME_WORDS = (("ONE MODEL · TWO EXPERIENCES", "ONE MODEL · THREE EXPERIENCES"), ("두 가지 항목", "세 가지 항목"))


def model_pieces(data, name):
    order = list(data["subjects"])
    return sorted((p for p in data["pieces"] if p["model"] == name), key=lambda p: order.index(p["subject"]))


def home_card(data, name):
    """The line-art card on a model's home page (docs/models/<model>/index.html); "" if the model has no pieces.

    `tools/model_pages.py::model_home` calls this through `home_card_for` so a rebuilt home page keeps the card."""
    m = next((m for m in data["models"] if m["model"] == name), None)
    if m is None:
        return ""
    pieces = model_pieces(data, name)
    passed = [p for p in pieces if p["passed"]]
    if passed:
        subject = data["subjects"][passed[0]["subject"]]["title"]
        preview = (f'<img src="../line-art/pieces/{esc(name)}/{esc(passed[0]["subject"])}.svg" '
                   f'alt="{esc(name)}의 {esc(subject)} 라인아트" loading="lazy" style="object-fit:contain;background:#fff">')
    else:
        reason = "규칙 통과 작품 없음" if any(p["status"] == "generated" for p in pieces) else "응답 없음"
        preview = f'<div class="placeholder"><span>LINE-ART</span><strong>{reason}</strong></div>'
    cost = f'생성 ≈ ${fixed(m["cost_usd"], 4)}' if m["tokens_out"] else "비용 —"
    status = f'규칙 통과 {m["passed"]}/{m["pieces"]}' if m["tokens_out"] else "응답 없음"
    return (f'<a class="portrait-card" {CARD_MARK} href="line-art/"><div class="preview">{preview}</div>'
            '<div class="caption"><small>LINE-ART</small><h2>펜을 떼지 않고 그리다.</h2>'
            '<p>세 주제를 path 하나로 그린 SVG 한 붓 라인아트</p>'
            f'<span>{status} ↗</span><p class="implementation-cost">{cost}</p></div></a>')


def home_card_for(name, out=OUT):
    path = out / "results.json"
    return home_card(json.loads(path.read_text(encoding="utf-8")), name) if path.exists() else ""


def patch_home(text, card):
    """Put `card` into a model home page in place of any earlier line-art card (idempotent)."""
    text = re.sub(r'<a class="portrait-card" ' + re.escape(CARD_MARK) + r' href="line-art/">.*?</a>', "", text, flags=re.S)
    if not card:
        return text
    assert text.count("</section></main>") == 1, "unexpected model home layout"
    for old, new in HOME_WORDS:
        text = text.replace(old, new)
    return text.replace("</section></main>", card + "</section></main>")


def model_page(data, name):
    """docs/models/<model>/line-art/index.html: one model's three pieces, linked from its home page."""
    judge_names = [j["name"] for j in data["judges"]]
    labels = {j["name"]: judge_label(j) for j in data["judges"]}
    rank, m = next((i, m) for i, m in enumerate(data["models"], 1) if m["model"] == name)
    cards = "".join(piece_card(p, data["subjects"][p["subject"]], judge_names, labels,
                               prefix="../../line-art/", card_heading=data["subjects"][p["subject"]]["title"])
                    for p in model_pieces(data, name))
    responded = bool(m["tokens_out"])
    judges = len(m["judges"])
    if not responded:
        about = ('세 요청 모두 응답을 받지 못해 작품이 없습니다. 원인은 아래 실행 기록에 있습니다.')
        stats = ['<li><strong>생성 비용</strong> —</li>',
                 '<li><strong>순위</strong> 없음(응답 없음)</li>']
    else:
        about = (f'{data["totals"]["models"]}개 모델에 공통으로 보낸 한국어 프롬프트로 세 주제를 요청했습니다. '
                 '응답은 path 하나, moveto(펜을 새 위치에 내려놓는 명령) 하나로 그린 SVG여야 하며, '
                 '규칙을 어긴 응답은 고치지 않고 위반으로 남겼습니다.')
        rubric = (f'{fixed(m["rubric_mean"])}/5 <small>(규칙 통과 작품 {m["rubric_pieces"]}개 평균)</small>'
                  if m["rubric_mean"] is not None else '없음 <small>(규칙 통과 작품 없음)</small>')
        stats = [
            f'<li><strong>규칙 통과</strong> {m["passed"]}/{m["pieces"]}</li>',
            f'<li><strong>주제 인식</strong> {m["recognized"]}/{m["recognition_possible"]} '
            f'<small>(작품 {m["pieces"]}개 × 판정 모델 {judges}개, 규칙 위반 작품은 인식 실패로 계산)</small></li>',
            f'<li><strong>루브릭 평균</strong> {rubric}</li>',
            f'<li><strong>생성 비용</strong> ${fixed(m["cost_usd"], 4)} · 출력 {m["tokens_out"]:,} 토큰</li>',
            f'<li><strong>순위</strong> 응답한 {sum(bool(x["tokens_out"]) for x in data["models"])}개 모델 중 {rank}위 <small>(응답한 모델 먼저, 규칙 통과 → 주제 인식률 → 루브릭 평균 → 생성 비용 낮은 순)</small></li>']
    if judges != len(data["judges"]):
        stats.append(f'<li>이 모델은 이 과제의 판정 모델이기도 해서 자기 작품은 판정하지 않았습니다. 판정은 '
                     f'{esc(labels[m["judges"][0]])} 한 모델만 맡았고, 그래서 주제 인식 분모가 {m["recognition_possible"]}입니다.</li>')
    note = f'<div><strong>실행 기록.</strong> {esc(m["note"])}</div>' if m.get("note") else ""
    return (
        '<!doctype html><html lang="ko"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{esc(name)} · 한 붓 라인아트</title><link rel="icon" href="../../../favicon.svg">'
        f'<link rel="stylesheet" href="../../portraits.css?v={CSS_VERSION}"><link rel="stylesheet" href="../../readability.css">'
        f'<link rel="stylesheet" href="../../line-art/line-art.css?v={CSS_VERSION}"></head><body class="catalog">{nav("../../../")}<main>'
        f'<p class="la-crumb"><a href="../">← {esc(name)} 모델 홈</a> · <a href="../../line-art/">전체 라인아트 갤러리</a></p>'
        f'<section class="intro"><p>SVG / ONE STROKE</p><h1>{esc(name)}의<br>한 붓 라인아트.</h1>'
        f'<div>{about} <a href="../../line-art/prompt.txt">공통 프롬프트 ↗</a></div>'
        f'<ul class="la-stats">{"".join(stats)}</ul>'
        '<div>평가 방법과 판정 모델 간 편차는 <a href="../../line-art/">전체 갤러리</a>에 있습니다.</div>'
        f'{note}</section><section class="la-subject"><h2>세 주제의 {"작품" if responded else "결과"}</h2><div class="la-grid">{cards}</div></section>'
        f'<p class="la-foot">실행 {esc(m["generation"])} · contract {esc(data["identity_sha256"][:12])}</p></main></body></html>')


def publish_model_pages(data):
    """Each model with a home page gets line-art/index.html and a home card; models without one stay gallery-only."""
    done = []
    for m in data["models"]:
        home = MODELS / m["model"] / "index.html"
        if not home.exists():
            continue
        (home.parent / "line-art").mkdir(exist_ok=True)
        (home.parent / "line-art" / "index.html").write_text(model_page(data, m["model"]), encoding="utf-8")
        home.write_text(patch_home(home.read_text(encoding="utf-8"), home_card(data, m["model"])), encoding="utf-8")
        done.append(m["model"])
    return done


def publish(generation, out=None):
    assert out or generation.startswith("line-art-"), "pilot generations are not published to docs/"
    out = Path(out) if out else OUT
    data = collect(generation)
    data["agreement"] = agreement(data)
    if out.exists():
        shutil.rmtree(out / "pieces", ignore_errors=True)
    for piece in data["pieces"]:
        folder = line_art.piece_dir(piece["generation"], piece["model"], piece["subject"])
        target = out / "pieces" / piece["model"]
        target.mkdir(parents=True, exist_ok=True)
        if (folder / "response.txt").exists():
            shutil.copy2(folder / "response.txt", target / f'{piece["subject"]}.txt')
        if piece["passed"]:
            shutil.copy2(folder / "artwork.svg", target / f'{piece["subject"]}.svg')
    shutil.copy2(line_art.PROMPT, out / "prompt.txt")
    shutil.copy2(line_art.contract_path(generation), out / "contract.json")
    for supplement in data["supplements"]:
        shutil.copy2(line_art.contract_path(supplement), out / f"contract-{supplement}.json")
    if (line_art.RECORDS / generation / "notes.json").exists():
        shutil.copy2(line_art.RECORDS / generation / "notes.json", out / "notes.json")
    (out / "results.json").write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (out / "line-art.css").write_text(CSS, encoding="utf-8")
    (out / "index.html").write_text(page(data), encoding="utf-8")
    if out == OUT:
        pages = publish_model_pages(data)
        print(f"model pages: {len(pages)} homes carry the line-art card")
    print(f"published {generation}: {data['totals']['passed']}/{data['totals']['pieces']} passing pieces → {out}")
    return data


def selfcheck(out=OUT):
    data = json.loads((out / "results.json").read_text(encoding="utf-8"))
    generations = [data["generation"]] + data["supplements"]
    assert data["supplements"] == supplements_of(data["generation"]), "a supplement is missing from the gallery"
    rows = [(g, r) for g in generations for r in line_art.read(line_art.RECORDS / g / "evaluation.json")["rows"]]
    assert len(rows) == len(data["pieces"]) == data["totals"]["pieces"]
    page_text = (out / "index.html").read_text(encoding="utf-8")
    for generation, row in rows:
        svg = out / "pieces" / row["model"] / f'{row["subject"]}.svg'
        assert svg.exists() == bool(row["passed"]), f"{svg}: published SVG must match the rule verdict"
        if row["passed"]:
            source = line_art.piece_dir(generation, row["model"], row["subject"]) / "artwork.svg"
            assert svg.read_bytes() == source.read_bytes(), f"{svg}: differs from the recorded artwork"
            assert line_art.check_svg(svg.read_text(encoding="utf-8"))["passed"], f"{svg}: fails the checker"
            assert f'pieces/{row["model"]}/{row["subject"]}.svg' in page_text
    for m in data["models"]:
        assert m["recognized"] <= m["recognition_judged"] <= m["recognition_possible"], m["model"]
    assert page_text.count('class="site-nav"') == 1
    if out == OUT:
        check_model_pages(data)
    print(f"line_art_pages selfcheck passed ({data['totals']['passed']}/{data['totals']['pieces']} pieces)")


def resolved(page, text):
    """Every local src/href in `text` (relative to `page`) names an existing file."""
    for ref in re.findall(r'(?:src|href)="([^"]+)"', text):
        ref = ref.split("#")[0].split("?")[0]
        if not ref or ref.startswith(("http:", "https:", "mailto:")):
            continue
        target = (page.parent / ref).resolve()
        target = target / "index.html" if ref.endswith("/") or target.is_dir() else target
        assert target.exists(), f"{page}: broken link {ref}"


def check_model_pages(data):
    homes = 0
    for m in data["models"]:
        home = MODELS / m["model"] / "index.html"
        sub_page = MODELS / m["model"] / "line-art" / "index.html"
        if not home.exists():
            assert not sub_page.exists(), f"{sub_page}: model has no home page"
            continue
        text = home.read_text(encoding="utf-8")
        card = home_card(data, m["model"])
        assert text.count(CARD_MARK) == 1 and card in text, f"{home}: line-art card missing or stale"
        assert patch_home(text, card) == text, f"{home}: patch is not idempotent"
        assert "THREE EXPERIENCES" in text and "세 가지 항목" in text, f"{home}: item count wording"
        assert sub_page.read_text(encoding="utf-8") == model_page(data, m["model"]), f"{sub_page}: stale"
        resolved(home, card)
        resolved(sub_page, sub_page.read_text(encoding="utf-8"))
        homes += 1
    print(f"line-art model pages ok ({homes} homes)")


if __name__ == "__main__":
    if sys.argv[1:] == ["selfcheck"]:
        selfcheck()
    else:
        sys.exit("usage: python3 -m bench.line_art_pages selfcheck (publish via bench.line_art publish)")
