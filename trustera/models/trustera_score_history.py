# Part of Trustera. See LICENSE file for full copyright and licensing details.

from odoo import fields, models

CATEGORIES = [
    # Keys are the categories of the API, Low being the most reliable; labels speak of reliability, as on trustera-insights.com.
    ("Low", "High reliability"),
    ("Moderate", "Good reliability"),
    ("High", "Fair reliability"),
    ("VeryHigh", "Poor reliability"),
    ("Critical", "Very poor reliability"),
    ("Unknown", "Not assessed"),
]


class TrusteraScoreHistory(models.Model):
    """One point of the Trustera score history of a company, recorded by Trustera when the score changed."""

    _name = "trustera.score.history"
    _description = "Trustera score history"
    _order = "computed_at desc"
    _rec_name = "computed_at"

    partner_id = fields.Many2one("res.partner", required=True, ondelete="cascade", index=True)
    computed_at = fields.Datetime("Computed on", required=True)
    score = fields.Integer()
    category = fields.Selection(CATEGORIES, string="Reliability category")
    model_version = fields.Char("Model version")

    _partner_computed_at_uniq = models.Constraint(
        "UNIQUE(partner_id, computed_at)",
        "A score is recorded once per computation.",
    )
