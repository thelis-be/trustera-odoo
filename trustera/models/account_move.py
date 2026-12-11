# Part of Trustera. See LICENSE file for full copyright and licensing details.

from markupsafe import Markup, escape

from odoo import api, fields, models
from odoo.tools import format_datetime

BANNER_CLASS = {
    "Low": "alert-success",
    "Moderate": "alert-info",
    "High": "alert-warning",
    "VeryHigh": "alert-danger",
    "Critical": "alert-danger",
}

# Customer invoices and vendor bills: they show the Trustera banner and go through the check when confirmed.
BANNER_MOVE_TYPES = ("out_invoice", "in_invoice")


class AccountMove(models.Model):
    _inherit = "account.move"

    trustera_score_display = fields.Char(related="commercial_partner_id.trustera_score_display")
    trustera_category = fields.Selection(related="commercial_partner_id.trustera_category")
    trustera_last_check = fields.Datetime(related="commercial_partner_id.trustera_last_check")
    trustera_url = fields.Char(related="commercial_partner_id.trustera_url")
    trustera_sanction_count = fields.Integer(related="commercial_partner_id.trustera_sanction_count")
    trustera_show_banner = fields.Boolean(compute="_compute_trustera_show_banner")
    trustera_banner = fields.Html(compute="_compute_trustera_banner", sanitize=False)

    @api.depends("move_type", "state", "commercial_partner_id")
    def _compute_trustera_show_banner(self):
        configured = bool(self.env["ir.config_parameter"].sudo().get_str("trustera.api_key"))
        for move in self:
            move.trustera_show_banner = (
                configured and move.move_type in BANNER_MOVE_TYPES and move.state == "draft" and bool(move.commercial_partner_id)
            )

    @api.depends("commercial_partner_id.trustera_state", "commercial_partner_id.trustera_score",
                 "commercial_partner_id.trustera_category", "commercial_partner_id.trustera_last_check",
                 "commercial_partner_id.trustera_url", "commercial_partner_id.trustera_sanction_summary",
                 "commercial_partner_id.trustera_category_status", "commercial_partner_id.trustera_has_score",
                 "commercial_partner_id.trustera_company_status")
    def _compute_trustera_banner(self):
        """Banner of a draft invoice or bill: score, category, last check and link, coloured by the reliability,
        plus a separate red alert when the partner is under sanctions."""
        partners = self.env["res.partner"]
        states = dict(partners._fields["trustera_state"]._description_selection(self.env))
        statuses = dict(partners._fields["trustera_company_status"]._description_selection(self.env))
        for move in self:
            partner = move.commercial_partner_id
            if not partner:
                move.trustera_banner = False
                continue
            supplier = move.move_type == "in_invoice"
            if not partner.trustera_last_check:
                text = (self.env._("Supplier not checked with Trustera yet.") if supplier
                        else self.env._("Customer not checked with Trustera yet."))
                text, css = escape(text), "alert-secondary"
            elif partner.trustera_state != "ok":
                text, css = escape(states.get(partner.trustera_state, partner.trustera_state)), "alert-secondary"
            else:
                text = Markup("<strong>%s</strong> - %s") % (partner.trustera_score_display, partner.trustera_reliability_label or "")
                if partner.trustera_status_alert:
                    text += Markup(" - <strong>%s</strong>") % statuses.get(partner.trustera_company_status)
                css = BANNER_CLASS.get(partner.trustera_category, "alert-secondary")
            parts = [Markup('<i class="fa fa-shield me-1"></i><strong>Trustera:</strong> '), text]
            if partner.trustera_last_check:
                parts.append(Markup(' <span class="text-muted">(%s)</span>') % self.env._(
                    "checked on %s", format_datetime(self.env, partner.trustera_last_check, dt_format="short")))
            if partner.trustera_url:
                parts.append(Markup(' - <a href="%s" target="_blank" rel="noopener">%s</a>') % (
                    partner.trustera_url, self.env._("See on Trustera")))
            banner = Markup('<div class="alert %s mb-0" role="alert">%s</div>') % (css, Markup("").join(parts))
            if partner.trustera_sanction_count:
                banner += Markup(
                    '<div class="alert alert-danger mb-0 mt-2" role="alert"><i class="fa fa-ban me-1"></i>'
                    '<strong>%s</strong> %s</div>'
                ) % (
                    self.env._("Supplier under sanctions (%s).", partner.trustera_sanction_summary) if supplier
                    else self.env._("Customer under sanctions (%s).", partner.trustera_sanction_summary),
                    self.env._("Check its situation before confirming the invoice."),
                )
            move.trustera_banner = banner

    @api.onchange("partner_id")
    def _onchange_partner_id_trustera(self):
        """Refreshes the score of the partner while the invoice is written, when it is older than the cache."""
        if self.move_type in BANNER_MOVE_TYPES and self.partner_id:
            self.partner_id.commercial_partner_id._origin._trustera_ensure_fresh()

    def _trustera_to_confirm(self):
        """Draft invoices and bills of this set whose partner needs a confirmation: a reliability at or below the
        threshold (setting trustera.alert_threshold) or sanctions. None when the confirmation is turned off."""
        invoices = self.filtered(lambda m: m.move_type in BANNER_MOVE_TYPES and m.state == "draft" and m.commercial_partner_id)
        if not invoices or not self.env["ir.config_parameter"].sudo().get_str("trustera.api_key"):
            return self.browse()
        invoices.commercial_partner_id._trustera_ensure_fresh()
        categories = self.env["res.partner"]._trustera_alert_categories()
        if not categories:
            return self.browse()
        return invoices.filtered(lambda m: m.commercial_partner_id.trustera_category in categories
                                 or m.commercial_partner_id.trustera_sanction_count)

    def action_trustera_post(self):
        """"Confirm" button of invoices and bills: asks for a confirmation when needed, then posts.

        action_post itself is left untouched, so invoices posted by code (sales, imports, API) are never stopped.
        """
        flagged = self._trustera_to_confirm()
        if flagged and not self.env.context.get("trustera_confirmed"):
            wizard = self.env["trustera.post.confirm"].create(
                {"move_ids": [(6, 0, self.ids)], "flagged_move_ids": [(6, 0, flagged.ids)]})
            return {
                "type": "ir.actions.act_window",
                "name": (self.env._("Supplier with low reliability") if set(flagged.mapped("move_type")) == {"in_invoice"}
                         else self.env._("Customer with low reliability")),
                "res_model": "trustera.post.confirm",
                "res_id": wizard.id,
                "view_mode": "form",
                "target": "new",
                "context": self.env.context,
            }
        return self.action_post()

    def action_trustera_check(self):
        return self.commercial_partner_id.action_trustera_check()
