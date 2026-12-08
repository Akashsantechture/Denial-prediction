import base64
import json
import logging
import threading
import time
from dataclasses import dataclass

import requests

from .thynk_config import region_config
from .thynk_normalizer import normalize_response

log = logging.getLogger(__name__)


@dataclass
class CachedToken:
    value: str
    expires_at: float | None


class ThynkClient:
    """
    Region-separated token cache and validation client.
    Cache is process-local; use Redis + a distributed lock for multi-worker deployments.
    """

    def __init__(self, timeout=30, refresh_buffer_seconds=600):
        self.timeout = timeout
        self.refresh_buffer = refresh_buffer_seconds
        self.http = requests.Session()
        self.tokens = {}
        self.locks = {}
        self.guard = threading.Lock()

    def _lock(self, key):
        with self.guard:
            return self.locks.setdefault(key, threading.Lock())

    @staticmethod
    def _claim_id(payload):
        claim = payload.get("Claim") or payload.get("claim") or {}
        return str(claim.get("submissionId") or claim.get("EpisodeID")
                   or claim.get("id") or payload.get("claim_id") or "unknown")

    @staticmethod
    def _jwt_exp(token):
        try:
            part = token.split(".")[1]
            part += "=" * (-len(part) % 4)
            data = json.loads(base64.urlsafe_b64decode(part))
            return float(data["exp"]) if "exp" in data else None
        except Exception:
            return None

    def _login(self, region, cfg):
        if not cfg["username"] or not cfg["company_key"]:
            raise RuntimeError(f"Missing {region.upper()} THYNK username/company key")
        response = self.http.post(
            cfg["base_url"] + cfg["login_path"],
            json={"username": cfg["username"], "companyKey": cfg["company_key"]},
            headers={"Accept": "application/json"},
            timeout=self.timeout,
        )
        response.raise_for_status()
        body = response.json()

        # Current observed token shape in the KSA login response.
        token = (((body.get("data") or {}).get("auth") or {}).get("token"))
        if not token:
            token = body.get("token") or body.get("access_token")
        if not token:
            raise RuntimeError(f"{region.upper()} login response did not contain a recognized token")

        now = time.time()
        exp = self._jwt_exp(token)
        if exp is None:
            expires_in = body.get("expires_in")
            if expires_in is None and isinstance(body.get("data"), dict):
                expires_in = body["data"].get("expires_in")
            if expires_in is not None:
                exp = now + float(expires_in)
            elif cfg["token_ttl_seconds"]:
                exp = now + cfg["token_ttl_seconds"]
            else:
                # Fallback: 1 hour — conservative but safe
                exp = now + 3600
                log.warning(
                    "THYNK %s token expiry not in JWT or response — "
                    "defaulting to 1-hour cache. Set THYNK_%s_TOKEN_TTL_SECONDS to override.",
                    region.upper(), region.upper()
                )

        log.info(
            "THYNK %s login OK — token expires in %.0f seconds (at %s)",
            region.upper(),
            (exp - now) if exp else -1,
            time.strftime("%H:%M:%S", time.localtime(exp)) if exp else "unknown"
        )
        return CachedToken(token, exp)

    def _get_token(self, region, cfg, force=False):
        key = (region, cfg["base_url"])
        with self._lock(key):
            cached = self.tokens.get(key)
            now = time.time()

            # Token is valid if: not forced, cached exists, AND either
            # has no expiry OR is more than refresh_buffer seconds from expiry
            # Use 60s buffer (not 600s) — tokens can be short-lived
            if (not force and cached and
                (cached.expires_at is None or now < cached.expires_at - 60)):
                log.debug(
                    "THYNK token cache HIT region=%s expires_in=%.0fs",
                    region, (cached.expires_at - now) if cached.expires_at else -1
                )
                return cached.value

            # Token missing, expired, or force refresh
            if cached and cached.expires_at:
                log.info(
                    "THYNK token refresh region=%s reason=%s",
                    region,
                    "forced" if force else
                    "expired" if now >= cached.expires_at else "pre-expiry buffer"
                )
            fresh = self._login(region, cfg)
            self.tokens[key] = fresh
            log.info(
                "THYNK token acquired region=%s expires_in=%.0fs",
                region, (fresh.expires_at - now) if fresh.expires_at else -1
            )
            return fresh.value

    def validate_claim(self, claim_payload: dict, region: str, params_override=None):
        region = region.lower()
        cfg = region_config(region)
        claim_id = self._claim_id(claim_payload)
        params = dict(cfg["params"])
        if params_override:
            params.update(params_override)
        url = cfg["base_url"] + cfg["validate_path"]

        for attempt in range(2):
            token = self._get_token(region, cfg, force=(attempt == 1))
            try:
                started = time.perf_counter()
                response = self.http.post(
                    url, params=params, json=claim_payload,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Content-Type": "application/json",
                        "Accept": "application/json",
                    },
                    timeout=self.timeout,
                )
                elapsed = time.perf_counter() - started
            except requests.Timeout:
                return self._error(region, claim_id, "timeout", "THYNK request timed out")
            except requests.RequestException as exc:
                log.warning("THYNK transport error region=%s type=%s", region, type(exc).__name__)
                return self._error(region, claim_id, "transport_error", str(exc))

            # Retry once on HTTP 401 (expired token) or 400 (KSA transient auth issue)
            if response.status_code in (400, 401) and attempt == 0:
                log.info("THYNK HTTP %d region=%s — clearing token and retrying once.",
                         response.status_code, region)
                self.tokens.pop((region, cfg["base_url"]), None)
                continue

            try:
                raw = response.json()
            except ValueError:
                raw = {"message": response.text[:1500], "code": None}

            result = normalize_response(region, claim_id, raw)
            result["http_status"] = response.status_code
            result["duration_seconds"] = round(elapsed, 3)
            if not response.ok and result["status"] == "unknown":
                result["status"] = "http_error"
                result["error"] = {
                    "code": response.status_code,
                    "message": "Non-2xx response from THYNK",
                    "log_id": raw.get("logId") if isinstance(raw, dict) else None,
                }
            return result

        return self._error(region, claim_id, "authentication_error",
                           "HTTP 401 after one token refresh attempt")

    @staticmethod
    def _error(region, claim_id, status, message):
        return {"region": region, "provider": "thynk", "source": "live_api",
                "status": status, "claim_id": claim_id, "rule_count": 0,
                "rules": [], "error": {"message": message}}
