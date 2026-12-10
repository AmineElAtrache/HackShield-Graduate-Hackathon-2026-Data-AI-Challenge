"""Evidence-only proposal worker and its single-operation provider socket relay."""

import http.client
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import socket
import socketserver
import sys
from time import monotonic

from . import model_gateway
from .model_proposal import (
    APPROVED_CLAUSES, CLAUSE_INSTRUCTIONS, PROPOSAL_INSTRUCTIONS, DecisionProposal, ProposalInput,
)
from .policy_corpus import allowed_clause_text
from .verifier import STARTER_CONTRACT_SHA256, _restore_snapshot


SOCKET_PATH = "/run/provider/chat.sock"
EGRESS_PATH = Path("/run/egress/provider.json")
MAX_CLAUSES = 10
MAX_ENVELOPE = 48_000
MAX_HOSTED_RESPONSE = 96_000
META_HOST = "api.meta.ai"
INSTRUCTIONS = PROPOSAL_INSTRUCTIONS + "\n" + CLAUSE_INSTRUCTIONS


def _dial_provider(target, timeout, source_address):
    """Dial a kernel-allowed address while HTTPS keeps the original hostname for TLS."""
    config = json.loads(EGRESS_PATH.read_text(encoding="ascii"))
    if target != (config["host"], config["port"]):
        raise OSError("The provider differs from the active egress policy")
    deadline = monotonic() + timeout
    for address in config["addresses"]:
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError("Provider connection deadline elapsed")
        try:
            return socket.create_connection((address, target[1]), remaining, source_address)
        except TimeoutError:
            raise
        except OSError:
            continue
    raise OSError("The provider could not be reached")


def _worker_provider() -> model_gateway.Provider:
    if os.environ.get("VERICLAIM_PROPOSER_PROVIDER", "ollama") == "ollama":
        return model_gateway._local_provider()
    if os.environ["VERICLAIM_PROPOSER_PROVIDER"] != "meta":
        raise ValueError("Unsupported proposer provider.")
    # The worker never holds the key. The relay adds it after validating the body.
    effort = os.environ.get("VERICLAIM_HOSTED_REASONING_EFFORT", "high")
    if effort not in model_gateway.REASONING_EFFORTS:
        raise ValueError("Unsupported reasoning effort.")
    model = model_gateway._hosted_model("VERICLAIM_META_MODEL", model_gateway.META_DEFAULT_MODEL)
    return model_gateway.Provider("meta", "meta/" + model, model_gateway.META_BASE_URL, None, effort)


def approved_excerpts(clauses: dict[str, str]) -> bool:
    """Accept the five starter clauses or a retrieved subset of the pinned extended corpus."""
    if clauses == APPROVED_CLAUSES:
        return True
    allowed = allowed_clause_text()
    return 0 < len(clauses) <= MAX_CLAUSES and all(allowed.get(key) == text for key, text in clauses.items())


def propose(raw: bytes) -> DecisionProposal:
    if len(raw) + len(INSTRUCTIONS.encode()) > model_gateway.MAX_REQUEST_BYTES:
        raise ValueError("Oversized projection.")
    payload = ProposalInput.model_validate_json(raw, strict=True)
    _restore_snapshot(payload.snapshot)
    if (payload.snapshot["contract_sha256"] != STARTER_CONTRACT_SHA256
        or not approved_excerpts(payload.approved_clauses)):
        raise ValueError("Unexpected contract.")
    provider = _worker_provider()
    timeout = model_gateway.HOSTED_TIMEOUT_SECONDS if provider.name == "meta" else model_gateway.CALL_BUDGET_SECONDS
    return model_gateway._request(
        "proposal", provider, INSTRUCTIONS, payload.model_dump_json(), DecisionProposal, timeout,
        provider_socket=SOCKET_PATH,
    )


def chat_body(raw: bytes) -> bytes:
    """Accept the pinned SDK's text-only Ollama request and omit empty media fields."""
    request = json.loads(raw)
    if (not isinstance(request, dict)
        or set(request) - {"model", "messages", "stream", "options", "format", "think"}
        or request["model"] != "qwen3.5:4b" or request["stream"] is not False):
        raise ValueError("Invalid proposal request.")
    messages = request["messages"]
    if not isinstance(messages, list) or len(messages) != 2:
        raise ValueError("Expected two text messages.")
    for role, message in zip(("system", "user"), messages):
        if (not isinstance(message, dict) or message.pop("images", []) != []
            or set(message) != {"role", "content"} or message["role"] != role
            or not isinstance(message["content"], str)):
            raise ValueError("Invalid text message.")
    return json.dumps(request, separators=(",", ":"), ensure_ascii=False).encode()


