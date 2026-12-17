# Part of Trustera. See LICENSE file for full copyright and licensing details.

from odoo import api, fields, models

# Customer invoices and vendor bills: they show the Trustera banner and go through the check when confirmed.
BANNER_MOVE_TYPES = ("out_invoice", "in_invoice")


class AccountMove(models.Model):
    _inherit = "account.move"

    trustera_banner = fields.Html(related="commercial_partner_id.trustera_banner")
    trustera_state = fields.Selection(related="commercial_partner_id.trustera_state")
    trustera_score_display = fields.Char(related="commercial_partner_id.trustera_score_display")
    trustera_reliability = fields.Char(related="commercial_partner_id.trustera_reliability")
    trustera_sanctions = fields.Char(related="commercial_partner_id.trustera_sanctions")

    @api.onchange("partner_id")
    def _onchange_partner_id_trustera(self):
        """Refreshes the score of the partner while the invoice is written, when it is older than the cache."""
        if self.move_type in BANNER_MOVE_TYPES and self.partner_id:
            self.partner_id.commercial_partner_id._origin._trustera_ensure_fresh()

    def _trustera_to_confirm(self):
        """Draft invoices and bills of this set whose partner needs a confirmation: a reliability at or below the
        threshold (setting trustera.alert_threshold) or sanctions. None when the confirmation is turned off."""
        invoices = self.filtered(lambda m: m.move_type in BANNER_MOVE_TYPES and m.state == "draft" and m.commercial_partner_id)
        invoices.commercial_partner_id._trustera_ensure_fresh()
        partners = self.env["res.partner"]
        categories = partners._trustera_param("api_key") and partners._trustera_alert_categories()
        return invoices.filtered(lambda m: categories and (
            m.commercial_partner_id.trustera_category in categories or m.commercial_partner_id.trustera_sanctions))

    def action_trustera_post(self):
        """"Confirm" button of invoices and bills: asks for a confirmation when needed, then posts.

        action_post itself is left untouched, so invoices posted by code (sales, imports, API) are never stopped.
        """
        flagged = self._trustera_to_confirm()
        if not flagged or self.env.context.get("trustera_confirmed"):
            return self.action_post()
        wizard = self.env["trustera.post.confirm"].create({"move_ids": self.ids, "flagged_move_ids": flagged.ids})
        return {"type": "ir.actions.act_window", "name": self.env._("Low reliability or sanctions"), "target": "new",
                "res_model": "trustera.post.confirm", "res_id": wizard.id, "view_mode": "form", "context": self.env.context}

    def action_trustera_check(self):
        return self.commercial_partner_id.action_trustera_check()
