"""Re-grade every published translation with a later judge set.

The KO integrated report (37 models, 3,300 inputs) and the EN-pivot report
(44 models, 3,080 inputs) were graded with sol + fable-5 and, for EN only,
astra + fable-5.1. This module grades the *same recorded translations* again
with ``scenario.translation.judge_sets.astra62-fable52`` and publishes
separate reports, leaving every earlier judgment and report untouched:

    uv run python3 -m bench.rejudge prepare --surface ko     # exact published rows -> results/<run>/
    uv run python3 -m bench.rejudge judge --surface ko --max-usd 2400
    uv run python3 -m bench.rejudge report --surface ko
    uv run python3 -m bench.rejudge selfcheck

Each command resolves the newest published base report. After a model
extension publishes a newer base, ``prepare`` appends only the added models'
rows (earlier rows, source runs and judgments must be unchanged), ``judge``
grades only those, and ``report`` republishes under the new base's stamp.
``bench.model_extension regrade-primary`` runs these three steps for new
models (and ``all`` runs it last).

A *primary-only* extension (``bench.model_extension --primary-only``) is graded
by this judge set alone, so its models are in no older judge-set report. Their
ungraded entries come from ``results/<run>/collection-report.json`` and are
appended to the newest base on every command (``primary_only_reports``).

Rules, shared with the extension pipeline: candidates are never regenerated;
only returned translations are graded; failed judge calls are retried on the
next ``judge`` run. Judge calls go through this module instead of bench.judge
so that bench/judge.py, which every frozen extension contract hashes, stays
byte-identical. They also record cache read/write tokens, which bench.judge
drops, and pass each judge's configured effort.
"""
import argparse
import asyncio
import copy
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import sacrebleu

from bench import judge, report, run

ROOT = run.ROOT if hasattr(run, "ROOT") else Path(__file__).resolve().parent.parent
RESULTS = run.RESULTS_DIR
DOCS = report.DOCS_RESULTS_DIR
JUDGE_SET = "astra62-fable52"
EXTENSIONS = ROOT / "validation/extensions"
SURFACES = {
    # base: the latest published report of this surface (re-resolved on every
    # command, so a later model extension is picked up); publish: its stamp.
    "ko": {
        "run_id": f"rejudge-ko-{JUDGE_SET}",
        "base_pattern": re.compile(r"integrated-(\d{4}-\d{2}-\d{2}[a-z]?)"),
        "dataset": RESULTS / "grok-explicit-2026-09-16/dataset.jsonl",
        "segments": 3300,
    },
    "en": {
        "run_id": f"rejudge-en-{JUDGE_SET}",
        "base_pattern": re.compile(r"en-pivot-(\d{8}[a-z]?)-judge2"),
        "dataset": RESULTS / "en-pivot-ext-20261202/dataset.jsonl",
        "segments": 3080,
    },
}


def primary_only_reports(surface):
    """[(tag, collection report path)] of extensions graded only by this judge
    set, once collected (bench.model_extension writes the report)."""
    prefix = {"ko": "bedrock-ext-", "en": "en-pivot-ext-"}[surface]
    out = []
    for contract in sorted(EXTENSIONS.glob("*/contract.json")):
        path = RESULTS / f"{prefix}{contract.parent.name}" / "collection-report.json"
        if read(contract)["identity"].get("primary_judge_set_only") and path.exists():
            out.append((contract.parent.name, path))
    return out


def publish_name(surface, base_stamp, tags):
    """Report name stamped with the newest of the base and primary-only tags."""
    stamps = [f"{t[:4]}-{t[4:6]}-{t[6:]}" if surface == "ko" else t for t in tags]
    return f"{surface}-{JUDGE_SET}-{max([base_stamp, *stamps])}"


def latest_base(surface):
    """(base report path, publish name) for the newest published report."""
    pattern = SURFACES[surface]["base_pattern"]
    found = sorted((m.group(1), p) for p in DOCS.glob("*.json") if (m := pattern.fullmatch(p.stem)))
    stamp, path = found[-1]
    return path, publish_name(surface, stamp, [tag for tag, _ in primary_only_reports(surface)])


def with_primary_only(surface, base):
    """The base report plus the primary-only extensions' ungraded entries."""
    base = copy.deepcopy(base)
    for tag, path in primary_only_reports(surface):
        extra = read(path)
        names = [m["name"] for m in extra["models"]]
        clash = set(names) & {m["name"] for m in base["models"]}
        assert not clash, f"{sorted(clash)}: already in the base report and in primary-only extension {tag}"
        base["models"] += extra["models"]
        base.setdefault("primary_only_extensions", []).append({
            "tag": tag, "run_id": extra["run_id"], "models": names,
            "collection_report": {"path": str(path.relative_to(ROOT)), "sha256": sha(path)},
            "contract_sha256": sha(EXTENSIONS / tag / "contract.json")})
        if "source_runs" in base:
            base["source_runs"] += extra["source_runs"]
            base["source_compatibility"] = report.source_compatibility(base["source_runs"])
        if "cohorts" in base:
            explicit = sum(m.get("evaluation_cohort") == "explicit" for m in base["models"])
            label = re.sub(r"\s*\d+개 모델$", "", base["cohorts"]["explicit"])
            base["cohorts"]["explicit"] = f"{label}·{'·'.join(names)} {explicit}개 모델"
            base["comparison_note"] += (f" {', '.join(names)}은 이 평가자 조합으로만 채점해 추가했고(명시적 지시, 합계 "
                                        f"{explicit}개), 이전 평가자 리포트에는 없습니다.")
    return base


