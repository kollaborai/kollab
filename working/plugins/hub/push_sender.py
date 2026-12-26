"""Send opaque push payloads without retaining addresses or message contents."""

import asyncio
import base64
import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

import httpx
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa, utils


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _jwt(header: dict, claims: dict, key) -> str:
    def part(item):
        return _b64(json.dumps(item, separators=(",", ":")).encode())

    message = f"{part(header)}.{part(claims)}".encode("ascii")
    if isinstance(key, ec.EllipticCurvePrivateKey):
        der = key.sign(message, ec.ECDSA(hashes.SHA256()))
        r, s = utils.decode_dss_signature(der)
        signature = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    else:
        signature = key.sign(message, padding.PKCS1v15(), hashes.SHA256())
    return f"{message.decode()}.{_b64(signature)}"


@dataclass(frozen=True)
class PushConfig:
    apns_key: object = None
    apns_key_id: str = ""
    apns_team_id: str = ""
    fcm_key: object = None
    fcm_email: str = ""
    fcm_project: str = ""
    fcm_token_uri: str = ""


def load_config(env: dict) -> PushConfig:
    """Read and validate private files, without including their contents in errors."""
    from .relay_service import RelayConfigError

    apns = None
    apns_path = env.get("KOLLAB_RELAY_APNS_KEY_FILE")
    key_id = env.get("KOLLAB_RELAY_APNS_KEY_ID", "")
    team_id = env.get("KOLLAB_RELAY_APNS_TEAM_ID", "")
    if apns_path is not None:
        if not key_id:
            raise RelayConfigError("KOLLAB_RELAY_APNS_KEY_ID is required")
        if not team_id:
            raise RelayConfigError("KOLLAB_RELAY_APNS_TEAM_ID is required")
        try:
            apns = serialization.load_pem_private_key(
                Path(apns_path).read_bytes(), password=None
            )
            if not isinstance(apns, ec.EllipticCurvePrivateKey) or not isinstance(
                apns.curve, ec.SECP256R1
            ):
                raise ValueError()
        except (OSError, ValueError, TypeError, UnsupportedAlgorithm):
            raise RelayConfigError(
                "KOLLAB_RELAY_APNS_KEY_FILE must name a valid ES256 private key"
            ) from None
    elif key_id or team_id:
        raise RelayConfigError("KOLLAB_RELAY_APNS_KEY_FILE is required")
    fcm_key, email, project, uri = None, "", "", ""
    fcm_path = env.get("KOLLAB_RELAY_FCM_FILE")
    if fcm_path is not None:
        try:
            data = json.loads(Path(fcm_path).read_text())
            email, project, uri = (
                data[name] for name in ("client_email", "project_id", "token_uri")
            )
            if not all(isinstance(x, str) and x for x in (email, project, uri)):
                raise ValueError()
            parsed = urlsplit(uri)
            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or parsed.username
                or parsed.password
            ):
                raise ValueError()
            if not all(c.isalnum() or c in "-_:" for c in project):
                raise ValueError()
            fcm_key = serialization.load_pem_private_key(
                data["private_key"].encode(), password=None
            )
            if not isinstance(fcm_key, rsa.RSAPrivateKey):
                raise ValueError()
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            UnsupportedAlgorithm,
        ):
            raise RelayConfigError(
                "KOLLAB_RELAY_FCM_FILE must name a valid service account file"
            ) from None
    return PushConfig(apns, key_id, team_id, fcm_key, email, project, uri)


