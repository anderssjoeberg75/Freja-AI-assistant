"""UniFi Network Controller API service for F.R.E.J.A.

Supports both:
- UniFi Integration API v1 (`X-API-KEY` header on `/integration/v1/...`)
- Classic Controller REST API (`POST /api/login` session cookie + CSRF token on `/api/s/{site}/...`)

Host defaults to `https://localhost:8443` when unset. Credentials are stored encrypted in
`keys.db` or provided via environment variables (`FREJA_UNIFI_HOST`, `FREJA_UNIFI_API_KEY`,
`FREJA_UNIFI_USERNAME`, `FREJA_UNIFI_PASSWORD`, `FREJA_UNIFI_SITE`).
"""

from __future__ import annotations

import hashlib
import logging
import os
from typing import Any, Dict, Optional

import httpx

from backend.database import get_api_key
from backend.services.network_security import build_pinned_transport, resolve_tls_verify

logger = logging.getLogger("freja.unifi")

HOST_SETTING = "freja_unifi_host"
API_KEY_SETTING = "freja_unifi_api_key"
USER_SETTING = "freja_unifi_username"
PASS_SETTING = "freja_unifi_password"
SITE_SETTING = "freja_unifi_site"
VERIFY_SSL_SETTING = "freja_unifi_verify_ssl"
CA_CERT_SETTING = "freja_unifi_ca_cert"
CERT_SHA256_SETTING = "freja_unifi_cert_sha256"
SAFE_MODE_SETTING = "freja_unifi_safe_mode"


def _setting(setting_name: str, env_names: tuple[str, ...], default: str = "") -> str:
    raw = get_api_key(setting_name)
    if raw is None or str(raw).strip() == "":
        for env_name in env_names:
            val = os.environ.get(env_name)
            if val is not None and val.strip() != "":
                return val.strip()
        return default
    return str(raw).strip()


def _setting_bool(setting_name: str, env_names: tuple[str, ...], default: bool) -> bool:
    raw = _setting(setting_name, env_names, "")
    if raw == "":
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


