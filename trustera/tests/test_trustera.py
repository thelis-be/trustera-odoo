# Part of Trustera. See LICENSE file for full copyright and licensing details.

# All companies, numbers and sanctions below are fictitious.

from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon

from ..models.trustera_client import TrusteraClient, TrusteraError


def company(score=82, category="Low", computed_at="2026-11-20T09:30:00.123456Z", sanctions=(), status=None, detail=None):
    return {
        "categoryStatus": status or ("Definitive" if category != "Unknown" else "Insufficient"),
        "country": "BE", "number": "0987654394", "name": "Brightwave Logistics", "status": "Active",
        "score": score, "category": category, "confidence": "High", "computedAt": computed_at,
        "modelVersion": "2", "profileUrl": "https://trustera-insights.com/fr/0987654394/brightwave-logistics",
        "sanctions": list(sanctions),
        "detail": detail,
    }


# The detail of the score as the API gives it to a Pro organization (fictitious values).
DETAIL = [
    {"code": "default_probability", "score": 90.0, "category": "Low", "value": 0.002, "situation": None},
    {"code": "liquidity", "score": 71.4, "category": "Moderate", "value": None, "situation": None},
    {"code": "solvency", "score": 84.0, "category": "Low", "value": None, "situation": None},
    {"code": "efficiency", "score": None, "category": "Unknown", "value": None, "situation": None},
    {"code": "profitability", "score": 55.0, "category": "High", "value": None, "situation": None},
    {"code": "result_trend", "score": 40.0, "category": "High", "value": None, "situation": "turned_loss"},
    {"code": "revenue_growth", "score": 66.0, "category": "Moderate", "value": 0.052, "situation": None},
]


SANCTION = {
    "listCode": "EU_FSF", "authority": "European Union", "entryName": "BRIGHTWAVE LOGISTICS", "programme": "Ukraine",
    "listedOn": "2022-03-15", "url": "https://data.europa.eu/fsf", "entryUrl": False,
}


HISTORY = [
    {"computedAt": "2026-11-20T09:30:00Z", "score": 82, "category": "Low", "modelVersion": "2"},
    {"computedAt": "2026-06-01T08:00:00Z", "score": 64, "category": "Moderate", "modelVersion": "1"},
]


