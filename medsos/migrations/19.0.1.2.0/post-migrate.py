"""Before version 19.0.1.2.0 the public pages named the publisher of the module as their operator.
Databases installed then belong to the publisher: keep their pages unchanged. New installations never
run this script and name their own company."""

from odoo import SUPERUSER_ID, api

PREVIOUS_OPERATOR = {
    'medsos.operator_name': 'Sel Studio',
    'medsos.contact_email': 'support@selstudio.id',
}


def migrate(cr, version):
    params = api.Environment(cr, SUPERUSER_ID, {})['ir.config_parameter']
    for key, value in PREVIOUS_OPERATOR.items():
        if not params.get_param(key):
            params.set_param(key, value)
