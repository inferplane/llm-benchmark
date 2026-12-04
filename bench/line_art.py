"""SVG one-stroke line art: a hand-run model artwork task with machine-checked rules.

Every candidate gets the same prompt per subject and one attempt. A response
passes only if bench.line_art.check_svg accepts it (one SVG document, one
<path> with a single moveto, stroke only, allowlisted elements/attributes,
inside an 800x800 viewBox, rendered ink within bounds). Passing artworks are
rendered here (no external renderer) and shown as PNG to two blind vision
judges: a recognition question (pick the subject among eight options) and a
1-5 rubric. Recorded failures stay failures; only transport errors that
bench.run.failure_details marks retryable are requested again.

Like WHOAMI and Lotte Tower, this is not part of bench.model_extension/CI.

    uv run python3 -m bench.line_art selfcheck
    uv run python3 -m bench.line_art freeze   --generation line-art-20261204
    uv run python3 -m bench.line_art generate --generation line-art-20261204 --max-usd 60
    uv run python3 -m bench.line_art judge    --generation line-art-20261204 --max-usd 40
    uv run python3 -m bench.line_art publish  --generation line-art-20261204
"""
import argparse
import asyncio
import base64
import hashlib
import json
import math
import random
import re
import struct
import sys
import zlib
from datetime import datetime, timezone
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np

from bench import rejudge, run, tatqa

ROOT = Path(__file__).resolve().parent.parent
RECORDS = ROOT / "results" / "line-art"
PROMPT = ROOT / "scenarios" / "line_art" / "prompt.txt"
SVG_NS = "http://www.w3.org/2000/svg"
CANVAS = 800
MAX_OUTPUT_TOKENS = 8192
MAX_BYTES = 40_000
MAX_SEGMENTS = 3000
MIN_LENGTH = 800.0
INK_RANGE = (0.002, 0.30)
STROKE_RANGE = (1.0, 6.0)

SUBJECTS = {
    "seoul-skyline": {
        "title": "서울 스카이라인",
        "brief": "서울 스카이라인: 롯데월드타워, N서울타워, 한강 다리가 함께 보이는 풍경",
        "option": "서울 스카이라인 (롯데월드타워·N서울타워·한강 다리)",
    },
    "moon-jar": {
        "title": "백자 달항아리",
        "brief": "조선 백자 달항아리",
        "option": "백자 달항아리",
    },
    "bull-bear": {
        "title": "황소와 곰",
        "brief": "서로 마주 선 황소와 곰 (금융 시장의 상승·하락을 상징하는 두 동물)",
        "option": "마주 선 황소와 곰",
    },
}
# Near misses keep the blind recognition question from being trivially easy.
DISTRACTORS = ["홍콩 빅토리아 항구 스카이라인", "고려 청자 매병", "마주 선 두 마리 황소",
               "늑대와 사슴", "파리 에펠탑"]
PILOT_SUBJECTS = {"lighthouse": {"title": "등대", "brief": "파도 위의 등대", "option": "파도 위의 등대"}}
PILOT_DISTRACTORS = ["풍차", "돛단배", "성당 종탑", "물레방아", "산 위의 정자", "해바라기", "기차"]

PRESENTATION = {"fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin", "stroke-miterlimit"}
ALLOWED = {
    "svg": {"viewBox", "width", "height", "version", "id"} | PRESENTATION,
    "g": {"id"} | PRESENTATION,
    "path": {"d", "id"} | PRESENTATION,
    "title": {"id"},
    "desc": {"id"},
}
NAMED_COLORS = {"black", "white", "gray", "grey", "silver", "maroon", "red", "purple", "fuchsia", "green",
                "lime", "olive", "yellow", "navy", "blue", "teal", "aqua", "orange", "brown", "darkblue",
                "darkgreen", "darkred", "dimgray", "darkslategray", "midnightblue", "indigo"}
NAMED_RGB = {"black": (0, 0, 0), "white": (255, 255, 255), "gray": (128, 128, 128), "grey": (128, 128, 128),
             "silver": (192, 192, 192), "maroon": (128, 0, 0), "red": (255, 0, 0), "purple": (128, 0, 128),
             "fuchsia": (255, 0, 255), "green": (0, 128, 0), "lime": (0, 255, 0), "olive": (128, 128, 0),
             "yellow": (255, 255, 0), "navy": (0, 0, 128), "blue": (0, 0, 255), "teal": (0, 128, 128),
             "aqua": (0, 255, 255), "orange": (255, 165, 0), "brown": (165, 42, 42), "darkblue": (0, 0, 139),
             "darkgreen": (0, 100, 0), "darkred": (139, 0, 0), "dimgray": (105, 105, 105),
             "darkslategray": (47, 79, 79), "midnightblue": (25, 25, 112), "indigo": (75, 0, 130)}
assert set(NAMED_RGB) == NAMED_COLORS


def now():
    return datetime.now(timezone.utc).isoformat()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


# ── path parsing ─────────────────────────────────────────────────────────────
NUMBER = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}


class PathError(ValueError):
    pass


