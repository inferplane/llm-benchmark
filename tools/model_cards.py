"""Official facts for the model cards in the dashboard's MODEL COMPARISON table.

Fetches each model's official page (Amazon Bedrock model card, or the
publisher's Hugging Face page for self-hosted weights) and the AWS Price List,
extracts the facts with fixed patterns and writes ``docs/model-cards.json``.
Nothing is inferred: a fact the page does not state is ``null`` and the
dashboard shows it as not confirmed. Each extracted fact keeps the page's own
wording in ``quotes``. Measured results are not stored here; docs/app.js reads
them from the published reports.

    uv run python3 tools/model_cards.py            # fetch and write (needs AWS credentials for prices)
    uv run python3 tools/model_cards.py --check    # offline: file covers every published model
"""
import argparse
import html
import json
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bench import run  # noqa: E402

OUT = ROOT / "docs/model-cards.json"
AWS = "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-{}.html"
HF = "https://huggingface.co/{}"
BEDROCK_PAGES = {  # config.toml name -> model card slug
    "amazon-ergo-1.0": "amazon-ergo-1-0", "claude-fable-5.1": "anthropic-claude-fable-5-1",
    "claude-fable-5.2": "anthropic-claude-fable-5-2", "claude-haiku-4.5": "anthropic-claude-haiku-4-5",
    "claude-haiku-5.5": "anthropic-claude-haiku-5-5", "claude-opus-5.5": "anthropic-claude-opus-5-5",
    "claude-opus-5.6": "anthropic-claude-opus-5-6", "claude-sonnet-4.5": "anthropic-claude-sonnet-4-5",
    "claude-sonnet-5": "anthropic-claude-sonnet-5", "claude-sonnet-5.5": "anthropic-claude-sonnet-5-5",
    "claude-sonnet-5.6": "anthropic-claude-sonnet-5-6", "gemma-4-31b-bedrock": "google-gemma-4-31b",
    "glm-4.7-flash": "zai-glm-4-7-flash", "glm-5.3": "zai-glm-5-3", "gpt-5.4": "openai-gpt-54",
    "gpt-5.5": "openai-gpt-55", "gpt-5.6-luna": "openai-gpt-56-luna", "gpt-5.6-terra": "openai-gpt-56-terra",
    "gpt-6-astra": "openai-gpt-6-astra", "gpt-6-luna": "openai-gpt-6-luna", "gpt-6.1-sol": "openai-gpt-6-1-sol",
    "gpt-6.1-terra": "openai-gpt-6-1-terra", "gpt-6.2-astra": "openai-gpt-6-2-astra",
    "gpt-6.2-sol": "openai-gpt-6-2-sol", "gpt-6.3-astra": "openai-gpt-6-3-astra",
    "gpt-oss-120b": "openai-gpt-oss-120b", "gpt-oss-20b": "openai-gpt-oss-20b", "grok-4.3": "xai-grok-4-3",
    "grok-4.6": "xai-grok-4-6", "grok-4.7": "xai-grok-4-7", "kimi-k3": "moonshot-ai-kimi-k3",
    "kimi-k3.1": "moonshot-ai-kimi-k3-1-highspeed", "kimi-k3.2-flash": "moonshot-ai-kimi-k3-2-flash",
    "llama-3.3-70b-bedrock": "meta-llama-3-3-70b-instruct",
    "llama4-maverick": "meta-llama-4-maverick-17b-instruct", "llama4-scout": "meta-llama-4-scout-17b-instruct",
    "ministral-14b": "mistral-ai-ministral-14b-3-0", "nemotron-nano-3-30b": "nvidia-nemotron-nano-3-30b",
    "nemotron-super-3-120b": "nvidia-nemotron-super-3-120b", "nova-lite": "amazon-nova-lite",
    "nova-micro": "amazon-nova-micro", "nova-pro": "amazon-nova-pro", "qwen3-235b-a22b": "qwen-qwen3-235b-a22b-2507",
    "qwen3-32b": "qwen-qwen3-32b",
}
PRICE_NAMES = {  # AWS Price List model names that differ from the config name
    "gemma-4-31b-bedrock": "google.gemma-4-31b", "grok-4.3": "xai.grok-4.3", "grok-4.6": "xai.grok-4.6",
    "llama-3.3-70b-bedrock": "Llama 3.3 70B", "llama4-maverick": "Llama 4 Maverick 17B",
    "llama4-scout": "Llama 4 Scout 17B", "ministral-14b": "Ministral 14B 3.0", "amazon-ergo-1.0": "Amazon Ergo 1.0",
    "nemotron-super-3-120b": "NVIDIA Nemotron 3 Super 120B A12B", "qwen3-235b-a22b": "Qwen3 235B A22B 2507",
}
PUBLISHERS = {"LGAI-EXAONE": "LG AI Research", "Qwen": "Qwen", "meta-llama": "Meta"}
NOT_STANDARD = re.compile(r"global|batch|flex|priority|cach|long|custom|latency|provision|ultrafast|reserved|_1h", re.I)
FIELDS = {"launched": "Model launch date:", "context": "Context window:", "max_output": "Max output tokens:",
          "temperature": "Sampling parameters:", "reasoning": "Reasoning:", "knowledge_cutoff": "Knowledge cutoff:",
          "lifecycle": "Model lifecycle:"}
