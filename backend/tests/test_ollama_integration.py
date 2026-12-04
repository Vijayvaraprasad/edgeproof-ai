"""Opt-in integration checks against a developer's local Ollama runtime."""

import json
import os
from typing import Any

import pytest

from edgeproof.application.agent_tools import NoArgs
from edgeproof.config import get_settings
from edgeproof.infrastructure.ollama import OllamaChatModel

pytestmark = pytest.mark.skipif(
    os.getenv("EDGE_RUN_OLLAMA_INTEGRATION") != "1",
    reason="set EDGE_RUN_OLLAMA_INTEGRATION=1 to call the local Ollama runtime",
)


def test_local_ollama_chat_response_is_normalized() -> None:
    settings = get_settings()
    model = OllamaChatModel(
        settings.ollama_base_url,
        settings.ollama_model,
        settings.ollama_context_window,
        settings.ollama_timeout_seconds,
    )
    response = model.chat([{"role": "user", "content": "Reply with the single word ready."}], [])
    assert isinstance(response.content, str)
    assert isinstance(response.tool_calls, list)


def test_local_ollama_structured_output_schema_is_supported() -> None:
    settings = get_settings()
    model = OllamaChatModel(
        settings.ollama_base_url,
        settings.ollama_model,
        settings.ollama_context_window,
        settings.ollama_timeout_seconds,
    )
    response = model.chat_structured(
        [{"role": "user", "content": "Return JSON with ready set to true."}],
        {
            "type": "object",
            "properties": {"ready": {"type": "boolean"}},
            "required": ["ready"],
            "additionalProperties": False,
        },
    )
    result: dict[str, Any] = json.loads(response.content)
    assert result["ready"] is True


def test_local_ollama_accepts_documented_function_tool_schema() -> None:
    settings = get_settings()
    model = OllamaChatModel(
        settings.ollama_base_url,
        settings.ollama_model,
        settings.ollama_context_window,
        settings.ollama_timeout_seconds,
    )
    tool = {
        "type": "function",
        "function": {
            "name": "list_alerts",
            "description": "List current synthetic alerts.",
            "parameters": NoArgs.model_json_schema(),
        },
    }
    response = model.chat([{"role": "user", "content": "Use list_alerts now."}], [tool])
    assert len(response.tool_calls) == 1
    assert response.tool_calls[0].name == "list_alerts"
    assert response.tool_calls[0].arguments == {}
