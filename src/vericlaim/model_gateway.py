"""Send bounded, role-specific requests through the optional LiteLLM SDK."""

from __future__ import annotations

import logging
import os
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import cache
from threading import Lock
from time import monotonic
from typing import Literal, TypeVar
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError


Stage = Literal["document", "contract", "proposal"]
T = TypeVar("T", bound=BaseModel)
LOGGER = logging.getLogger(__name__)
MAX_REQUEST_BYTES = 18_000
MAX_RESPONSE_BYTES = 12_000
CALL_BUDGET_SECONDS = 60
HOSTED_TIMEOUT_SECONDS = 30
# Reasoning tokens count toward this limit on the Meta Responses API.
META_MAX_OUTPUT_TOKENS = 8000
META_BASE_URL = "https://api.meta.ai/v1"
META_DEFAULT_MODEL = "muse-wonder-1.0"
OPENAI_DEFAULT_MODEL = "gpt-5.4-2026-03-05"
REASONING_EFFORTS = frozenset({"minimal", "low", "medium", "high", "xhigh", "max"})
HOSTED_BUDGET_LOCK = Lock()
_hosted_calls = 0


class GatewayEvidencePayload(BaseModel):
    """Marker for the narrow structured decision input."""

    model_config = ConfigDict(extra="forbid")


class GatewayContractPayload(BaseModel):
    """Marker for the narrow input containing approved contract excerpts."""

    model_config = ConfigDict(extra="forbid")


