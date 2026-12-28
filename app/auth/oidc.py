"""Anmeldung über OpenID Connect (Authorization Code mit PKCE), zum Beispiel Microsoft 365 (Entra ID).

Die Anwendung leitet zum Anbieter, bekommt nach der Anmeldung einen Code zurück, tauscht ihn gegen ein
Anmeldetoken und prüft dessen Signatur, Aussteller, Empfänger, Ablauf und die mitgegebene Zufallszahl.
"""

import base64
import hashlib
import secrets
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx
import jwt

from app.auth.external import ExternalIdentity
from app.config import Settings

CALLBACK_PATH = "/anmelden/oidc/callback"


class OidcError(Exception):
    """Anmeldung am Anbieter fehlgeschlagen oder Token ungültig."""


@dataclass(frozen=True)
class LoginAttempt:
    """Was zwischen Weiterleitung und Rückkehr im Cookie des Browsers liegt."""

    state: str
    nonce: str
    verifier: str
    target: str

    def __post_init__(self) -> None:
        # der Cookie kommt vom Browser zurück: Etwas anderes als Text ist keine begonnene Anmeldung (B-83)
        if not all(isinstance(value, str) for value in (self.state, self.nonce, self.verifier, self.target)):
            raise TypeError  # wer den Cookie liest, behandelt das wie einen fehlenden

    @classmethod
    def new(cls, target: str) -> "LoginAttempt":
        return cls(secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48), target)

    @property
    def challenge(self) -> str:
        digest = hashlib.sha256(self.verifier.encode()).digest()
        return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


class OidcClient:
    def __init__(self, http: httpx.AsyncClient, settings: Settings):
        self._http, self.settings = http, settings
        self._metadata: dict | None = None
        self._keys: dict[str, dict] = {}

    @property
    def configured(self) -> bool:
        """Anbindung eingetragen; ob darüber angemeldet wird, sagt `enabled`."""
        s = self.settings
        return bool(s.oidc_issuer and s.oidc_client_id and s.app_base_url)

    @property
    def enabled(self) -> bool:
        """Anmeldung über den Anbieter: eingetragen und nicht abgeschaltet (OIDC_LOGIN, C-143)."""
        return self.configured and self.settings.oidc_login

    @property
    def redirect_uri(self) -> str:
        return self.settings.app_base_url.rstrip("/") + CALLBACK_PATH

    async def metadata(self) -> dict:
        if self._metadata is None:
            url = self.settings.oidc_issuer.rstrip("/") + "/.well-known/openid-configuration"
            response = await self._http.get(url, timeout=10)
            response.raise_for_status()
            data = response.json()
            if data.get("issuer", "").rstrip("/") != self.settings.oidc_issuer.rstrip("/"):
                raise OidcError("Der Anbieter nennt einen anderen Aussteller als eingetragen")
            self._metadata = data
        return self._metadata

    async def authorization_url(self, attempt: LoginAttempt) -> str:
        meta = await self.metadata()
        query = {
            "response_type": "code", "client_id": self.settings.oidc_client_id, "redirect_uri": self.redirect_uri,
            "scope": self.settings.oidc_scopes, "state": attempt.state, "nonce": attempt.nonce,
            "code_challenge": attempt.challenge, "code_challenge_method": "S256",
        }
        return meta["authorization_endpoint"] + "?" + urlencode(query)

    async def _signing_key(self, key_id: str | None):
        if key_id not in self._keys:  # unbekannter Schlüssel: Liste neu holen (der Anbieter wechselt sie)
            meta = await self.metadata()
            response = await self._http.get(meta["jwks_uri"], timeout=10)
            response.raise_for_status()
            self._keys = {key.get("kid"): key for key in response.json().get("keys", [])}
        if key_id not in self._keys:
            raise OidcError("Das Token ist mit einem unbekannten Schlüssel unterschrieben")
        return jwt.PyJWK(self._keys[key_id]).key

    async def identity(self, code: str, attempt: LoginAttempt) -> ExternalIdentity:
        """Code gegen das Anmeldetoken tauschen, es prüfen und den Benutzer daraus lesen."""
        s = self.settings
        meta = await self.metadata()
        response = await self._http.post(
            meta["token_endpoint"], timeout=15,
            data={"grant_type": "authorization_code", "code": code, "redirect_uri": self.redirect_uri,
                  "client_id": s.oidc_client_id, "client_secret": s.oidc_client_secret, "code_verifier": attempt.verifier},
        )
        if response.status_code != 200:
            raise OidcError("Der Anbieter hat den Code nicht angenommen")
        token = response.json().get("id_token")
        if not token:
            raise OidcError("Die Antwort des Anbieters enthält kein Anmeldetoken")
        try:
            header = jwt.get_unverified_header(token)
            claims = jwt.decode(
                token, await self._signing_key(header.get("kid")), algorithms=["RS256", "ES256"],
                audience=s.oidc_client_id, issuer=meta["issuer"], leeway=60,
                options={"require": ["exp", "iat", "sub", "iss", "aud"]},
            )
        except jwt.PyJWTError as exc:
            raise OidcError(f"Das Anmeldetoken ist ungültig ({type(exc).__name__})") from exc
        if not secrets.compare_digest(str(claims.get("nonce", "")).encode(), attempt.nonce.encode()):
            raise OidcError("Das Anmeldetoken gehört nicht zu dieser Anmeldung")

        groups = claims.get(s.oidc_groups_claim) or []
        if isinstance(groups, str):
            groups = [groups]
        username = claims.get("preferred_username") or claims.get("email") or claims["sub"]
        return ExternalIdentity(
            provider="oidc", external_id=str(claims["sub"]), username=str(username),
            display_name=str(claims.get("name") or username), email=claims.get("email"),
            groups=tuple(sorted({str(g).strip().lower() for g in groups if str(g).strip()})),
            object_id=str(claims["oid"]).lower() if claims.get("oid") else None,
            tenant_id=str(claims["tid"]).lower() if claims.get("tid") else None,
        )