@tagged("post_install", "-at_install")
class TestTrustera(AccountTestInvoicingCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        params = cls.env["ir.config_parameter"].sudo()
        params.set_str("trustera.api_key", "trk_live_test")
        params.set_str("trustera.alert_threshold", "High")
        params.set_int("trustera.cache_hours", 24)
        cls.customer = cls.env["res.partner"].with_context(trustera_no_check=True).create(
            {"name": "Brightwave Logistics", "is_company": True, "vat": "BE0987654394"}).with_context(trustera_no_check=False)

    def mock(self, data=None, history=HISTORY, error=None):
        """Patches the Trustera calls; returns the patch of company() to count the calls."""
        if error:
            company_patch = patch.object(TrusteraClient, "company", side_effect=TrusteraError(error))
        else:
            company_patch = patch.object(TrusteraClient, "company", return_value=data or company())
        history_patch = patch.object(TrusteraClient, "history", return_value=history)
        history_patch.start()
        self.addCleanup(history_patch.stop)
        mocked = company_patch.start()
        self.addCleanup(company_patch.stop)
        return mocked

    # --- identification

    def test_identifier_from_vat(self):
        partner = self.env["res.partner"].new({"name": "X", "vat": "be 0987.654.394"})
        self.assertEqual(partner._trustera_identifier(), ("BE", "0987654394"))
        self.assertEqual(self.env["res.partner"].new({"vat": "EL123456789"})._trustera_identifier(), ("GR", "123456789"))

    def test_identifier_from_number_and_country(self):
        belgium = self.env.ref("base.be")
        partner = self.env["res.partner"].new({"name": "X", "vat": "0987.654.394", "country_id": belgium.id})
        self.assertEqual(partner._trustera_identifier(), ("BE", "0987654394"))
        self.assertIsNone(self.env["res.partner"].new({"name": "Private person"})._trustera_identifier())

    # --- check

    def test_check_stores_the_score_the_link_and_the_history(self):
        mocked = self.mock()
        self.customer.action_trustera_check()

        mocked.assert_called_once_with("BE", "0987654394", lang=self.customer._trustera_lang())
        self.assertEqual(self.customer.trustera_state, "ok")
        self.assertEqual(self.customer.trustera_score, 82)
        self.assertEqual(self.customer.trustera_category, "Low")
        self.assertEqual(self.customer.trustera_company_status, "Active")
        self.assertFalse(self.customer.trustera_status_alert)
        self.assertEqual(self.customer.trustera_score_display, "82/100")
        self.assertEqual(self.customer.trustera_url, "https://trustera-insights.com/fr/0987654394/brightwave-logistics")
        self.assertEqual(self.customer.trustera_computed_at, fields.Datetime.to_datetime("2026-11-20 09:30:00"))
        self.assertTrue(self.customer.trustera_last_check)
        self.assertEqual(self.customer.trustera_history_ids.mapped("score"), [82, 64])

        # A second check adds no duplicate point.
        self.customer._trustera_refresh()
        self.assertEqual(len(self.customer.trustera_history_ids), 2)

    def test_check_of_a_contact_updates_its_company(self):
        self.mock()
        contact = self.env["res.partner"].create({"name": "Jane", "parent_id": self.customer.id})
        contact.action_trustera_check()
        self.assertEqual(self.customer.trustera_category, "Low")

    def test_category_change_is_logged(self):
        self.mock(company(score=30, category="VeryHigh"))
        self.customer.trustera_category = "Low"
        self.customer._trustera_refresh()
        self.assertIn("Trustera", self.customer.message_ids[0].body)

    def test_legal_status_change_is_logged_and_shown_on_the_invoice(self):
        self.mock()
        self.customer._trustera_refresh()
        self.mock(dict(company(score=8, category="Critical"), status="Bankrupt"))
        self.customer._trustera_refresh()
        self.assertEqual(self.customer.trustera_company_status, "Bankrupt")
        self.assertTrue(self.customer.trustera_status_alert)
        self.assertTrue(any("Bankrupt" in str(m.body) for m in self.customer.message_ids))
        self.assertIn("Bankrupt", str(self.invoice().trustera_banner))

    def test_unknown_legal_status_is_kept_as_unknown(self):
        self.mock(dict(company(), status="SomethingNew"))
        self.customer._trustera_refresh()
        self.assertEqual(self.customer.trustera_company_status, "Unknown")
        self.assertFalse(self.customer.trustera_status_alert)

    def test_score_detail_is_stored_for_pro(self):
        self.mock(company(detail=DETAIL))
        self.customer._trustera_refresh()
        financial = self.customer.trustera_detail_financial_ids
        momentum = self.customer.trustera_detail_momentum_ids
        # The probability of default is not shown; the order is the one of the company page.
        self.assertEqual(financial.mapped("code"), ["liquidity", "solvency", "efficiency", "profitability"])
        self.assertEqual(momentum.mapped("code"), ["result_trend", "revenue_growth"])
        self.assertEqual(financial[0].score_display, "71/100")
        self.assertEqual(financial[2].score_display, "-")
        self.assertEqual(financial[2].category, "Unknown")
        self.assertEqual(momentum[0].value_display, "Turned to a loss")
        self.assertEqual(momentum[1].value_display, "+5.2 %")

    def test_score_detail_is_not_kept_without_pro(self):
        self.mock(company(detail=DETAIL))
        self.customer._trustera_refresh()
        # Essential: the API gives no detail; the one of a former Pro plan goes.
        self.mock(company(detail=None))
        self.customer._trustera_refresh()
        self.assertFalse(self.customer.trustera_detail_ids)

    def test_errors_are_recorded_not_raised(self):
        for code in ("no_subscription", "not_found", "invalid_key", "error", "rate_limited"):
            with patch.object(TrusteraClient, "company", side_effect=TrusteraError(code)):
                self.customer._trustera_refresh()
            self.assertEqual(self.customer.trustera_state, code)
        with (
            patch.object(TrusteraClient, "company", side_effect=ValueError("bad JSON")),
            self.assertLogs("odoo.addons.trustera.models.res_partner", level="ERROR"),
        ):
            self.customer._trustera_refresh()
        self.assertEqual(self.customer.trustera_state, "error")

    def test_partner_without_number(self):
        partner = self.env["res.partner"].create({"name": "Private person"})
        mocked = self.mock()
        partner._trustera_refresh()
        self.assertEqual(partner.trustera_state, "no_vat")
        mocked.assert_not_called()

    def test_not_configured(self):
        self.env["ir.config_parameter"].sudo().set_str("trustera.api_key", False)
        self.assertFalse(self.customer._trustera_ensure_fresh())
        self.customer._trustera_refresh()
        self.assertEqual(self.customer.trustera_state, "not_configured")

    def test_cache_is_respected(self):
        mocked = self.mock()
        self.customer._trustera_ensure_fresh()
        self.customer._trustera_ensure_fresh()
        self.assertEqual(mocked.call_count, 1)
        self.customer.trustera_last_check = fields.Datetime.now() - timedelta(hours=25)
        self.customer._trustera_ensure_fresh()
        self.assertEqual(mocked.call_count, 2)

    def test_score_without_category_is_shown_with_its_data_status(self):
        """A low confidence gives a score but no category: shown as on trustera-insights.com, not as "not assessed"."""
        self.mock(company(score=67, category="Unknown", status="Insufficient"))
        self.customer._trustera_refresh()
        self.assertTrue(self.customer.trustera_scored)
        self.assertEqual(self.customer.trustera_score_display, "67/100")
        self.assertEqual(self.customer.trustera_reliability_label, "Insufficient data")
        self.assertIn("67/100", self.invoice().trustera_banner)

        self.mock(company(score=58, category="Unknown", status="Indicative"))
        self.customer._trustera_refresh()
        self.assertEqual(self.customer.trustera_reliability_label, "Limited data")

    def test_no_score_is_not_assessed(self):
        self.mock(company(score=None, category="Unknown"))
        self.customer._trustera_refresh()
        self.assertFalse(self.customer.trustera_scored)
        self.assertEqual(self.customer.trustera_score_display, "-")
        self.assertEqual(self.customer.trustera_reliability_label, "Not assessed")

    # --- automatic check

    def test_new_company_is_checked_automatically(self):
        mocked = self.mock(company(score=72, category="Moderate"))
        partner = self.env["res.partner"].create({"name": "Supplier", "is_company": True, "vat": "BE0987654394"})
        mocked.assert_called_once()
        self.assertEqual(partner.trustera_state, "ok")
        self.assertEqual(partner.trustera_score, 72)

    def test_contacts_partners_without_number_and_imports_are_not_checked(self):
        mocked = self.mock()
        self.env["res.partner"].create({"name": "Jane", "parent_id": self.customer.id})
        self.env["res.partner"].create({"name": "Private person"})
        self.env["res.partner"].with_context(import_file=True).create({"name": "Imported", "vat": "BE0987650139"})
        mocked.assert_not_called()

    def test_vat_change_checks_the_new_company_and_forgets_the_old_one(self):
        self.mock(company(sanctions=[SANCTION]))
        self.customer._trustera_refresh()
        self.assertEqual(len(self.customer.trustera_history_ids), 2)

        mocked = self.mock(company(score=55, category="High"), history=[])
        self.customer.vat = "BE0987650139"

        mocked.assert_called_once_with("BE", "0987650139", lang=self.customer._trustera_lang())
        self.assertEqual(self.customer.trustera_score, 55)
        self.assertFalse(self.customer.trustera_history_ids)
        self.assertFalse(self.customer.trustera_sanction_ids)

    def test_other_changes_do_not_check(self):
        mocked = self.mock()
        self.customer.write({"phone": "+32 2 000 00 00", "vat": "BE 0987.654.394"})
        mocked.assert_not_called()

    # --- sanctions

    def test_sanctions_are_stored_and_noted(self):
        self.mock(company(score=5, category="Critical", sanctions=[SANCTION]))
        self.customer._trustera_refresh()
        self.assertEqual(self.customer.trustera_sanction_count, 1)
        self.assertEqual(self.customer.trustera_sanction_summary, "European Union")
        sanction = self.customer.trustera_sanction_ids
        self.assertEqual((sanction.list_code, sanction.entry_name, sanction.programme), ("EU_FSF", "BRIGHTWAVE LOGISTICS", "Ukraine"))
        self.assertEqual(sanction.listed_on, fields.Date.to_date("2022-03-15"))
        self.assertIn("sanctions", self.customer.message_ids[0].body)

        # The same sanctions again: nothing new is noted; none any more: they are removed.
        count = len(self.customer.message_ids)
        self.customer._trustera_refresh()
        self.assertEqual(len(self.customer.message_ids), count)
        self.mock(company(score=5, category="Critical"))
        self.customer._trustera_refresh()
        self.assertEqual(self.customer.trustera_sanction_count, 0)

    def test_sanctioned_customer_asks_for_a_confirmation_and_is_shown_on_the_invoice(self):
        self.mock(company(score=85, category="Low", sanctions=[SANCTION]))
        self.customer._trustera_refresh()
        invoice = self.invoice()
        # The score keeps its own colour; the sanction is a second, red alert.
        self.assertIn("alert-success", invoice.trustera_banner)
        self.assertEqual(invoice.trustera_banner.count('class="alert '), 2)
        self.assertIn("alert-danger", invoice.trustera_banner)
        self.assertIn("European Union", invoice.trustera_banner)
        action = invoice.action_trustera_post()
        self.assertEqual(action["res_model"], "trustera.post.confirm")
        self.assertEqual(invoice.state, "draft")

    # --- invoice

    def invoice(self):
        return self.init_invoice("out_invoice", partner=self.customer, amounts=[100])

    def test_banner_of_a_draft_invoice(self):
        self.mock(company(score=72, category="Moderate"))
        self.customer._trustera_refresh()
        invoice = self.invoice()
        self.assertTrue(invoice.trustera_show_banner)
        self.assertIn("alert-info", invoice.trustera_banner)
        self.assertIn("72/100", invoice.trustera_banner)
        self.assertIn("https://trustera-insights.com/fr/0987654394/brightwave-logistics", invoice.trustera_banner)

    def test_banner_of_a_draft_vendor_bill(self):
        self.mock(company(score=12, category="Critical"))
        self.customer._trustera_refresh()
        bill = self.init_invoice("in_invoice", partner=self.customer, amounts=[100])
        self.assertTrue(bill.trustera_show_banner)
        self.assertIn("alert-danger", bill.trustera_banner)
        self.assertIn("12/100", bill.trustera_banner)

    def test_best_score_shows_a_green_alert(self):
        self.mock(company(score=100, category="Low"))
        self.customer._trustera_refresh()
        banner = self.invoice().trustera_banner
        self.assertIn("alert-success", banner)
        self.assertIn("100/100", banner)
        self.assertEqual(banner.count('class="alert '), 1)

    def test_safe_customer_posts_directly(self):
        self.mock(company(score=85, category="Low"))
        invoice = self.invoice()
        invoice.action_trustera_post()
        self.assertEqual(invoice.state, "posted")

    def test_unreliable_customer_asks_for_a_confirmation(self):
        self.mock(company(score=12, category="Critical"))
        invoice = self.invoice()

        action = invoice.action_trustera_post()

        self.assertEqual(invoice.state, "draft")
        self.assertEqual(action["res_model"], "trustera.post.confirm")
        wizard = self.env["trustera.post.confirm"].browse(action["res_id"])
        self.assertEqual(wizard.flagged_move_ids, invoice)
        wizard.action_confirm()
        self.assertEqual(invoice.state, "posted")
        self.assertTrue(any("Trustera" in body for body in invoice.message_ids.mapped("body")))

    def test_unreliable_supplier_asks_for_a_confirmation(self):
        self.mock(company(score=12, category="Critical"))
        bill = self.init_invoice("in_invoice", partner=self.customer, amounts=[100])
        action = bill.action_trustera_post()
        self.assertEqual(bill.state, "draft")
        self.assertEqual(action["res_model"], "trustera.post.confirm")
        self.env["trustera.post.confirm"].browse(action["res_id"]).action_confirm()
        self.assertEqual(bill.state, "posted")

    def test_threshold_never_posts_directly(self):
        self.env["ir.config_parameter"].sudo().set_str("trustera.alert_threshold", "never")
        self.mock(company(score=12, category="Critical"))
        invoice = self.invoice()
        invoice.action_trustera_post()
        self.assertEqual(invoice.state, "posted")

    def test_trustera_failure_does_not_block_the_invoice(self):
        self.mock(error="error")
        invoice = self.invoice()
        invoice.action_trustera_post()
        self.assertEqual(invoice.state, "posted")

    def test_action_post_by_code_is_untouched(self):
        mocked = self.mock(company(score=12, category="Critical"))
        invoice = self.invoice()
        invoice.action_post()
        self.assertEqual(invoice.state, "posted")
        mocked.assert_not_called()

    # --- cron

    def test_cron_refreshes_the_customers_with_open_invoices(self):
        mocked = self.mock()
        self.invoice()
        other = self.env["res.partner"].with_context(trustera_no_check=True).create(
            {"name": "No invoice", "vat": "BE0987650139"})
        self.env["res.partner"]._cron_trustera_refresh()
        self.assertEqual(self.customer.trustera_state, "ok")
        self.assertFalse(other.trustera_last_check)
        self.assertEqual(mocked.call_count, 1)
