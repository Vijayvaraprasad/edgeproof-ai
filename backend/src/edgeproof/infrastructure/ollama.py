"""Local Ollama `/api/chat` adapter with strict response normalization."""

from __future__ import annotations

import json
import time
from email.message import Message
from typing import IO, Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from edgeproof.application.incident_agent import ChatModel, ModelMessage, ToolCall


class _NoRedirect(HTTPRedirectHandler):
    """Refuse endpoint redirects so the local adapter cannot be redirected off-host."""

    def redirect_request(
        self,
        request: Request,
        file_pointer: IO[bytes],
        code: int,
        message: str,
        headers: Message,
        new_url: str,
    ) -> None:
        return None


class OllamaToolFunction(BaseModel):
    """Documented Ollama tool call function envelope."""

    model_config = ConfigDict(extra="ignore")
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class OllamaToolCall(BaseModel):
    """Documented Ollama function tool call."""

    model_config = ConfigDict(extra="ignore")
    function: OllamaToolFunction


class OllamaMessage(BaseModel):
    """Documented assistant message envelope."""

    model_config = ConfigDict(extra="ignore")
    content: str = ""
    tool_calls: list[OllamaToolCall] = Field(default_factory=list)


class OllamaChatResponse(BaseModel):
    """Typed response validation for Ollama `/api/chat`."""

    model_config = ConfigDict(extra="ignore")
    message: OllamaMessage
    model: str | None = None
    total_duration: int | None = None
    load_duration: int | None = None
    prompt_eval_count: int | None = None
    prompt_eval_cached_count: int | None = None
    prompt_eval_duration: int | None = None
    eval_count: int | None = None
    eval_duration: int | None = None


class OllamaChatModel(ChatModel):
    """Calls only a configured loopback Ollama endpoint, never model-selected URLs."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        model: str = "qwen3.5:4b",
        context_window: int = 4096,
        timeout_seconds: float = 120.0,
    ) -> None:
        parts = urlsplit(base_url)
        allowed_hosts = {"localhost", "127.0.0.1", "::1", "host.docker.internal"}
        if (
            parts.scheme != "http"
            or parts.hostname not in allowed_hosts
            or parts.username is not None
            or parts.password is not None
            or parts.path not in {"", "/"}
            or parts.query
            or parts.fragment
            or parts.port not in {None, 11434}
        ):
            raise ValueError("Ollama endpoint must use a loopback or Docker host-gateway URL")
        if not 512 <= context_window <= 32768:
            raise ValueError("context_window must be between 512 and 32768")
        if not 1 <= timeout_seconds <= 600:
            raise ValueError("timeout_seconds must be between 1 and 600")
        self._endpoint = base_url.rstrip("/") + "/api/chat"
        self.model = model
        self._context_window = context_window
        self._timeout_seconds = timeout_seconds

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelMessage:
        """Send a non-streaming tool-enabled chat completion to local Ollama."""
        return self._request(messages, tools, None)

    def chat_structured(
        self, messages: list[dict[str, Any]], schema: dict[str, Any]
    ) -> ModelMessage:
        """Request a JSON Schema-constrained response without exposing any tools."""
        return self._request(messages, [], schema)

    def _request(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        response_format: dict[str, Any] | None,
    ) -> ModelMessage:
        started = time.perf_counter()
        request_body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "tools": tools,
            "stream": False,
            "think": False,
            "options": {"num_ctx": self._context_window, "temperature": 0},
        }
        if response_format is not None:
            request_body["format"] = response_format
        body = json.dumps(
            request_body,
            separators=(",", ":"),
        ).encode("utf-8")
        request = Request(  # noqa: S310 - endpoint constructor restricts this to loopback HTTP
            self._endpoint, data=body, headers={"Content-Type": "application/json"}
        )
        try:
            opener = build_opener(_NoRedirect())
            with opener.open(request, timeout=self._timeout_seconds) as response:
                raw = response.read(2_000_000)
        except TimeoutError as exc:
            raise TimeoutError("Ollama request timed out") from exc
        except HTTPError as exc:
            raise RuntimeError(f"Ollama returned HTTP {exc.code}") from exc
        except URLError as exc:
            raise RuntimeError("Ollama is unavailable at the configured loopback endpoint") from exc
        try:
            payload = OllamaChatResponse.model_validate_json(raw)
        except ValidationError as exc:
            raise ValueError("Ollama returned a malformed chat response") from exc
        return ModelMessage(
            content=payload.message.content,
            tool_calls=[
                ToolCall(name=call.function.name, arguments=call.function.arguments)
                for call in payload.message.tool_calls
            ],
            telemetry={
                "model": payload.model,
                "total_duration_ns": payload.total_duration,
                "load_duration_ns": payload.load_duration,
                "prompt_eval_count": payload.prompt_eval_count,
                "prompt_eval_cached_count": payload.prompt_eval_cached_count,
                "prompt_eval_duration_ns": payload.prompt_eval_duration,
                "eval_count": payload.eval_count,
                "eval_duration_ns": payload.eval_duration,
                "adapter_elapsed_ms": round((time.perf_counter() - started) * 1000, 3),
                "raw_response": json.loads(raw),
            },
        )