class UniFiService:
    """Async client for UniFi Network Controller."""

    def __init__(self) -> None:
        self._cookies: Optional[httpx.Cookies] = None
        self._csrf_token: Optional[str] = None
        self._session_key: Optional[tuple[str, str, str]] = None

    def get_host(self) -> str:
        return _setting(HOST_SETTING, ("FREJA_UNIFI_HOST", "UNIFI_HOST"), "https://localhost:8443").rstrip("/")

    def get_site(self) -> str:
        return _setting(SITE_SETTING, ("FREJA_UNIFI_SITE", "UNIFI_SITE"), "default") or "default"

    def get_api_key(self) -> str:
        return _setting(API_KEY_SETTING, ("FREJA_UNIFI_API_KEY", "UNIFI_API_KEY"), "")

    def get_credentials(self) -> tuple[str, str]:
        user = _setting(USER_SETTING, ("FREJA_UNIFI_USERNAME", "UNIFI_USERNAME"), "")
        pwd = _setting(PASS_SETTING, ("FREJA_UNIFI_PASSWORD", "UNIFI_PASSWORD"), "")
        return user, pwd

    def is_verify_ssl(self) -> bool:
        return _setting_bool(VERIFY_SSL_SETTING, ("FREJA_UNIFI_VERIFY_SSL", "UNIFI_VERIFY_SSL"), True)

    def get_ca_cert(self) -> str:
        return _setting(CA_CERT_SETTING, ("FREJA_UNIFI_CA_CERT", "UNIFI_CA_CERT"), "")

    def get_cert_sha256(self) -> str:
        return _setting(CERT_SHA256_SETTING, ("FREJA_UNIFI_CERT_SHA256", "UNIFI_CERT_SHA256"), "")

    def is_safe_mode(self) -> bool:
        return _setting_bool(SAFE_MODE_SETTING, ("FREJA_UNIFI_SAFE_MODE",), True)

    @staticmethod
    def _make_session_key(host: str, username: str, password: str) -> tuple[str, str, str]:
        pwd_hash = hashlib.sha256(password.encode("utf-8")).hexdigest()
        return (host, username, pwd_hash)

    def _clear_session(self) -> None:
        self._cookies = None
        self._csrf_token = None
        self._session_key = None

    async def _login(self, client: httpx.AsyncClient, host: str, username: str, password: str) -> Optional[str]:
        res = await client.post(
            f"{host}/api/login",
            json={"username": username, "password": password, "remember": True},
        )
        if res.status_code != 200:
            return f"UniFi login failed (HTTP {res.status_code}): {res.text[:300]}"
        self._cookies = client.cookies
        self._csrf_token = res.headers.get("X-Csrf-Token") or res.headers.get("x-csrf-token")
        self._session_key = self._make_session_key(host, username, password)
        return None

    async def request(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
        timeout: float = 15.0,
    ) -> Dict[str, Any]:
        host = self.get_host()
        api_key = self.get_api_key()
        username, password = self.get_credentials()
        ca_cert = self.get_ca_cert()
        cert_sha256 = self.get_cert_sha256()

        is_integration = path.startswith("/integration/")
        if is_integration and not api_key:
            return {
                "ok": False,
                "error": "UniFi Integration API requires freja_unifi_api_key in Settings (Network & Firewall).",
            }
        if not is_integration and not (username and password) and not api_key:
            return {
                "ok": False,
                "error": (
                    "UniFi credentials are not configured. Add freja_unifi_api_key or "
                    "freja_unifi_username + freja_unifi_password in Settings."
                ),
            }

        # Drop cached classic session immediately when host, username, or password changed (#187).
        if not is_integration and username and password:
            current_key = self._make_session_key(host, username, password)
            if self._cookies is not None and self._session_key != current_key:
                self._clear_session()
        elif self._cookies is not None and not (username and password):
            self._clear_session()

        try:
            client_kwargs: Dict[str, Any] = {"timeout": timeout, "cookies": self._cookies}
            if cert_sha256:
                client_kwargs["transport"] = build_pinned_transport(cert_sha256, ca_cert=ca_cert)
            else:
                client_kwargs["verify"] = resolve_tls_verify(self.is_verify_ssl(), ca_cert)
        except (FileNotFoundError, ValueError, OSError) as tls_exc:
            logger.error("[UNIFI] TLS configuration error: %s", tls_exc)
            return {"ok": False, "error": f"UniFi TLS configuration error: {tls_exc}"}

        url = f"{host}{path}"
        headers: Dict[str, str] = {"Accept": "application/json"}
        # The key authenticates Integration API calls, and classic /api/s/ calls when no
        # username/password is configured (otherwise those calls carried no credentials at all).
        if api_key and (is_integration or not (username and password)):
            headers["X-API-KEY"] = api_key

        try:
            async with httpx.AsyncClient(**client_kwargs) as client:
                if not is_integration and username and password and self._cookies is None:
                    login_err = await self._login(client, host, username, password)
                    if login_err:
                        return {"ok": False, "error": login_err}

                if self._csrf_token and method.upper() in ("POST", "PUT", "PATCH", "DELETE"):
                    headers["X-Csrf-Token"] = self._csrf_token

                res = await client.request(method.upper(), url, headers=headers, params=params, json=json_body)
                if res.status_code == 401 and not is_integration and username and password:
                    # Session expired; re-authenticate once
                    self._clear_session()
                    login_err = await self._login(client, host, username, password)
                    if login_err:
                        return {"ok": False, "error": login_err}
                    if self._csrf_token and method.upper() in ("POST", "PUT", "PATCH", "DELETE"):
                        headers["X-Csrf-Token"] = self._csrf_token
                    res = await client.request(method.upper(), url, headers=headers, params=params, json=json_body)
        except httpx.RequestError as exc:
            logger.warning("[UNIFI] %s %s failed: %s", method, path, exc)
            return {"ok": False, "error": f"Could not reach UniFi controller at {host}: {exc}"}

        if res.status_code >= 400:
            return {"ok": False, "error": f"UniFi API returned HTTP {res.status_code}: {res.text[:400]}"}

        try:
            payload = res.json()
        except ValueError:
            return {"ok": True, "data": res.text}

        if isinstance(payload, dict) and "data" in payload:
            return {"ok": True, "data": payload["data"]}
        return {"ok": True, "data": payload}


unifi_service = UniFiService()