class PushSender:
    def __init__(
        self,
        config: PushConfig,
        *,
        client=None,
        clock: Callable[[], float] = time.time,
        apns_base="https://api.push.apple.com",
        fcm_base="https://fcm.googleapis.com",
    ):
        self.config, self.clock = config, clock
        # A relay without keys never opens a connection.
        self.client = client or (
            httpx.AsyncClient(http2=True, follow_redirects=False)
            if self.platforms
            else None
        )
        self.apns_base, self.fcm_base = apns_base, fcm_base
        self._apple_token, self._apple_at = "", 0.0
        self._google_token, self._google_until = "", 0.0
        self._google_lock = asyncio.Lock()
        # Apple's device token is in the URL; httpx logs URLs at INFO.
        logging.getLogger("httpx").setLevel(logging.WARNING)
        logging.getLogger("httpcore").setLevel(logging.WARNING)

    @property
    def platforms(self):
        return (["ios"] if self.config.apns_key else []) + (
            ["android"] if self.config.fcm_key else []
        )

    async def close(self):
        if self.client is not None:
            await self.client.aclose()

    def _apple_auth(self, stale=None):
        now = self.clock()
        # Two refused requests renew it once: Apple refuses a sender that renews too often.
        if (
            not self._apple_token
            or now - self._apple_at >= 2400
            or self._apple_token == stale
        ):
            self._apple_token = _jwt(
                {"alg": "ES256", "kid": self.config.apns_key_id},
                {"iss": self.config.apns_team_id, "iat": int(now)},
                self.config.apns_key,
            )
            self._apple_at = now
        return self._apple_token

    async def _google_auth(self, stale=None):
        async with self._google_lock:
            now = self.clock()
            if (
                self._google_token
                and now < self._google_until
                and self._google_token != stale
            ):
                return self._google_token
            assertion = _jwt(
                {"alg": "RS256", "typ": "JWT"},
                {
                    "iss": self.config.fcm_email,
                    "scope": "https://www.googleapis.com/auth/firebase.messaging",
                    "aud": self.config.fcm_token_uri,
                    "iat": int(now),
                    "exp": int(now) + 3600,
                },
                self.config.fcm_key,
            )
            response = await self.client.post(
                self.config.fcm_token_uri,
                data={
                    "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                    "assertion": assertion,
                },
            )
            response.raise_for_status()
            data = response.json()
            token, lifetime = data["access_token"], int(data["expires_in"])
            if not isinstance(token, str) or not token or lifetime <= 0:
                raise ValueError("invalid access token")
            self._google_token, self._google_until = token, now + lifetime - 300
            return token

    async def send(self, platform, token, sealed, replace):
        if platform not in self.platforms:
            return "unavailable"
        try:
            async with asyncio.timeout(10):
                if platform == "ios":
                    return await self._apple(token, sealed, replace)
                return await self._google(token, sealed, replace)
        except (
            httpx.HTTPError,
            TimeoutError,
            ValueError,
            KeyError,
            TypeError,
            OSError,
        ):
            return "failed"

    async def _apple(self, token, sealed, replace):
        payload = {
            "aps": {
                "alert": {"title": "Kollab", "body": "An agent has news for you."},
                "sound": "default",
                "mutable-content": 1,
            },
            "sealed": sealed,
        }

        async def request(auth):
            return await self.client.post(
                f"{self.apns_base}/3/device/{token}",
                json=payload,
                headers={
                    "authorization": f"bearer {auth}",
                    "apns-topic": "ai.kollabor.kollab",
                    "apns-push-type": "alert",
                    "apns-priority": "10",
                    "apns-expiration": str(int(self.clock()) + 3600),
                    "apns-collapse-id": replace,
                },
            )

        auth = self._apple_auth()
        response = await request(auth)
        reason = _reason(response)
        if response.status_code == 403 and reason == "ExpiredProviderToken":
            response = await request(self._apple_auth(stale=auth))
            reason = _reason(response)
        if response.status_code == 200:
            return "sent"
        if response.status_code == 410 or (
            response.status_code == 400
            and reason in {"BadDeviceToken", "DeviceTokenNotForTopic"}
        ):
            return "gone"
        return "limited" if response.status_code == 429 else "failed"

    async def _google(self, token, sealed, replace):
        payload = {
            "message": {
                "token": token,
                "data": {"sealed": sealed},
                "android": {
                    "priority": "HIGH",
                    "collapse_key": replace,
                    "ttl": "3600s",
                },
            }
        }

        async def request(auth):
            return await self.client.post(
                f"{self.fcm_base}/v1/projects/{self.config.fcm_project}/messages:send",
                json=payload,
                headers={"authorization": f"Bearer {auth}"},
            )

        auth = await self._google_auth()
        response = await request(auth)
        if response.status_code == 401:
            response = await request(await self._google_auth(stale=auth))
        if response.status_code == 200:
            return "sent"
        try:
            details = response.json().get("error", {}).get("details", [])
            unregistered = any(
                isinstance(item, dict) and item.get("errorCode") == "UNREGISTERED"
                for item in details
            )
        except (ValueError, AttributeError, TypeError):
            unregistered = False
        if response.status_code == 404 or unregistered:
            return "gone"
        return "limited" if response.status_code == 429 else "failed"


def _reason(response):
    try:
        return response.json().get("reason")
    except (ValueError, AttributeError):
        return None
