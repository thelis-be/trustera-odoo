# Part of Trustera. See LICENSE file for full copyright and licensing details.

# All companies, numbers and sanctions below are fictitious.

from datetime import timedelta
from unittest.mock import MagicMock, patch

import requests

from odoo import fields
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon

SANCTION = {"listCode": "EU_FSF", "authority": "European Union", "entryName": "BRIGHTWAVE LOGISTICS"}


def company(score=82, category="Low", reliability="High reliability", sanctions=()):
    """An answer of the API; its HTML is written by Trustera, the module shows it as it is."""
    return {
        "country": "BE", "number": "0987654394", "name": "Brightwave Logistics", "status": "Active",
        "score": score, "category": category, "sanctions": list(sanctions), "labels": {"reliability": reliability},
        "summaryHtml": f'<div class="o_trustera_summary"><span style="color: #059669">{score}/100</span></div>',
        "bannerHtml": f'<div class="alert alert-success mb-0">Trustera: <strong>{score}/100</strong></div>',
    }


@tagged("post_install", "-at_install")
class TestTrustera(AccountTestInvoicingCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        params = cls.env["ir.config_parameter"].sudo()
        params.set_str("trustera.api_key", "trk_live_test")
        params.set_str("trustera.alert_threshold", "High")
        cls.customer = cls.env["res.partner"].with_context(trustera_no_check=True).create(
            {"name": "Brightwave Logistics", "is_company": True, "vat": "BE0987654394"}).with_context(trustera_no_check=False)

    def mock(self, data=None, status=200, error=None):
        """Patches the HTTP calls to Trustera; returns the patch to count them."""
        response = MagicMock(status_code=status)
        response.json.return_value = data or company()
        get = patch("odoo.addons.trustera.models.res_partner.requests.get", return_value=response, side_effect=error)
        mocked = get.start()
        self.addCleanup(get.stop)
        return mocked

    def invoice(self, move_type="out_invoice"):
        return self.init_invoice(move_type, partner=self.customer, amounts=[100])

    # --- identification

    def test_identifier_from_vat(self):
        self.assertEqual(self.env["res.partner"].new({"vat": "be 0987.654.394"})._trustera_identifier(), ("BE", "0987654394"))
        self.assertEqual(self.env["res.partner"].new({"vat": "EL123456789"})._trustera_identifier(), ("GR", "123456789"))

    def test_identifier_from_number_and_country(self):
        partner = self.env["res.partner"].new({"vat": "0987.654.394", "country_id": self.env.ref("base.be").id})
        self.assertEqual(partner._trustera_identifier(), ("BE", "0987654394"))
        self.assertIsNone(self.env["res.partner"].new({"name": "Private person"})._trustera_identifier())

    # --- check

    def test_check_stores_the_score_and_the_html_of_trustera(self):
        mocked = self.mock(company(sanctions=[SANCTION, SANCTION]))
        self.customer.action_trustera_check()

        url = mocked.call_args.args[0]
        self.assertEqual(url, "https://trustera-insights.com/api/integrations/v1/odoo/companies/BE/0987654394")
        self.assertEqual(mocked.call_args.kwargs["headers"], {"Authorization": "Bearer trk_live_test"})
        self.assertIn(mocked.call_args.kwargs["params"]["lang"], ("fr", "nl", "en"))
        customer = self.customer
        self.assertEqual((customer.trustera_state, customer.trustera_score, customer.trustera_category), ("ok", 82, "Low"))
        self.assertEqual(customer.trustera_score_display, "82/100")
        self.assertEqual(customer.trustera_reliability, "High reliability")
        self.assertEqual(customer.trustera_sanctions, "European Union")
        self.assertTrue(customer.trustera_last_check)
        # The colours of Trustera go through Odoo's sanitizer.
        self.assertIn("color:#059669", customer.trustera_summary)
        self.assertIn("alert-success", customer.trustera_banner)

    def test_no_score(self):
        self.mock(company(score=None, category="Unknown", reliability="Not assessed"))
        self.customer._trustera_refresh()
        self.assertEqual((self.customer.trustera_score, self.customer.trustera_score_display), (0, "-"))
        self.assertEqual(self.customer.trustera_reliability, "Not assessed")

    def test_check_of_a_contact_updates_its_company(self):
        self.mock()
        self.env["res.partner"].create({"name": "Jane", "parent_id": self.customer.id}).action_trustera_check()
        self.assertEqual(self.customer.trustera_category, "Low")

    def test_errors_are_recorded_not_raised(self):
        for status, state in ((402, "no_subscription"), (404, "not_found"), (401, "invalid_key"), (429, "rate_limited"),
                              (400, "invalid_vat"), (500, "error")):
            self.mock(status=status)
            self.customer._trustera_refresh()
            self.assertEqual(self.customer.trustera_state, state)
        self.mock(error=requests.ConnectionError("down"))
        with self.assertLogs("odoo.addons.trustera.models.res_partner", level="WARNING"):
            self.customer._trustera_refresh()
        self.assertEqual(self.customer.trustera_state, "error")
        self.assertEqual(self.customer.action_trustera_check()["params"]["type"], "warning")

    def test_partner_without_number(self):
        partner = self.env["res.partner"].create({"name": "Private person"})
        mocked = self.mock()
        partner._trustera_refresh()
        self.assertEqual(partner.trustera_state, "no_vat")
        mocked.assert_not_called()

    def test_not_configured(self):
        self.env["ir.config_parameter"].sudo().set_str("trustera.api_key", False)
        mocked = self.mock()
        self.assertFalse(self.customer._trustera_ensure_fresh())
        self.customer._trustera_refresh()
        self.assertEqual(self.customer.trustera_state, "not_configured")
        mocked.assert_not_called()

    def test_cache_is_respected(self):
        mocked = self.mock()
        self.customer._trustera_ensure_fresh()
        self.customer._trustera_ensure_fresh()
        self.assertEqual(mocked.call_count, 1)
        self.customer.trustera_last_check = fields.Datetime.now() - timedelta(hours=25)
        self.customer._trustera_ensure_fresh()
        self.assertEqual(mocked.call_count, 2)

    # --- automatic check

    def test_new_company_is_checked_automatically(self):
        mocked = self.mock(company(score=72, category="Moderate"))
        partner = self.env["res.partner"].create({"name": "Supplier", "is_company": True, "vat": "BE0987654394"})
        mocked.assert_called_once()
        self.assertEqual((partner.trustera_state, partner.trustera_score), ("ok", 72))

    def test_contacts_partners_without_number_and_imports_are_not_checked(self):
        mocked = self.mock()
        self.env["res.partner"].create({"name": "Jane", "parent_id": self.customer.id})
        self.env["res.partner"].create({"name": "Private person"})
        self.env["res.partner"].with_context(import_file=True).create({"name": "Imported", "vat": "BE0987650139"})
        mocked.assert_not_called()

    def test_vat_change_checks_the_new_company_and_forgets_the_old_one(self):
        self.mock(company(sanctions=[SANCTION]))
        self.customer._trustera_refresh()
        mocked = self.mock(company(score=55, category="High"), status=404)
        self.customer.vat = "BE0987650139"

        self.assertTrue(mocked.call_args.args[0].endswith("/companies/BE/0987650139"))
        self.assertEqual(self.customer.trustera_state, "not_found")
        self.assertFalse(self.customer.trustera_sanctions)
        self.assertFalse(self.customer.trustera_summary)
        self.assertFalse(self.customer.trustera_category)

    def test_other_changes_do_not_check(self):
        mocked = self.mock()
        self.customer.write({"phone": "+32 2 000 00 00", "vat": "BE 0987.654.394"})
        mocked.assert_not_called()

    # --- invoice

    def test_banner_of_a_draft_invoice_and_bill(self):
        self.mock(company(score=72, category="Moderate"))
        self.customer._trustera_refresh()
        self.assertIn("72/100", self.invoice().trustera_banner)
        self.assertIn("72/100", self.invoice("in_invoice").trustera_banner)

    def test_safe_customer_posts_directly(self):
        self.mock(company(score=85, category="Low"))
        invoice = self.invoice()
        invoice.action_trustera_post()
        self.assertEqual(invoice.state, "posted")

    def test_unreliable_customer_asks_for_a_confirmation(self):
        self.mock(company(score=12, category="Critical", reliability="Very poor reliability"))
        invoice = self.invoice()

        action = invoice.action_trustera_post()

        self.assertEqual(invoice.state, "draft")
        self.assertEqual(action["res_model"], "trustera.post.confirm")
        wizard = self.env["trustera.post.confirm"].browse(action["res_id"])
        self.assertEqual(wizard.flagged_move_ids, invoice)
        wizard.action_confirm()
        self.assertEqual(invoice.state, "posted")
        self.assertTrue(any("Very poor reliability" in body for body in invoice.message_ids.mapped("body")))

    def test_unreliable_supplier_asks_for_a_confirmation(self):
        self.mock(company(score=12, category="Critical"))
        bill = self.invoice("in_invoice")
        action = bill.action_trustera_post()
        self.assertEqual(bill.state, "draft")
        self.env["trustera.post.confirm"].browse(action["res_id"]).action_confirm()
        self.assertEqual(bill.state, "posted")

    def test_sanctioned_customer_asks_for_a_confirmation(self):
        self.mock(company(score=85, category="Low", sanctions=[SANCTION]))
        invoice = self.invoice()
        action = invoice.action_trustera_post()
        self.assertEqual(action["res_model"], "trustera.post.confirm")
        self.env["trustera.post.confirm"].browse(action["res_id"]).action_confirm()
        self.assertTrue(any("European Union" in body for body in invoice.message_ids.mapped("body")))

    def test_threshold_never_posts_directly(self):
        self.env["ir.config_parameter"].sudo().set_str("trustera.alert_threshold", "never")
        self.mock(company(score=12, category="Critical"))
        invoice = self.invoice()
        invoice.action_trustera_post()
        self.assertEqual(invoice.state, "posted")

    def test_trustera_failure_does_not_block_the_invoice(self):
        self.mock(error=requests.Timeout("slow"))
        invoice = self.invoice()
        invoice.action_trustera_post()
        self.assertEqual(invoice.state, "posted")

    def test_action_post_by_code_is_untouched(self):
        mocked = self.mock(company(score=12, category="Critical"))
        invoice = self.invoice()
        invoice.action_post()
        self.assertEqual(invoice.state, "posted")
        mocked.assert_not_called()