def now():
    return datetime.now(timezone.utc).isoformat()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def rows_of(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_rows(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def write_json(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def judges_of(cfg=None):
    cfg = cfg or run.load_config()
    return cfg["scenario"]["translation"]["judge_sets"][JUDGE_SET]


# ── prepare: the exact rows the published report counted ────────────────────
def source_runs(surface):
    """{model: run_id} for every model of the published base report."""
    base = with_primary_only(surface, read(latest_base(surface)[0]))
    out = {}
    for entry in base["models"]:
        by_run = entry["observation_provenance"]["translations_by_run"]
        assert len(by_run) == 1, f"{entry['name']}: translations from several runs"
        # EN judge-set-2 runs carry a byte copy of the collection run's
        # translations (model_extension.clone_for_judge2); read the original.
        run_id = re.sub(r"-judge2$", "", next(iter(by_run)))
        names = {r["model"] for r in rows_of(RESULTS / run_id / "translations.jsonl")}
        assert entry["name"] in names, f"{entry['name']} not in {run_id}"
        out[entry["name"]] = run_id
    return out, base


def prepare(surface):
    """Write the rows to grade. Append-only: when a later model extension
    publishes a newer base, the new models' rows are appended and every
    earlier source run, row and judgment must stay exactly as it was."""
    spec = SURFACES[surface]
    folder = RESULTS / spec["run_id"]
    base_path = latest_base(surface)[0]
    mapping, base = source_runs(surface)
    dataset = rows_of(spec["dataset"])
    assert len(dataset) == spec["segments"], "dataset size changed"
    ids = {r["id"] for r in dataset}
    rows, sources = [], {}
    for run_id in sorted(set(mapping.values())):
        path = RESULTS / run_id / "translations.jsonl"
        latest = run.dedupe_latest(rows_of(path), lambda r: (r["model"], r["id"]))
        sources[run_id] = {"translations_sha256": sha(path), "models": sorted(n for n, r in mapping.items() if r == run_id)}
        for row in latest:
            if mapping.get(row["model"]) == run_id:
                rows.append(row)
    keys = Counter((r["model"], r["id"]) for r in rows)
    assert all(v == 1 for v in keys.values())
    assert set(keys) == {(n, i) for n in mapping for i in ids}, "published rows do not cover models x inputs"
    for entry in base["models"]:
        counted = next(iter(entry["observation_provenance"]["translations_by_run"].values()))
        assert counted == sum(1 for r in rows if r["model"] == entry["name"]), entry["name"]
    key = lambda r: (r["model"], r["id"])
    rows.sort(key=key)
    manifest = {
        "run_id": spec["run_id"], "judge_set": JUDGE_SET, "prepared_at": now(),
        "judge_models": [j["model_id"] for j in judges_of()], "judges": judges_of(),
        "base_report": {"path": str(base_path.relative_to(ROOT)), "sha256": sha(base_path), "run_id": base["run_id"]},
        "dataset_sha256": sha(spec["dataset"]), "dataset_segments": len(dataset),
        "source_runs": sources, "candidate_regenerated": False,
        "rows": len(rows), "returned": sum(r.get("error") is None and bool(r.get("output_text")) for r in rows),
    }
    if base.get("primary_only_extensions"):
        manifest["primary_only_extensions"] = base["primary_only_extensions"]
    if folder.exists():
        previous = read(folder / "manifest.json")
        for field in ("judges", "dataset_sha256"):
            assert previous[field] == manifest[field], f"{field} changed since prepare; use a new judge set name"
        for run_id, src in previous["source_runs"].items():
            assert manifest["source_runs"].get(run_id) == src, f"{run_id} changed since prepare"
        existing = rows_of(folder / "translations.jsonl")
        before = {n for src in previous["source_runs"].values() for n in src["models"]}
        assert sorted(existing, key=key) == [r for r in rows if r["model"] in before], "prepared rows changed"
        same_base = previous["base_report"] == manifest["base_report"]
        if same_base and previous.get("primary_only_extensions") == manifest.get("primary_only_extensions"):
            print(f"{spec['run_id']} already prepared ({previous['rows']} rows)")
            return previous
        added = [r for r in rows if r["model"] not in before]
        with open(folder / "translations.jsonl", "a", encoding="utf-8") as f:
            for row in added:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        manifest["prepared_at"] = previous["prepared_at"]
        manifest["base_history"] = previous.get("base_history", []) + (
            [] if same_base else [previous["base_report"] | {"extended_at": now()}])
        write_json(folder / "manifest.json", manifest)
        print(f"extended {spec['run_id']} onto {base['run_id']}: +{len(added)} rows "
              f"({sorted({r['model'] for r in added})})")
        return manifest
    folder.mkdir(parents=True)
    write_rows(folder / "translations.jsonl", rows)
    write_rows(folder / "dataset.jsonl", dataset)
    write_json(folder / "manifest.json", manifest)
    print(f"prepared {spec['run_id']}: {manifest['rows']} rows, {manifest['returned']} returned, "
          f"{len(mapping)} models from {len(sources)} runs")
    return manifest


# ── judge ────────────────────────────────────────────────────────────────────
async def call(clients, judge_cfg, prompt):
    if judge_cfg["api"] == "bedrock_mantle":
        return await run.call_mantle(clients["mantle"], judge_cfg.get("mantle_region", "us-east-1"), judge_cfg["model_id"],
                                     prompt, response_format={"type": "json_object"},
                                     reasoning_effort=judge_cfg.get("mantle_reasoning_effort"))
    return await run.call_bedrock(clients["bedrock"], judge_cfg["model_id"], prompt, judge_cfg.get("bedrock_reasoning_effort"))


async def call_with_fallback(clients, judge_cfg, prompt):
    try:
        return judge_cfg["name"], await call(clients, judge_cfg, prompt)
    except run.ContentFilteredError:
        if not judge_cfg.get("fallback_model_id"):
            raise
        return judge_cfg["fallback_name"], await call(clients, {"api": "bedrock", "model_id": judge_cfg["fallback_model_id"]}, prompt)


def null_scores(judges):
    out = {a: None for a in judge.AXES} | {"overall": None, "chrf": None, "judges_used": None}
    for name in [n for j in judges for n in (j["name"], j.get("fallback_name")) if n]:
        out |= {f"{name}_{k}": None for k in (*judge.AXES, "overall", "tokens_in", "tokens_out",
                                                "cache_read_tokens", "cache_write_tokens")}
    return out


def parse_judge_text(text):
    """(scores, extracted). Strict bench.judge.parse_scores first, so every reply
    that is pure JSON parses exactly as before. claude-fable-5.2 (Converse, no
    JSON mode) occasionally writes its reasoning first and ends with the score
    object; only then take the one JSON object that closes the reply (nothing
    but whitespace after it) and validate it with the same parse_scores."""
    try:
        return judge.parse_scores(text), False
    except json.JSONDecodeError:
        decoder = json.JSONDecoder()
        for start in (i for i in range(len(text) - 1, -1, -1) if text[i] == "{"):
            try:
                obj, end = decoder.raw_decode(text, start)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict) and not text[end:].strip():
                return judge.parse_scores(json.dumps(obj)), True
            break
        raise


async def judge_one(clients, judges, seg, candidate):
    """bench.judge.judge_one's row shape, plus per-judge cache tokens."""
    prompt = judge.build_rubric_prompt(seg, candidate)
    outcomes = await asyncio.gather(*(call_with_fallback(clients, j, prompt) for j in judges), return_exceptions=True)
    per_judge = {}
    for outcome in outcomes:
        if isinstance(outcome, BaseException):
            raise outcome
        name, result = outcome
        scores, extracted = parse_judge_text(result["text"])
        scores["overall"] = round(sum(scores.values()) / len(scores), 3)
        per_judge[name] = {**scores, "tokens_in": result["tokens_in"], "tokens_out": result["tokens_out"],
                           "cache_read_tokens": result.get("cache_read_tokens", 0),
                           "cache_write_tokens": result.get("cache_write_tokens", 0)}
        if extracted:
            per_judge[name]["json_extracted"] = True
    names = list(per_judge)
    averaged = {a: round(sum(per_judge[n][a] for n in names) / len(names), 3) for a in judge.AXES}
    averaged["overall"] = round(sum(averaged.values()) / len(averaged), 3)
    averaged["judges_used"] = names
    if seg.get("ref_text") and seg.get("ref_source") != "llm":
        averaged["chrf"] = round(sacrebleu.sentence_chrf(candidate, [seg["ref_text"]]).score, 2)
    else:
        averaged["chrf"] = None
    out = dict(averaged)
    for name, values in per_judge.items():
        for key, value in values.items():
            out[f"{name}_{key}"] = value
    return out


def row_cost(row, judges):
    total = 0.0
    for j in judges:
        for name, pin, pout, pread, pwrite in (
                (j["name"], j["price_in"], j["price_out"], j.get("price_cache_read", 0), j.get("price_cache_write", 0)),
                (j.get("fallback_name"), j.get("fallback_price_in"), j.get("fallback_price_out"), 0, 0)):
            if name and row.get(f"{name}_tokens_in") is not None:
                total += (row[f"{name}_tokens_in"] * pin + row[f"{name}_tokens_out"] * pout +
                          (row.get(f"{name}_cache_read_tokens") or 0) * pread +
                          (row.get(f"{name}_cache_write_tokens") or 0) * pwrite) / 1e6
    return total


async def judge_surface(surface, concurrency, max_usd, limit=None):
    import boto3
    cfg = run.load_config()
    run.register_temperature_omissions(cfg)
    judges = judges_of(cfg)
    spec = SURFACES[surface]
    folder = RESULTS / spec["run_id"]
    manifest = read(folder / "manifest.json")
    assert manifest["judges"] == judges, "judge set changed since prepare"
    translations = [r for r in rows_of(folder / "translations.jsonl") if r.get("error") is None and r.get("output_text")]
    segments = {s["id"]: s for s in rows_of(folder / "dataset.jsonl")}
    cache = run.ResultCache(folder / "judgments.jsonl")
    spent = sum(row_cost(r, judges) for r in rows_of(cache.path)) if cache.path.exists() else 0.0
    todo = [t for t in translations if not cache.has(t["model"], t["id"])]
    if limit:
        todo = todo[:limit]
    print(f"{surface}: {len(todo)}/{len(translations)} to judge, ${spent:.2f} spent so far, cap ${max_usd}", flush=True)
    clients = {"mantle": boto3.Session(), "bedrock": boto3.client("bedrock-runtime", region_name=cfg["aws"]["region"])}
    sem = asyncio.Semaphore(concurrency)
    state = {"spent": spent, "done": 0, "failed": 0, "stopped": False}

    async def one(t):
        async with sem:
            if state["spent"] >= max_usd:
                state["stopped"] = True
                return
            model_judges = [j for j in judges if t["model"] not in j.get("skip_for_models", ())]
            details = None
            try:
                scores, error = await judge_one(clients, model_judges, segments[t["id"]], t["output_text"]), None
            except Exception as e:
                details = run.failure_details(e)
                scores, error = null_scores(judges), f"{details['type']}: {details['message']}"
                state["failed"] += 1
            row = {"model": t["model"], "id": t["id"], **scores, "error": error, "judge_error_details": details}
            state["spent"] += row_cost(row, judges)
            await cache.append(row)
            state["done"] += 1
            if state["done"] % 500 == 0:
                print(f"{now()} {surface} {state['done']}/{len(todo)} failed {state['failed']} ${state['spent']:.2f}", flush=True)

    await asyncio.gather(*(one(t) for t in todo))
    remaining = sum(not cache.has(t["model"], t["id"]) for t in translations)
    print(f"{surface}: judged {state['done']}, failed {state['failed']}, remaining {remaining}, "
          f"${state['spent']:.2f}{' (stopped at cap)' if state['stopped'] else ''}", flush=True)
    return remaining


def spent_usd(surface):
    """Measured judge cost recorded so far for one surface (failed attempts' partial usage included)."""
    path = RESULTS / SURFACES[surface]["run_id"] / "judgments.jsonl"
    judges = judges_of()
    return sum(row_cost(r, judges) for r in rows_of(path)) if path.exists() else 0.0


# Pilot measurement (100 prompts, both judges at effort low) used until real
# judgments exist; afterwards the measured mean per recorded row is used.
PILOT_USD_PER_JUDGMENT = 0.0134


def usd_per_judgment():
    judges = judges_of()
    rows = [r for spec in SURFACES.values() if (path := RESULTS / spec["run_id"] / "judgments.jsonl").exists()
            for r in rows_of(path)]
    return sum(row_cost(r, judges) for r in rows) / len(rows) if rows else PILOT_USD_PER_JUDGMENT


# ── report ───────────────────────────────────────────────────────────────────
# Fields that do not depend on the judges; they must come out identical to the
# published base report, which proves the same rows were graded.
JUDGE_FREE = ("segments", "successful_translations", "translation_failures", "chrf")


def joined_rows(surface):
    spec = SURFACES[surface]
    folder = RESULTS / spec["run_id"]
    translations = rows_of(folder / "translations.jsonl")
    judgments = run.dedupe_latest(rows_of(folder / "judgments.jsonl"), lambda r: (r["model"], r["id"]))
    by_key = {(j["model"], j["id"]): j for j in judgments}
    manifest = read(folder / "manifest.json")
    source_of = {name: run_id for run_id, src in manifest["source_runs"].items() for name in src["models"]}
    segments = rows_of(folder / "dataset.jsonl")
    doc_type = {s["id"]: s["doc_type"] for s in segments}
    joined = []
    for t in translations:
        j = by_key.get((t["model"], t["id"]), {})
        row = {**t, "translation_error": t.get("error"), "judge_attempted": bool(j),
               "translation_source_run": source_of[t["model"]], "judgment_source_run": spec["run_id"] if j else None}
        for k, v in j.items():
            if k == "error":
                row["judge_error"] = v
            elif k not in ("model", "id"):
                row[k] = v
        row.setdefault("judge_error", None)
        row["doc_type"] = doc_type[t["id"]]
        joined.append(row)
    return joined, segments, judgments


def judge_cost(judgments, judges):
    out, total = [], 0.0
    for j in judges:
        entries = [(j["name"], j["model_id"], j["price_in"], j["price_out"], j.get("price_cache_read", 0), j.get("price_cache_write", 0))]
        if j.get("fallback_name"):
            entries.append((j["fallback_name"], j["fallback_model_id"], j["fallback_price_in"], j["fallback_price_out"], 0, 0))
        for name, model_id, pin, pout, pread, pwrite in entries:
            rows = [r for r in judgments if r.get(f"{name}_tokens_in") is not None]
            tin, tout = (sum(r[f"{name}_tokens_{k}"] for r in rows) for k in ("in", "out"))
            cread = sum(r.get(f"{name}_cache_read_tokens") or 0 for r in rows)
            cwrite = sum(r.get(f"{name}_cache_write_tokens") or 0 for r in rows)
            cost = round((tin * pin + tout * pout + cread * pread + cwrite * pwrite) / 1e6, 4)
            total += cost
            out.append({"judge_model": model_id, "name": name, "judged_segments": len(rows), "tokens_in": tin,
                        "tokens_out": tout, "cache_read_tokens": cread, "cache_write_tokens": cwrite, "cost_usd": cost})
    return {"judges": out, "cost_usd_total": round(total, 4),
            "note": "Latest successful judgment per segment; cache read/write tokens priced at each judge's cache rates."}


def regraded_entry(base_entry, rows, baseline_rows, check=JUDGE_FREE):
    entry = copy.deepcopy(base_entry)
    # Keep the base report's comparison population: models the base never
    # paired with the baseline (extension cohorts, paired_segments 0) are not
    # given a new cross-run comparison here.
    if not (base_entry["aggregate"].get("baseline_comparison") or {}).get("paired_segments"):
        baseline_rows = []
    quality = report.aggregate_quality(rows)
    for key in check:
        assert quality[key] == base_entry["aggregate"][key], f"{base_entry['name']}: {key} {quality[key]} != {base_entry['aggregate'][key]}"
    aggregate = entry["aggregate"]
    # chrF is stored with judgments, so an ungraded primary-only entry has none yet.
    aggregate.update({k: v for k, v in quality.items() if k not in JUDGE_FREE or k not in check and aggregate[k] is None})
    aggregate["baseline_comparison"] = report.baseline_comparison(rows, baseline_rows)
    successful = quality["successful_translations"]
    complete = quality["judged_segments"] == quality["quality_eligible_segments"] == successful
    cost, passes = aggregate.get("cost_total_usd"), quality["quality_pass_segments"]
    aggregate["cost_per_quality_pass_usd"] = round(cost / passes, 5) if cost is not None and complete and passes else None
    entry["by_pair"] = {}
    for pair in base_entry["by_pair"]:
        src, tgt = pair.split("-")
        entry["by_pair"][pair] = report.aggregate_quality([r for r in rows if r["src_lang"] == src and r["tgt_lang"] == tgt])
    entry["by_track"] = {}
    for track in base_entry["by_track"]:
        track_rows = [r for r in rows if report.track_of(r["doc_type"]) == track]
        entry["by_track"][track] = report.aggregate_quality(track_rows)
        entry["by_track"][track]["baseline_comparison"] = report.baseline_comparison(
            track_rows, [r for r in baseline_rows if report.track_of(r["doc_type"]) == track])
    if "by_lang_group" in base_entry:
        entry["by_lang_group"] = {g: report.aggregate_quality([r for r in rows if report.LANG_GROUP.get(report._classified_lang(r)) == g])
                                  for g in base_entry["by_lang_group"]}
    provenance = entry.setdefault("observation_provenance", {})
    provenance["judgments_by_run"] = dict(Counter(r["judgment_source_run"] for r in rows if r.get("judge_attempted")))
    return entry


def spearman(xs, ys):
    def ranks(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        out = [0.0] * len(v)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
                j += 1
            for k in range(i, j + 1):
                out[order[k]] = (i + j) / 2 + 1
            i = j + 1
        return out
    rx, ry = ranks(xs), ranks(ys)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    var = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    return cov / var if var else None


def interpretation(surface, out, base, judges):
    """Data-backed reading of the regrade against the base report's judges."""
    old = {m["name"]: m["aggregate"].get("judge_overall") for m in base["models"]}
    new = {m["name"]: m["aggregate"].get("judge_overall") for m in out["models"]}
    names = [n for n in new if new[n] is not None and old.get(n) is not None]
    shift = sum(new[n] - old[n] for n in names) / len(names)
    rho = spearman([old[n] for n in names], [new[n] for n in names])
    rank = lambda d: {n: i + 1 for i, n in enumerate(sorted(names, key=lambda n: (-d[n], n)))}
    ro, rn = rank(old), rank(new)
    movers = [n for n in sorted(names, key=lambda n: (-abs(ro[n] - rn[n]), n)) if ro[n] != rn[n]][:3]
    single = sorted({m for j in judges for m in j.get("skip_for_models", ())} & set(new))
    # The base reports' judge sets: KO integrated = scenario default judges,
    # EN judge2 = astra-fable51 (bench.model_extension.ALT_JUDGE_SET).
    scenario = run.load_config()["scenario"]["translation"]
    base_set = scenario["judges"] if surface == "ko" else scenario["judge_sets"]["astra-fable51"]
    old_judges = " · ".join(j["model_id"] for j in base_set)
    language = "한국어↔15개 언어 · 3300개 입력" if surface == "ko" else "영어↔14개 언어 · 3080개 입력"
    text = (f"{language} · {len(out['models'])}개 모델의 기록된 번역을 gpt-6.2-astra · claude-fable-5.2"
            f"(둘 다 reasoning effort low)로 다시 채점했습니다. 번역은 다시 생성하지 않았고, 번역 실패·chrF·비용·처리량은 "
            f"기준 리포트({base['run_id']}, 평가자 {old_judges})와 같습니다. "
            f"종합 점수는 모델 평균 {shift:+.3f}점 달라졌고, 이전 평가자 기준 순위와의 Spearman 상관은 {rho:.3f}입니다. "
            + ("순위 변화가 큰 모델: " + ", ".join(f"{n} {ro[n]}→{rn[n]}위" for n in movers) + ". " if movers
               else "모델 순위는 그대로입니다. "))
    if single:
        text += (f"평가자와 같은 모델({', '.join(single)})은 나머지 한 평가자만 채점했습니다. 두 평가자 원점수가 필요한 "
                 "통과·위험 의심·불일치 지표는 이 모델들에 없고, 종합 점수도 단일 평가자 기준이라 다른 모델과 직접 비교할 때 주의하세요. ")
    for extra in base.get("primary_only_extensions", []):
        text += (f"{', '.join(extra['models'])}({extra['tag']})은 이 평가자 조합으로만 채점해 이전 평가자 리포트에는 없고, "
                 "위의 점수 변화·순위 비교에서도 빠집니다. ")
    failed = out["regrading"]["failed_judgment_attempts"]
    if failed:
        text += f"평가 요청 실패 {failed}건은 같은 설정으로 재시도했고, 비용은 최종 성공 채점 기준 추정치입니다. "
    extracted = {n: c for n, c in out["regrading"].get("json_extracted_judgments", {}).items() if c}
    if extracted:
        text += ("근거 문장 뒤에 점수 JSON을 붙여 답한 채점 "
                 + ", ".join(f"{n} {c}건" for n, c in extracted.items())
                 + "은 응답 끝의 JSON 객체만 같은 축·범위 검증으로 읽었습니다.")
    return text.strip()


def publish(surface, allow_pending=False):
    spec = SURFACES[surface]
    cfg = run.load_config()
    judges = judges_of(cfg)
    base_path, run_id = latest_base(surface)
    base = with_primary_only(surface, read(base_path))
    manifest = read(RESULTS / spec["run_id"] / "manifest.json")
    assert manifest["base_report"]["sha256"] == sha(base_path), "newer base published since prepare; rerun prepare and judge"
    extras = base.get("primary_only_extensions", [])
    assert manifest.get("primary_only_extensions", []) == extras, "primary-only extensions changed since prepare; rerun prepare and judge"
    ungraded = {n for e in extras for n in e["models"]}  # no judge-free chrF in the collection report
    joined, segments, judgments = joined_rows(surface)
    returned = [r for r in joined if r["translation_error"] is None and r.get("output_text")]
    pending = [r for r in returned if not report.valid_judgment(r)]
    if pending and not allow_pending:
        raise SystemExit(f"{len(pending)} returned translations not validly judged yet; rerun judge")
    baseline_rows = [r for r in joined if r["model"] == report.BASELINE_MODEL]
    out = copy.deepcopy(base)
    check = JUDGE_FREE[:3] if allow_pending else JUDGE_FREE  # chrF comes with each judgment
    out["models"] = [regraded_entry(e, [r for r in joined if r["model"] == e["name"]], baseline_rows,
                                    JUDGE_FREE[:3] if e["name"] in ungraded else check) for e in base["models"]]
    out["samples"] = report.build_samples(joined, segments)
    out["judge_cost"] = judge_cost(judgments, judges)
    out["run_id"] = run_id
    out["parent_run_id"] = base["run_id"]
    out["judge_set"] = {"name": JUDGE_SET, "judges": [{k: j[k] for k in ("name", "model_id") if k in j} |
                                                       {"effort": j.get("mantle_reasoning_effort") or j.get("bedrock_reasoning_effort"),
                                                        "skip_for_models": j.get("skip_for_models", [])} for j in judges]}
    out["regrading"] = {
        "regraded_at": now(), "judge_run_id": spec["run_id"], "base_report": manifest["base_report"],
        "source_runs": manifest["source_runs"], "candidate_regenerated": False,
        "judge_free_fields_verified": list(JUDGE_FREE),
        "recorded_judgment_rows": len(rows_of(RESULTS / spec["run_id"] / "judgments.jsonl")),
        "failed_judgment_attempts": sum(bool(r.get("error")) for r in rows_of(RESULTS / spec["run_id"] / "judgments.jsonl")),
        # Final judgments whose score object was taken from the end of a reply
        # that also carried prose (parse_judge_text); per judge.
        "json_extracted_judgments": {j["name"]: sum(bool(r.get(f"{j['name']}_json_extracted")) for r in judgments)
                                     for j in judges},
        # Code at publish time (aggregation); judge calls are recorded per row.
        "publish_code_sha256": {"bench/rejudge.py": sha(__file__), "bench/report.py": sha(report.__file__)},
    }
    titles = {"ko": f"통합 벤치마크 결과 · 판정 astra-6.2+fable-5.2 · {len(out['models'])}개 모델",
              "en": f"영어 중심 번역 비교 · 판정 astra-6.2+fable-5.2 · {len(out['models'])}개 모델"}
    out["title"] = titles[surface]
    if surface == "en":
        out["default"] = True
    out["interpretation"] = interpretation(surface, out, base, judges)
    if allow_pending:
        return out
    path = DOCS / f"{run_id}.json"
    # report.write_report keeps index.json sorted; the dashboard picks the
    # primary judge set by its `judge_set` field, not by index order.
    report.write_report(out)
    print(f"wrote {path.relative_to(ROOT)} ({len(out['models'])} models, judge cost ${out['judge_cost']['cost_usd_total']:.2f})")
    return out


# ── selfcheck: no API calls ──────────────────────────────────────────────────
def selfcheck():
    judges = judges_of()
    by_name = {j["name"]: j for j in judges}
    assert [j["name"] for j in judges] == ["astra62", "fable52"], judges
    assert by_name["astra62"]["mantle_reasoning_effort"] == by_name["fable52"]["bedrock_reasoning_effort"] == "low"

    # Cost: hand-computed from the configured $/1M prices, cache tokens included.
    row = {"astra62_tokens_in": 1000, "astra62_tokens_out": 100, "astra62_cache_read_tokens": 500,
           "astra62_cache_write_tokens": 0, "fable52_tokens_in": 2000, "fable52_tokens_out": 50,
           "fable52_cache_read_tokens": 0, "fable52_cache_write_tokens": 100}
    # (1000*8.8 + 100*44 + 500*0.44) + (2000*8.8 + 50*44 + 100*11) = 34320 → $0.03432
    assert abs(row_cost(row, judges) - 0.03432) < 1e-12, row_cost(row, judges)
    fallback = {"fable52-fallback_tokens_in": 1000, "fable52-fallback_tokens_out": 100}
    assert abs(row_cost(fallback, judges) - 0.0075) < 1e-12  # 1000*5 + 100*25
    cost = judge_cost([row, fallback], judges)
    assert [c["cost_usd"] for c in cost["judges"]] == [0.0134, 0.0209, 0.0075] and cost["cost_usd_total"] == 0.0418, cost

    # parse_judge_text: strict JSON unchanged; prose + one closing object extracted
    # and validated the same way; anything else still fails.
    good = {"adequacy": 3, "terminology": 4, "numbers_entities_dates": 2, "fluency": 5, "format": 5}
    pure = json.dumps(good)
    assert parse_judge_text(pure) == (judge.parse_scores(pure), False)
    tail = f'Source "{{x}}" means {{y}}. Adequacy: 3.\n\n{pure}\n'
    assert parse_judge_text(tail) == (judge.parse_scores(pure), True), parse_judge_text(tail)
    for bad, error in ((f"{pure} trailing prose", json.JSONDecodeError), ("no object at all", json.JSONDecodeError),
                       ('note {"a": 1}' + " " + json.dumps({"x": good}), json.JSONDecodeError),
                       ("why\n" + json.dumps({k: v for k, v in good.items() if k != "format"}), ValueError),
                       ("why\n" + json.dumps(good | {"fluency": 6}), ValueError)):
        try:
            parse_judge_text(bad)
        except error:
            pass
        else:
            raise AssertionError(f"parsed {bad!r}")

    # judge_one: averaged + per-judge fields, using stubbed judge replies.
    replies = {"astra62": dict.fromkeys(judge.AXES, 4), "fable52": dict.fromkeys(judge.AXES, 5)}
    replies["fable52"]["format"] = 3

    async def stub(clients, judge_cfg, prompt):
        text = json.dumps(replies[judge_cfg["name"]])
        if prompt.endswith("PROSE") and judge_cfg["name"] == "fable52":
            text = "Reasoning first.\n\n" + text
        return judge_cfg["name"], {"text": text, "tokens_in": 10, "tokens_out": 2, "cache_read_tokens": 7}
    global call_with_fallback
    real, call_with_fallback = call_with_fallback, stub
    try:
        seg = {"id": "flores-1-ko-en", "src_lang": "ko", "tgt_lang": "en", "src_text": "가", "doc_type": "flores",
               "ref_text": "a", "ref_source": "human"}
        out = asyncio.run(judge_one({}, judges, seg, "a"))
        single = asyncio.run(judge_one({}, judges[1:], {**seg, "ref_source": "llm"}, "a"))
        real_prompt, judge.build_rubric_prompt = judge.build_rubric_prompt, lambda s, c: "rubric PROSE"
        try:
            prose = asyncio.run(judge_one({}, judges, seg, "a"))
        finally:
            judge.build_rubric_prompt = real_prompt
    finally:
        call_with_fallback = real
    assert out["format"] == 3.5 and out["adequacy"] == 4.5 and out["overall"] == 4.3, out
    assert out["judges_used"] == ["astra62", "fable52"] and out["astra62_cache_read_tokens"] == 7
    assert out["fable52_overall"] == 4.6 and out["chrf"] == 100.0, out
    assert single["judges_used"] == ["fable52"] and single["overall"] == 4.6 and single["chrf"] is None, single
    assert "fable52_json_extracted" not in out and "astra62_json_extracted" not in prose, (out, prose)
    assert prose["fable52_json_extracted"] is True and {k: prose[k] for k in out} == out, prose

    # regraded_entry: judge-free fields must match the base report exactly.
    def make(i, score, judged=True):
        r = {"model": "m", "id": f"flores-{i}-ko-en", "src_lang": "ko", "tgt_lang": "en", "doc_type": "flores",
             "output_text": "x", "translation_error": None, "judge_attempted": judged, "judge_error": None,
             "chrf": 50.0, "judges_used": ["astra62", "fable52"]}
        for name in ("", "astra62_", "fable52_"):
            r |= {f"{name}{a}": score for a in [*judge.AXES, "overall"]}
        return r
    old = [make(i, 3.0) for i in range(4)]
    new = [make(i, 4.0) for i in range(4)]
    base_entry = {"name": "m", "aggregate": {**report.aggregate_quality(old), "cost_total_usd": 1.0,
                                             "baseline_comparison": report.baseline_comparison(old, old)},
                  "by_pair": {"ko-en": {}}, "by_track": {"flores": {}}}
    new = [r | {"judgment_source_run": "x"} for r in new]
    entry = regraded_entry(base_entry, new, old)
    assert entry["aggregate"]["judge_overall"] == 4.0 and base_entry["aggregate"]["judge_overall"] == 3.0
    assert entry["aggregate"]["baseline_comparison"]["mean_delta"] == 1.0
    assert entry["aggregate"]["cost_per_quality_pass_usd"] == 0.25 and entry["by_pair"]["ko-en"]["judge_overall"] == 4.0
    assert entry["observation_provenance"]["judgments_by_run"] == {"x": 4}
    unpaired = copy.deepcopy(base_entry)
    unpaired["aggregate"]["baseline_comparison"] = report.baseline_comparison(old, [])
    entry = regraded_entry(unpaired, new, old)
    assert entry["aggregate"]["baseline_comparison"]["paired_segments"] == 0
    assert entry["by_track"]["flores"]["baseline_comparison"]["paired_segments"] == 0
    # A primary-only entry has no chrF until this judge set grades it.
    ungraded = copy.deepcopy(unpaired)
    ungraded["aggregate"]["chrf"] = None
    entry = regraded_entry(ungraded, new, old, JUDGE_FREE[:3])
    assert entry["aggregate"]["chrf"] == 50.0 and entry["aggregate"]["judge_overall"] == 4.0
    assert publish_name("ko", "2026-12-14b", ["20261221b"]) == f"ko-{JUDGE_SET}-2026-12-21b"
    assert publish_name("en", "20270102", ["20261221b"]) == f"en-{JUDGE_SET}-20270102"
    try:
        regraded_entry(base_entry, new[:3], old)
    except AssertionError:
        pass
    else:
        raise AssertionError("a missing row must fail the judge-free check")

    # Prepared runs: the frozen source translations are still byte-identical,
    # and every judgment belongs to a prepared row.
    for surface, spec in SURFACES.items():
        folder = RESULTS / spec["run_id"]
        if not (folder / "manifest.json").exists():
            continue
        manifest = read(folder / "manifest.json")
        assert manifest["judges"] == judges, f"{surface}: judge set changed since prepare"
        base_path = ROOT / manifest["base_report"]["path"]
        assert manifest["base_report"]["sha256"] == sha(base_path), f"{surface}: base report changed"
        for run_id, src in manifest["source_runs"].items():
            assert sha(RESULTS / run_id / "translations.jsonl") == src["translations_sha256"], f"{run_id} changed"
        keys = {(r["model"], r["id"]) for r in rows_of(folder / "translations.jsonl")}
        assert len(keys) == manifest["rows"]
        if (folder / "judgments.jsonl").exists():
            stray = {(r["model"], r["id"]) for r in rows_of(folder / "judgments.jsonl")} - keys
            assert not stray, f"{surface}: judgments for unprepared rows {sorted(stray)[:3]}"
        extras = manifest.get("primary_only_extensions", [])
        for e in extras:
            assert sha(ROOT / e["collection_report"]["path"]) == e["collection_report"]["sha256"], f"{e['tag']}: collection report changed"
            assert sha(EXTENSIONS / e["tag"] / "contract.json") == e["contract_sha256"], f"{e['tag']}: contract changed"
        ungraded = {n for e in extras for n in e["models"]}
        published = DOCS / (publish_name(surface, spec["base_pattern"].fullmatch(base_path.stem).group(1),
                                         [e["tag"] for e in extras]) + ".json")
        if published.exists():
            out = read(published)
            base = {m["name"]: m for m in read(base_path)["models"]}
            for e in extras:
                base |= {m["name"]: m for m in read(ROOT / e["collection_report"]["path"])["models"]}
            assert {m["name"] for m in out["models"]} == set(base), f"{surface}: published models differ"
            assert out["judge_set"]["name"] == JUDGE_SET and out["parent_run_id"] == read(base_path)["run_id"]
            for m in out["models"]:
                for key in JUDGE_FREE[:3] if m["name"] in ungraded else JUDGE_FREE:
                    assert m["aggregate"][key] == base[m["name"]]["aggregate"][key], (surface, m["name"], key)
                for key in ("cost_total_usd", "cost_per_segment_usd", "wall_clock_seconds"):
                    assert m["aggregate"].get(key) == base[m["name"]]["aggregate"].get(key), (surface, m["name"], key)
        print(f"{surface}: prepared run verified")
    print("rejudge selfcheck passed")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["prepare", "judge", "report", "selfcheck"])
    p.add_argument("--surface", choices=sorted(SURFACES))
    p.add_argument("--concurrency", type=int, default=48)
    p.add_argument("--max-usd", type=float)
    p.add_argument("--limit", type=int)
    args = p.parse_args(argv)
    if args.command == "selfcheck":
        return selfcheck()
    if not args.surface:
        p.error("--surface is required")
    if args.command == "prepare":
        prepare(args.surface)
    elif args.command == "judge":
        if args.max_usd is None:
            p.error("--max-usd is required for judge")
        return int(asyncio.run(judge_surface(args.surface, args.concurrency, args.max_usd, args.limit)) != 0)
    elif args.command == "report":
        publish(args.surface)
    return 0


if __name__ == "__main__":
    sys.exit(main())
