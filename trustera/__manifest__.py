# Part of Trustera. See LICENSE file for full copyright and licensing details.
{
    "name": "Trustera",
    "summary": "Check the reliability score and sanctions of your customers and suppliers before you invoice them",
    "version": "20.0.1.6.0",
    "category": "Accounting/Accounting",
    "author": "Thelis",
    "maintainer": "Thelis",
    "website": "https://trustera-insights.com",
    "license": "LGPL-3",
    "depends": ["account"],
    "external_dependencies": {"python": ["requests"]},
    "data": [
        "security/ir.access.csv",
        "data/ir_cron.xml",
        "views/trustera_score_history_views.xml",
        "views/res_partner_views.xml",
        "views/account_move_views.xml",
        "views/res_config_settings_views.xml",
        "wizard/trustera_post_confirm_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "trustera/static/src/**/*",
        ],
    },
    # Odoo Apps: the first image is the cover (thumbnail), and the first one whose name ends with "_screenshot" is the
    # big screenshot of the store page.
    "images": ["static/description/banner.png", "static/description/main_screenshot.png"],
    "installable": True,
    "application": False,
}