def tokenize(d):
    """[(command letter, [numbers...]), ...] with implicit repeats split out.
    Arc flags are single 0/1 characters, so 'a1 1 0 01 2 2' parses as the spec says."""
    i, n, out = 0, len(d), []
    def skip():
        nonlocal i
        while i < n and (d[i] in " \t\r\n,"):
            i += 1
    def number():
        nonlocal i
        skip()
        m = NUMBER.match(d, i)
        if not m:
            raise PathError(f"number expected at {i}")
        i = m.end()
        value = float(m.group(0))
        if not math.isfinite(value):
            raise PathError("nonfinite number")
        return value
    def flag():
        nonlocal i
        skip()
        if i < n and d[i] in "01":
            i += 1
            return float(d[i - 1])
        raise PathError(f"arc flag expected at {i}")
    skip()
    while i < n:
        c = d[i]
        if c.upper() not in ARGS:
            raise PathError(f"unexpected {c!r} at {i}")
        i += 1
        count = ARGS[c.upper()]
        if count == 0:
            out.append((c, []))
            skip()
            continue
        first = True
        while True:
            skip()
            if not first and (i >= n or not (NUMBER.match(d, i))):
                break
            if c.upper() == "A":
                args = [number(), number(), number(), flag(), flag(), number(), number()]
            else:
                args = [number() for _ in range(count)]
            # Implicit repeats after a moveto are linetos.
            command = c if first or c.upper() != "M" else ("l" if c == "m" else "L")
            out.append((command, args))
            first = False
            skip()
            if i >= n or d[i].upper() in ARGS:
                break
    return out


def _arc_points(p0, rx, ry, phi, large, sweep, p1):
    """SVG arc to points (endpoint → center parameterization, spec F.6.5/F.6.6)."""
    (x1, y1), (x2, y2) = p0, p1
    if (x1, y1) == (x2, y2):
        return []
    rx, ry = abs(rx), abs(ry)
    if rx == 0 or ry == 0:
        return [p1]
    cos, sin = math.cos(math.radians(phi)), math.sin(math.radians(phi))
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    xp, yp = cos * dx + sin * dy, -sin * dx + cos * dy
    lam = (xp * xp) / (rx * rx) + (yp * yp) / (ry * ry)
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    num = rx * rx * ry * ry - rx * rx * yp * yp - ry * ry * xp * xp
    den = rx * rx * yp * yp + ry * ry * xp * xp
    coef = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        coef = -coef
    cxp, cyp = coef * rx * yp / ry, -coef * ry * xp / rx
    cx, cy = cos * cxp - sin * cyp + (x1 + x2) / 2, sin * cxp + cos * cyp + (y1 + y2) / 2
    def angle(ux, uy, vx, vy):
        a = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return a
    t1 = angle(1, 0, (xp - cxp) / rx, (yp - cyp) / ry)
    dt = angle((xp - cxp) / rx, (yp - cyp) / ry, (-xp - cxp) / rx, (-yp - cyp) / ry)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    steps = max(4, int(abs(dt) * max(rx, ry) / 3) + 1)
    pts = []
    for k in range(1, steps + 1):
        t = t1 + dt * k / steps
        x, y = rx * math.cos(t), ry * math.sin(t)
        pts.append((cos * x - sin * y + cx, sin * x + cos * y + cy))
    pts[-1] = p1
    return pts


def _bezier(points, steps):
    out = []
    for k in range(1, steps + 1):
        t = k / steps
        pts = list(points)
        while len(pts) > 1:
            pts = [((1 - t) * a[0] + t * b[0], (1 - t) * a[1] + t * b[1]) for a, b in zip(pts, pts[1:])]
        out.append(pts[0])
    return out


def flatten(d):
    """(subpaths, moveto count, segment count) for a path's d attribute; each
    subpath is a polyline, so a moveto's jump never counts as drawn length."""
    commands = tokenize(d)
    if not commands or commands[0][0] not in "Mm":
        raise PathError("path must start with a moveto")
    subpaths, moves, segments = [], 0, 0
    pts = []
    cur = start = (0.0, 0.0)
    last_ctrl, last_cmd = None, ""
    for c, a in commands:
        rel = c.islower()
        C = c.upper()
        ox, oy = cur if rel else (0.0, 0.0)
        if C == "M":
            moves += 1
            cur = start = (ox + a[0], oy + a[1])
            pts = [cur]
            subpaths.append(pts)
        elif C == "Z":
            segments += 1
            pts.append(start)
            cur = start
        elif C in "LHV":
            segments += 1
            if C == "L":
                cur = (ox + a[0], oy + a[1])
            elif C == "H":
                cur = ((cur[0] if rel else 0.0) + a[0], cur[1])
            else:
                cur = (cur[0], (cur[1] if rel else 0.0) + a[0])
            pts.append(cur)
        elif C in "CS":
            segments += 1
            if C == "C":
                c1, c2, end = (ox + a[0], oy + a[1]), (ox + a[2], oy + a[3]), (ox + a[4], oy + a[5])
            else:
                c1 = (2 * cur[0] - last_ctrl[0], 2 * cur[1] - last_ctrl[1]) if last_cmd in "CS" else cur
                c2, end = (ox + a[0], oy + a[1]), (ox + a[2], oy + a[3])
            chord = math.dist(cur, c1) + math.dist(c1, c2) + math.dist(c2, end)
            pts += _bezier([cur, c1, c2, end], max(4, int(chord / 3) + 1))
            last_ctrl, cur = c2, end
        elif C in "QT":
            segments += 1
            if C == "Q":
                q, end = (ox + a[0], oy + a[1]), (ox + a[2], oy + a[3])
            else:
                q = (2 * cur[0] - last_ctrl[0], 2 * cur[1] - last_ctrl[1]) if last_cmd in "QT" else cur
                end = (ox + a[0], oy + a[1])
            chord = math.dist(cur, q) + math.dist(q, end)
            pts += _bezier([cur, q, end], max(4, int(chord / 3) + 1))
            last_ctrl, cur = q, end
        elif C == "A":
            segments += 1
            end = (ox + a[5], oy + a[6])
            pts += _arc_points(cur, a[0], a[1], a[2], bool(a[3]), bool(a[4]), end)
            cur = end
        if C not in "CSQT":
            last_ctrl = None
        last_cmd = C
    return subpaths, moves, segments


