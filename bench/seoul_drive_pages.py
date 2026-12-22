"""Publish a Seoul drive generation to ``docs/models/seoul-drive/``.

Separate from ``bench/seoul_drive.py`` so page changes never touch the frozen
generation contract (which hashes that module). Copies each model's first
response unchanged (``artwork.html``), its recorded ``video.mp4``, poster and
chunk-start frames, and writes the comparison hub plus one page per model.
Supplement generations (``bench.seoul_drive_extra``, ``<gen>-<suffix>``) are
merged into the parent's pages after asserting that everything but the roster
is equal; always publish the parent generation.

Publish the agent edition first: the single-request hub's same-time table also
shows its models, read from the published ``agent/results.json``.

    uv run python3 -m bench.seoul_drive_pages publish --generation seoul-drive-agent-20261215   # → agent/
    uv run python3 -m bench.seoul_drive_pages publish --generation seoul-drive-20261215
    uv run python3 -m bench.seoul_drive_pages selfcheck
"""
import argparse
import html
import re
import shutil
from pathlib import Path

from bench import seoul_drive as sd
from bench import seoul_drive_extra as extra

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "models" / "seoul-drive"
CSS_VERSION = "20261222"
COMPANY = {"gpt-6.3-astra": "OpenAI", "claude-fable-5.2": "Anthropic", "kimi-k3.1": "Moonshot AI",
           "claude-opus-5.6": "Anthropic", "claude-sonnet-5.6": "Anthropic"}
CSS = """
.sd-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(560px,100%),1fr));gap:28px;margin:28px 0}
.sd-card{border:1px solid rgba(0,0,0,.16);border-radius:14px;overflow:hidden;background:rgba(0,0,0,.02)}
.sd-card video{display:block;width:100%;aspect-ratio:16/9;background:#000}
.sd-card .sd-missing{display:flex;align-items:center;justify-content:center;width:100%;aspect-ratio:16/9;box-sizing:border-box;background:#000;text-align:center;padding:24px;color:#e4e8ec;font-size:1.2rem;word-break:keep-all}
.sd-body{padding:18px 20px 22px}
.sd-body h2{margin:.1em 0 .3em;font-size:1.45rem}
.sd-body small{font-size:1.2rem;letter-spacing:.06em;text-transform:uppercase;opacity:.8}
.sd-stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:6px 18px;margin:12px 0;padding:0;list-style:none;font-size:1.2rem;word-break:keep-all}
.sd-stats b{display:block;font-size:1.2rem;opacity:.7;font-weight:600}
.sd-links a{margin-right:14px}
.sd-strip{overflow-x:auto;margin:20px 0 36px}
.sd-strip table{border-collapse:collapse;min-width:900px;width:100%}
.sd-strip th,.sd-strip td{padding:6px;text-align:left;vertical-align:top;font-size:1.2rem}
.sd-strip img{width:100%;height:auto;aspect-ratio:16/9;min-width:140px;border-radius:6px;display:block}
.sd-strip th[scope=row]{white-space:nowrap}
.sd-strip .sd-group{padding:18px 6px 8px;border-bottom:1px solid rgba(0,0,0,.25)}
.sd-strip .sd-none{word-break:keep-all;background:rgba(0,0,0,.05);border-radius:6px;padding:12px}
.sd-note{font-size:1.2rem;line-height:1.7;word-break:keep-all}
.sd-quote{white-space:pre-wrap;font-family:inherit;margin:0}
.sd-live iframe{width:100%;aspect-ratio:16/9;border:0;border-radius:12px;background:#000;display:block}
"""


def published_identity(contract):
    """The frozen identity as published: models that were never called are left out of the pages."""
    return {k: v for k, v in contract["identity"].items() if k != "unavailable_models"}


def esc(value):
    return html.escape(str(value), quote=True)


def nav(root):
    links = (("index.html", "번역 품질"), ("finqa.html", "FinQA · 감사 20문항"),
             ("tatqa.html", "TAT-QA · 200문항"), ("models/", "모델이 만든 미디어아트"))
    items = "".join(f'<a href="{root}{href}"' + (' aria-current="true"' if href == "models/" else "") + f">{label}</a>"
                    for href, label in links)
    return ('<nav class="site-nav" aria-label="벤치마크"><div class="site-nav-inner">'
            f'<a class="site-nav-brand" href="{root}index.html">LLM 벤치마크</a><div class="site-nav-links">{items}</div></div></nav>')


def head(title, prefix):
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{esc(title)}</title><link rel="icon" href="{prefix}../../favicon.svg">'
            f'<link rel="stylesheet" href="{prefix}../portraits.css?v={CSS_VERSION}"><link rel="stylesheet" href="{prefix}../readability.css">'
            f'<link rel="stylesheet" href="{prefix}seoul-drive.css?v={CSS_VERSION}"></head><body class="catalog">')


def minutes(rec):
    if rec.get("latency_s"):
        return rec["latency_s"] / 60
    if rec.get("generated_at") and rec.get("requested_at"):
        from datetime import datetime
        return (datetime.fromisoformat(rec["generated_at"]) - datetime.fromisoformat(rec["requested_at"])).total_seconds() / 60
    return None


def money(value):
    return "—" if value is None else f"${value:.2f}"


def supplements_of(generation):
    """Supplement generations with a contract, checked against the parent's."""
    parent = sd.read(sd.contract_path(generation))["identity"]
    kind = "agent" if parent.get("kind") == "agent-harness" else "single"
    found = sorted(p.parent.name for p in sd.RECORDS.glob(f"{generation}-*/contract.json"))
    for name in found:
        extra.assert_shared(kind, parent, sd.read(sd.contract_path(name))["identity"], name)
    return found


def run_ids(generation):
    return esc(generation) + "".join(f" · 보충 실행 {esc(g)}" for g in supplements_of(generation))


def supplement_results(generation):
    """The supplements' frozen identities and notes for results.json."""
    notes = lambda g: sd.read(sd.RECORDS / g / "notes.json") if (sd.RECORDS / g / "notes.json").exists() else None
    return [{"generation": g, "contract_sha256": sd.sha(sd.contract_path(g)),
             "frozen_identity": published_identity(sd.read(sd.contract_path(g))), "notes": notes(g)}
            for g in supplements_of(generation)]


