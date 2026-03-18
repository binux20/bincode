from __future__ import annotations

import json
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from bincode.providers.base import ProviderError
from bincode.runtime import BincodeRuntime


@dataclass(slots=True)
class BridgeConfig:
    source_provider: str
    host: str = "127.0.0.1"
    port: int = 3210
    default_model: str | None = None
    bearer_token: str | None = None


class OpenAICompatBridgeServer:
    def __init__(self, runtime: BincodeRuntime, config: BridgeConfig) -> None:
        self.runtime = runtime
        self.config = config
        self._server: ThreadingHTTPServer | None = None

    def serve_forever(self) -> None:
        server = ThreadingHTTPServer((self.config.host, self.config.port), self._build_handler())
        self._server = server
        try:
            server.serve_forever()
        finally:
            server.server_close()

    def shutdown(self) -> None:
        if self._server is not None:
            self._server.shutdown()

    def _build_handler(self):  # noqa: ANN001
        runtime = self.runtime
        config = self.config

        class Handler(BaseHTTPRequestHandler):
            server_version = "BinCodeBridge/1.0"

            def do_GET(self) -> None:  # noqa: N802
                route = urlparse(self.path).path
                if route == "/health":
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "source_provider": config.source_provider,
                            "default_model": config.default_model,
                            "ts": int(time.time()),
                        },
                    )
                    return
                if route == "/v1/models":
                    if not self._check_auth():
                        return
                    try:
                        _, models, _ = runtime.list_models(provider_name=config.source_provider)
                    except ProviderError as exc:
                        self._send_openai_error(502, str(exc), error_type="bridge_upstream_error")
                        return

                    payload = {
                        "object": "list",
                        "data": [
                            {
                                "id": m.model_id,
                                "object": "model",
                                "owned_by": m.owned_by or config.source_provider,
                            }
                            for m in models
                        ],
                    }
                    self._send_json(200, payload)
                    return

                self._send_openai_error(404, "Not found", error_type="invalid_request_error")

            def do_POST(self) -> None:  # noqa: N802
                route = urlparse(self.path).path
                if route != "/v1/chat/completions":
                    self._send_openai_error(404, "Not found", error_type="invalid_request_error")
                    return
                if not self._check_auth():
                    return

                payload = self._read_json_body()
                if payload is None:
                    self._send_openai_error(400, "Invalid JSON body", error_type="invalid_request_error")
                    return

                messages = payload.get("messages")
                if not isinstance(messages, list) or not messages:
                    self._send_openai_error(400, "Field 'messages' must be a non-empty array.")
                    return

                stream = bool(payload.get("stream", False))
                if stream:
                    self._send_openai_error(501, "Streaming is not supported by BinCode bridge yet.")
                    return

                model = payload.get("model")
                model_name = (
                    model
                    if isinstance(model, str) and model.strip()
                    else config.default_model
                )
                if not model_name:
                    self._send_openai_error(400, "No model selected for chat completion.")
                    return

                temperature = payload.get("temperature")
                if not isinstance(temperature, (int, float)):
                    temperature = None

                max_tokens = payload.get("max_tokens")
                if not isinstance(max_tokens, int):
                    max_tokens = None

                try:
                    content = runtime.chat_messages(
                        messages=messages,
                        provider_name=config.source_provider,
                        model=model_name,
                        temperature=temperature,
                        max_tokens=max_tokens,
                    )
                except ProviderError as exc:
                    self._send_openai_error(502, str(exc), error_type="bridge_upstream_error")
                    return
                except Exception as exc:  # pragma: no cover
                    self._send_openai_error(500, f"Bridge internal error: {exc}", error_type="server_error")
                    return

                now = int(time.time())
                response = {
                    "id": f"chatcmpl-bincode-{now}",
                    "object": "chat.completion",
                    "created": now,
                    "model": model_name,
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": content},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 0,
                        "completion_tokens": 0,
                        "total_tokens": 0,
                    },
                }
                self._send_json(200, response)

            def _check_auth(self) -> bool:
                expected = config.bearer_token
                if not expected:
                    return True
                header = self.headers.get("Authorization", "")
                if header == f"Bearer {expected}":
                    return True
                self._send_openai_error(
                    401,
                    "Unauthorized. Provide 'Authorization: Bearer <bridge token>'.",
                    error_type="authentication_error",
                )
                return False

            def _read_json_body(self) -> dict | None:
                raw_len = self.headers.get("Content-Length")
                if not raw_len or not raw_len.isdigit():
                    return None
                length = int(raw_len)
                body = self.rfile.read(length)
                try:
                    data = json.loads(body.decode("utf-8", errors="replace"))
                except json.JSONDecodeError:
                    return None
                if not isinstance(data, dict):
                    return None
                return data

            def _send_openai_error(self, status: int, message: str, error_type: str = "invalid_request_error") -> None:
                payload = {"error": {"message": message, "type": error_type, "param": None, "code": status}}
                self._send_json(status, payload)

            def _send_json(self, status: int, payload: dict) -> None:
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format: str, *args) -> None:  # noqa: A003
                return

        return Handler
