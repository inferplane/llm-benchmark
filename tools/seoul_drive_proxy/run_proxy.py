"""LiteLLM proxy with one mapping fix: Kimi K3 on Bedrock Converse takes
additionalModelRequestFields.reasoning_effort (as gpt-oss does), but LiteLLM
1.113.4 maps it to Anthropic `thinking`, which Kimi ignores."""
import sys
import litellm.llms.bedrock.chat.converse_transformation as ct

_orig = ct.AmazonConverseConfig._handle_reasoning_effort_parameter

def _patched(self, model, reasoning_effort, optional_params):
    if "moonshotai.kimi" in model:
        optional_params["reasoning_effort"] = reasoning_effort
        return None
    return _orig(self, model, reasoning_effort, optional_params)

ct.AmazonConverseConfig._handle_reasoning_effort_parameter = _patched
from litellm.proxy.proxy_cli import run_server
sys.exit(run_server())
