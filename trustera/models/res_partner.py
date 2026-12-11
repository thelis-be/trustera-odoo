# Part of Trustera. See LICENSE file for full copyright and licensing details.

import logging
import re
from datetime import datetime, timedelta, timezone

from odoo import api, fields, models

from .trustera_client import TIMEOUT, TrusteraClient, TrusteraError
from .trustera_score_detail import GROUPS, MEASURES, SITUATIONS
from .trustera_score_history import CATEGORIES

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

# VAT prefixes that are not the ISO code of the country.
VAT_PREFIX_COUNTRY = {"EL": "GR"}

# How firmly Trustera states the category, from the confidence of the score (categoryStatus of the API). Below
# "Reserved" the category is "Unknown" while the score is still given, as on trustera-insights.com.
CATEGORY_STATUSES = [
    ("Definitive", "Definitive"),
    ("Reserved", "With reservations"),
    ("Indicative", "Limited data"),
    ("Insufficient", "Insufficient data"),
]

# Legal status of the company in the official register, as the API gives it (CompanyStatus).
COMPANY_STATUSES = [
    ("Active", "Active"),
    ("InLiquidation", "In liquidation"),
    ("Bankrupt", "Bankrupt"),
    ("JudicialReorganisation", "Judicial reorganisation"),
    ("Dissolved", "Dissolved"),
    ("Inactive", "Struck off"),
    ("Unknown", "Unknown status"),
]

# The statuses that put the trust in the company in question: shown as an alert.
ALERT_COMPANY_STATUSES = ("InLiquidation", "Bankrupt", "JudicialReorganisation", "Dissolved", "Inactive")

# Confidence of the score, as the API gives it.
CONFIDENCES = [
    ("High", "High"),
    ("Medium", "Medium"),
    ("Low", "Low"),
]

# Categories from the most to the least reliable ("Unknown" is outside the scale).
CATEGORY_ORDER = ["Low", "Moderate", "High", "VeryHigh", "Critical"]

# Fields that identify the company on Trustera: changing one of them checks the partner again.
IDENTIFIER_FIELDS = {"vat", "company_registry", "country_id"}

# Above this number of partners created or changed at once (imports), the automatic check is left to the cron and
# to the invoices, so as not to slow the operation down.
AUTO_CHECK_LIMIT = 20

# Timeout in seconds of the checks made while the user waits (saving a partner, writing an invoice).
INTERACTIVE_TIMEOUT = 5


def parse_datetime(value):
    """A UTC datetime of the API ("2026-11-23T10:00:00.123Z") as a naive UTC datetime, to the second."""
    if not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed.replace(microsecond=0)