def polyline_length(pts):
    arr = np.asarray(pts, dtype=float)
    return float(np.hypot(*np.diff(arr, axis=0).T).sum()) if len(arr) > 1 else 0.0


# ── rendering (stroke-only polyline, round caps/joins, 2x supersampling) ─────
def render(pts, width, rgb, size=CANVAS, scale=2):
    big = size * scale
    mask = np.zeros((big, big), dtype=bool)
    r = width * scale / 2
    arr = np.asarray(pts, dtype=float) * scale
    if len(arr) == 1:
        arr = np.vstack([arr, arr])
    for (x0, y0), (x1, y1) in zip(arr[:-1], arr[1:]):
        lo_x, hi_x = int(max(0, math.floor(min(x0, x1) - r))), int(min(big - 1, math.ceil(max(x0, x1) + r)))
        lo_y, hi_y = int(max(0, math.floor(min(y0, y1) - r))), int(min(big - 1, math.ceil(max(y0, y1) + r)))
        if lo_x > hi_x or lo_y > hi_y:
            continue
        ys, xs = np.mgrid[lo_y:hi_y + 1, lo_x:hi_x + 1]
        px, py = xs + 0.5, ys + 0.5
        dx, dy = x1 - x0, y1 - y0
        seg = dx * dx + dy * dy
        t = np.clip(((px - x0) * dx + (py - y0) * dy) / seg, 0, 1) if seg else 0.0
        dist = np.hypot(px - (x0 + t * dx), py - (y0 + t * dy))
        mask[lo_y:hi_y + 1, lo_x:hi_x + 1] |= dist <= r
    alpha = mask.reshape(size, scale, size, scale).mean(axis=(1, 3))
    white = np.full((size, size, 3), 255.0)
    color = np.array(rgb, dtype=float)
    image = white * (1 - alpha[..., None]) + color * alpha[..., None]
    return np.rint(image).astype(np.uint8), alpha


def png_bytes(image):
    h, w, _ = image.shape
    raw = b"".join(b"\x00" + image[y].tobytes() for y in range(h))
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


# ── rule checker ─────────────────────────────────────────────────────────────
FENCE = re.compile(r"\s*```(?:svg|xml)?[ \t]*\r?\n(.*?)\r?\n```\s*", re.DOTALL | re.IGNORECASE)
HEX = re.compile(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})")
LENGTH = re.compile(r"(\d+(?:\.\d+)?|\.\d+)(?:px)?")


def color_rgb(value):
    value = value.strip()
    if HEX.fullmatch(value):
        h = value[1:]
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        return tuple(int(h[k:k + 2], 16) for k in (0, 2, 4))
    if value.lower() in NAMED_RGB:
        return NAMED_RGB[value.lower()]
    return None


