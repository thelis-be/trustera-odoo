# Part of Trustera. See LICENSE file for full copyright and licensing details.

"""HTTP client of the Trustera integration API (``/api/integrations/v1``), authenticated by an organization API key."""

import logging
from urllib.parse import quote

import requests

_logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://trustera-insights.com"
TIMEOUT = 10

# HTTP status of the API -> state stored on the partner (see res.partner.trustera_state).
STATUS_CODES = {
    400: "invalid_vat",
    401: "invalid_key",
    402: "no_subscription",
    404: "not_found",
    429: "rate_limited",
}


class TrusteraError(Exception):
    """A call that gave no score. ``code`` is one of the partner states (``not_configured``, ``invalid_key``…)."""

    def __init__(self, code, detail=None):
        super().__init__(detail or code)
        self.code = code


class TrusteraClient:
    def __init__(self, api_key, base_url=None, timeout=TIMEOUT):
        self.api_key = (api_key or "").strip()
        self.base_url = (base_url or DEFAULT_BASE_URL).strip().rstrip("/")
        self.timeout = timeout

    @classmethod
    def from_env(cls, env, timeout=TIMEOUT):
        params = env["ir.config_parameter"].sudo()
        return cls(params.get_str("trustera.api_key"), params.get_str("trustera.base_url"), timeout)

    @property
    def configured(self):
        return bool(self.api_key)

    def company(self, country, number, lang=None):
        """The company and its score: ``{name, status, score, category, confidence, computedAt, profileUrl…}``."""
        params = {"lang": lang} if lang else None
        return self._get(f"/api/integrations/v1/companies/{quote(country)}/{quote(number, safe='')}", params)

    def history(self, country, number):
        """Score history, newest first: ``[{computedAt, score, category, modelVersion}]``."""
        return self._get(f"/api/integrations/v1/companies/{quote(country)}/{quote(number, safe='')}/history")

    def _get(self, path, params=None):
        if not self.configured:
            raise TrusteraError("not_configured")
        try:
            response = requests.get(
                self.base_url + path,
                params=params,
                headers={"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"},
                timeout=self.timeout,
            )
        except requests.RequestException as e:
            _logger.warning("Trustera unreachable: %s", e)
            raise TrusteraError("error", str(e)) from e
        if response.status_code == 200:
            return response.json()
        code = STATUS_CODES.get(response.status_code, "error")
        if code == "error":
            _logger.warning("Trustera answered %s on %s", response.status_code, path)
        raise TrusteraError(code, f"HTTP {response.status_code}")
