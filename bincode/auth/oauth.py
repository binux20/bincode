from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
import webbrowser
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from bincode.config import OAuthConfig, OAuthToken


@dataclass(slots=True)
class OAuthAuthorizationResult:
    code: str | None = None
    error: str | None = None
    state: str | None = None


def _generate_pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("utf-8")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("utf-8").rstrip("=")
    return verifier, challenge


def _wait_for_callback(redirect_uri: str, expected_state: str, timeout: int = 300) -> OAuthAuthorizationResult:
    parsed = urlparse(redirect_uri)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 80
    path = parsed.path or "/"
    result = OAuthAuthorizationResult()

    class CallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            req = urlparse(self.path)
            if req.path != path:
                self.send_response(404)
                self.end_headers()
                self.wfile.write(b"Not found")
                return

            query = parse_qs(req.query)
            result.code = (query.get("code") or [None])[0]
            result.error = (query.get("error") or [None])[0]
            result.state = (query.get("state") or [None])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(
                b"<html><body><h3>Bincode OAuth complete.</h3><p>You can return to terminal.</p></body></html>"
            )

        def log_message(self, format: str, *args) -> None:  # noqa: A003
            return

    server = HTTPServer((host, port), CallbackHandler)
    server.timeout = 1
    deadline = time.time() + timeout
    try:
        while time.time() < deadline:
            server.handle_request()
            if result.code or result.error:
                break
    finally:
        server.server_close()

    if result.state and result.state != expected_state:
        return OAuthAuthorizationResult(error="state_mismatch")
    return result


class OAuthManager:
    def authorize(self, conf: OAuthConfig, timeout: int = 300, open_browser: bool = True) -> OAuthToken:
        code_verifier, code_challenge = _generate_pkce_pair()
        state = secrets.token_urlsafe(24)

        params = {
            "response_type": "code",
            "client_id": conf.client_id,
            "redirect_uri": conf.redirect_uri,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        if conf.scopes:
            params["scope"] = " ".join(conf.scopes)
        params.update(conf.extra_auth_params)
        auth_url = f"{conf.auth_url}?{urlencode(params)}"

        if open_browser:
            webbrowser.open(auth_url, new=2)
        print(f"\nOpen this URL to authorize:\n{auth_url}\n")

        callback = _wait_for_callback(conf.redirect_uri, expected_state=state, timeout=timeout)
        if callback.error:
            raise RuntimeError(f"OAuth authorization error: {callback.error}")
        if not callback.code:
            raise RuntimeError("No authorization code received before timeout.")

        token = self._exchange_code(conf, callback.code, code_verifier)
        return token

    def refresh(self, conf: OAuthConfig, refresh_token: str) -> OAuthToken:
        payload = {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": conf.client_id,
        }
        if conf.client_secret:
            payload["client_secret"] = conf.client_secret

        response = httpx.post(conf.token_url, data=payload, timeout=60)
        response.raise_for_status()
        data = response.json()
        return self._to_token_model(data, fallback_refresh=refresh_token)

    def _exchange_code(self, conf: OAuthConfig, code: str, code_verifier: str) -> OAuthToken:
        payload = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": conf.redirect_uri,
            "client_id": conf.client_id,
            "code_verifier": code_verifier,
        }
        if conf.client_secret:
            payload["client_secret"] = conf.client_secret

        response = httpx.post(conf.token_url, data=payload, timeout=60)
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise RuntimeError(f"Token exchange failed [{exc.response.status_code}] {exc.response.text}") from exc

        data = response.json()
        return self._to_token_model(data)

    @staticmethod
    def _to_token_model(payload: dict, fallback_refresh: str | None = None) -> OAuthToken:
        access_token = payload.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            raise RuntimeError(f"Invalid token response: {json.dumps(payload, ensure_ascii=False)}")

        expires_in = payload.get("expires_in")
        expires_at = None
        if isinstance(expires_in, int):
            expires_at = time.time() + expires_in
        elif isinstance(expires_in, str) and expires_in.isdigit():
            expires_at = time.time() + int(expires_in)

        refresh_token = payload.get("refresh_token")
        if not isinstance(refresh_token, str):
            refresh_token = fallback_refresh

        token_type = payload.get("token_type")
        if not isinstance(token_type, str):
            token_type = "Bearer"

        scope = payload.get("scope")
        if not isinstance(scope, str):
            scope = None

        return OAuthToken(
            access_token=access_token,
            refresh_token=refresh_token,
            token_type=token_type,
            expires_at=expires_at,
            scope=scope,
        )
