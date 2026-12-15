# Kimi K3.1 proxy for the Seoul drive agent run

`bench.seoul_drive_agent` runs Kimi K3.1 in Codex CLI. Codex speaks only the
Responses API. Kimi is not on bedrock-mantle, so a local LiteLLM 1.113.4
proxy translates those requests to Bedrock Converse
(`us.moonshotai.kimi-k3.1`, AWS profile `photo`, us-west-2).

| File | Role |
|---|---|
| `start.sh <state-dir>` | Starts the proxy on 127.0.0.1:4011. It creates `master.key` (mode 600, never committed) in the state dir. |
| `run_proxy.py` | LiteLLM's proxy CLI with one patch: LiteLLM maps `reasoning_effort` for Kimi to Anthropic `thinking`, which Kimi ignores. The patch passes it as `additionalModelRequestFields.reasoning_effort`, as LiteLLM does for gpt-oss. |
| `config.yaml` | Model route, `maxTokens` 65,536, temperature/top_p dropped, usage callback. |
| `usage_log.py` | Writes one JSON line per Converse call to `<state-dir>/calls.jsonl`, failures included. Kimi's tokens and cost come from this log, because Codex does not count streams it discards. |
| `kimi-codex-instructions.md` | Codex CLI's own model-neutral fallback instructions (open source, Apache-2.0), captured verbatim from a pilot rollout. They are used as `base_instructions` in the Kimi catalog entry, so that Kimi is not told it is "Codex, based on GPT-6". |

Every file except this README is hashed into the generation contract. Editing
any of them requires a new generation name.