def responses_body(raw: bytes) -> bytes:
    """Accept only the proposal request this worker builds, with the pinned instructions and schema."""
    request = json.loads(raw)
    model = model_gateway._hosted_model("VERICLAIM_META_MODEL", model_gateway.META_DEFAULT_MODEL)
    if not isinstance(request, dict):
        raise ValueError("Invalid proposal request.")
    effort = request.get("reasoning", {}).get("effort") if isinstance(request.get("reasoning"), dict) else None
    if effort not in model_gateway.REASONING_EFFORTS:
        raise ValueError("Invalid reasoning effort.")
    provider = model_gateway.Provider("meta", "meta/" + model, model_gateway.META_BASE_URL, None, effort)
    inputs = request.get("input")
    if (not isinstance(inputs, list) or len(inputs) != 1 or not isinstance(inputs[0], dict)
        or not isinstance(inputs[0].get("content"), list) or len(inputs[0]["content"]) != 1
        or not isinstance(inputs[0]["content"][0], dict)):
        raise ValueError("Expected one text input.")
    text = inputs[0]["content"][0].get("text")
    if not isinstance(text, str):
        raise ValueError("Expected one text input.")
    payload = ProposalInput.model_validate_json(text, strict=True)
    _restore_snapshot(payload.snapshot)
    if (payload.snapshot["contract_sha256"] != STARTER_CONTRACT_SHA256
        or not approved_excerpts(payload.approved_clauses)):
        raise ValueError("Unexpected contract.")
    expected = model_gateway.meta_request_body(provider, INSTRUCTIONS, text, DecisionProposal)
    if request != expected:
        raise ValueError("Invalid proposal request.")
    return json.dumps(request, separators=(",", ":"), ensure_ascii=False).encode()


class ChatRelay(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # Keep evidence payloads and model responses out of service logs.

    def do_POST(self):
        hosted = os.environ.get("VERICLAIM_RELAY_PROVIDER", "ollama") == "meta"
        if self.path != ("/v1/responses" if hosted else "/api/chat"):
            self.send_error(404)
            return
        try:
            length = int(self.headers["Content-Length"])
            if not 0 < length <= MAX_ENVELOPE:
                raise ValueError
            raw = self.rfile.read(length)
            body = responses_body(raw) if hosted else chat_body(raw)
        except (ValueError, KeyError, TypeError, model_gateway.ModelGatewayError):
            self.send_error(400)
            return
        if hosted:
            key = os.environ.get("META_API_KEY")
            if not key:
                self.send_error(503)
                return
            provider = http.client.HTTPSConnection(META_HOST, 443, timeout=model_gateway.HOSTED_TIMEOUT_SECONDS)
            path, headers, limit = "/v1/responses", {"Authorization": f"Bearer {key}"}, MAX_HOSTED_RESPONSE
        else:
            provider = http.client.HTTPConnection("host.docker.internal", int(os.environ["OLLAMA_PORT"]),
                                                  timeout=model_gateway.CALL_BUDGET_SECONDS)
            path, headers, limit = "/api/chat", {}, MAX_ENVELOPE
        try:
            provider._create_connection = _dial_provider
            provider.request("POST", path, body, {"Content-Type": "application/json", **headers})
            response = provider.getresponse()
            content = response.read(limit + 1)
            if response.status != 200 or len(content) > limit:
                self.send_error(504 if response.status == 504 else 502)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        except TimeoutError:
            self.send_error(504)
        except (OSError, ValueError, KeyError, http.client.HTTPException):
            self.send_error(502)
        finally:
            provider.close()


def main():
    if sys.argv[1:] == ["relay"]:
        path = Path(SOCKET_PATH)
        path.unlink(missing_ok=True)
        with socketserver.ThreadingUnixStreamServer(SOCKET_PATH, ChatRelay) as server:
            path.chmod(0o666)
            server.serve_forever()
    elif not sys.argv[1:]:
        with model_gateway.capture_calls() as attempts:
            try:
                result = propose(sys.stdin.buffer.read(model_gateway.MAX_REQUEST_BYTES + 1))
            except (ValueError, KeyError):
                return 2
            finally:
                for attempt in attempts:
                    print("VERICLAIM_CALL " + attempt.model_dump_json(), file=sys.stderr)
        print(result.model_dump_json())
    else:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
