# Part of Trustera. See LICENSE file for full copyright and licensing details.

from odoo import fields, models
from odoo.exceptions import UserError

from .trustera_client import DEFAULT_BASE_URL, TrusteraClient, TrusteraError

# A company known to Trustera, used to test the connection when the Odoo company has no VAT number.
TEST_COMPANY = ("BE", "0477472701")


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    trustera_api_key = fields.Char(
        "Trustera API key", config_parameter="trustera.api_key", groups="base.group_system")
    trustera_base_url = fields.Char(
        "Trustera URL", config_parameter="trustera.base_url", default=DEFAULT_BASE_URL, groups="base.group_system")
    trustera_cache_hours = fields.Integer(
        "Score valid for (hours)", config_parameter="trustera.cache_hours", default=24)
    trustera_alert_threshold = fields.Selection(
        [
            ("High", "Fair reliability or lower"),
            ("VeryHigh", "Poor reliability or lower"),
            ("Critical", "Very poor reliability only"),
            ("never", "Never"),
        ],
        string="Confirm invoices to customers at",
        config_parameter="trustera.alert_threshold",
        default="High",
    )

    def action_trustera_test(self):
        """Tests the key: any answer past authentication and subscription checks is a success."""
        self.ensure_one()
        client = TrusteraClient(self.trustera_api_key, self.trustera_base_url)
        identifier = self.env.company.partner_id._trustera_identifier() or TEST_COMPANY
        try:
            client.company(*identifier)
        except TrusteraError as e:
            if e.code not in ("not_found", "invalid_vat"):
                states = dict(self.env["res.partner"]._fields["trustera_state"]._description_selection(self.env))
                raise UserError(self.env._("Trustera connection failed: %s", states.get(e.code, e.code))) from e
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": self.env._("Trustera"),
                "message": self.env._("Connection successful."),
                "type": "success",
            },
        }
