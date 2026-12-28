"""Shared security helpers for network controller integrations (pfSense & UniFi).

Provides:
  - Recursive secret redaction before API responses are returned to the LLM (#166, #183).
  - Strict API endpoint path validation preventing traversal and query/fragment injection.
  - TLS verification helpers supporting system CAs (default on), custom CA/cert PEM files,
    and SHA-256 certificate fingerprint pinning verified before HTTP headers are sent (#184).
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import ssl
from typing import Any, Optional

import httpcore
import httpx

REDACTED = "***redacted***"

_SAFE_PATH_RE = re.compile(r"^/[A-Za-z0-9/_\-.:]+$")

# Matches UniFi's private "x_*" prefix as well as pfSense and general credential field names
# (WireGuard privatekey/presharedkey, certificate private key 'prv', passwords, tokens, etc.).
_SECRET_KEY_RE = re.compile(
    r"^x_"
    r"|(^|_)pass(word|phrase|wordfld)?$"
    r"|passphrase"
    r"|secret"
    r"|psk"
    r"|pre[_-]?shared[_-]?key"
    r"|private[_-]?key"
    r"|(^|_)prv$"
    r"|token"
    r"|authkey"
    r"|api[_-]?key"
    r"|shared[_-]?key"
    r"|tls[_-]?key"
    r"|static[_-]?key"
    r"|bindpw"
    r"|bcrypt_?hash"
    r"|(^|_)key$",
    re.IGNORECASE,
)

# Explicit non-secret keys that would otherwise match broad patterns above (e.g. public keys).
_NOT_SECRET_KEYS = {
    "wpa_psk_radius",
    "x_has_ssh_hostkey",
    "publickey",
    "public_key",
    "pubkey",
    "key_type",
    "key_length",
    "keysize",
}

_PEM_SECRET_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*(?:PRIVATE KEY|OPENVPN STATIC KEY)-----",
    re.IGNORECASE,
)

_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


def is_safe_api_path(endpoint: str, allowed_prefixes: tuple[str, ...]) -> bool:
    """Validate that an API endpoint starts with an allowed prefix and has no traversal or query tricks."""
    if not isinstance(endpoint, str) or not any(endpoint.startswith(p) for p in allowed_prefixes):
        return False
    if not _SAFE_PATH_RE.match(endpoint) or "//" in endpoint:
        return False
    return all(seg not in (".", "..") for seg in endpoint.split("/"))


def redact_network_secrets(value: Any) -> Any:
    """Recursively replace secrets in firewall/controller API responses before they reach the LLM."""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            k_low = k.lower() if isinstance(k, str) else ""
            if (
                isinstance(k, str)
                and k_low not in _NOT_SECRET_KEYS
                and _SECRET_KEY_RE.search(k)
                and not isinstance(v, (bool, dict, list))
            ):
                out[k] = REDACTED if v not in (None, "") else v
            else:
                out[k] = redact_network_secrets(v)
        return out
    if isinstance(value, list):
        return [redact_network_secrets(v) for v in value]
    if isinstance(value, str) and _PEM_SECRET_RE.search(value):
        return REDACTED
    return value


def normalize_cert_sha256(fingerprint: str) -> str:
    """Normalize a SHA-256 certificate fingerprint (strips colons/spaces, lowercases) and validate."""
    cleaned = re.sub(r"[:\s-]+", "", str(fingerprint or "")).lower()
    if not _SHA256_HEX_RE.match(cleaned):
        raise ValueError(
            "Invalid TLS certificate SHA-256 fingerprint: expected 64 hexadecimal characters "
            "(optionally colon-separated)."
        )
    return cleaned


def verify_peer_cert_sha256(der_bytes: Optional[bytes], expected_fingerprint: str) -> bool:
    """Constant-time check that a DER-encoded peer certificate matches the pinned SHA-256 hex."""
    expected = normalize_cert_sha256(expected_fingerprint)
    if not der_bytes:
        return False
    actual = hashlib.sha256(der_bytes).hexdigest()
    return secrets.compare_digest(actual, expected)


def resolve_tls_verify(verify_ssl: bool, ca_cert: str = "") -> bool | ssl.SSLContext:
    """Build the `verify` argument for httpx.AsyncClient.

    If `ca_cert` is provided, returns an SSLContext trusting that PEM file or CA directory.
    Otherwise returns `bool(verify_ssl)`.
    """
    ca_path = str(ca_cert or "").strip()
    if ca_path:
        if not os.path.exists(ca_path):
            raise FileNotFoundError(f"Configured TLS CA certificate file not found: {ca_path}")
        if os.path.isdir(ca_path):
            return ssl.create_default_context(capath=ca_path)
        return ssl.create_default_context(cafile=ca_path)
    return bool(verify_ssl)


class _PinnedCertStream(httpcore.AsyncNetworkStream):
    """Wraps an httpcore stream so `start_tls` enforces SHA-256 certificate pinning before HTTP data flows."""

    def __init__(self, inner: httpcore.AsyncNetworkStream, expected_sha256: str) -> None:
        self._inner = inner
        self._expected_sha256 = expected_sha256

    async def read(self, max_bytes: int, timeout: Optional[float] = None) -> bytes:
        return await self._inner.read(max_bytes, timeout=timeout)

    async def write(self, buffer: bytes, timeout: Optional[float] = None) -> None:
        await self._inner.write(buffer, timeout=timeout)

    async def aclose(self) -> None:
        await self._inner.aclose()

    async def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> httpcore.AsyncNetworkStream:
        tls_stream = await self._inner.start_tls(
            ssl_context, server_hostname=server_hostname, timeout=timeout
        )
        ssl_obj = tls_stream.get_extra_info("ssl_object")
        der = ssl_obj.getpeercert(binary_form=True) if ssl_obj is not None else None
        if not verify_peer_cert_sha256(der, self._expected_sha256):
            await tls_stream.aclose()
            raise httpcore.ConnectError(
                "TLS certificate SHA-256 fingerprint does not match the configured pin."
            )
        return tls_stream

    def get_extra_info(self, info: str) -> Any:
        return self._inner.get_extra_info(info)


class _PinnedCertBackend(httpcore.AsyncNetworkBackend):
    """httpcore AsyncNetworkBackend that wraps TCP streams with SHA-256 certificate pinning."""

    def __init__(self, expected_sha256: str, inner: Optional[httpcore.AsyncNetworkBackend] = None) -> None:
        from httpcore._backends.anyio import AnyIOBackend

        self._expected_sha256 = normalize_cert_sha256(expected_sha256)
        self._inner = inner or AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: Optional[float] = None,
        local_address: Optional[str] = None,
        socket_options: Any = None,
    ) -> httpcore.AsyncNetworkStream:
        stream = await self._inner.connect_tcp(
            host=host,
            port=port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )
        return _PinnedCertStream(stream, self._expected_sha256)

    async def connect_unix_socket(
        self,
        path: str,
        timeout: Optional[float] = None,
        socket_options: Any = None,
    ) -> httpcore.AsyncNetworkStream:
        return await self._inner.connect_unix_socket(path, timeout=timeout, socket_options=socket_options)

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


def build_pinned_transport(
    cert_sha256: str,
    *,
    ca_cert: str = "",
) -> httpx.AsyncHTTPTransport:
    """Create an httpx AsyncHTTPTransport enforcing a pinned server certificate SHA-256.

    When `ca_cert` is also provided, both the CA trust chain and the leaf SHA-256 pin are
    verified. When only `cert_sha256` is provided (common for self-signed firewall/controller
    certificates), certificate chain verification is replaced by exact leaf SHA-256 pinning
    during the TLS handshake before any HTTP headers are sent.
    """
    expected = normalize_cert_sha256(cert_sha256)
    if str(ca_cert or "").strip():
        ssl_ctx = resolve_tls_verify(True, ca_cert)
    else:
        ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE
    transport = httpx.AsyncHTTPTransport(verify=ssl_ctx)
    transport._pool._network_backend = _PinnedCertBackend(expected)
    return transport
