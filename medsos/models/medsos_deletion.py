import secrets

from odoo import fields, models


class MedsosDeletionRequest(models.Model):
    """Data deletion requests sent by Meta when a user removes the app from Facebook."""
    _name = 'medsos.deletion.request'
    _description = 'Data Deletion Request'
    _order = 'id desc'

    code = fields.Char('Confirmation Code', required=True, readonly=True, index=True,
                       default=lambda self: secrets.token_urlsafe(12))
    platform_user_id = fields.Char('Platform User ID', readonly=True)
    account_count = fields.Integer('Accounts Disconnected', readonly=True)
    request_date = fields.Datetime(default=fields.Datetime.now, readonly=True)

    _code_unique = models.Constraint('UNIQUE(code)', 'The confirmation code must be unique.')