def check_svg(text):
    """{"passed", "violations", "metrics", "svg"}. Never repairs the response."""
    violations, metrics = [], {}
    def result(svg=None, pts=None, width=None, rgb=None):
        return {"passed": not violations, "violations": violations, "metrics": metrics, "svg": svg,
                "_render": (pts, width, rgb) if not violations else None}
    if not isinstance(text, str) or not text.strip():
        violations.append("empty_response")
        return result()
    match = FENCE.fullmatch(text)
    svg = (match[1] if match else text).strip()
    metrics["fence_stripped"] = bool(match)
    metrics["bytes"] = len(svg.encode("utf-8"))
    if metrics["bytes"] > MAX_BYTES:
        violations.append("too_large")
    body = re.sub(r"^<\?xml[^>]*\?>\s*", "", svg)
    if not body.startswith("<svg") or not body.endswith("</svg>"):
        violations.append("not_a_single_svg_document")
        return result()
    if re.search(r"<!DOCTYPE|<!ENTITY|<\?(?!xml )", svg, re.IGNORECASE) or svg.count("<?") > 1:
        violations.append("doctype_entity_or_processing_instruction")
        return result()
    # DOCTYPE/ENTITY are rejected above, before parsing, so neither entity
    # expansion nor external entities reach expat (which does not fetch them).
    try:
        root = ET.fromstring(svg)
    except ET.ParseError:
        violations.append("invalid_xml")
        return result()
    if root.tag != f"{{{SVG_NS}}}svg":
        violations.append("missing_svg_namespace")
        return result()
    parents = {child: parent for parent in root.iter() for child in parent}
    paths, titles = [], []
    for el in root.iter():
        ns, _, local = el.tag.rpartition("}")
        if ns != "{" + SVG_NS or local not in ALLOWED:
            violations.append(f"element_not_allowed:{local or el.tag}")
            continue
        for attr in el.attrib:
            if attr not in ALLOWED[local]:
                violations.append(f"attribute_not_allowed:{local}.{attr}")
        if local in ("title", "desc"):
            if len(el):
                violations.append(f"{local}_has_children")
        elif (el.text or "").strip():
            violations.append(f"text_in_{local}")
        if el is not root and (el.tail or "").strip():
            violations.append("stray_text")
        if local == "path":
            paths.append(el)
        if local == "title" and parents.get(el) is root:
            titles.append(el)
    view = re.split(r"[\s,]+", root.get("viewBox", "").strip())
    if view != ["0", "0", "800", "800"]:
        violations.append("viewbox_must_be_0_0_800_800")
    if len(titles) != 1 or not re.search(r"[가-힣]", titles[0].text or ""):
        violations.append("korean_title_required")
    metrics["title"] = (titles[0].text or "").strip() if titles else None
    metrics["paths"] = len(paths)
    if len(paths) != 1:
        violations.append("exactly_one_path_required")
        return result(svg)
    path = paths[0]
    def effective(attr, default):
        el = path
        while el is not None:
            if attr in el.attrib:
                return el.attrib[attr]
            el = parents.get(el)
        return default
    fill, stroke, width = effective("fill", "black"), effective("stroke", "none"), effective("stroke-width", "1")
    metrics.update(fill=fill, stroke=stroke, stroke_width=width)
    if fill.strip().lower() != "none":
        violations.append("fill_must_be_none")
    rgb = color_rgb(stroke)
    if rgb is None:
        violations.append("stroke_must_be_hex_or_basic_named_color")
    m = LENGTH.fullmatch(width.strip())
    w = float(m.group(1)) if m else None
    if w is None or not (STROKE_RANGE[0] <= w <= STROKE_RANGE[1]):
        violations.append("stroke_width_must_be_1_to_6")
    for attr, allowed in (("stroke-linecap", {"butt", "round", "square"}),
                          ("stroke-linejoin", {"miter", "round", "bevel"})):
        value = effective(attr, None)
        if value is not None and value.strip() not in allowed:
            violations.append(f"invalid_{attr}")
    try:
        subpaths, moves, segments = flatten(path.get("d", ""))
        pts = [p for sub in subpaths for p in sub]
    except (PathError, ZeroDivisionError, OverflowError, ValueError) as error:
        violations.append("invalid_path_data")
        metrics["path_error"] = str(error)[:120]
        return result(svg)
    metrics.update(movetos=moves, segments=segments)
    if moves != 1:
        violations.append("pen_lifted_more_than_one_moveto")
    if segments > MAX_SEGMENTS:
        violations.append("too_many_segments")
    arr = np.asarray(pts)
    metrics["bbox"] = [round(float(v), 2) for v in (arr[:, 0].min(), arr[:, 1].min(), arr[:, 0].max(), arr[:, 1].max())]
    if arr.min() < 0 or arr.max() > CANVAS:
        violations.append("outside_canvas")
    metrics["length"] = round(sum(polyline_length(sub) for sub in subpaths), 1)
    if metrics["length"] < MIN_LENGTH:
        violations.append("line_too_short")
    if violations:
        return result(svg)
    _, alpha = render(pts, w, rgb)
    # Ink is any non-white pixel on the white render, so a white stroke has none.
    ink = 0.0 if rgb == (255, 255, 255) else float((alpha > 0).mean())
    metrics["ink"] = round(ink, 4)
    if not (INK_RANGE[0] <= ink <= INK_RANGE[1]):
        violations.append("ink_coverage_out_of_range")
    return result(svg, pts, w, rgb)


# ── generation ───────────────────────────────────────────────────────────────
def subjects_of(generation):
    return PILOT_SUBJECTS if generation.startswith("pilot") else SUBJECTS


def options_of(generation):
    subjects = subjects_of(generation)
    distractors = PILOT_DISTRACTORS if generation.startswith("pilot") else DISTRACTORS
    return [s["option"] for s in subjects.values()] + distractors[:8 - len(subjects)]


def prompt_for(model, subject):
    return (PROMPT.read_text(encoding="utf-8").replace("{name}", model["name"])
            .replace("{subject}", subject["brief"]))


def roster(cfg, names=None):
    models, excluded = tatqa.cohort_of(cfg)
    if names:
        unknown = set(names) - {m["name"] for m in models}
        assert not unknown, f"not in the API cohort: {sorted(unknown)}"
        models = [m for m in models if m["name"] in names]
    return models, excluded


def settings_of(model):
    effort = model.get("mantle_reasoning_effort") or model.get("bedrock_reasoning_effort")
    if (effort is None and model["api"] == "bedrock_mantle" and model["model_id"].startswith("openai.")
            and model["model_id"] in run.MANTLE_NO_TEMPERATURE):
        effort = "low"
    temperature_sent = not (model["api"] == "bedrock" and model["model_id"] in run.BEDROCK_NO_TEMPERATURE
                            or model["api"] == "bedrock_mantle" and model["model_id"] in run.MANTLE_NO_TEMPERATURE)
    return {"reasoning_effort": effort, "temperature": 0 if temperature_sent else None,
            "max_output_tokens": MAX_OUTPUT_TOKENS}


def contract_path(generation):
    return RECORDS / generation / "contract.json"


def identity(cfg, generation, names=None):
    models, excluded = roster(cfg, names)
    judges = rejudge.judges_of(cfg)
    return {
        "generation": generation, "prompt_sha256": sha(PROMPT), "subjects": subjects_of(generation),
        "options": options_of(generation), "checker_sha256": sha(__file__),
        "rules": {"canvas": CANVAS, "max_bytes": MAX_BYTES, "max_segments": MAX_SEGMENTS, "min_length": MIN_LENGTH,
                  "ink_range": INK_RANGE, "stroke_range": STROKE_RANGE},
        "models": {m["name"]: {"api": m["api"], "model_id": m["model_id"], **settings_of(m),
                               "prices": {k: m.get(k) for k in ("price_in", "price_out", "price_cache_read", "price_cache_write")}}
                   for m in models},
        "excluded_models": excluded,
        "judges": [{k: j.get(k) for k in ("name", "model_id", "api", "skip_for_models")} for j in judges],
        "attempt_policy": "one attempt per model×subject; only transport errors marked retryable are requested again",
    }


