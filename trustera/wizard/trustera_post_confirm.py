# Part of Trustera. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


class TrusteraPostConfirm(models.TransientModel):
    """Confirmation asked before posting invoices or bills whose partner has a low reliability or sanctions."""

    _name = "trustera.post.confirm"
    _description = "Confirm an invoice to a partner with low reliability"

    move_ids = fields.Many2many("account.move", "trustera_post_confirm_move_rel", string="Invoices")
    flagged_move_ids = fields.Many2many("account.move", "trustera_post_confirm_flagged_rel", string="Invoices to check")

    def action_confirm(self):
        """Posts the invoices anyway and leaves a note on each flagged one."""
        for move in self.flagged_move_ids:
            partner = move.commercial_partner_id
            move.message_post(body=self.env._(
                "Confirmed despite the Trustera check of %(partner)s: %(score)s - %(reliability)s. Sanctions: %(sanctions)s.",
                partner=partner.display_name, score=partner.trustera_score_display, reliability=partner.trustera_reliability,
                sanctions=partner.trustera_sanctions or self.env._("none")))
        return self.move_ids.with_context(trustera_confirmed=True).action_trustera_post()
