# Part of Trustera. See LICENSE file for full copyright and licensing details.

from odoo import api, fields, models
from odoo.tools.misc import formatLang

from .trustera_score_history import CATEGORIES

# Measures of the score detail shown in Odoo, in display order: the four pillars of the financial strength (TFSS),
# then the momentum. The API also gives the probability of default, which is not shown.
MEASURES = [
    ("liquidity", "Liquidity"),
    ("solvency", "Solvency"),
    ("efficiency", "Efficiency"),
    ("profitability", "Profitability"),
    ("result_trend", "Net result trend"),
    ("revenue_growth", "Revenue growth"),
]
GROUPS = {
    "liquidity": "financial",
    "solvency": "financial",
    "efficiency": "financial",
    "profitability": "financial",
    "result_trend": "momentum",
    "revenue_growth": "momentum",
}

# Situation of the net result trend, as the API gives it.
SITUATIONS = [
    ("losses_worsening", "Growing losses"),
    ("losses_repeated", "Repeated losses"),
    ("turned_loss", "Turned to a loss"),
    ("recovering", "Recovering"),
    ("back_to_profit", "Back to profit"),
    ("near_zero", "Near zero"),
    ("strong_drop", "Strong drop"),
    ("moderate_drop", "Moderate drop"),
    ("stable", "Stable or rising"),
]


class TrusteraScoreDetail(models.Model):
    """One measure of the detail of the Trustera score (Pro plan), on the scale of the score: 0 to 100, 100 being
    the most reliable. Replaced at each check."""

    _name = "trustera.score.detail"
    _description = "Trustera score detail"
    _order = "partner_id, sequence, id"
    _rec_name = "code"

    partner_id = fields.Many2one("res.partner", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    code = fields.Selection(MEASURES, string="Measure", required=True)
    group = fields.Selection([("financial", "Financial strength"), ("momentum", "Momentum")], required=True)
    score = fields.Float("Score (0-100)", digits=(16, 1))
    has_score = fields.Boolean("Scored")
    category = fields.Selection(CATEGORIES, string="Reliability")
    growth = fields.Float("Revenue growth (share)")
    has_growth = fields.Boolean()
    situation = fields.Selection(SITUATIONS, string="Situation")
    score_display = fields.Char("Score", compute="_compute_displays")
    value_display = fields.Char("Measured", compute="_compute_displays")

    @api.depends("score", "has_score", "growth", "has_growth", "situation")
    def _compute_displays(self):
        situations = dict(self._fields["situation"]._description_selection(self.env))
        for detail in self:
            detail.score_display = f"{round(detail.score)}/100" if detail.has_score else "-"
            if detail.code == "revenue_growth" and detail.has_growth:
                percent = detail.growth * 100
                detail.value_display = f"{'+' if percent >= 0 else '-'}{formatLang(self.env, abs(percent), digits=1)} %"
            elif detail.code == "result_trend" and detail.situation:
                detail.value_display = situations.get(detail.situation)
            else:
                detail.value_display = False
