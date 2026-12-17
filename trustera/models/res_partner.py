# Part of Trustera. See LICENSE file for full copyright and licensing details.

import logging
import re
from datetime import timedelta
from urllib.parse import quote

import requests

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

STATES = [
    ("ok", "Up to date"),
    ("no_vat", "No VAT or company number"),
    ("invalid_vat", "Invalid VAT or company number"),
    ("not_found", "Company unknown to Trustera"),
    ("no_subscription", "Trustera subscription required"),
    ("invalid_key", "Invalid Trustera API key"),
    ("not_configured", "Trustera is not configured"),
    ("rate_limited", "Too many requests, try again in a minute"),
    ("error", "Trustera could not be reached"),
]

# HTTP status of the API -> trustera_state.
HTTP_STATES = {400: "invalid_vat", 401: "invalid_key", 402: "no_subscription", 404: "not_found", 429: "rate_limited"}

# Categories of the API from the most to the least reliable ("Unknown" is outside the scale).
CATEGORY_ORDER = ["Low", "Moderate", "High", "VeryHigh", "Critical"]

# Fields that identify the company on Trustera: changing one of them checks the partner again.
IDENTIFIER_FIELDS = {"vat", "company_registry", "country_id"}

# Above this number of partners created or changed at once (imports), the check is left to the invoices.
AUTO_CHECK_LIMIT = 20

# Timeout in seconds of the checks made while the user waits (saving a partner, writing an invoice).
INTERACTIVE_TIMEOUT = 5


