# Part of Trustera. See LICENSE file for full copyright and licensing details.


def migrate(cr, version):
    """The checks made by 1.x have no summary nor banner: they are made again on the next invoice or click on
    "Check with Trustera"."""
    cr.execute("UPDATE res_partner SET trustera_last_check = NULL WHERE trustera_last_check IS NOT NULL")