LABELS = [*FIELDS.values(), "EOL no sooner than:", "Legacy period:", "Legacy date:", "Model lifecycle policy:", "Model EOL date:",
          "End User License", "Preserved thinking:", "Marketplace product ID:", "Input Modalities"]


def page_text(url):
    request = urllib.request.Request(url, headers={"User-Agent": "llm-benchmark-model-cards/1.0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        page = response.read(5_000_000).decode("utf-8", "replace")
    page = re.sub(r"(?s)<(script|style)\b.*?</\1>", " ", page)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))


def iso_date(text):
    match = re.search(r"([A-Z][a-z]{2})[a-z]*\.? (\d{1,2}), (\d{4})", text)
    if match:
        month, day, year = match.groups()
    elif match := re.search(r"(\d{1,2})(?:st|nd|rd|th) ([A-Z][a-z]{2})[a-z]* (\d{4})", text):
        day, month, year = match.groups()
    else:
        raise ValueError(f"unreadable date {text!r}")
    return datetime.strptime(f"{year} {month} {day}", "%Y %b %d").date().isoformat()


def reasoning_ko(text):
    """Korean summary built only from phrases present in the official text."""
    if "always reasons at a fixed effort" in text:
        return "항상 켜짐 · effort를 바꿔도 추론량은 고정"
    if "always on and cannot be disabled" in text:
        parts = ["항상 켜짐(끌 수 없음)"]
    elif "on by default" in text:
        parts = ["기본으로 켜짐"]
        if "can be turned off" in text:
            parts.append("끌 수 있음")
        elif "is not supported" in text:
            parts.append("완전히 끌 수 없음")
    elif text.startswith("Supported"):
        parts = ["지원"]
    else:
        raise ValueError(f"unreadable reasoning text {text!r}")
    if match := re.search(r"configurable\s*(?:—|:)\s*((?:none|low|medium|high|xhigh|max)(?:, (?:none|low|medium|high|xhigh|max))*)", text):
        parts.append(f"effort {match.group(1)}")
    if match := re.search(r"default:? (low|medium|high|xhigh|max)", text):
        parts.append(f"기본 {match.group(1)}")
    return " · ".join(parts)


def bedrock_facts(model, text):
    base_id = re.sub(r"^(us|global)\.", "", model["model_id"])
    if base_id not in text:
        raise ValueError(f"{model['name']}: {base_id} is not on its model card page")
    provider = re.search(r"Guide (\w[\w. ]{0,20}?) (?:—|–|-) ", text)
    stop = "|".join(map(re.escape, LABELS))
    quotes = {}
    for field, label in FIELDS.items():
        if match := re.search(re.escape(label) + rf" (.{{1,400}}?) (?={stop})", text):
            quotes[field] = match.group(1).strip()
    facts = {field: quotes.get(field) for field in FIELDS}
    if facts["launched"]:
        facts["launched"] = iso_date(facts["launched"])
    if facts["reasoning"]:
        facts["reasoning"] = reasoning_ko(facts["reasoning"])
    if facts["temperature"]:
        if not facts["temperature"].startswith("Set temperature to 1.0 or top_p to 0.99, or leave both unset."):
            raise ValueError(f"{model['name']}: new sampling text {facts['temperature']!r}")
        facts["temperature"] = "1.0만 허용(또는 보내지 않음)"
    return {"provider": provider.group(1).strip() if provider else None, **facts}, quotes


def hugging_face_facts(model, text):
    quotes = {}
    if match := re.search(r"Version Release Date: ([A-Z][a-z]+ \d{1,2}, \d{4})", text):
        quotes["launched"] = match.group(0)
    if match := re.search(r"Context Length: ([\d,]+)(?: tokens| natively)", text):
        quotes["context"] = match.group(0)
    elif match := re.search(r"Multilingual Text and code (\d+k) ", text):
        quotes["context"] = f"Context length: {match.group(1)}"
    if match := re.search(r"Knowledge cutoff .{0,400}?((?:January|February|March|April|May|June|July|August|September|October|November|December) \d{4})", text):
        quotes["knowledge_cutoff"] = match.group(1)
    number = re.search(r"[\d,]+k?", quotes.get("context", "").split(":")[-1])
    facts = dict.fromkeys(FIELDS)
    facts.update(launched=iso_date(quotes["launched"]) if "launched" in quotes else None,
                 context=f"{number.group(0).upper()} tokens" if number else None,
                 knowledge_cutoff=quotes.get("knowledge_cutoff"))
    return {"provider": PUBLISHERS[model["model_id"].split("/")[0]], **facts}, quotes


