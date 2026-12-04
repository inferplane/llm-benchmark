"""Supplementary line-art generation for a model that is disabled in config.toml.

`config.toml` keeps some models `enabled = false` on purpose (e.g. kimi-k3.1,
so the frozen 20261110 extension contract still verifies), and
`bench/line_art.py` cannot change without invalidating every frozen
generation's `checker_sha256`. This wrapper runs the unchanged
`line_art.freeze`/`generate` with only the named models enabled in the
in-memory config, under its own generation name (`line-art-<date>-<suffix>`)
and contract. Evaluate, judge and publish use `bench.line_art` as usual;
`bench.line_art_pages` shows a supplement next to its parent generation.

    uv run python3 -m bench.line_art_extra freeze --generation line-art-20261204-k31 --models kimi-k3.1
    uv run python3 -m bench.line_art_extra generate --generation line-art-20261204-k31 --models kimi-k3.1 --max-usd 5
"""
import argparse
import asyncio
import re

from bench import line_art, run

_load_config = run.load_config


def enable_only(names):
    def load_config(*args, **kwargs):
        cfg = _load_config(*args, **kwargs)
        known = {m["name"] for m in cfg["models"]}
        assert set(names) <= known, f"not in config.toml: {sorted(set(names) - known)}"
        for model in cfg["models"]:
            if model["name"] in names:
                model["enabled"] = True
        return cfg
    run.load_config = load_config


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["freeze", "generate"])
    parser.add_argument("--generation", required=True)
    parser.add_argument("--models", required=True, help="comma-separated models to enable for this supplement")
    parser.add_argument("--max-usd", type=float)
    parser.add_argument("--concurrency", type=int, default=1)
    args = parser.parse_args()
    assert re.fullmatch(r"line-art-\d{8}-[0-9a-z]+", args.generation), "supplement name: line-art-<date>-<suffix>"
    names = args.models.split(",")
    enable_only(names)
    if args.command == "freeze":
        line_art.freeze(args.generation, names)
    else:
        assert args.max_usd, "--max-usd required"
        asyncio.run(line_art.generate(args.generation, args.max_usd, names, args.concurrency))


if __name__ == "__main__":
    main()