class ResPartner(models.Model):
    _inherit = "res.partner"

    trustera_score = fields.Integer("Trustera score", readonly=True, copy=False)
    trustera_category = fields.Selection(CATEGORIES, string="Trustera reliability", readonly=True, copy=False)
    trustera_category_status = fields.Selection(CATEGORY_STATUSES, string="Trustera category status", readonly=True, copy=False)
    trustera_has_score = fields.Boolean("Trustera score given", readonly=True, copy=False)
    trustera_confidence = fields.Char("Trustera score confidence", readonly=True, copy=False)
    trustera_confidence_level = fields.Selection(CONFIDENCES, string="Score confidence", compute="_compute_trustera_confidence_level")
    trustera_company_name = fields.Char("Name on Trustera", readonly=True, copy=False)
    trustera_company_status = fields.Selection(COMPANY_STATUSES, string="Legal status", readonly=True, copy=False)
    trustera_status_alert = fields.Boolean("Legal status to check", compute="_compute_trustera_status_alert")
    trustera_computed_at = fields.Datetime("Score computed on", readonly=True, copy=False)
    trustera_last_check = fields.Datetime("Last Trustera check", readonly=True, copy=False)
    trustera_url = fields.Char("Trustera page", readonly=True, copy=False)
    trustera_state = fields.Selection(STATES, string="Trustera status", readonly=True, copy=False)
    trustera_history_ids = fields.One2many("trustera.score.history", "partner_id", string="Trustera history", readonly=True)
    trustera_score_display = fields.Char("Trustera", compute="_compute_trustera_score_display")
    trustera_scored = fields.Boolean("Scored by Trustera", compute="_compute_trustera_score_display")
    trustera_reliability_label = fields.Char("Trustera assessment", compute="_compute_trustera_score_display")
    trustera_sanction_ids = fields.One2many("trustera.sanction", "partner_id", string="Trustera sanctions", readonly=True)
    trustera_detail_ids = fields.One2many("trustera.score.detail", "partner_id", string="Trustera score detail", readonly=True)
    trustera_detail_financial_ids = fields.One2many(
        "trustera.score.detail", "partner_id", string="Financial strength", readonly=True, domain=[("group", "=", "financial")])
    trustera_detail_momentum_ids = fields.One2many(
        "trustera.score.detail", "partner_id", string="Momentum", readonly=True, domain=[("group", "=", "momentum")])
    trustera_sanction_count = fields.Integer("Sanctions", compute="_compute_trustera_sanction_count", store=True)
    trustera_sanction_summary = fields.Char("Sanctions lists", compute="_compute_trustera_sanction_count", store=True)

    @api.depends("trustera_score", "trustera_category", "trustera_category_status", "trustera_has_score",
                 "trustera_state", "trustera_last_check")
    def _compute_trustera_score_display(self):
        """The score is shown whenever Trustera gives one, even without a category (low confidence). The label is
        the category, or "Limited data" / "Insufficient data" when the confidence is too low to state one."""
        categories = dict(self._fields["trustera_category"]._description_selection(self.env))
        statuses = dict(self._fields["trustera_category_status"]._description_selection(self.env))
        for partner in self:
            known_category = partner.trustera_category and partner.trustera_category != "Unknown"
            # Data checked before trustera_has_score existed: a known category implies a score.
            scored = partner.trustera_state == "ok" and (partner.trustera_has_score or bool(known_category))
            partner.trustera_scored = scored
            partner.trustera_score_display = f"{partner.trustera_score}/100" if scored else "-"
            if known_category:
                label = categories.get(partner.trustera_category, partner.trustera_category)
            elif scored:
                status = partner.trustera_category_status
                label = statuses.get(status if status == "Indicative" else "Insufficient")
            else:
                label = categories.get("Unknown") if partner.trustera_last_check else False
            partner.trustera_reliability_label = label

    @api.depends("trustera_confidence")
    def _compute_trustera_confidence_level(self):
        """The confidence as a translatable selection; trustera_confidence keeps the raw value of the API."""
        for partner in self:
            confidence = partner.trustera_confidence
            partner.trustera_confidence_level = confidence if confidence in dict(CONFIDENCES) else False

    @api.depends("trustera_company_status")
    def _compute_trustera_status_alert(self):
        for partner in self:
            partner.trustera_status_alert = partner.trustera_company_status in ALERT_COMPANY_STATUSES

    @api.depends("trustera_sanction_ids", "trustera_sanction_ids.authority")
    def _compute_trustera_sanction_count(self):
        for partner in self:
            sanctions = partner.trustera_sanction_ids
            partner.trustera_sanction_count = len(sanctions)
            partner.trustera_sanction_summary = ", ".join(dict.fromkeys(sanctions.mapped("authority"))) or False

    # --- automatic check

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
        moved.filtered(lambda p: before[p.id])._trustera_forget()
        moved._trustera_auto_check()
        return result

    def _trustera_auto_check(self):
        """Checks the companies just created or whose identifier changed. Skips contacts, partners without an
        identifier and bulk operations; never raises (see _trustera_refresh)."""
        if self.env.context.get("trustera_no_check") or self.env.context.get("import_file") or self.env.context.get("install_mode"):
            return self.browse()
        if not self.env["ir.config_parameter"].sudo().get_str("trustera.api_key"):
            return self.browse()
        partners = self.filtered(lambda p: not p.parent_id and p._trustera_identifier())
        if not partners or len(partners) > AUTO_CHECK_LIMIT:
            return self.browse()
        return partners._trustera_refresh(timeout=INTERACTIVE_TIMEOUT)

    def _trustera_forget(self):
        """Clears the Trustera data of partners that now designate another company."""
        if not self:
            return
        self.sudo().trustera_history_ids.unlink()
        self.sudo().trustera_sanction_ids.unlink()
        self.sudo().trustera_detail_ids.unlink()
        self.sudo().write({
            "trustera_score": 0, "trustera_category": False, "trustera_confidence": False,
            "trustera_category_status": False, "trustera_has_score": False,
            "trustera_company_name": False, "trustera_company_status": False, "trustera_computed_at": False,
            "trustera_last_check": False, "trustera_url": False, "trustera_state": False,
        })

    # --- identification

    def _trustera_identifier(self):
        """(country, number) of the company on Trustera, from the VAT number ("BE0477472701") or else from the
        company registry and the country. None when the partner has neither."""
        self.ensure_one()
        vat = re.sub(r"[\s.\-/]", "", self.vat or "").upper()
        if len(vat) > 2 and vat[:2].isalpha():
            return VAT_PREFIX_COUNTRY.get(vat[:2], vat[:2]), vat[2:]
        country = self.country_id.code
        if vat and country:
            return country, vat
        # Not a core field in Odoo 20: only some localizations add it.
        registry = (self["company_registry"] or "").strip() if "company_registry" in self._fields else ""
        if registry and country:
            return country, registry
        return None

    def _trustera_lang(self):
        lang = (self.lang or self.env.lang or "fr")[:2]
        return lang if lang in ("fr", "nl", "en") else "fr"

    # --- checks

    @api.model
    def _trustera_alert_categories(self):
        """Categories that require a confirmation before posting an invoice (setting trustera.alert_threshold)."""
        threshold = self.env["ir.config_parameter"].sudo().get_str("trustera.alert_threshold", "High")
        if threshold not in CATEGORY_ORDER:
            return []
        return CATEGORY_ORDER[CATEGORY_ORDER.index(threshold):]

    def _trustera_refresh(self, timeout=None):
        """Fetches the score, history, sanctions and detail of the commercial partners from Trustera.

        Never raises: a failure is recorded in trustera_state. Returns the partners checked.
        """
        partners = self.commercial_partner_id
        client = TrusteraClient.from_env(self.env, timeout=timeout or TIMEOUT)
        now = fields.Datetime.now()
        for partner in partners:
            values = {"trustera_last_check": now}
            identifier = partner._trustera_identifier()
            if not identifier:
                values["trustera_state"] = "no_vat"
            else:
                try:
                    data = client.company(*identifier, lang=partner._trustera_lang())
                    history = client.history(*identifier)
                except TrusteraError as e:
                    values["trustera_state"] = e.code
                except Exception:  # an unexpected answer must never break an invoice or the cron
                    _logger.exception("Trustera check of partner %s failed", partner.id)
                    values["trustera_state"] = "error"
                else:
                    previous = partner.trustera_category
                    previous_status = partner.trustera_company_status
                    company_status = data.get("status") if data.get("status") in dict(COMPANY_STATUSES) else "Unknown"
                    category = data.get("category") if data.get("category") in dict(CATEGORIES) else "Unknown"
                    status = data.get("categoryStatus")
                    values.update({
                        "trustera_state": "ok",
                        "trustera_score": data.get("score") or 0,
                        "trustera_has_score": data.get("score") is not None,
                        "trustera_category": category,
                        "trustera_category_status": status if status in dict(CATEGORY_STATUSES) else False,
                        "trustera_confidence": data.get("confidence"),
                        "trustera_company_name": data.get("name"),
                        "trustera_company_status": company_status,
                        "trustera_computed_at": parse_datetime(data.get("computedAt")),
                        "trustera_url": url if (url := data.get("profileUrl") or "").startswith(("https://", "http://")) else False,
                    })
                    partner._trustera_sync_history(history)
                    partner._trustera_sync_sanctions(data.get("sanctions"))
                    partner._trustera_sync_detail(data.get("detail"))
                    if previous_status and previous_status != company_status:
                        statuses = dict(partner._fields["trustera_company_status"]._description_selection(self.env))
                        partner.message_post(body=self.env._(
                            "Trustera: legal status changed from %(old)s to %(new)s.",
                            old=statuses.get(previous_status, previous_status),
                            new=statuses.get(company_status, company_status),
                        ))
                    if previous and previous != category:
                        labels = dict(partner._fields["trustera_category"]._description_selection(self.env))
                        partner.message_post(body=self.env._(
                            "Trustera reliability changed from %(old)s to %(new)s (score %(score)s/100).",
                            old=labels.get(previous, previous), new=labels.get(category, category),
                            score=values["trustera_score"],
                        ))
            partner.sudo().write(values)
        return partners

    def _trustera_sync_history(self, points):
        """Adds the points of the Trustera history the partner does not have yet."""
        self.ensure_one()
        known = set(self.trustera_history_ids.mapped("computed_at"))
        new = []
        for point in points or []:
            computed_at = parse_datetime(point.get("computedAt"))
            if not computed_at or computed_at in known:
                continue
            known.add(computed_at)
            category = point.get("category")
            new.append({
                "partner_id": self.id,
                "computed_at": computed_at,
                "score": point.get("score") or 0,
                "category": category if category in dict(CATEGORIES) else "Unknown",
                "model_version": point.get("modelVersion"),
            })
        if new:
            self.env["trustera.score.history"].sudo().create(new)

    def _trustera_sync_sanctions(self, sanctions):
        """Replaces the sanctions of the partner with those Trustera reports; posts a note for new ones."""
        self.ensure_one()
        values = []
        for index, sanction in enumerate(sanctions or []):
            if not isinstance(sanction, dict):
                continue
            url = sanction.get("url") or ""
            values.append({
                "partner_id": self.id,
                "sequence": index,
                "list_code": sanction.get("listCode"),
                "authority": sanction.get("authority") or sanction.get("listCode"),
                "entry_name": sanction.get("entryName"),
                "programme": sanction.get("programme"),
                "listed_on": sanction.get("listedOn") or False,
                "url": url if url.startswith(("https://", "http://")) else False,
            })
        current = self.trustera_sanction_ids
        known = {(s.list_code or "", s.entry_name or "") for s in current}
        reported = {(v["list_code"] or "", v["entry_name"] or ""): v for v in values}
        if set(reported) == known:
            return
        new = [v for k, v in reported.items() if k not in known]
        current.sudo().unlink()
        if values:
            self.env["trustera.sanction"].sudo().create(values)
        if new:
            self.message_post(body=self.env._(
                "Trustera: this company is under sanctions (%(lists)s).",
                lists=", ".join(dict.fromkeys(v["authority"] or "" for v in new)),
            ))

    def _trustera_sync_detail(self, detail):
        """Replaces the detail of the score with the measures Trustera gives, in display order.

        The API gives no detail when the plan of the organization does not include it (Pro only): none is kept then.
        """
        self.ensure_one()
        by_code = {item.get("code"): item for item in detail or [] if isinstance(item, dict)}
        situations = dict(SITUATIONS)
        categories = dict(CATEGORIES)
        values = []
        for sequence, (code, _label) in enumerate(MEASURES):
            item = by_code.get(code)
            if item is None:
                continue
            score, growth, situation = item.get("score"), item.get("value"), item.get("situation")
            values.append({
                "partner_id": self.id,
                "sequence": sequence,
                "code": code,
                "group": GROUPS[code],
                "score": score or 0.0,
                "has_score": score is not None,
                "category": item.get("category") if item.get("category") in categories else "Unknown",
                "growth": (growth or 0.0) if code == "revenue_growth" else 0.0,
                "has_growth": code == "revenue_growth" and growth is not None,
                "situation": situation if code == "result_trend" and situation in situations else False,
            })
        self.sudo().trustera_detail_ids.unlink()
        if values:
            self.env["trustera.score.detail"].sudo().create(values)

    def _trustera_stale(self):
        """The partners of this set whose last check is older than the cache duration (trustera.cache_hours)."""
        hours = self.env["ir.config_parameter"].sudo().get_int("trustera.cache_hours", 24) or 24
        limit = fields.Datetime.now() - timedelta(hours=hours)
        return self.filtered(lambda p: not p.trustera_last_check or p.trustera_last_check < limit)

    def _trustera_ensure_fresh(self, timeout=INTERACTIVE_TIMEOUT):
        """Refreshes the commercial partners whose last check is stale."""
        if not self.env["ir.config_parameter"].sudo().get_str("trustera.api_key"):
            return self.browse()
        stale = self.commercial_partner_id._trustera_stale()
        return stale._trustera_refresh(timeout=timeout) if stale else stale

    def action_trustera_check(self):
        """"Check with Trustera" button."""
        partners = self._trustera_refresh()
        failed = partners.filtered(lambda p: p.trustera_state != "ok")
        if failed:
            states = dict(self._fields["trustera_state"]._description_selection(self.env))
            message, kind = states.get(failed[0].trustera_state, failed[0].trustera_state), "warning"
        else:
            message = "\n".join(
                f"{p.display_name}: {p.trustera_score_display} - {p.trustera_reliability_label or ''}" for p in partners
            )
            kind = "success"
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": self.env._("Trustera"),
                "message": message,
                "type": kind,
                "sticky": False,
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }

    def action_trustera_history(self):
        self.ensure_one()
        partner = self.commercial_partner_id
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Trustera history of %s", partner.display_name),
            "res_model": "trustera.score.history",
            "view_mode": "graph,list",
            "domain": [("partner_id", "=", partner.id)],
            # Only the recorded points: no empty day drawn as a score of 0.
            "context": {"default_partner_id": partner.id, "fill_temporal": False},
        }

    # --- scheduled refresh

    @api.model
    def _cron_trustera_refresh(self, batch_size=100):
        """Refreshes the stale customers with a draft or unpaid customer invoice, one batch per run."""
        if not self.env["ir.config_parameter"].sudo().get_str("trustera.api_key"):
            return
        groups = self.env["account.move"].sudo()._read_group(
            [
                ("move_type", "=", "out_invoice"),
                ("state", "in", ("draft", "posted")),
                ("payment_state", "not in", ("paid", "reversed", "in_payment")),
            ],
            groupby=["commercial_partner_id"],
        )
        stale = self.browse([partner.id for (partner,) in groups if partner])._trustera_stale()
        stale.sorted(lambda p: p.trustera_last_check or datetime.min)[:batch_size]._trustera_refresh()
