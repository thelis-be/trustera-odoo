# Part of Trustera. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    trustera_api_key = fields.Char("Trustera API key", config_parameter="trustera.api_key", groups="base.group_system")
    trustera_alert_threshold = fields.Selection([
        ("High", "Fair reliability or lower"),
        ("VeryHigh", "Poor reliability or lower"),
        ("Critical", "Very poor reliability only"),
        ("never", "Never"),
    ], string="Confirm invoices at", config_parameter="trustera.alert_threshold", default="High")