def collect(generation):
    """The parent's contract and every row, the parent's models first."""
    contract, rows = collect_one(generation)
    return contract, rows + [row for g in supplements_of(generation) for row in collect_one(g)[1]]


def collect_one(generation):
    contract = sd.read(sd.contract_path(generation))
    rows = []
    for name, settings in contract["identity"]["models"].items():
        folder = sd.model_dir(generation, name)
        record = sd.read(folder / "record.json") if (folder / "record.json").exists() else {"status": "pending"}
        recording = sd.read(folder / "recording.json") if (folder / "recording.json").exists() else None
        ok = bool(recording and recording["ok"])
        if record.get("outcome_note"):
            outcome = record["outcome_note"]
        elif record["status"] != "generated":
            outcome = f"생성 실패 · {(record.get('error') or {}).get('message', record['status'])}"
        elif record.get("html") != "ok" and record.get("truncated"):
            response = folder / "response.txt"
            size = len(response.read_text(encoding="utf-8")) if response.exists() else 0
            outcome = f"출력 한도 {settings['max_output_tokens']:,} 토큰 도달 · " + (
                f"응답이 {size:,}자에서 잘려 완결된 HTML이 없음" if size else "응답 본문이 나오기 전에 한도를 모두 씀(추론에 쓰인 것으로 보임)")
        elif record.get("html") != "ok":
            outcome = f"HTML 검사 실패 · {record.get('html')}"
        elif record.get("truncated"):
            outcome = "출력 한도 도달(잘림)"
        elif not recording:
            outcome = "녹화 대기"
        elif not ok:
            aborted = next((c["report"]["aborted"] for c in recording["chunks"] if c["report"] and c["report"].get("aborted")), None)
            outcome = "녹화 실패 · " + (aborted["error"] if aborted else "구간 녹화가 끝나지 않음")
        else:
            outcome = "녹화 완료"
        frame_ms = [c["report"]["frame_ms_p50"] for c in (recording or {}).get("chunks", []) if c.get("report") and c["report"].get("frame_ms_p50")]
        rows.append({"name": name, "generation": generation, "company": COMPANY.get(name, ""), "model_id": settings["model_id"], "settings": settings,
                     "record": record, "recording": recording, "ok": ok, "outcome": outcome,
                     "cost": sd.cost_of(record, settings["prices"]) + sum(
                         sd.cost_of(sd.read(a), settings["prices"]) for a in sorted((folder / "attempts").glob("*-record.json"))),
                     "attempts": record.get("attempts", 1),
                     "tokens_out_total": (record.get("tokens_out") or 0) + sum(
                         sd.read(a).get("tokens_out") or 0 for a in sorted((folder / "attempts").glob("*-record.json"))),
                     "frame_ms_p50": sorted(frame_ms)[len(frame_ms) // 2] if frame_ms else None})
    return contract, rows


def card(row, generation):
    name, rec = row["name"], row["record"]
    media = (f'<video controls preload="metadata" playsinline poster="{esc(name)}/poster.jpg" src="{esc(name)}/video.mp4"'
             f' aria-label="{esc(name)} 모델이 렌더링한 180초 서울 주행 영상"></video>' if row["ok"]
             else f'<div class="sd-missing">{esc(row["outcome"])}</div>')
    stats = [("결과", row["outcome"]), ("출력 토큰", (f'{rec["tokens_out"]:,}' + (f' (요청 {row["attempts"]}회 합계 {row["tokens_out_total"]:,})' if row["tokens_out_total"] != rec["tokens_out"] else ""))
              if rec.get("tokens_out") else "—"),
             ("생성 비용" + (f'(요청 {row["attempts"]}회 합계)' if row["attempts"] > 1 else ""), money(row["cost"]) if rec.get("tokens_in") is not None else "—"),
             ("생성 시간", f'{minutes(rec):.1f}분' if minutes(rec) else "—"),
             ("프레임 렌더(중앙값)", f'{row["frame_ms_p50"] / 1000:.1f}초' if row["frame_ms_p50"] else "—"),
             ("호출 경로", f'{ACCOUNT_KO.get(row["settings"]["aws_profile"], row["settings"]["aws_profile"])} · effort {row["settings"]["reasoning_effort"]}'),
             ("요청 횟수", "1회" if row["attempts"] == 1 else f'{row["attempts"]}회 (1차가 무응답 타임아웃이라 같은 조건으로 1회 재요청)')]
    links = [f'<a href="{esc(name)}/">{"상세·실시간 재생" if rec.get("html") == "ok" else "상세 기록"} ↗</a>', f'<a href="{esc(name)}/prompt.txt">프롬프트 ↗</a>']
    if not row["ok"] and (AGENT_OUT / name / "video.mp4").exists():
        links.append(f'<a href="agent/{esc(name)}/">에이전트 버전 영상 ↗</a>')
    if row["record"].get("html") == "ok":
        links.append(f'<a href="{esc(name)}/artwork.html">모델 원본 HTML ↗</a>')
    return (f'<article class="sd-card" id="{esc(name)}">{media}<div class="sd-body"><small>{esc(row["company"])}</small>'
            f'<h2>{esc(name)}</h2><ul class="sd-stats">' + "".join(f"<li><b>{esc(k)}</b>{esc(v)}</li>" for k, v in stats)
            + f'</ul><p class="sd-links">{"".join(links)}</p></div></article>')


def strip_rows(rows, times, prefix=""):
    """One table row per model: its frames, or why it has no video. Never skip a model."""
    body = ""
    for row in rows:
        name = row["name"]
        if row["ok"]:
            cells = "".join(f'<td><img src="{prefix}{esc(name)}/frame-{k:02d}.jpg" alt="{esc(name)} {t}초 장면" width="1280" height="720" loading="lazy"></td>'
                            for k, t in enumerate(times))
        else:
            cells = f'<td class="sd-none" colspan="{len(times)}"><strong>영상 없음</strong> · {esc(row["outcome"])}</td>'
        body += f'<tr><th scope="row">{esc(name)}</th>{cells}</tr>'
    return body


def strip(rows, contract, agent_rows=None):
    """The same-time table. The single-request hub also passes the agent edition's rows as a second group."""
    rec = contract["identity"]["recording"]
    times = [rec["seconds"] * k // rec["chunks"] for k in range(rec["chunks"])]
    head_cells = "".join(f'<th scope="col">{t // 60}:{t % 60:02d}</th>' for t in times)
    group = lambda title, body: f'<tbody><tr><th class="sd-group" scope="rowgroup" colspan="{len(times) + 1}">{title}</th></tr>{body}</tbody>'
    note = "각 칸은 해당 구간의 첫 프레임입니다. 검은 칸은 페이드인 같은 연출일 수 있으니 영상과 함께 보세요."
    if agent_rows:
        note += " 한 번의 요청과 에이전트 버전은 작업 조건이 다르니 같은 묶음 안에서 비교하세요."
        body = (group(f"한 번의 요청 · {len(rows)}개 모델 중 {sum(r['ok'] for r in rows)}개 영상", strip_rows(rows, times))
                + group(f'<a href="agent/">에이전트 최대 60분 ↗</a> · {len(agent_rows)}개 모델 중 {sum(r["ok"] for r in agent_rows)}개 영상',
                        strip_rows(agent_rows, times, "agent/")))
    else:
        body = f"<tbody>{strip_rows(rows, times)}</tbody>"
    return (f'<section class="sd-strip" aria-label="같은 시각의 장면 비교"><h2>같은 시각, 다른 서울</h2><p class="sd-note">{note}</p>'
            f'<table><thead><tr><th scope="col">모델</th>{head_cells}</tr></thead>{body}</table></section>')


def published_agent_rows():
    """The published agent edition's models, for the single-request hub's table."""
    path = AGENT_OUT / "results.json"
    return sd.read(path)["models"] if path.exists() else None


def hub(contract, rows, generation):
    ident = contract["identity"]
    rec = ident["recording"]
    done = sum(r["ok"] for r in rows)
    total_cost = sum(r["cost"] for r in rows)
    cards = "".join(card(r, generation) for r in rows)
    method = (
        "<section class=\"la-method\"><h2>만든 방법</h2><ul>"
        f"<li><strong>한 번의 요청.</strong> 각 회사의 최상위 모델과, 뒤에 추가한 Claude Opus 5.6·Sonnet 5.6에 같은 한국어 프롬프트를 한 번 보냈습니다. 응답은 하나의 HTML 문서이며, "
        f"추론 effort {esc(ident['models'][rows[0]['name']]['reasoning_effort'])}, 출력 한도 {sd.MAX_OUTPUT_TOKENS:,} 토큰을 모든 모델에 똑같이 적용했습니다. "
        "응답은 고치거나 다시 생성하지 않았고, 재요청은 응답을 받지 못한 전송 오류만 대상으로 했습니다.</li>"
        "<li><strong>보충 실행.</strong> Claude Opus 5.6과 Sonnet 5.6은 처음 세 모델을 실행한 2026-12-15 이후에 출시돼 2026-12-22에 따로 실행했습니다. "
        "프롬프트, effort, 출력 한도, 실행 코드, 녹화기와 녹화 설정은 처음 실행과 같습니다.</li>"
        "<li><strong>시간 계약.</strong> 모델은 window.renderFrame(t)를 구현해야 하고, 같은 t에는 같은 장면을 그려야 합니다. "
        f"녹화기는 페이지의 시계와 난수를 고정한 뒤 {rec['width']}×{rec['height']}, 초당 {rec['fps']}프레임으로 이 함수를 호출하고 화면을 캡처합니다. "
        f"180초를 {rec['chunks']}구간으로 나눠 따로 렌더링한 뒤 이어 붙였습니다.</li>"
        "<li><strong>GPU 없는 렌더링.</strong> GPU 없이 headless Chromium의 SwiftShader WebGL로 그립니다. 실시간 속도는 평가하지 않습니다. 대신 프레임 하나를 그리는 데 걸린 시간을 함께 적었습니다. "
        f"한 프레임이 {rec['frame_timeout_ms'] // 1000}초를 넘으면 녹화 실패로 기록합니다.</li>"
        "<li><strong>참고 영상과의 차이.</strong> 이 과제의 계기가 된 영상(오늘코딩, “죽음을 각오한 GPT, Astra 6.3은 강력했다”)은 "
        "GPT-6.3 Astra로 만든 데모 여섯 개를 소개합니다. 영상 설명란이 인용한 X 게시물 원문(공개 oEmbed로 확인)에 따르면 "
        "고엔지역 재현은 effort max로 첫 지시 후 40분 남짓, C++ 일본 풍경 단편은 약 1시간 7분(19컷, 약 3,240만 폴리곤), "
        "미래 도시 오픈월드는 Unreal·fal·Blender로 12시간, 메시 경기 해설 영상은 30분 뒤에 나왔습니다. "
        "모두 에이전트가 도구를 쓰며 오래 작업한 결과입니다. 이 페이지는 모델마다 한 번의 응답(HTML 한 편, 실행·수정 없음)만 받은 결과라 직접 비교할 수 없습니다. "
        "같은 과제를 코딩 에이전트(Claude Code 또는 Codex CLI)로 최대 60분 작업한 결과는 <a href=\"agent/\">에이전트 버전</a>에 있습니다. "
        "YouTube 영상 자체는 봇 확인 화면 때문에 프레임을 볼 수 없었습니다. "
        '<a href="reference.json">참고 게시물 원문 ↗</a></li>'
        "<li><strong>점수 없음.</strong> 이 과제에는 LLM 판정을 붙이지 않았습니다. 영상과 같은 시각의 장면을 나란히 보고 판단하세요.</li></ul></section>")
    return (head("서울 주행 3분 · 모델이 만든 미디어아트", "") + nav("../../")
            + '<main><p class="la-crumb"><a href="../">← 모델이 만든 미디어아트</a></p><section class="intro"><p>VIDEO / 180 SECONDS</p>'
            + "<h1>광화문에서 잠실까지,<br>사이버캡으로 3분.</h1>"
            + f"<div>광화문에서 출발해 잠실 롯데월드타워에 도착하는 180초 주행 영상을, 각 모델에 Three.js/WebGL 코드 한 편으로 작성하게 했고, 완성된 코드만 녹화기로 렌더링했습니다({len(rows)}개 모델 중 {done}개). "
            + f"실제 서울처럼 보이게 하는 것이 목표이며, 지도·사진 텍스처 없이 모든 형상과 질감을 코드로 만들어야 합니다. "
            + '<a href="prompt.txt">공통 프롬프트 ↗</a> · <a href="results.json">전체 기록 JSON ↗</a>'
            + (' · <strong><a href="agent/">에이전트 60분 버전 ↗</a></strong>' if (AGENT_OUT / "index.html").exists() else "") + '</div>'
            + f"<div>모델 {len(rows)}개 중 {done}개 녹화 완료 · 생성 비용 합계 {money(total_cost)} · 실행 ID {run_ids(generation)}</div></section>"
            + method + f'<section class="sd-grid">{cards}</section>' + strip(rows, contract, published_agent_rows()) + "</main></body></html>")


def model_page(row, generation):
    name, rec = row["name"], row["record"]
    live = (f'<section class="sd-live"><h2>실시간 재생 (모델 원본 HTML)</h2><iframe src="artwork.html" sandbox="allow-scripts" '
            f'title="{esc(name)}의 원본 HTML 실시간 재생" loading="lazy"></iframe><p class="sd-note">브라우저의 실제 GPU로 재생하므로 녹화본과 속도·화질이 다를 수 있습니다.</p></section>'
            if rec.get("html") == "ok" else "")
    video = (f'<video controls preload="metadata" playsinline poster="poster.jpg" src="video.mp4" style="width:100%;border-radius:12px" '
             f'aria-label="{esc(name)} 모델이 렌더링한 180초 서울 주행 영상"></video>' if row["ok"] else f'<p class="sd-note">{esc(row["outcome"])}</p>')
    num = lambda v: f"{v:,}" if isinstance(v, int) else v
    recording = row["recording"] or {}
    facts = {"모델 ID": row["model_id"], "호출 경로": ACCOUNT_KO.get(row["settings"]["aws_profile"], row["settings"]["aws_profile"]),
             "추론 effort": row["settings"]["reasoning_effort"], "출력 한도": num(row["settings"]["max_output_tokens"]),
             "입력 토큰": num(rec.get("tokens_in")), "출력 토큰": num(rec.get("tokens_out")),
             "캐시 읽기 토큰": num(rec.get("cache_read_tokens")) if rec.get("cache_read_tokens") else None,
             "캐시 쓰기 토큰": num(rec.get("cache_write_tokens")) if rec.get("cache_write_tokens") else None,
             "요청 횟수": f'{row["attempts"]}회', "생성 비용" + ("(요청 합계)" if row["attempts"] > 1 else ""): money(row["cost"]),
             "녹화": "완료" if row["ok"] else "없음",
             "영상 크기": f'{recording["video_bytes"] / 1e6:.1f}MB' if recording.get("video_bytes") else None,
             "페이지 오류": (f'{len(recording["errors"])}건' if recording["errors"] else "없음") if "errors" in recording else None}
    rows = "".join(f"<li><b>{esc(k)}</b>{esc(v)}</li>" for k, v in facts.items() if v is not None)
    return (head(f"{name} · 서울 주행 3분", "../") + nav("../../../")
            + f'<main><p class="la-crumb"><a href="../">← 서울 주행 3분 전체 비교</a></p><section class="intro"><p>{esc(row["company"])} · VIDEO</p>'
            + f'<h1>{esc(name)}</h1><div>{esc(row["outcome"])}. <a href="prompt.txt">요청 프롬프트 ↗</a>'
            + (' · <a href="artwork.html">모델 원본 HTML ↗</a>' if rec.get("html") == "ok" else "") + "</div></section>"
            + f"<section><h2>{'녹화본 (1280×720 · 30fps · 180초)' if row['ok'] else '녹화 없음'}</h2>{video}"
            + (f'<p class="sd-note"><a href="../agent/{esc(name)}/">같은 과제를 에이전트로 완성한 영상 ↗</a></p>'
               if not row["ok"] and (AGENT_OUT / name / "video.mp4").exists() else "") + f"</section>{live}"
            + f'<section><h2>기록</h2><ul class="sd-stats">{rows}</ul></section></main></body></html>')


# ── agent-harness generation (bench.seoul_drive_agent) → docs/models/seoul-drive/agent/ ──
AGENT_OUT = OUT / "agent"
HARNESS_KO = {"claude-code": "Claude Code", "codex": "Codex CLI"}
TOOL_KO = {"MCP resource listing (no servers)": "MCP 리소스 조회(연결된 서버 없음)"}
ACCOUNT_KO = {"default": "기본 계정", "photo": "photo 계정"}
ACCOUNT_ID = re.compile(r"(?<![0-9A-Fa-f])\d{12}(?![0-9A-Fa-f])")  # AWS account IDs; hex-bounded so hashes don't match


def api_responses(folder, harness):
    """Completed model API responses, counted the same way for every harness: distinct assistant
    message ids (Claude Code stream-json) or distinct cumulative token_count totals (Codex rollout)."""
    import gzip
    import json
    if harness == "claude-code":
        path = folder / "transcript.jsonl.gz"
        if not path.exists():
            return None
        return len({e["message"]["id"] for e in map(json.loads, gzip.open(path, "rt"))
                    if e.get("type") == "assistant" and e.get("message", {}).get("id")})
    path = folder / "codex-rollout.jsonl.gz"
    if not path.exists():
        return None
    count, previous = 0, None
    for line in gzip.open(path, "rt"):
        p = json.loads(line).get("payload") or {}
        if p.get("type") == "token_count" and (p.get("info") or {}).get("last_token_usage"):
            total = json.dumps(p["info"]["total_token_usage"], sort_keys=True)
            count += total != previous
            previous = total
    return count


def agent_collect(generation):
    """The parent's contract and every row, the parent's models first."""
    contract, rows = agent_collect_one(generation)
    return contract, rows + [row for g in supplements_of(generation) for row in agent_collect_one(g)[1]]


def agent_collect_one(generation):
    contract = sd.read(sd.contract_path(generation))
    notes_path = sd.RECORDS / generation / "notes.json"
    notes = sd.read(notes_path)["models"] if notes_path.exists() else {}
    rows = []
    for name, settings in contract["identity"]["models"].items():
        folder = sd.model_dir(generation, name)
        record = sd.read(folder / "record.json") if (folder / "record.json").exists() else {"status": "pending"}
        recording = sd.read(folder / "recording.json") if (folder / "recording.json").exists() else None
        attempts = sorted(folder.glob("recording-attempt*.json"))
        ok = bool(recording and recording["ok"])
        if record["status"] == "pending":
            outcome = "실행 대기"
        elif record.get("html") != "ok":
            outcome = "결과물 없음 · artwork.html이 없음" if record.get("html") == "missing" else f"HTML 검사 실패 · {record.get('html')}"
        elif not recording:
            outcome = "녹화 대기"
        elif not ok:
            aborted = next((c["report"]["aborted"] for c in recording["chunks"] if c["report"] and c["report"].get("aborted")), None)
            outcome = "녹화 실패 · " + (aborted["error"] if aborted else "구간 녹화가 끝나지 않음")
        else:
            outcome = "녹화 완료" + (" (계약 예외: 재녹화)" if attempts else "")
        if record.get("timed_out"):
            outcome += f" · 작업 시간 {contract['identity']['wall_clock_seconds'] // 60}분 만료 시점의 파일"
        frame_ms = [c["report"]["frame_ms_p50"] for c in (recording or {}).get("chunks", []) if c.get("report") and c["report"].get("frame_ms_p50")]
        note = notes.get(name, {})
        rows.append({"name": name, "generation": generation, "company": COMPANY.get(name, ""), "model_id": settings["model_id"], "settings": settings,
                     "record": record, "recording": recording, "ok": ok, "outcome": outcome,
                     "note": note.get("summary_ko"), "ended_by": note.get("ended_by"), "recording_note": note.get("recording_ko"),
                     "busy_recording": bool(sd.read(notes_path).get("recording", {}).get("load")) if notes_path.exists() else False,
                     "recording_attempts": 1 + len(attempts), "attempt_files": [a.name for a in attempts],
                     "api_responses": api_responses(folder, settings["harness"]),
                     "cost": record.get("cost_usd"), "frame_ms_p50": sorted(frame_ms)[len(frame_ms) // 2] if frame_ms else None})
    return contract, rows


def agent_stats(row, ident):
    rec, st = row["record"], row["settings"]
    wall = rec.get("wall_clock_seconds")
    ended = {"harness_error": " · 오류로 세션 종료", "agent_finished": " · 스스로 완료"}.get(row.get("ended_by"), "")
    tokens_in = (rec.get("tokens_in") or 0) + (rec.get("cache_read_tokens") or 0) + (rec.get("cache_write_tokens") or 0)
    return [("결과", row["outcome"]), ("에이전트", f'{HARNESS_KO[st["harness"]]} {st["harness_version"]}'),
            ("작업 시간", (f"{wall / 60:.1f}분" + (" · 시간 만료" if rec.get("timed_out") else "") + ended) if wall else "—"),
            ("출력 토큰", f'{rec["tokens_out"]:,}' if rec.get("tokens_out") else "—"),
            ("입력 토큰(캐시 읽기·쓰기 포함)", f"{tokens_in:,}" if rec.get("tokens_in") is not None else "—"),
            ("비용(설정 단가 기준)", money(row["cost"])),
            ("API 응답 수", f'{row["api_responses"]:,}' if row["api_responses"] else "—"),
            ("프레임 렌더(중앙값)", (f'{row["frame_ms_p50"] / 1000:.1f}초' + (" · 다른 작업과 함께 녹화해 비교 불가" if row["busy_recording"] else ""))
             if row["frame_ms_p50"] else "—"),
            ("녹화 횟수", "1회" if row["recording_attempts"] == 1 else f'{row["recording_attempts"]}회 · 계약 예외(설명 참조)'),
            ("호출 경로", f'{ACCOUNT_KO.get(st["aws_profile"], st["aws_profile"])} · effort {ident["effort"]}')]


def agent_card(row, ident):
    name = row["name"]
    media = (f'<video controls preload="metadata" playsinline poster="{esc(name)}/poster.jpg" src="{esc(name)}/video.mp4"'
             f' aria-label="{esc(name)} 모델이 에이전트로 만든 180초 서울 주행 영상"></video>' if row["ok"]
             else f'<div class="sd-missing">{esc(row["outcome"])}</div>')
    links = [f'<a href="{esc(name)}/">상세·실시간 재생 ↗</a>', f'<a href="{esc(name)}/prompt.txt">프롬프트 ↗</a>']
    if row["record"].get("html") == "ok":
        links.append(f'<a href="{esc(name)}/artwork.html">모델이 만든 HTML ↗</a>')
    attempts = "".join(f' <a href="{esc(name)}/{esc(f)}">{esc(f)} ↗</a>' for f in row["attempt_files"])
    extra = (f'<p class="sd-note">{esc(row["note"])}</p>' if row.get("ended_by") == "harness_error" and row.get("note") else "") + (
        f'<p class="sd-note">{esc(row["recording_note"])}{attempts}</p>' if row.get("recording_note") else "")
    return (f'<article class="sd-card" id="{esc(name)}">{media}<div class="sd-body"><small>{esc(row["company"])} · '
            f'{esc(HARNESS_KO[row["settings"]["harness"]])}</small><h2>{esc(name)}</h2><ul class="sd-stats">'
            + "".join(f"<li><b>{esc(k)}</b>{esc(v)}</li>" for k, v in agent_stats(row, ident))
            + f'</ul>{extra}<p class="sd-links">{"".join(links)}</p></div></article>')


def agent_method(ident, rows):
    rec = ident["recording"]
    who = " · ".join(f'{r["name"]} → {HARNESS_KO[r["settings"]["harness"]]} {r["settings"]["harness_version"]}' for r in rows)
    minutes = ", ".join(f'{r["name"]} {r["record"]["wall_clock_seconds"] / 60:.1f}분' for r in rows if r["record"].get("wall_clock_seconds"))
    observed = ident["tools"]["codex"]["observed_in_pilot"]
    return (
        "<section class=\"la-method\"><h2>실행 조건</h2><ul>"
        f"<li><strong>에이전트 프로그램.</strong> {esc(who)}. Claude 모델은 Anthropic의 Claude Code, GPT-6.3 Astra와 Kimi K3.1은 OpenAI의 Codex CLI에서 실행했습니다. "
        "Kimi K3.1은 이 벤치마크에서 Bedrock으로만 호출하므로, Bedrock에 연결할 수 있는 Codex CLI에서 함께 실행했습니다.</li>"
        f"<li><strong>시간과 effort.</strong> 프롬프트는 한 번의 요청 버전과 같은 본문에 작업 환경 안내만 덧붙였습니다. 추론 effort {esc(ident['effort'])}, "
        f"작업 시간 상한 {ident['wall_clock_seconds'] // 60}분을 모두에게 같게 적용했습니다. 실제 작업 시간은 {esc(minutes)}이었습니다. "
        f"Claude Code에는 비용 안전장치(--max-budget-usd, Fable 5.2는 ${ident['claude_max_budget_usd']}, Opus 5.6·Sonnet 5.6은 $"
        f"{extra.SUPPLEMENTS['c56']['claude_max_budget_usd']})를 추가로 걸었지만 닿지 않았습니다. "
        "끝난 시점의 artwork.html을 고치지 않고 녹화했으며, 모델당 한 번만 실행했습니다.</li>"
        "<li><strong>보충 실행.</strong> Claude Opus 5.6과 Sonnet 5.6은 처음 세 모델을 실행한 뒤에 출시돼 2026-12-22에 따로 실행했습니다. "
        "프롬프트, 시간 상한, 도구, 샌드박스, 녹화 설정, Claude Code 실행 파일은 Fable 5.2와 같습니다. 다만 이 Claude Code 버전(2.1.347)은 5.6 모델을 알지 못해 "
        "effort 설정을 보내지 않으므로, 모델이 지원하는 기능을 환경 변수로 알려 주어 Fable 5.2와 같은 effort high·적응형 추론·출력 한도 128,000으로 요청하게 했습니다"
        "(요청 본문을 캡처해 확인). 두 모델을 녹화하는 동안 같은 컴퓨터에서 다른 작업이 함께 돌아(1분 평균 부하 최대 154와 117, CPU 16개) "
        "프레임 렌더 시간은 처음 세 모델과 비교할 수 없습니다. 가상 시계로 녹화하므로 영상 내용에는 영향이 없습니다.</li>"
        "<li><strong>도구.</strong> 셸과 파일 읽기·쓰기·수정, 이미지 보기를 중심으로 맞췄고, 웹 검색·브라우저·이미지 생성·서브에이전트는 도구 목록에서 뺐습니다. "
        "셸 명령은 인터넷에 접근할 수 없습니다(Codex는 자체 샌드박스, Claude Code는 별도 네트워크 네임스페이스). "
        f"도구 이름은 에이전트마다 다르며, 파일럿에서 확인한 목록은 다음과 같습니다. Claude Code: {esc(', '.join(ident['tools']['claude-code']['observed_in_pilot']))}. "
        f"Codex(GPT-6.3 Astra): {esc(', '.join(TOOL_KO.get(t, t) for t in observed['gpt-6.3-astra']))}. Codex(Kimi K3.1): {esc(', '.join(observed['kimi-k3.1']))}. "
        "본 실행에서 GPT-6.3 Astra에는 sleep, send_message_to_user_async도 노출됐고, 모든 도구를 Codex의 코드 모드(exec)를 거쳐 호출했습니다.</li>"
        "<li><strong>작업 공간.</strong> 모델마다 격리된 bubblewrap 샌드박스에서 실행했습니다. 다른 모델의 결과물과 이 저장소는 보이지 않습니다. "
        "모델 호출에 필요한 AWS 설정 파일만 읽기 전용으로 넣었고(자격 증명 파일은 없음), 실행 기록을 검사한 결과 어느 에이전트도 이 파일을 읽지 않았습니다. "
        "고정된 Three.js 실행 파일과 미리보기 도구가 함께 들어 있습니다.</li>"
        "<li><strong>미리보기.</strong> preview.cjs는 녹화기와 같은 방식(가상 시계, 고정 난수, renderFrame(t), 1280×720 소프트웨어 WebGL)으로 "
        "원하는 시각의 프레임을 PNG로 그려 줍니다. 모든 모델이 같은 렌더러를 거칩니다. 파일럿에서 처음 세 모델은 이미지 속 무작위 숫자를, Opus 5.6과 Sonnet 5.6은 자신이 만든 단순한 화면의 미리보기를 열어 색과 문구를 맞게 답했습니다(내용을 미리 아는 화면이라 더 약한 확인입니다).</li>"
        "<li><strong>Kimi K3.1의 경로.</strong> Kimi는 Codex가 쓰는 Responses API 엔드포인트(bedrock-mantle)에 없어, 로컬 LiteLLM 프록시가 "
        "Responses 요청을 Bedrock Converse로 옮겼습니다. 호출마다 reasoning_effort high가 전달됐는지 기록했고, 비용도 프록시 기록으로 계산했습니다. "
        "Codex에는 Kimi용 모델 정보가 없어, 코드 모드 없는 일반 Codex 설정과 Codex의 모델 중립 기본 지시문을 넣었습니다.</li>"
        f"<li><strong>녹화.</strong> 한 번의 요청 버전과 같은 녹화기로 {rec['width']}×{rec['height']}, 초당 {rec['fps']}프레임, "
        f"180초를 {rec['chunks']}구간으로 나눠 렌더링했습니다. GPU 없이 headless Chromium의 SwiftShader WebGL로 그립니다. "
        "계약은 녹화 실패를 실패로 남기도록 정했지만, GPT-6.3 Astra는 한 번 다시 녹화했습니다. 이 예외의 이유는 해당 카드에 적었습니다.</li>"
        "<li><strong>점수 없음.</strong> LLM 판정을 붙이지 않았습니다. 영상과 같은 시각의 장면을 나란히 보고 판단하세요.</li></ul></section>")


def agent_hub(contract, rows, generation):
    ident = contract["identity"]
    done = sum(r["ok"] for r in rows)
    total = sum(r["cost"] or 0 for r in rows)
    cards = "".join(agent_card(r, ident) for r in rows)
    late = [esc(r["name"]) for r in rows if r["record"].get("timed_out")]
    prompts = " · ".join(f'<a href="{esc(r["name"])}/prompt.txt">{esc(r["name"])} 프롬프트 ↗</a>' for r in rows)
    return (head("서울 주행 3분 · 에이전트 버전", "../") + nav("../../../")
            + '<main><p class="la-crumb"><a href="../">← 서울 주행 3분 · 한 번의 요청 버전</a></p><section class="intro"><p>VIDEO / AGENTS / UP TO 60 MINUTES</p>'
            + "<h1>같은 과제를,<br>에이전트로 최대 60분.</h1>"
            + "<div>한 번의 응답 대신, 각 모델이 코딩 에이전트(Claude Code 또는 Codex CLI) 안에서 직접 코드를 쓰고, 프레임을 렌더링해 보고, 고치며 작업했습니다. "
            + "작업 시간 상한은 60분이고, "
            + (f"{len(rows)}개 모델 모두 그 전에 끝났습니다. " if not late else f"{'·'.join(late)}은 시간이 다 된 시점의 파일을 썼습니다. ")
            + f'{prompts} · <a href="results.json">전체 기록 JSON ↗</a></div>'
            + f"<div>모델 {len(rows)}개 중 {done}개 녹화 완료 · 비용 합계 {money(total)} · 실행 ID {run_ids(generation)}</div></section>"
            + agent_method(ident, rows) + f'<section class="sd-grid">{cards}</section>' + strip(rows, contract) + "</main></body></html>")


def agent_model_page(row, ident):
    name, rec = row["name"], row["record"]
    live = (f'<section class="sd-live"><h2>실시간 재생 (모델이 만든 HTML)</h2><iframe src="artwork.html" sandbox="allow-scripts" '
            f'title="{esc(name)} 모델이 만든 HTML 실시간 재생" loading="lazy"></iframe><p class="sd-note">브라우저의 실제 GPU로 재생하므로 녹화본과 속도·화질이 다를 수 있습니다.</p></section>'
            if rec.get("html") == "ok" else "")
    video = (f'<video controls preload="metadata" playsinline poster="poster.jpg" src="video.mp4" style="width:100%;border-radius:12px" '
             f'aria-label="{esc(name)} 모델이 에이전트로 만든 180초 서울 주행 영상"></video>' if row["ok"] else f'<p class="sd-note">{esc(row["outcome"])}</p>')
    summary = (f'<section><h2>에이전트의 마지막 보고 (원문)</h2><p class="sd-note">에이전트가 스스로 쓴 보고입니다. 렌더 시간 등 수치는 에이전트의 주장이며, '
               f'측정값은 위 기록을 보세요.</p><pre class="sd-note sd-quote">{esc(rec["final_message"])}</pre></section>'
               if rec.get("final_message") else "")
    attempts = "".join(f' <a href="{esc(f)}">{esc(f)} ↗</a>' for f in row["attempt_files"])
    stats = "".join(f"<li><b>{esc(k)}</b>{esc(v)}</li>" for k, v in agent_stats(row, ident))
    return (head(f"{name} · 서울 주행 3분 · 에이전트", "../../") + nav("../../../../")
            + f'<main><p class="la-crumb"><a href="../">← 에이전트 버전 전체 비교</a></p><section class="intro"><p>{esc(row["company"])} · '
            + f'{esc(HARNESS_KO[row["settings"]["harness"]])} · VIDEO</p><h1>{esc(name)}</h1><div>{esc(row["outcome"])}. <a href="prompt.txt">요청 프롬프트 ↗</a>'
            + (' · <a href="artwork.html">모델이 만든 HTML ↗</a>' if rec.get("html") == "ok" else "")
            + f' · <a href="../../{esc(name)}/">한 번의 요청 버전 ↗</a></div></section>'
            + f"<section><h2>녹화본 (1280×720 · 30fps · 180초)</h2>{video}</section>{live}"
            + (f'<section><h2>세션 종료</h2><p class="sd-note">{esc(row["note"])}</p></section>' if row.get("note") else "")
            + (f'<section><h2>녹화 (계약 예외)</h2><p class="sd-note">{esc(row["recording_note"])}{attempts}</p></section>' if row.get("recording_note") else "")
            + f'<section><h2>기록</h2><ul class="sd-stats">{stats}</ul></section>{summary}</main></body></html>')


def redact(text):
    """Published JSON: no account IDs, and no account suffixes either."""
    text = re.sub(r'\n\s*"account_suffix": "[^"]*",?', "", text)
    return ACCOUNT_ID.sub("[account]", text)


def publish_agent(generation):
    """Write agent/; ``generation`` is the parent (supplements are merged in)."""
    contract, rows = agent_collect(generation)
    ident = contract["identity"]
    AGENT_OUT.mkdir(parents=True, exist_ok=True)
    (AGENT_OUT / "runtime").mkdir(exist_ok=True)  # artwork.html loads ../runtime/three-runtime.js
    for filename in ("three-runtime.js", "LICENSE"):
        if (sd.RUNTIME / filename).exists():
            shutil.copy2(sd.RUNTIME / filename, AGENT_OUT / "runtime" / filename)
    for stale in AGENT_OUT.glob("prompt-*.txt"):
        stale.unlink()
    for row in rows:
        src, dst = sd.model_dir(row["generation"], row["name"]), AGENT_OUT / row["name"]
        dst.mkdir(exist_ok=True)
        names = ["prompt.txt", "artwork.html", "video.mp4", "poster.jpg"] + row["attempt_files"] + [
            f"frame-{k:02d}.jpg" for k in range(ident["recording"]["chunks"])]
        for filename in names:
            if (src / filename).exists():
                shutil.copy2(src / filename, dst / filename)
        (dst / "index.html").write_text(agent_model_page(row, ident), encoding="utf-8")
    keep_out = ("final_message", "workspace_files")
    notes_path = sd.RECORDS / generation / "notes.json"
    results = {"generation": generation, "contract_sha256": sd.sha(sd.contract_path(generation)), "frozen_identity": published_identity(contract),
               "notes": sd.read(notes_path) if notes_path.exists() else None,
               "supplements": supplement_results(generation),
               "models": [{**{k: v for k, v in r.items() if k not in ("settings", "record")},
                           "record": {k: v for k, v in r["record"].items() if k not in keep_out}} for r in rows]}
    import json
    (AGENT_OUT / "results.json").write_text(redact(json.dumps(results, ensure_ascii=False, indent=2)) + "\n", encoding="utf-8")
    (AGENT_OUT / "index.html").write_text(agent_hub(contract, rows, generation), encoding="utf-8")
    print(f"published {generation}: {sum(r['ok'] for r in rows)}/{len(rows)} recorded → {AGENT_OUT}")

def publish(generation):
    contract, rows = collect(generation)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "seoul-drive.css").write_text(CSS.lstrip(), encoding="utf-8")
    shutil.copy2(sd.PROMPT, OUT / "prompt.txt")
    (OUT / "runtime").mkdir(exist_ok=True)
    for filename in ("three-runtime.js", "LICENSE"):
        if (sd.RUNTIME / filename).exists():
            shutil.copy2(sd.RUNTIME / filename, OUT / "runtime" / filename)
    for row in rows:
        src, dst = sd.model_dir(row["generation"], row["name"]), OUT / row["name"]
        dst.mkdir(exist_ok=True)
        for filename in ["prompt.txt", "artwork.html", "video.mp4", "poster.jpg"] + [f"frame-{k:02d}.jpg" for k in range(contract["identity"]["recording"]["chunks"])]:
            if (src / filename).exists():
                shutil.copy2(src / filename, dst / filename)
        (dst / "index.html").write_text(model_page(row, generation), encoding="utf-8")
    results = {"generation": generation, "contract_sha256": sd.sha(sd.contract_path(generation)), "frozen_identity": published_identity(contract),
               "supplements": supplement_results(generation),
               "models": [{k: v for k, v in r.items() if k not in ("settings",)} for r in rows]}
    import json
    (OUT / "results.json").write_text(redact(json.dumps(results, ensure_ascii=False, indent=2)) + "\n", encoding="utf-8")
    reference = sd.RECORDS / generation / "reference" / "x-posts-oembed.json"
    if reference.exists():
        shutil.copy2(reference, OUT / "reference.json")
    (OUT / "index.html").write_text(hub(contract, rows, generation), encoding="utf-8")
    print(f"published {generation}: {sum(r['ok'] for r in rows)}/{len(rows)} recorded → {OUT}")


def selfcheck():
    page = (OUT / "index.html").read_text(encoding="utf-8")
    refs = re.findall(r'(?:src|href)="([^"#?]+)', page)
    missing = [r for r in refs if not r.startswith(("http", "../")) and not (OUT / r).exists() and not (OUT / r / "index.html").exists()]
    assert not missing, f"broken links: {missing}"
    if (AGENT_OUT / "index.html").exists():
        sub = (AGENT_OUT / "index.html").read_text(encoding="utf-8")
        bad = [r for r in re.findall(r'(?:src|href)="([^"#?]+)', sub)
               if not r.startswith(("http", "../")) and not (AGENT_OUT / r).exists() and not (AGENT_OUT / r / "index.html").exists()]
        assert not bad, f"agent hub broken links: {bad}"
    folders = [p for p in OUT.iterdir() if p.is_dir() and p.name not in ("runtime", "agent")]
    folders += [p for p in AGENT_OUT.iterdir() if p.is_dir() and p.name != "runtime"] if AGENT_OUT.exists() else []
    for folder in folders:
        if (folder / "artwork.html").exists():
            assert (folder.parent / "runtime" / "three-runtime.js").exists(), f"{folder}: ../runtime/three-runtime.js missing"
        sub = (folder / "index.html").read_text(encoding="utf-8")
        for r in re.findall(r'(?:src|href)="([^"#?]+)', sub):
            if not r.startswith(("http", "../")):
                assert (folder / r).exists(), f"{folder.name}: broken {r}"
        if (folder / "video.mp4").exists():
            assert (folder / "video.mp4").stat().st_size < 90 * 1024 * 1024, f"{folder.name}: video too large for git"
    for hub_page, results in ((page, OUT / "results.json"), (AGENT_OUT / "index.html", AGENT_OUT / "results.json")):
        if results.exists():
            text = hub_page if isinstance(hub_page, str) else hub_page.read_text(encoding="utf-8")
            published = sd.read(results)
            assert [g["generation"] for g in published["supplements"]] == supplements_of(published["generation"]), f"{results}: supplement missing"
            assert all(f'id="{m["name"]}"' in text for m in published["models"]), f"{results}: a model has no card"
            table = text[text.index('class="sd-strip"'):]
            groups = [("", published["models"])] + ([("agent/", published_agent_rows() or [])] if results.parent == OUT else [])
            for prefix, models in groups:
                for m in models:
                    frames = table.count(f'src="{prefix}{m["name"]}/frame-')
                    assert frames == (published["frozen_identity"]["recording"]["chunks"] if m["ok"] else 0), f"{results}: {prefix}{m['name']} has {frames} frames in the table"
            assert table.count('<th scope="row">') == sum(len(m) for _, m in groups), f"{results}: the table skips a model"
    leaks = [str(f) for f in OUT.rglob("*") if f.suffix in (".html", ".json", ".txt")
             and ACCOUNT_ID.search(f.read_text(encoding="utf-8", errors="ignore"))]
    assert not leaks, f"12-digit account-ID-like numbers in published files: {leaks}"
    print("seoul_drive_pages selfcheck ok")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("publish", "selfcheck"))
    parser.add_argument("--generation")
    args = parser.parse_args()
    if args.command == "publish":
        assert re.fullmatch(r"seoul-drive(-agent)?-\d{8}", args.generation or ""), "publish the parent generation; supplements are merged in"
        kind = sd.read(sd.contract_path(args.generation))["identity"].get("kind")
        (publish_agent if kind == "agent-harness" else publish)(args.generation)
    else:
        selfcheck()


if __name__ == "__main__":
    main()