class ModelGatewayError(ValueError):
    """Report a stable code without request or response content."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


ProviderName = Literal["ollama", "openai", "meta"]


@dataclass(frozen=True)
class Provider:
    name: ProviderName
    model: str
    base_url: str
    api_key: str | None = field(default=None, repr=False)
    reasoning_effort: str | None = None


class ModelCall(BaseModel):
    """Content-free receipt for one provider attempt. Durations exclude container startup."""

    model_config = ConfigDict(extra="forbid", strict=True)
    stage: Stage
    provider: ProviderName
    model: str = Field(pattern=r"^[a-z0-9][a-z0-9_./:-]{0,159}$")
    isolation: Literal["process", "container"]
    status: Literal["ok", "model_unavailable", "model_invalid_response", "model_timeout",
                    "model_config_invalid", "model_dependency_missing"]
    duration_ms: int = Field(ge=0)
    prompt_tokens: int | None = Field(ge=0)
    completion_tokens: int | None = Field(ge=0)
    estimated_provider_cost_usd: float | None = Field(ge=0)


_calls: ContextVar[list[ModelCall] | None] = ContextVar("vericlaim_model_calls", default=None)


@contextmanager
def capture_calls():
    calls: list[ModelCall] = []
    token = _calls.set(calls)
    try:
        yield calls
    finally:
        _calls.reset(token)


def current_calls() -> list[ModelCall]:
    return list(_calls.get() or ())


def record_call(call: ModelCall) -> None:
    calls = _calls.get()
    if calls is not None:
        calls.append(call)


def model_enabled() -> bool:
    return os.environ.get("VERICLAIM_MODEL_MODE", "off") != "off"


def _local_provider() -> Provider:
    model = os.environ.get("VERICLAIM_OLLAMA_MODEL", "qwen3.5:4b")
    address = os.environ.get("VERICLAIM_OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}(?::[a-z0-9][a-z0-9_.-]{0,63})?", model):
        raise ModelGatewayError("model_config_invalid")
    # A cloud-tagged Ollama model can relay an otherwise local request.
    if "cloud" in model:
        raise ModelGatewayError("model_config_invalid")
    try:
        parsed = urlsplit(address)
        port = parsed.port
    except ValueError:
        raise ModelGatewayError("model_config_invalid") from None
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"127.0.0.1", "::1", "localhost"}
        or not port
        or parsed.username is not None or parsed.password is not None
        or parsed.path not in {"", "/"} or parsed.query or parsed.fragment
    ):
        raise ModelGatewayError("model_config_invalid")
    # Avoid relying on localhost DNS or any spelling outside the loopback allowlist.
    host = "[::1]" if parsed.hostname == "::1" else "127.0.0.1"
    return Provider("ollama", f"ollama_chat/{model}", f"http://{host}:{port}")


def hosted_provider_name() -> Literal["meta", "openai"]:
    name = os.environ.get("VERICLAIM_HOSTED_PROVIDER", "meta")
    if name not in {"meta", "openai"}:
        raise ModelGatewayError("model_config_invalid")
    return name


def _reasoning_effort(default: str | None) -> str | None:
    effort = os.environ.get("VERICLAIM_HOSTED_REASONING_EFFORT") or default
    if effort is not None and effort not in REASONING_EFFORTS | {"none"}:
        raise ModelGatewayError("model_config_invalid")
    return effort


def _hosted_model(variable: str, default: str) -> str:
    model = os.environ.get(variable) or default
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,95}", model):
        raise ModelGatewayError("model_config_invalid")
    return model


def _hosted_provider() -> Provider:
    global _hosted_calls
    name = hosted_provider_name()
    key = os.environ.get("META_API_KEY" if name == "meta" else "OPENAI_API_KEY")
    if os.environ.get("VERICLAIM_ALLOW_HOSTED") != "1" or not key:
        raise ModelGatewayError("hosted_not_authorized")
    budget = os.environ.get("VERICLAIM_HOSTED_MAX_CALLS", "")
    if not re.fullmatch(r"[1-9][0-9]{0,4}", budget):
        raise ModelGatewayError("hosted_budget_required")
    if name == "meta":
        provider = Provider(
            "meta", "meta/" + _hosted_model("VERICLAIM_META_MODEL", META_DEFAULT_MODEL),
            META_BASE_URL, key, _reasoning_effort("high"),
        )
        if provider.reasoning_effort == "none":
            raise ModelGatewayError("model_config_invalid")
    else:
        provider = Provider(
            "openai", "openai/" + _hosted_model("VERICLAIM_OPENAI_MODEL", OPENAI_DEFAULT_MODEL),
            "https://api.openai.com/v1", key, _reasoning_effort("none"),
        )
    with HOSTED_BUDGET_LOCK:
        if _hosted_calls >= int(budget):
            raise ModelGatewayError("hosted_budget_reached")
        _hosted_calls += 1
    return provider


def _estimated_cost(provider: Provider, prompt_tokens: int | None, completion_tokens: int | None) -> float | None:
    if provider.name == "ollama":
        return 0.0
    try:
        input_rate = float(os.environ["VERICLAIM_HOSTED_INPUT_USD_PER_MTOK"])
        output_rate = float(os.environ["VERICLAIM_HOSTED_OUTPUT_USD_PER_MTOK"])
    except (KeyError, ValueError):
        return None
    if prompt_tokens is None or completion_tokens is None or input_rate < 0 or output_rate < 0:
        return None
    return round((prompt_tokens * input_rate + completion_tokens * output_rate) / 1_000_000, 6)


def _responses(*, api_base: str, api_key: str, body: dict, timeout: float,
               provider_socket: str | None = None) -> dict:
    """Post one Meta Responses request. A seam so tests can capture the outbound body."""
    import httpx

    origin = httpx.URL(api_base)

    def same_origin(request: httpx.Request) -> None:
        actual = request.url
        if (actual.scheme, actual.host, actual.port) != (origin.scheme, origin.host, origin.port):
            raise ModelGatewayError("model_config_invalid")

    if provider_socket:
        # The isolated proposer reaches the provider only through the relay socket,
        # which holds the key and pins the upstream host.
        url, headers = "http://relay/v1/responses", {}
        transport = httpx.HTTPTransport(uds=provider_socket)
        hooks: dict = {}
    else:
        url, headers = api_base.rstrip("/") + "/responses", {"Authorization": f"Bearer {api_key}"}
        transport, hooks = None, {"request": [same_origin]}
    with httpx.Client(trust_env=False, follow_redirects=False, transport=transport, event_hooks=hooks) as client:
        response = client.post(url, json=body, headers=headers, timeout=timeout)
    if response.status_code >= 500 or response.status_code == 429:
        raise ModelGatewayError("model_unavailable")
    if response.status_code != 200:
        raise ModelGatewayError("model_invalid_response")
    if len(response.content) > MAX_RESPONSE_BYTES * 8:
        raise ModelGatewayError("model_invalid_response")
    try:
        return response.json()
    except ValueError:
        raise ModelGatewayError("model_invalid_response") from None


def meta_request_body(provider: Provider, instructions: str, payload_json: str,
                      response_model: type[BaseModel]) -> dict:
    return {
        "model": provider.model.removeprefix("meta/"),
        "instructions": instructions,
        "input": [{"role": "user", "content": [{"type": "input_text", "text": payload_json}]}],
        "text": {"format": {
            "type": "json_schema", "name": response_model.__name__,
            "schema": response_model.model_json_schema(), "strict": True,
        }},
        "reasoning": {"effort": provider.reasoning_effort},
        "max_output_tokens": META_MAX_OUTPUT_TOKENS,
        "store": False,
        "stream": False,
    }


def meta_output_text(body: dict) -> str:
    """Return the single visible answer. Reasoning items carry no answer text."""
    if not isinstance(body, dict) or body.get("status") != "completed":
        raise ModelGatewayError("model_invalid_response")
    texts = []
    for item in body.get("output") or []:
        if not isinstance(item, dict):
            raise ModelGatewayError("model_invalid_response")
        if item.get("type") == "reasoning":
            continue
        if item.get("type") != "message":
            raise ModelGatewayError("model_invalid_response")
        for part in item.get("content") or []:
            if not isinstance(part, dict) or part.get("type") != "output_text" or not isinstance(part.get("text"), str):
                raise ModelGatewayError("model_invalid_response")
            texts.append(part["text"])
    if len(texts) != 1:
        raise ModelGatewayError("model_invalid_response")
    return texts[0]


@cache
def _load_sdk():
    # Load bundled metadata and keep SDK prompt telemetry out of this application.
    os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
    os.environ["LITELLM_TELEMETRY"] = "False"
    try:
        import litellm
    except ImportError:
        raise ModelGatewayError("model_dependency_missing") from None
    litellm.telemetry = False
    litellm.turn_off_message_logging = True
    litellm.suppress_debug_info = True
    return litellm


def _completion(*, provider_socket: str | None = None, **options):
    """Small SDK seam so contract tests can capture the exact outbound request."""
    litellm = _load_sdk()
    import httpx

    origin = httpx.URL(options["api_base"])

    def same_origin(request: httpx.Request) -> None:
        actual = request.url
        if (actual.scheme, actual.host, actual.port) != (origin.scheme, origin.host, origin.port):
            raise ModelGatewayError("model_config_invalid")

    with httpx.Client(
        trust_env=False, follow_redirects=False, event_hooks={"request": [same_origin]},
        transport=httpx.HTTPTransport(uds=provider_socket) if provider_socket else None,
    ) as transport:
        if options["model"].startswith("ollama_chat/"):
            from litellm.llms.custom_httpx.http_handler import HTTPHandler

            client = HTTPHandler(client=transport, follow_redirects=False)
        else:
            from openai import OpenAI

            client = OpenAI(
                api_key=options["api_key"], base_url=options["api_base"],
                max_retries=0, http_client=transport,
            )
        return litellm.completion(client=client, **options)


def _request(
    stage: Stage, provider: Provider, instructions: str, payload_json: str,
    response_model: type[T], timeout: float, *, provider_socket: str | None = None,
) -> T:
    started = monotonic()
    status = "model_unavailable"
    prompt_tokens = completion_tokens = None
    try:
        if provider.name == "meta":
            body = _responses(
                api_base=provider.base_url, api_key=provider.api_key or "",
                body=meta_request_body(provider, instructions, payload_json, response_model),
                timeout=timeout, provider_socket=provider_socket,
            )
            usage = body.get("usage") if isinstance(body, dict) else None
            if isinstance(usage, dict):
                prompt_tokens, completion_tokens = usage.get("input_tokens"), usage.get("output_tokens")
            content = meta_output_text(body)
        else:
            response = _completion(
                **({"provider_socket": provider_socket} if provider_socket else {}),
                model=provider.model,
                api_base=provider.base_url,
                api_key=provider.api_key if provider.name == "openai" else "vericlaim-local",
                messages=[
                    {"role": "system", "content": instructions},
                    {"role": "user", "content": payload_json},
                ],
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": response_model.__name__,
                        "schema": response_model.model_json_schema(),
                        "strict": True,
                    },
                },
                timeout=timeout,
                max_tokens=1200,
                num_retries=0,
                stream=False,
                reasoning_effort=provider.reasoning_effort or "none",
                **({"store": False} if provider.name == "openai" else {"temperature": 0}),
            )
            usage = getattr(response, "usage", None)
            prompt_tokens = getattr(usage, "prompt_tokens", None)
            completion_tokens = getattr(usage, "completion_tokens", None)
            message = response.choices[0].message
            content = message.content
            if getattr(message, "tool_calls", None) or getattr(message, "function_call", None):
                raise ModelGatewayError("model_invalid_response")
        if not isinstance(content, str) or len(content.encode("utf-8")) > MAX_RESPONSE_BYTES:
            raise ModelGatewayError("model_invalid_response")
        result = response_model.model_validate_json(content, strict=True)
        status = "ok"
        return result
    except ModelGatewayError as exc:
        status = exc.code
        raise
    except (ValidationError, AttributeError, IndexError, TypeError) as exc:
        status = "model_invalid_response"
        raise ModelGatewayError(status) from None
    except Exception as exc:
        # LiteLLM's supported adapters normalize provider timeouts into Timeout.
        if isinstance(exc, TimeoutError) or type(exc).__name__ in {
            "Timeout", "ReadTimeout", "ConnectTimeout", "WriteTimeout", "PoolTimeout",
        }:
            status = "model_timeout"
        raise ModelGatewayError(status) from None
    finally:
        duration_ms = int((monotonic() - started) * 1000)
        if not isinstance(prompt_tokens, int) or prompt_tokens < 0:
            prompt_tokens = None
        if not isinstance(completion_tokens, int) or completion_tokens < 0:
            completion_tokens = None
        if _calls.get() is not None:
            record_call(ModelCall(
                stage=stage, provider=provider.name, model=provider.model,
                isolation="container" if provider_socket else "process", status=status,
                duration_ms=duration_ms, prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                estimated_provider_cost_usd=_estimated_cost(provider, prompt_tokens, completion_tokens),
            ))
        LOGGER.info(
            "model_gateway stage=%s provider=%s model=%s status=%s duration_ms=%d "
            "prompt_tokens=%s completion_tokens=%s",
            stage, provider.name, provider.model, status, duration_ms, prompt_tokens, completion_tokens,
        )


def complete_structured(
    stage: Stage, payload: BaseModel, response_model: type[T], *, instructions: str,
) -> T:
    if stage not in {"document", "contract", "proposal"}:
        raise ModelGatewayError("model_config_invalid")
    if (
        stage == "contract" and not isinstance(payload, GatewayContractPayload)
        or stage == "proposal" and not isinstance(payload, GatewayEvidencePayload)
    ):
        raise ModelGatewayError("model_payload_invalid")
    mode = os.environ.get("VERICLAIM_MODEL_MODE", "off")
    if mode == "off":
        raise ModelGatewayError("model_disabled")
    if mode not in {"local", "hosted"}:
        raise ModelGatewayError("model_config_invalid")
    data = payload.model_dump_json()
    if len(data.encode("utf-8")) + len(instructions.encode("utf-8")) > MAX_REQUEST_BYTES:
        raise ModelGatewayError("model_input_too_large")

    deadline = monotonic() + CALL_BUDGET_SECONDS
    if mode == "hosted" and stage != "document":
        try:
            provider = _hosted_provider()
            return _request(
                stage, provider, instructions, data, response_model, HOSTED_TIMEOUT_SECONDS,
            )
        except ModelGatewayError as exc:
            if exc.code not in {"hosted_budget_reached", "model_timeout", "model_unavailable"}:
                raise
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise ModelGatewayError("model_timeout")
    return _request(stage, _local_provider(), instructions, data, response_model, remaining)
