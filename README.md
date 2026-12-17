# Trustera for Odoo

Odoo 20 module that shows the [Trustera](https://trustera-insights.com) reliability score of your customers and suppliers on
their contact form and before you confirm an invoice.

The module is free software (LGPL-3). It works with the Trustera service, which requires a Trustera subscription and
an API key.

## Features

**Contact form**

- Automatic check when a company is created, and again when its VAT number, company registry or country changes.
  When the identifier changes, the data of the previous company is cleared.
- Banner in the header of the form: score, reliability, an alarming legal status (bankrupt, in liquidation, in
  judicial reorganisation, dissolved or struck off), date of the check and link to the Trustera profile; plus a red
  alert when the company is under sanctions (confirmed match with an active UN, EU, OFAC, UK or national sanctions list).
- Smart button with the score (`72/100`) that checks the company again.
- *Trustera* tab with the card of the company written by Trustera: score and confidence, legal status, sanctions (or
  a confirmation that there are none), the score detail (Trustera Pro plan only: liquidity, solvency, efficiency,
  profitability, net result trend, revenue growth), the latest points of the score history and the link to the full
  profile.
- Optional columns in the list of contacts: reliability, sanctions lists, last check.

**Invoices and vendor bills**

- Banner on drafts, coloured by the reliability, with the score, reliability, date of the check and link.
- The score is refreshed when the partner is selected, if it is older than 24 hours.
- The *Confirm* button asks for a confirmation when the partner's reliability is at or below the configured threshold,
  or when the partner is under sanctions. If the user confirms anyway, a note is left on the invoice. The module warns
  but never blocks, and does not interfere with invoices posted by code (sales, imports, API).

**Keeping up to date**

- A score is refreshed when it is used and older than 24 hours: on an invoice, on its confirmation, and with the
  *Check with Trustera* button. The module runs no scheduled task: to be warned when a customer or supplier gets into
  trouble, follow it in the Trustera watchlist, which sends alerts by e-mail.

Contacts of a company share its data. Partners without an identifier and bulk operations (imports, more than 20
partners at once) are not checked on the fly: the invoices and the button take care of them.

Translations: French and Dutch.

## Requirements

- Odoo 20 (Community or Enterprise), on premise or Odoo.sh. Odoo Online does not allow third-party modules.
- The `account` module.
- The Python package `requests` (shipped with Odoo).
- A Trustera subscription and an API key of your organization. The score detail requires the Pro plan.

## Installation

1. Copy the `trustera/` folder into an addons path of your Odoo 20 server.
2. Update the apps list and install **Trustera**.

## Configuration

1. On trustera-insights.com, an administrator of your organization creates a key in **Organization › API keys**. The key is
   shown only once.
2. In Odoo, go to **Invoicing › Configuration › Settings › Trustera**:
   - paste the key; the **Check with Trustera** button of a contact then tells whether it works;
   - choose when invoices need a confirmation (default: fair reliability or lower).

Two system parameters (**Settings › Technical › System Parameters**) cover the other cases: `trustera.cache_hours`,
how long a score stays valid (default: 24), and `trustera.base_url`, the address of Trustera (default:
`https://trustera-insights.com`).

## How it works

Partners are identified by their VAT number (`BE0477472701`). Without a country prefix, the module uses the number
with the partner's country, then the company registry when a localization provides that field.

The module calls the Trustera integration API with the header `Authorization: Bearer <API key>`:
`GET /api/integrations/v1/odoo/companies/{country}/{number}?lang=fr|nl|en`, the endpoint of the Odoo module. The answer
gives the score, the category, the sanctions, the labels in the language of the user and two HTML blocks written for
Odoo, the card of the Trustera tab and the banner,
that the module stores and shows as they are (through Odoo's HTML sanitizer). The module thus keeps no layout or
translation of the Trustera data: Odoo bills the maintenance of custom code by line (`odoo-bin cloc`).

| Response | State shown in Odoo |
|---|---|
| 400 | Invalid VAT or company number |
| 401 | Invalid Trustera API key |
| 402 | Trustera subscription required |
| 404 | Company unknown to Trustera |
| 429 | Too many requests, try again in a minute |
| network error, 5xx | Trustera could not be reached |

An error never blocks the entry or the confirmation of an invoice.

**Data sent to Trustera**: only the country and the VAT or company number of the partners checked, and a language code
(French, Dutch or English) for the labels and the HTML. No other data of your database leaves Odoo.

## Development

The repository contains a test bench (Odoo 20 and PostgreSQL in Docker) with the module mounted as an addon.

Run the tests:

```bash
docker compose -p trustera-odoo up -d db
docker compose -p trustera-odoo run --rm odoo odoo -d trustera_test -i trustera --test-tags /trustera \
    --stop-after-init --db_host db --db_user odoo --db_password odoo
```

On Windows, run it from PowerShell (on one line): Git Bash rewrites `/trustera` into a Windows path and no test runs.

Start a development server on http://localhost:8069:

```bash
docker compose -p trustera-odoo up -d
```

To use a Trustera API running on the host, set the Trustera URL to `http://host.docker.internal:<port>`.

Upgrading from 1.x drops the score history, sanctions and detail models of the module; the migration script makes
every partner be checked again, so that it gets the card and the banner.

After a change that adds a field, a model or a view, update the module on your database, or Odoo answers
"Internal Server Error":

```bash
docker compose -p trustera-odoo run --rm odoo odoo -d <database> -u trustera --stop-after-init \
    --db_host db --db_user odoo --db_password odoo
docker restart trustera-odoo-odoo-1
```

### Translations

Source strings are in English. After changing a string, export the template and complete `fr.po` and `nl.po`:

```bash
odoo i18n export -d <database> -o trustera/i18n/trustera.pot trustera
```

### Odoo 20 specifics

- Access rights in `security/ir.access.csv` (model `ir.access`).
- Parameters read with `ir.config_parameter.get_str` / `get_int`.
- No core `company_registry` field.
- Icons are Material Symbols: `icon="refresh"`, not `icon="fa-refresh"`; `<i class="fa ...">` is no longer drawn.
- Html fields keep inline colours only with `sanitize_style=True`.

### Screenshots of the Odoo Apps page

The images in `trustera/static/description/` come from a demo database with fictitious companies. Never show a real
company as unreliable or sanctioned in a public image.

## Contributing

Issues and pull requests are welcome. Please keep the tests passing, add a test for any change of behaviour, and
update the French and Dutch translations of new strings. Tests, demo data and screenshots must only use fictitious
companies, numbers and people.

## License

Copyright (c) 2026 Thelis.

Released under the GNU Lesser General Public License v3 (`LGPL-3`), the license of Odoo Community: see
[`trustera/COPYRIGHT`](trustera/COPYRIGHT), [`trustera/LICENSE`](trustera/LICENSE) (LGPL v3) and
[`trustera/COPYING`](trustera/COPYING) (GPL v3, which the LGPL supplements).

The license covers the code of this module, not the Trustera service or its data.