def freeze(generation, names=None):
    cfg = run.load_config()
    run.register_temperature_omissions(cfg)
    path = contract_path(generation)
    current = json.loads(json.dumps(identity(cfg, generation, names)))  # compare as stored
    if path.exists():
        saved = read(path)["identity"]
        assert saved == current, "contract changed since freeze; use a new generation name"
        print(f"{generation}: contract unchanged ({len(current['models'])} models)")
        return saved
    write_json(path, {"frozen_at": now(), "identity": current, "identity_sha256": digest(current)})
    print(f"froze {generation}: {len(current['models'])} models × {len(current['subjects'])} subjects")
    return current


def cost_of(record, prices):
    if record.get("tokens_in") is None:
        return 0.0
    return ((record.get("tokens_in") or 0) * (prices.get("price_in") or 0)
            + (record.get("tokens_out") or 0) * (prices.get("price_out") or 0)
            + (record.get("cache_read_tokens") or 0) * (prices.get("price_cache_read") or 0)
            + (record.get("cache_write_tokens") or 0) * (prices.get("price_cache_write") or 0)) / 1e6


def piece_dir(generation, model, subject):
    return RECORDS / generation / "models" / model / subject


def generation_spent(generation, contract):
    total = 0.0
    for rec in (RECORDS / generation / "models").glob("*/*/record.json"):
        r = read(rec)
        total += cost_of(r, contract["models"][r["model"]]["prices"])
    return total


async def generate_piece(model, subject_key, contract, generation, clients, limiter, budget):
    folder = piece_dir(generation, model["name"], subject_key)
    record_path = folder / "record.json"
    if record_path.exists():
        previous = read(record_path)
        if previous["status"] in ("generated", "failed") and not previous.get("retryable"):
            return
    subject = contract["subjects"][subject_key]
    prompt = prompt_for(model, subject)
    settings = contract["models"][model["name"]]
    async with limiter:
        if budget["spent"] >= budget["cap"]:
            print(f"budget reached; skipping {model['name']}/{subject_key}", flush=True)
            return
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "prompt.txt").write_text(prompt, encoding="utf-8")
        record = {"model": model["name"], "model_id": model["model_id"], "subject": subject_key,
                  "generation": generation, "requested_at": now(), "prompt_sha256": digest(prompt), **settings,
                  "attempts": (read(record_path).get("attempts", 0) if record_path.exists() else 0) + 1}
        write_json(record_path, {**record, "status": "requesting"})
        try:
            if model["api"] == "bedrock":
                result = await run.call_bedrock(clients["bedrock"], model["model_id"], prompt,
                                                settings["reasoning_effort"], max_tokens=MAX_OUTPUT_TOKENS)
            else:
                result = await run.call_mantle(clients["mantle"], model.get("mantle_region", "us-east-1"),
                                               model["model_id"], prompt, reasoning_effort=settings["reasoning_effort"])
            record.update({k: v for k, v in result.items() if k != "text"})
            (folder / "response.txt").write_text(result["text"], encoding="utf-8")
            truncated = result.get("finish_reason") in ("length", "max_tokens")
            record.update(status="generated", generated_at=now(), truncated=truncated)
            print(f"{model['name']}/{subject_key}: {result.get('tokens_out')} tokens out"
                  + (" (truncated)" if truncated else ""), flush=True)
        except Exception as error:
            details = run.failure_details(error)
            failed = getattr(error, "_failed_response", None)
            if failed:
                write_json(folder / "incomplete-response.json", failed)
                usage = failed.get("usage") or {}
                record.update(tokens_in=usage.get("input_tokens"), tokens_out=usage.get("output_tokens"),
                              truncated=True)
            record.update(status="failed", failed_at=now(), error=details, retryable=bool(details.get("retryable")))
            print(f"{model['name']}/{subject_key}: failed {details.get('message')}", flush=True)
        finally:
            write_json(record_path, record)
            budget["spent"] += cost_of(record, settings["prices"])


async def generate(generation, max_usd, names=None, concurrency=6):
    import boto3
    from botocore.config import Config
    cfg = run.load_config()
    run.register_temperature_omissions(cfg)
    frozen = list(read(contract_path(generation))["identity"]["models"])
    contract = freeze(generation, frozen)  # asserts unchanged
    assert not names or set(names) <= set(frozen), "--models outside the frozen roster"
    run.MAX_OUTPUT_TOKENS = MAX_OUTPUT_TOKENS  # call_mantle reads this module global
    models, _ = roster(cfg, names or frozen)
    clients = {"bedrock": boto3.client("bedrock-runtime", region_name=cfg["aws"]["region"],
                                       config=Config(connect_timeout=15, read_timeout=600,
                                                     retries={"total_max_attempts": 1, "mode": "standard"})),
               "mantle": boto3.Session()}
    budget = {"spent": generation_spent(generation, contract), "cap": max_usd}
    limiter = asyncio.Semaphore(concurrency)
    await asyncio.gather(*(generate_piece(m, s, contract, generation, clients, limiter, budget)
                           for m in models for s in contract["subjects"]))
    print(f"{generation}: generation spend ${budget['spent']:.2f} (cap ${max_usd})")


