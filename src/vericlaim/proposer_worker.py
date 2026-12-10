"""Local evidence-only worker and its single-operation Ollama socket relay."""

import http.client
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import socketserver
import sys

from . import model_gateway
from .model_proposal import (
    APPROVED_CLAUSES, CLAUSE_INSTRUCTIONS, PROPOSAL_INSTRUCTIONS, DecisionProposal, ProposalInput,
)
from .verifier import STARTER_CONTRACT_SHA256, _restore_snapshot


SOCKET_PATH = "/run/provider/chat.sock"
MAX_ENVELOPE = 48_000


def propose(raw: bytes) -> DecisionProposal:
    instructions = PROPOSAL_INSTRUCTIONS + "\n" + CLAUSE_INSTRUCTIONS
    if len(raw) + len(instructions.encode()) > model_gateway.MAX_REQUEST_BYTES:
        raise ValueError("Oversized projection.")
    payload = ProposalInput.model_validate_json(raw, strict=True)
    _restore_snapshot(payload.snapshot)
    if (payload.snapshot["contract_sha256"] != STARTER_CONTRACT_SHA256
        or payload.approved_clauses != APPROVED_CLAUSES):
        raise ValueError("Unexpected contract.")
    return model_gateway._request(
        "proposal", model_gateway._local_provider(), instructions,
        payload.model_dump_json(), DecisionProposal, model_gateway.CALL_BUDGET_SECONDS,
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


class ChatRelay(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # Keep evidence payloads and model responses out of service logs.

    def do_POST(self):
        if self.path != "/api/chat":
            self.send_error(404)
            return
        try:
            length = int(self.headers["Content-Length"])
            if not 0 < length <= MAX_ENVELOPE:
                raise ValueError
            body = chat_body(self.rfile.read(length))
        except (ValueError, KeyError, TypeError):
            self.send_error(400)
            return
        provider = http.client.HTTPConnection("host.docker.internal", int(os.environ["OLLAMA_PORT"]),
                                              timeout=model_gateway.CALL_BUDGET_SECONDS)
        try:
            provider.request("POST", "/api/chat", body, {"Content-Type": "application/json"})
            response = provider.getresponse()
            content = response.read(MAX_ENVELOPE + 1)
            if response.status != 200 or len(content) > MAX_ENVELOPE:
                self.send_error(502)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        except (OSError, http.client.HTTPException):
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
