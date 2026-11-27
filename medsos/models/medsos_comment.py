from odoo import api, fields, models


class MedsosPostComment(models.Model):
    """A comment (or reply) that the public left on a published post."""
    _name = 'medsos.post.comment'
    _inherit = ['medsos.company.guard']
    _company_source = 'post_id'
    _description = 'Post Comment'
    _order = 'created_time desc, id desc'

    post_id = fields.Many2one('medsos.post', required=True, ondelete='cascade', index=True)
    account_id = fields.Many2one(related='post_id.account_id', store=True)
    platform_id = fields.Many2one(related='post_id.platform_id', store=True)
    content_id = fields.Many2one(related='post_id.content_id', store=True)
    company_id = fields.Many2one(related='post_id.company_id', store=True)

    external_id = fields.Char('Platform Comment ID', required=True, readonly=True, index=True)
    parent_id = fields.Many2one('medsos.post.comment', string='Reply To', ondelete='cascade')
    is_reply = fields.Boolean(compute='_compute_is_reply', store=True)
    message = fields.Text()
    author_name = fields.Char('Author')
    created_time = fields.Datetime('Commented On')
    like_count = fields.Integer('Likes')
    reply_count = fields.Integer('Replies')
    permalink_url = fields.Char('Link')

    sentiment = fields.Selection([
        ('positive', 'Positive'),
        ('neutral', 'Neutral'),
        ('negative', 'Negative'),
    ], help='Set by the AI when the comments are analyzed.')

    _external_uniq = models.Constraint(
        'UNIQUE(post_id, external_id)', 'This comment is already stored for the post.')

    @api.depends('parent_id')
    def _compute_is_reply(self):
        for rec in self:
            rec.is_reply = bool(rec.parent_id)

    def action_open_external(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': self.permalink_url or self.post_id.external_url,
                'target': 'new'}