# ── evaluation ───────────────────────────────────────────────────────────────
def evaluate(generation):
    """Check every recorded response; write renders for passing pieces."""
    contract = read(contract_path(generation))["identity"]
    rows = []
    for model in contract["models"]:
        for subject in contract["subjects"]:
            folder = piece_dir(generation, model, subject)
            record = read(folder / "record.json") if (folder / "record.json").exists() else {"status": "missing"}
            row = {"model": model, "subject": subject, "status": record["status"],
                   "cost_usd": round(cost_of(record, contract["models"][model]["prices"]), 6),
                   "tokens_out": record.get("tokens_out"), "truncated": record.get("truncated", False)}
            if record["status"] == "generated" and not record.get("truncated"):
                checked = check_svg((folder / "response.txt").read_text(encoding="utf-8"))
                row.update(passed=checked["passed"], violations=checked["violations"], metrics=checked["metrics"])
                if checked["passed"]:
                    pts, width, rgb = checked["_render"]
                    image, _ = render(pts, width, rgb)
                    (folder / "render.png").write_bytes(png_bytes(image))
                    (folder / "artwork.svg").write_text(checked["svg"], encoding="utf-8")
            else:
                row.update(passed=False, violations=["truncated" if record.get("truncated") else record["status"]])
            rows.append(row)
    write_json(RECORDS / generation / "evaluation.json", {"evaluated_at": now(), "rows": rows})
    passed = sum(r["passed"] for r in rows)
    print(f"{generation}: {passed}/{len(rows)} pieces passed the rules")
    return rows


def parse_reply(text, keys):
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        tail = text.rstrip()
        start = tail.rfind("{")
        if start == -1:
            raise
        obj = json.loads(tail[start:])
    if not isinstance(obj, dict) or not set(keys) <= set(obj):
        raise ValueError("judge reply missing keys")
    return obj


RECOGNITION = ("아래 이미지는 한 줄로 이어 그린 라인아트입니다. 이 그림이 나타내는 주제를 보기에서 하나만 고르세요.\n"
               "{options}\n"
               '응답은 JSON 하나만: {{"choice": "<보기 문자>"}}')
RUBRIC = ("아래 이미지는 '{subject}'를 주제로, 펜을 한 번도 떼지 않고 그린 SVG 라인아트입니다. "
          "작가는 공개하지 않습니다. 각 항목을 1–5점 정수로 평가하세요.\n"
          "- line_flow: 선의 흐름과 끊김 없는 연결이 자연스러운가\n"
          "- form: 주제의 형태가 정확하고 알아볼 수 있는가\n"
          "- composition: 구도·균형·여백이 좋은가\n"
          "- constraint_use: 한 붓 제약을 표현의 장점으로 살렸는가\n"
          '응답은 JSON 하나만: {{"line_flow": n, "form": n, "composition": n, "constraint_use": n}}')
AXES = ("line_flow", "form", "composition", "constraint_use")


def shuffled_options(generation, model, subject):
    options = list(read(contract_path(generation))["identity"]["options"])
    random.Random(f"{generation}|{model}|{subject}").shuffle(options)
    return options


async def call_judge_image(clients, judge_cfg, text, png):
    if judge_cfg["api"] == "bedrock_mantle":
        content = [{"type": "input_text", "text": text},
                   {"type": "input_image", "image_url": "data:image/png;base64," + base64.b64encode(png).decode()}]
        return await run.call_mantle(clients["mantle"], judge_cfg.get("mantle_region", "us-east-1"), judge_cfg["model_id"],
                                     content, response_format={"type": "json_object"},
                                     reasoning_effort=judge_cfg.get("mantle_reasoning_effort"))
    def invoke():
        fields = {"output_config": {"effort": judge_cfg["bedrock_reasoning_effort"]}} \
            if judge_cfg.get("bedrock_reasoning_effort") else {}
        return clients["bedrock"].converse(
            modelId=judge_cfg["model_id"],
            messages=[{"role": "user", "content": [{"image": {"format": "png", "source": {"bytes": png}}},
                                                   {"text": text}]}],
            inferenceConfig={"maxTokens": 1024}, **({"additionalModelRequestFields": fields} if fields else {}))
    resp = await asyncio.to_thread(invoke)
    usage = resp["usage"]
    return {"text": "".join(b["text"] for b in resp["output"]["message"]["content"] if "text" in b),
            "tokens_in": usage["inputTokens"], "tokens_out": usage["outputTokens"],
            "cache_read_tokens": usage.get("cacheReadInputTokens", 0),
            "cache_write_tokens": usage.get("cacheWriteInputTokens", 0), "finish_reason": resp.get("stopReason")}


def judgments_path(generation):
    return RECORDS / generation / "judgments.jsonl"


def judged_keys(generation):
    path = judgments_path(generation)
    done = set()
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            if r.get("error") is None:
                done.add((r["model"], r["subject"], r["judge"], r["kind"]))
    return done


def judge_spent(generation, judges):
    path = judgments_path(generation)
    if not path.exists():
        return 0.0
    prices = {j["name"]: j for j in judges}
    total = 0.0
    for line in path.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        j = prices[r["judge"]]
        total += cost_of(r, {"price_in": j["price_in"], "price_out": j["price_out"],
                             "price_cache_read": j.get("price_cache_read", 0),
                             "price_cache_write": j.get("price_cache_write", 0)})
    return total


