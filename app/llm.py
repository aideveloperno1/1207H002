"""Call the selected model provider. Only public lodging lookups use web search."""
import asyncio
import json
import os

import httpx

from .errors import ApiError

LABELS = {"openai": "OpenAI (GPT)", "anthropic": "Anthropic (Claude)"}
MODELS = {"openai": "gpt-5.4-mini", "anthropic": "claude-sonnet-5-5"}


def provider():
    explicit = os.getenv("LLM_PROVIDER", "").strip().lower()
    if explicit:
        if explicit not in LABELS:
            raise ApiError(503, "MODEL_SETUP", "LLM_PROVIDER 설정을 확인해 주세요.")
        return explicit
    if os.getenv("ANTHROPIC_API_KEY", "").strip() and not os.getenv("OPENAI_API_KEY", "").strip():
        return "anthropic"
    return "openai"


def key():
    return os.getenv(provider().upper() + "_API_KEY", "").strip()


class ProviderError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(f"Model provider returned HTTP {code}")


def wire_schema(model):
    # Both providers accept this JSON Schema subset. Pydantic enforces local size/range limits.
    def convert(node):
        if isinstance(node, list):
            return [convert(item) for item in node]
        if not isinstance(node, dict):
            return node
        result = {}
        for k, v in node.items():
            if k in {"properties", "$defs"}:
                result[k] = {name: convert(definition) for name, definition in v.items()}
            elif k not in {"minimum", "maximum", "maxLength", "maxItems", "title"}:
                result[k] = convert(v)
        if result.get("type") == "object":
            result["additionalProperties"] = False
        return result
    return convert(model.model_json_schema())


async def request(payload, instruction, *, schema=None, timeout=20, max_tokens=1800):
    service = provider()
    token = key()
    if not token:
        raise ProviderError(401)
    model = os.getenv(service.upper() + "_MODEL", "").strip() or MODELS[service]
    content = json.dumps(payload, ensure_ascii=False)
    if service == "openai":
        url = "https://api.openai.com/v1/responses"
        headers = {"Authorization": "Bearer " + token}
        body = {"model": model, "instructions": instruction, "input": content,
                "max_output_tokens": max_tokens, "store": False}
        if schema:
            body["text"] = {"format": {"type": "json_schema", "name": schema.__name__,
                                       "strict": True, "schema": wire_schema(schema)}}
        else:
            body.update(tools=[{"type": "web_search"}], tool_choice="required", max_tool_calls=3)
    else:
        url = "https://api.anthropic.com/v1/messages"
        headers = {"x-api-key": token, "anthropic-version": "2023-06-01"}
        body = {"model": model, "system": instruction, "max_tokens": max_tokens,
                "messages": [{"role": "user", "content": content}]}
        if schema:
            body["output_config"] = {"format": {"type": "json_schema", "schema": wire_schema(schema)}}
        else:
            body["tools"] = [{"type": "web_search_20250305", "name": "web_search", "max_uses": 3}]
    async with asyncio.timeout(timeout):
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(url, headers=headers, json=body)
            if response.is_error:
                raise ProviderError(response.status_code)
            data = response.json()
    if service == "openai":
        if data.get("status") != "completed":
            raise ValueError("Incomplete model output")
        blocks = [block for item in data.get("output", []) if item.get("type") == "message"
                  for block in item.get("content", []) if block.get("type") == "output_text"]
    else:
        if data.get("stop_reason") != "end_turn":
            raise ValueError("Incomplete model output")
        blocks = [block for block in data.get("content", []) if block.get("type") == "text"]
    return blocks
