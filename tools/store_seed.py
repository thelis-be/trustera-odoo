# Fictitious demo data for the screenshots of the Odoo Apps page (see tools/store_screenshots.mjs and the README).
# Run in "odoo shell" on a fresh database with the module installed. All companies, numbers and sanctions are fictitious:
# never show a real company as sanctioned or unreliable in a public screenshot.
from datetime import datetime, timedelta

Partner = env["res.partner"].with_context(trustera_no_check=True)
be = env.ref("base.be")
env["ir.config_parameter"].sudo().set_str("trustera.api_key", "trk_live_not_a_real_key")
env["ir.config_parameter"].sudo().set_str("trustera.base_url", "https://trustera-insights.com")
env.company.write({"name": "Demo Company", "country_id": be.id})
env.user.partner_id.write({"name": "Sarah Peeters"})

# Recent enough that the scores are still valid (24 hours by default) when the screenshots are taken: an older check
# makes the invoice confirmation refresh the score with the fake key above.
now = (datetime.utcnow() - timedelta(minutes=10)).replace(second=0, microsecond=0)

def scored(partner, score, category, history, status="Definitive", sanctions=()):
    partner.sudo().write({
        "trustera_state": "ok", "trustera_score": score, "trustera_has_score": True,
        "trustera_category": category, "trustera_category_status": status, "trustera_confidence": "High",
        "trustera_company_name": partner.name.upper(), "trustera_computed_at": now - timedelta(hours=2),
        "trustera_last_check": now, "trustera_url": "https://trustera-insights.com/en/company",
    })
    partner._trustera_sync_history([
        {"computedAt": (now - timedelta(days=d)).strftime("%Y-%m-%dT%H:%M:%SZ"), "score": s, "category": c, "modelVersion": "2"}
        for d, s, c in history
    ])
    partner._trustera_sync_sanctions(list(sanctions))

tag_key = env["res.partner.category"].create({"name": "Key account"})
tag_supplier = env["res.partner.category"].create({"name": "Supplier"})

bright = Partner.create({
    "name": "Brightwave Logistics", "is_company": True, "vat": "BE0987654394",
    "street": "Rue de la Loi 42", "zip": "1000", "city": "Brussels", "country_id": be.id,
    "email": "accounting@brightwave.example", "phone": "+32 2 555 01 23", "website": "https://brightwave.example",
    "function": False, "category_id": [(6, 0, [tag_key.id])],
})
scored(bright, 82, "Low", [(0, 82, "Low"), (60, 78, "Moderate"), (150, 74, "Moderate"), (260, 69, "Moderate"), (380, 71, "Moderate")])

north = Partner.create({
    "name": "Northgate Trading", "is_company": True, "vat": "BE0987650139",
    "street": "Havenlaan 7", "zip": "2000", "city": "Antwerp", "country_id": be.id,
    "email": "info@northgate.example", "phone": "+32 3 555 44 10", "category_id": [(6, 0, [tag_supplier.id])],
})
scored(north, 12, "Critical", [(0, 12, "Critical"), (90, 41, "High"), (200, 55, "Moderate")], sanctions=[
    {"listCode": "EU_FSF", "authority": "European Union", "entryName": "NORTHGATE TRADING", "programme": "Russia",
     "listedOn": "2024-06-24", "url": "https://trustera-insights.com/en/sanctions"},
    {"listCode": "OFAC_SDN", "authority": "U.S. Treasury - OFAC", "entryName": "NORTHGATE TRADING BV", "programme": "RUSSIA-EO14024",
     "listedOn": "2024-02-23", "url": "https://trustera-insights.com/en/sanctions"},
])

harbor = Partner.create({
    "name": "Harbor Point Services", "is_company": True, "vat": "BE0987650238",
    "street": "Boulevard d'Avroy 15", "zip": "4000", "city": "Liège", "country_id": be.id,
})
scored(harbor, 36, "VeryHigh", [(0, 36, "VeryHigh"), (120, 52, "High")])

product = env["product.product"].create({"name": "Consulting services", "list_price": 1250.0})

def invoice(partner, qty):
    return env["account.move"].create({
        "move_type": "out_invoice", "partner_id": partner.id,
        "invoice_line_ids": [(0, 0, {"product_id": product.id, "quantity": qty, "price_unit": 1250.0})],
    })

inv_north = invoice(north, 4)
inv_harbor = invoice(harbor, 2)
inv_bright = invoice(bright, 8)
# Assets compiled by this container are lost with it (docker compose run --rm): the server compiles them again.
env["ir.attachment"].search([("url", "=like", "/web/assets/%")]).unlink()
env.cr.commit()
print("STORE", bright.id, north.id, harbor.id, inv_north.id, inv_harbor.id, inv_bright.id)