async def judge(generation, max_usd, concurrency=8):
    import boto3
    cfg = run.load_config()
    judges = rejudge.judges_of(cfg)
    contract = read(contract_path(generation))["identity"]
    rows = [r for r in read(RECORDS / generation / "evaluation.json")["rows"] if r["passed"]]
    clients = {"bedrock": boto3.client("bedrock-runtime", region_name=cfg["aws"]["region"]), "mantle": boto3.Session()}
    done = judged_keys(generation)
    budget = {"spent": judge_spent(generation, judges)}
    limiter = asyncio.Semaphore(concurrency)
    out = judgments_path(generation)
    lock = asyncio.Lock()

    async def one(row, j, kind):
        key = (row["model"], row["subject"], j["name"], kind)
        if key in done or row["model"] in j.get("skip_for_models", ()):
            return
        png = (piece_dir(generation, row["model"], row["subject"]) / "render.png").read_bytes()
        subject = contract["subjects"][row["subject"]]
        if kind == "recognition":
            options = shuffled_options(generation, row["model"], row["subject"])
            text = RECOGNITION.format(options="\n".join(f"{chr(65 + i)}. {o}" for i, o in enumerate(options)))
        else:
            text = RUBRIC.format(subject=subject["brief"])
        async with limiter:
            if budget["spent"] >= max_usd:
                return
            rec = {"model": row["model"], "subject": row["subject"], "judge": j["name"], "kind": kind,
                   "judged_at": now(), "error": None}
            try:
                result = await call_judge_image(clients, j, text, png)
                rec.update({k: result.get(k) for k in ("tokens_in", "tokens_out", "cache_read_tokens", "cache_write_tokens")})
                if kind == "recognition":
                    reply = parse_reply(result["text"], ["choice"])
                    letter = str(reply["choice"]).strip().upper()[:1]
                    index = ord(letter) - 65
                    if not 0 <= index < len(options):
                        raise ValueError("choice out of range")
                    rec.update(choice=options[index], correct=options[index] == subject["option"])
                else:
                    reply = parse_reply(result["text"], AXES)
                    scores = {a: int(reply[a]) for a in AXES}
                    if not all(1 <= v <= 5 for v in scores.values()):
                        raise ValueError("score out of range")
                    rec.update(scores=scores)
            except Exception as error:
                rec["error"] = run.failure_details(error).get("message") if not isinstance(error, ValueError) else str(error)
            budget["spent"] += cost_of(rec, {"price_in": j["price_in"], "price_out": j["price_out"],
                                            "price_cache_read": j.get("price_cache_read", 0),
                                            "price_cache_write": j.get("price_cache_write", 0)})
            async with lock:
                with open(out, "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    await asyncio.gather(*(one(r, j, k) for r in rows for j in judges for k in ("recognition", "rubric")))
    print(f"{generation}: judge spend ${budget['spent']:.2f} (cap ${max_usd})")


# ── selfcheck: no API calls ──────────────────────────────────────────────────
def _svg(d, extra="", title="<title>테스트</title>", attrs='fill="none" stroke="#222" stroke-width="3"'):
    return (f'<svg xmlns="{SVG_NS}" viewBox="0 0 800 800">{title}'
            f'<path d="{d}" {attrs}/>{extra}</svg>')


def selfcheck():
    # Path syntax that browsers accept: compact numbers, exponents, implicit repeats, arc flags.
    cmds = tokenize("M10-5.5.5.0l1e1 0 5 5a1 1 0 012 2h3v-3z")
    assert [c for c, _ in cmds] == ["M", "L", "l", "l", "a", "h", "v", "z"], cmds
    assert cmds[0][1] == [10, -5.5] and cmds[1][1] == [0.5, 0] and cmds[2][1] == [10, 0], cmds
    assert cmds[4][1] == [1, 1, 0, 0, 1, 2, 2], cmds
    (pts,), moves, segs = flatten("M0 0 L100 0 100 100")
    assert moves == 1 and segs == 2 and abs(polyline_length(pts) - 200) < 1e-9
    (pts,), _, _ = flatten("M0 400 A200 200 0 0 1 400 400")  # half circle radius 200 → length 200π
    assert abs(polyline_length(pts) - 200 * math.pi) < 2, polyline_length(pts)
    (pts,), _, _ = flatten("M0 0 C0 100 100 100 100 0 S200 -100 200 0")
    assert abs(pts[-1][0] - 200) < 1e-9 and min(p[1] for p in pts) < -70
    subs, moves, _ = flatten("M0 0 L10 0 M20 0 L30 0")
    assert moves == 2 and sum(polyline_length(x) for x in subs) == 20  # the 10px jump is not drawn
    assert flatten("m0 0 1 1 1 1")[1:] == (1, 2)

    big = "M100 100 L700 100 L700 700 L100 700 Z"
    good = check_svg(_svg(big))
    assert good["passed"], good
    assert INK_RANGE[0] <= good["metrics"]["ink"] <= INK_RANGE[1] and good["metrics"]["length"] == 2400.0
    assert check_svg("```svg\n" + _svg(big) + "\n```")["passed"]
    assert check_svg('<?xml version="1.0"?>\n' + _svg(big))["passed"]
    group = (f'<svg xmlns="{SVG_NS}" viewBox="0 0 800 800" fill="none"><title>그룹</title>'
             f'<g stroke="black" stroke-width="2"><path d="{big}"/></g></svg>')
    assert check_svg(group)["passed"], check_svg(group)

    def fails(text, reason):
        checked = check_svg(text)
        assert not checked["passed"] and any(v.startswith(reason) for v in checked["violations"]), (reason, checked["violations"])
    fails("여기 있습니다:\n" + _svg(big), "not_a_single_svg_document")
    fails(_svg(big).replace(f' xmlns="{SVG_NS}"', ""), "missing_svg_namespace")
    fails(_svg(big, attrs='stroke="#222"'), "fill_must_be_none")          # default fill is black
    fails(_svg(big, attrs='fill="none"'), "stroke_must_be")                # default stroke is none
    fails(_svg(big, attrs='fill="none" stroke="url(#g)" stroke-width="2"'), "stroke_must_be")
    fails(_svg(big, attrs='fill="none" stroke="#000" stroke-width="9"'), "stroke_width_must_be_1_to_6")
    fails(_svg(big, attrs='fill="none" stroke="#000" stroke-dasharray="5 5"'), "attribute_not_allowed")
    fails(_svg(big, attrs='fill="none" stroke="#000" transform="scale(2)"'), "attribute_not_allowed")
    fails(_svg(big, attrs='fill="none" stroke="#000" style="stroke:red"'), "attribute_not_allowed")
    fails(_svg(big, attrs='fill="none" stroke="#000" onload="x()"'), "attribute_not_allowed")
    fails(_svg(big, extra="<text>a</text>"), "element_not_allowed:text")
    fails(_svg(big, extra="<script>alert(1)</script>"), "element_not_allowed:script")
    fails(_svg(big, extra='<path d="M1 1 L2 2" fill="none" stroke="#000"/>'), "exactly_one_path_required")
    fails(_svg("M100 100 L700 100 M100 700 L700 700"), "pen_lifted")
    fails(_svg(big, title=""), "korean_title_required")
    fails(_svg(big, title="<title>Seoul</title>"), "korean_title_required")
    fails(_svg("M100 100 L900 100 L100 700"), "outside_canvas")
    fails(_svg("M100 100 L300 100"), "line_too_short")
    fails(_svg(big, attrs='fill="none" stroke="#fff" stroke-width="3"'), "ink_coverage_out_of_range")
    fails(_svg(big).replace('viewBox="0 0 800 800"', 'viewBox="0 0 400 400"'), "viewbox")
    fails('<!DOCTYPE svg [<!ENTITY a "b">]>' + _svg(big), "not_a_single_svg_document")
    fails(_svg(big).replace("<svg ", "<svg ", 1)[:-6] + '<!DOCTYPE x></svg>', "doctype")
    fails(_svg("M100 100 L700 100 L700 700 Q"), "invalid_path_data")
    fails(_svg(" ".join(["M100 100"] + ["L700 100 L100 100"] * 1600)), "too_many_segments")
    fails(_svg(big, extra="x" * 41_000), "too_large")
    dense = "M0 0 " + " ".join(f"L800 {y} L0 {y + 4}" for y in range(0, 800, 8))
    fails(_svg(dense, attrs='fill="none" stroke="#000" stroke-width="6"'), "ink_coverage_out_of_range")

    # PNG writer: valid signature and decodable IDAT.
    image, alpha = render([(10, 10), (790, 790)], 4, (0, 0, 0))
    png = png_bytes(image)
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(zlib.decompress(png[41:-16])) == 800 * (800 * 3 + 1)
    assert image[400, 400].tolist() == [0, 0, 0] and image[10, 790].tolist() == [255, 255, 255]

    # Judge reply parsing: strict JSON first, trailing object only after prose.
    assert parse_reply('{"choice": "B"}', ["choice"]) == {"choice": "B"}
    assert parse_reply('보기 B가 맞습니다.\n{"choice": "B"}', ["choice"]) == {"choice": "B"}
    for bad in ("no json", '{"other": 1}'):
        try:
            parse_reply(bad, ["choice"])
        except (ValueError, json.JSONDecodeError):
            pass
        else:
            raise AssertionError(bad)
    # Options: the right answer is present once and the shuffle is deterministic per piece.
    opts = options_of("line-art-x")
    assert len(opts) == 8 == len(set(opts)) and all(s["option"] in opts for s in SUBJECTS.values())
    print("line_art selfcheck passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["selfcheck", "freeze", "generate", "evaluate", "judge", "publish"])
    parser.add_argument("--generation")
    parser.add_argument("--models", help="comma-separated subset (freeze: pilot roster)")
    parser.add_argument("--max-usd", type=float)
    parser.add_argument("--concurrency", type=int, default=6)
    args = parser.parse_args()
    names = args.models.split(",") if args.models else None
    if args.command == "selfcheck":
        return selfcheck()
    assert args.generation and re.fullmatch(r"(pilot|line-art)-[0-9a-z-]+", args.generation), "--generation required"
    if args.command == "freeze":
        freeze(args.generation, names)
    elif args.command == "generate":
        assert args.max_usd, "--max-usd required"
        asyncio.run(generate(args.generation, args.max_usd, names, args.concurrency))
    elif args.command == "evaluate":
        evaluate(args.generation)
    elif args.command == "judge":
        assert args.max_usd, "--max-usd required"
        asyncio.run(judge(args.generation, args.max_usd, args.concurrency))
    elif args.command == "publish":
        from bench import line_art_pages
        line_art_pages.publish(args.generation)


if __name__ == "__main__":
    sys.exit(main())
