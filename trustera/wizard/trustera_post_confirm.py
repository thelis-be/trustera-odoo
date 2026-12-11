# Part of Trustera. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


class TrusteraPostConfirm(models.TransientModel):
    """Confirmation asked before posting invoices or bills whose partner has a low reliability or sanctions."""

    _name = "trustera.post.confirm"
    _description = "Confirm an invoice to a customer with low reliability"

    move_ids = fields.Many2many("account.move", "trustera_post_confirm_move_rel", string="Invoices")
    flagged_move_ids = fields.Many2many("account.move", "trustera_post_confirm_flagged_rel", string="Invoices to check")

    def action_confirm(self):
        """Posts the invoices anyway and leaves a note on each flagged one."""
        self.ensure_one()
        labels = dict(self.env["res.partner"]._fields["trustera_category"]._description_selection(self.env))
        for move in self.flagged_move_ids:
            partner = move.commercial_partner_id
            move.message_post(body=self.env._(
                "Confirmed despite the Trustera reliability of %(partner)s: %(category)s (score %(score)s/100).",
                partner=partner.display_name,
                category=labels.get(partner.trustera_category, partner.trustera_category),
                score=partner.trustera_score,
            ))
            if partner.trustera_sanction_count:
                move.message_post(body=self.env._(
                    "Confirmed although %(partner)s is under sanctions (%(lists)s).",
                    partner=partner.display_name, lists=partner.trustera_sanction_summary,
                ))
        return self.move_ids.with_context(trustera_confirmed=True).action_trustera_post()
