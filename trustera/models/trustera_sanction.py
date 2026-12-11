# Part of Trustera. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


class TrusteraSanction(models.Model):
    """A sanction the company is under, as Trustera reports it: a confirmed match with an active entry of a
    sanctions list (UN, EU, OFAC, UK, national lists). Replaced at each check."""

    _name = "trustera.sanction"
    _description = "Trustera sanction"
    _order = "partner_id, sequence, id"
    _rec_name = "entry_name"

    partner_id = fields.Many2one("res.partner", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    list_code = fields.Char("List")
    authority = fields.Char("Authority")
    entry_name = fields.Char("Listed name")
    programme = fields.Char("Programme")
    listed_on = fields.Date("Listed on")
    url = fields.Char("Source")