def price_rows():
    """[(region, model name, usage type, USD, unit)] from the AWS Price List."""
    import boto3
    client = boto3.client("pricing", region_name="us-east-1")

    def fetch(args):
        service, region = args
        rows = []
        for page in client.get_paginator("get_products").paginate(
                ServiceCode=service, Filters=[{"Type": "TERM_MATCH", "Field": "regionCode", "Value": region}]):
            for item in map(json.loads, page["PriceList"]):
                attributes = item["product"]["attributes"]
                name = (attributes.get("model") or attributes.get("servicename", "")).replace(" (Amazon Bedrock Edition)", "")
                for term in item["terms"].get("OnDemand", {}).values():
                    rows += [(region, name, attributes["usagetype"], float(d["pricePerUnit"]["USD"]), d["unit"])
                             for d in term["priceDimensions"].values()]
        return rows
    jobs = [(s, r) for s in ("AmazonBedrock", "AmazonBedrockFoundationModels") for r in ("us-west-2", "us-east-1")]
    with ThreadPoolExecutor(5) as pool:
        return [row for rows in pool.map(fetch, [*jobs, ("translate", "us-west-2")]) for row in rows]


def official_price(model, rows, text):
    """Current Standard US price per 1M tokens, or None unless it is unambiguous."""
    region = model.get("mantle_region", "us-west-2")
    if model["api"] == "translate":
        price = {r[3] for r in rows if r[1] == "Amazon Translate" and r[2] == "USW2-TranslateText"}
        return {"per_character": price.pop(), "source": "AWS Price List", "region": region} if len(price) == 1 else None
    norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower()).removeprefix("openai")
    want = norm(PRICE_NAMES.get(model["name"], model["name"]))
    found = {"input": set(), "output": set()}
    for row_region, name, usage, usd, unit in rows:
        if row_region != region or norm(name) != want or NOT_STANDARD.search(usage):
            continue
        for side in found:
            if side in usage.lower():
                found[side].add(round(usd * {"1K tokens": 1000, "1M tokens": 1}[unit], 6))
    if all(len(v) == 1 for v in found.values()):
        return {**{k: v.pop() for k, v in found.items()}, "source": "AWS Price List", "region": region}
    # Not in the price list yet: accept the measured rate only if the card prints both numbers.
    # Whole amounts only, so $0.39 never matches a printed $0.396; sub-cent digits are kept.
    printed = {float(p) for p in re.findall(r"\$(\d+(?:\.\d+)?)", text)}
    if all(model[k] in printed for k in ("price_in", "price_out")):
        return {"input": model["price_in"], "output": model["price_out"], "source": "model card", "region": region}
    return None


def published_models():
    names = set()
    for path in (ROOT / "docs/results").glob("*-astra62-fable52-*.json"):
        names |= {m["name"] for m in json.loads(path.read_text())["models"]}
    return names


def build():
    cfg = {m["name"]: m for m in run.load_config()["models"]}
    names = sorted(published_models() | (set(BEDROCK_PAGES) & set(cfg)))
    urls = {}
    for name in names:
        model = cfg[name]
        if model["api"] == "translate":
            urls[name] = "https://docs.aws.amazon.com/translate/latest/dg/what-is-limits.html"
        elif model.get("base_url"):
            urls[name] = HF.format(model["model_id"])
        else:
            urls[name] = AWS.format(BEDROCK_PAGES[name])
    with ThreadPoolExecutor(8) as pool:
        texts = dict(zip(names, pool.map(page_text, urls.values())))
    rows = price_rows()
    checked, cards = datetime.now(timezone.utc).date().isoformat(), {}
    for name in names:
        model, text = cfg[name], texts[name]
        if model["api"] == "translate":
            limit = re.search(r"Maximum input text ([\d,]+ bytes)", text)
            facts, quotes = {"provider": "Amazon", **dict.fromkeys(FIELDS)}, {"context": limit.group(0)}
            # A translation API, not a language model: these fields do not exist.
            facts.update(context=f"요청당 {limit.group(1)}", **dict.fromkeys(("max_output", "temperature", "reasoning", "knowledge_cutoff"), "해당 없음"))
        elif model.get("base_url"):
            facts, quotes = hugging_face_facts(model, text)
        else:
            facts, quotes = bedrock_facts(model, text)
        cards[name] = {"model_id": model["model_id"], **facts, "source_url": urls[name], "quotes": quotes,
                       "official_price": None if model.get("base_url") else official_price(model, rows, text)}
    OUT.write_text(json.dumps({"checked_at": checked, "models": cards}, ensure_ascii=False, indent=1) + "\n")
    return check()


def check():
    data = json.loads(OUT.read_text())
    cfg = {m["name"]: m for m in run.load_config()["models"]}
    missing = published_models() - set(data["models"])
    assert not missing, f"no model card for {sorted(missing)}; run tools/model_cards.py"
    for name, card in data["models"].items():
        assert card["model_id"] == cfg[name]["model_id"], name
        assert card["source_url"].startswith(("https://docs.aws.amazon.com/", "https://huggingface.co/")), name
    print(f"{len(data['models'])} model cards, checked {data['checked_at']}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true")
    sys.exit(check() if parser.parse_args().check else build())