class ResPartner(models.Model):
    _inherit = "res.partner"

    trustera_score = fields.Integer("Trustera score", readonly=True, copy=False)
    trustera_score_display = fields.Char("Trustera", readonly=True, copy=False)
    trustera_category = fields.Char("Trustera category", readonly=True, copy=False)
    trustera_reliability = fields.Char("Trustera reliability", readonly=True, copy=False)
    trustera_sanctions = fields.Char("Sanctions lists", readonly=True, copy=False)
    trustera_last_check = fields.Datetime("Last Trustera check", readonly=True, copy=False)
    trustera_state = fields.Selection(STATES, string="Trustera status", readonly=True, copy=False)
    # Written by Trustera in the language of the user who checked; kept through Odoo's sanitizer with its colours.
    trustera_summary = fields.Html("Trustera summary", readonly=True, copy=False, sanitize_style=True)
    trustera_banner = fields.Html("Trustera banner", readonly=True, copy=False, sanitize_style=True)

    @api.model_create_multi
    def create(self, vals_list):
        partners = super().create(vals_list)
        partners._trustera_auto_check()
        return partners

    def write(self, vals):
        if not IDENTIFIER_FIELDS & set(vals):
            return super().write(vals)
        before = {partner.id: partner._trustera_identifier() for partner in self}
        result = super().write(vals)
        moved = self.filtered(lambda p: p._trustera_identifier() != before[p.id])
        # Another company: its former data goes.
        moved.filtered(lambda p: before[p.id]).sudo().write({name: False for name in self._fields if name.startswith("trustera_")})
        moved._trustera_auto_check()
        return result

    def _trustera_auto_check(self):
        """Checks the companies just created or whose identifier changed, except contacts, partners without an
        identifier and bulk operations."""
        if any(self.env.context.get(key) for key in ("trustera_no_check", "import_file", "install_mode")):
            return
        partners = self.filtered(lambda p: not p.parent_id and p._trustera_identifier())
        if partners and len(partners) <= AUTO_CHECK_LIMIT and self._trustera_param("api_key"):
            partners._trustera_refresh(timeout=INTERACTIVE_TIMEOUT)

    def _trustera_param(self, name, default=False):
        return self.env["ir.config_parameter"].sudo().get_str(f"trustera.{name}") or default

    def _trustera_identifier(self):
        """(country, number) of the company on Trustera, from the VAT number ("BE0477472701") or else from the
        company registry and the country. None when the partner has neither."""
        self.ensure_one()
        vat = re.sub(r"[\s.\-/]", "", self.vat or "").upper()
        if len(vat) > 2 and vat[:2].isalpha():
            return {"EL": "GR"}.get(vat[:2], vat[:2]), vat[2:]
        # company_registry is not a core field in Odoo 20: only some localizations add it.
        registry = (self["company_registry"] or "").strip() if "company_registry" in self._fields else ""
        number = vat or registry
        return (self.country_id.code, number) if number and self.country_id else None

    @api.model
    def _trustera_alert_categories(self):
        """Categories that require a confirmation before posting an invoice (setting trustera.alert_threshold)."""
        threshold = self._trustera_param("alert_threshold", "High")
        return CATEGORY_ORDER[CATEGORY_ORDER.index(threshold):] if threshold in CATEGORY_ORDER else []

    def _trustera_refresh(self, timeout=10):
        """Fetches the score of the commercial partners from Trustera. Never raises: a failure is recorded in
        trustera_state. Returns the partners checked."""
        partners = self.commercial_partner_id
        key, url = self._trustera_param("api_key"), self._trustera_param("base_url", "https://trustera-insights.com")
        lang = (self.env.lang or "fr")[:2]
        for partner in partners:
            values = {"trustera_last_check": fields.Datetime.now(), "trustera_state": "ok"}
            identifier = partner._trustera_identifier()
            if not identifier or not key:
                values["trustera_state"] = "not_configured" if identifier else "no_vat"
            else:
                try:
                    response = requests.get(
                        f"{url.rstrip('/')}/api/integrations/v1/odoo/companies/{quote(identifier[0])}/{quote(identifier[1], safe='')}",
                        params={"lang": lang if lang in ("fr", "nl", "en") else "fr"},
                        headers={"Authorization": f"Bearer {key.strip()}"}, timeout=timeout)
                    if response.status_code != 200:
                        values["trustera_state"] = HTTP_STATES.get(response.status_code, "error")
                    else:
                        data = response.json()
                        values.update({
                            "trustera_score": data.get("score") or 0,
                            "trustera_score_display": "-" if data.get("score") is None else f"{data['score']}/100",
                            "trustera_category": data.get("category"),
                            "trustera_reliability": (data.get("labels") or {}).get("reliability"),
                            "trustera_sanctions": ", ".join(dict.fromkeys(s.get("authority") or "" for s in data.get("sanctions") or [])) or False,
                            "trustera_summary": data.get("summaryHtml"),
                            "trustera_banner": data.get("bannerHtml"),
                        })
                except Exception:  # an unreachable Trustera or an unexpected answer must never break an invoice
                    _logger.warning("Trustera check of partner %s failed", partner.id, exc_info=True)
                    values["trustera_state"] = "error"
            partner.sudo().write(values)
        return partners

    def _trustera_ensure_fresh(self, timeout=INTERACTIVE_TIMEOUT):
        """Refreshes the commercial partners whose last check is older than the cache (trustera.cache_hours)."""
        limit = fields.Datetime.now() - timedelta(hours=int(self._trustera_param("cache_hours", 24)))
        stale = self.commercial_partner_id.filtered(lambda p: not p.trustera_last_check or p.trustera_last_check < limit)
        return stale._trustera_refresh(timeout=timeout) if stale and self._trustera_param("api_key") else stale.browse()

    def action_trustera_check(self):
        """"Check with Trustera" button."""
        partners = self._trustera_refresh()
        failed = partners.filtered(lambda p: p.trustera_state != "ok")
        states = dict(self._fields["trustera_state"]._description_selection(self.env))
        message = states[failed[0].trustera_state] if failed else "\n".join(
            f"{p.display_name}: {p.trustera_score_display} - {p.trustera_reliability or ''}" for p in partners)
        return {"type": "ir.actions.client", "tag": "display_notification", "params": {
            "title": "Trustera", "message": message, "type": "warning" if failed else "success",
            "next": {"type": "ir.actions.client", "tag": "soft_reload"}}}
