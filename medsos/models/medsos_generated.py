from odoo import api, fields, models
from odoo.exceptions import UserError

from .medsos_post import POST_TYPES, post_type_label


class MedsosGenerated(models.Model):
    _name = 'medsos.generated'
    _description = 'Generated Content'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(compute='_compute_name', store=True, readonly=False)
    content_id = fields.Many2one('medsos.content', string='Source Content', required=True,
                                 index=True, ondelete='cascade', tracking=True)
    platform_id = fields.Many2one('medsos.platform', required=True, index=True,
                                  ondelete='restrict', tracking=True)
    platform_code = fields.Selection(related='platform_id.code', store=True)
    company_id = fields.Many2one(related='content_id.company_id', store=True)
    color = fields.Integer(related='platform_id.color')
    user_id = fields.Many2one('res.users', string='Responsible',
                              default=lambda self: self.env.user)

    variant_no = fields.Integer('Variant', default=1)
    ai_model = fields.Char('AI Model', readonly=True)
    post_type = fields.Selection(POST_TYPES, default='feed', required=True)
    post_type_label = fields.Char(compute='_compute_post_type_label')
    caption = fields.Text()
    link_url = fields.Char('Link')
    media_ids = fields.Many2many('medsos.media', string='Media')
    char_count = fields.Integer('Characters', compute='_compute_char_count')
    char_limit = fields.Integer(related='platform_id.max_caption_length')
    is_over_limit = fields.Boolean(compute='_compute_char_count')
    notes = fields.Text('Generator Notes', readonly=True,
                        help='Warnings raised while the caption was generated.')

    post_ids = fields.One2many('medsos.post', 'generated_id', string='Posts')
    post_count = fields.Integer(compute='_compute_post_counts')
    published_count = fields.Integer(compute='_compute_post_counts')
    state = fields.Selection([
        ('draft', 'Not Published'),
        ('scheduled', 'Scheduled'),
        ('partial', 'Partially Published'),
        ('published', 'Published'),
        ('failed', 'Failed'),
    ], compute='_compute_state', store=True, tracking=True)

    @api.depends('post_type', 'platform_code')
    def _compute_post_type_label(self):
        for rec in self:
            rec.post_type_label = post_type_label(self.env, rec.platform_code, rec.post_type)

    @api.depends('content_id.name', 'platform_id.name', 'variant_no')
    def _compute_name(self):
        for rec in self:
            rec.name = ' - '.join(filter(None, [rec.content_id.name, rec.platform_id.name,
                                                f'#{rec.variant_no}' if rec.variant_no else '']))

    @api.depends('caption', 'char_limit')
    def _compute_char_count(self):
        for rec in self:
            rec.char_count = len(rec.caption or '')
            rec.is_over_limit = bool(rec.char_limit and rec.char_count > rec.char_limit)

    @api.depends('post_ids.state')
    def _compute_post_counts(self):
        for rec in self:
            posts = rec.post_ids.filtered(lambda p: p.state != 'cancelled')
            rec.post_count = len(posts)
            rec.published_count = len(posts.filtered(lambda p: p.state == 'published'))

    @api.depends('post_ids.state')
    def _compute_state(self):
        for rec in self:
            states = rec.post_ids.filtered(lambda p: p.state != 'cancelled').mapped('state')
            if not states:
                rec.state = 'draft'
            elif all(s == 'published' for s in states):
                rec.state = 'published'
            elif 'failed' in states:
                rec.state = 'failed'
            elif 'published' in states:
                rec.state = 'partial'
            elif 'scheduled' in states or 'publishing' in states:
                rec.state = 'scheduled'
            else:
                rec.state = 'draft'

    @api.ondelete(at_uninstall=False)
    def _unlink_except_active_posts(self):
        for rec in self:
            active = rec.post_ids.filtered(lambda p: p.state in ('scheduled', 'publishing', 'published'))
            if active:
                raise UserError(self.env._(
                    '"%(name)s" cannot be deleted: it has scheduled or published posts. '
                    'Cancel or delete those posts first.', name=rec.name))

    # ── Actions ───────────────────────────────────────────────────────
    def action_open_publish_wizard(self):
        self.ensure_one()
        if not self.caption and not self.media_ids:
            raise UserError(self.env._('Fill in the caption or media before publishing.'))
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Schedule / Publish'),
            'res_model': 'medsos.publish.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_generated_id': self.id},
        }

    def action_view_posts(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Posts'),
            'res_model': 'medsos.post',
            'view_mode': 'list,kanban,calendar,form',
            'domain': [('generated_id', '=', self.id)],
            'context': {'default_generated_id': self.id},
        }
