"""Per-call usage log for the Kimi proxy: one JSON line per Converse call (success or
failure), including calls whose streamed response the client discarded, so the
reported cost does not depend on what Codex chose to count."""
import json
import os
import time

from litellm.integrations.custom_logger import CustomLogger

LOG = os.environ.get("SEOUL_PROXY_CALL_LOG", "calls.jsonl")


class UsageLog(CustomLogger):
    def _write(self, status, kwargs, start_time, end_time):
        slo = kwargs.get("standard_logging_object") or {}
        meta = slo.get("metadata") or {}
        params = slo.get("model_parameters") or {}
        row = {"logged_at": time.time(), "status": status, "model": slo.get("model"),
               "start": str(start_time), "end": str(end_time),
               "prompt_tokens": slo.get("prompt_tokens"), "completion_tokens": slo.get("completion_tokens"),
               "usage": meta.get("usage_object"), "response_cost": slo.get("response_cost"),
               "reasoning_effort": params.get("reasoning_effort"), "max_tokens": params.get("max_tokens"),
               "error": (slo.get("error_str") or "")[:500] or None}
        with open(LOG, "a") as f:
            f.write(json.dumps(row, default=str) + "\n")

    async def async_log_success_event(self, kwargs, response_obj, start_time, end_time):
        self._write("success", kwargs, start_time, end_time)

    async def async_log_failure_event(self, kwargs, response_obj, start_time, end_time):
        self._write("failure", kwargs, start_time, end_time)


handler = UsageLog()
