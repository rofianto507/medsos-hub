from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_datetime

from .medsos_post import POST_TYPES, post_type_label
from .medsos_youtube_sums import NO_DERIVED_METRIC_PLATFORMS


class MedsosGenerated(models.Model):
    _name = 'medsos.generated'
    _description = 'Generated Content'
    _inherit = ['medsos.company.guard', 'medsos.youtube.sums', 'mail.thread', 'mail.activity.mixin']
    _company_source = 'content_id'
    _youtube_summed_fields = ('total_impressions', 'total_reach', 'total_views', 'total_likes',
                              'total_comments', 'total_shares', 'total_saves', 'total_engagement',
                              'avg_engagement_rate')
    _order = 'id desc'

    name = fields.Char(compute='_compute_name', store=True, readonly=False)
    content_id = fields.Many2one('medsos.content', string='Source Content', required=True,
                                 index=True, ondelete='cascade', tracking=True)
    platform_id = fields.Many2one('medsos.platform', required=True, index=True,
                                  group_expand='_read_group_expand_platform',
                                  ondelete='restrict', tracking=True)
    platform_code = fields.Selection(related='platform_id.code', store=True)
    platform_icon_class = fields.Char(related='platform_id.icon_class')
    platform_has_icon = fields.Boolean(compute='_compute_platform_has_icon')
    platform_brand_color = fields.Char(related='platform_id.brand_color')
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
    caption_preview = fields.Char('Caption', compute='_compute_caption_preview')
    cover_media_id = fields.Many2one('medsos.media', compute='_compute_cover_media_id',
                                     help='First media with a thumbnail, shown on the kanban card.')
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

    # ── Aggregated analytics (published posts of this generated content) ──
    total_impressions = fields.Integer(compute='_compute_analytics', store=True)
    total_reach = fields.Integer(compute='_compute_analytics', store=True)
    total_views = fields.Integer(compute='_compute_analytics', store=True)
    total_likes = fields.Integer(compute='_compute_analytics', store=True)
    total_comments = fields.Integer(compute='_compute_analytics', store=True)
    total_shares = fields.Integer(compute='_compute_analytics', store=True)
    total_saves = fields.Integer(compute='_compute_analytics', store=True)
    total_engagement = fields.Integer(compute='_compute_analytics', store=True)
    avg_engagement_rate = fields.Float('Avg. Engagement Rate (%)', digits=(16, 2),
                                       compute='_compute_analytics', store=True,
                                       aggregator='avg')

    @api.depends('post_ids.state', 'post_ids.impressions', 'post_ids.reach', 'post_ids.views',
                 'post_ids.likes', 'post_ids.comments', 'post_ids.shares', 'post_ids.saves',
                 'post_ids.engagement', 'post_ids.engagement_rate')
    def _compute_analytics(self):
        for rec in self:
            # the numbers of YouTube are not added up (see medsos.youtube.sums)
            posts = rec.post_ids.filtered(
                lambda p: p.state == 'published' and p.platform_code not in NO_DERIVED_METRIC_PLATFORMS)
            rec.total_impressions = sum(posts.mapped('impressions'))
            rec.total_reach = sum(posts.mapped('reach'))
            rec.total_views = sum(posts.mapped('views'))
            rec.total_likes = sum(posts.mapped('likes'))
            rec.total_comments = sum(posts.mapped('comments'))
            rec.total_shares = sum(posts.mapped('shares'))
            rec.total_saves = sum(posts.mapped('saves'))
            rec.total_engagement = sum(posts.mapped('engagement'))
            rates = [r for r in posts.mapped('engagement_rate') if r]
            rec.avg_engagement_rate = sum(rates) / len(rates) if rates else 0.0

    @api.model
    def _read_group_expand_platform(self, platforms, domain):
        # one kanban column per platform, even without generated content
        return self.env['medsos.platform'].search([])

    @api.depends('platform_id.icon')
    def _compute_platform_has_icon(self):
        for rec in self:
            rec.platform_has_icon = bool(rec.platform_id.icon)

    @api.depends('caption')
    def _compute_caption_preview(self):
        for rec in self:
            text = ' '.join((rec.caption or '').split())
            rec.caption_preview = text[:140] + ('…' if len(text) > 140 else '')

    @api.depends('media_ids.avatar_128', 'media_ids.sequence')
    def _compute_cover_media_id(self):
        for rec in self:
            rec.cover_media_id = rec.media_ids.sorted(lambda m: (m.sequence, m.id)).filtered(
                'avatar_128')[:1]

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

    # ── Analytics tab ─────────────────────────────────────────────────
    def get_analytics_data(self):
        """Data of the Analytics tab (widget ``medsos_analytics_panel``)."""
        self.ensure_one()
        posts = self.post_ids.filtered(
            lambda p: p.state == 'published' and p.platform_code not in NO_DERIVED_METRIC_PLATFORMS
        ).sorted(lambda p: (p.published_date or p.create_date, p.id))
        # not every platform reports views: use the first audience metric that has numbers
        visibility = next((f for f in ('views', 'impressions', 'reach') if any(posts.mapped(f))), 'views')

        def chart_date(value):
            return fields.Datetime.to_string(fields.Datetime.context_timestamp(self, value))

        accounts = [post.account_id for post in posts]
        result = []
        for post in posts:
            published = post.published_date or post.create_date
            published_label = format_datetime(self.env, published, dt_format='short')
            trend = [{'date': chart_date(published), 'visibility': 0, 'engagement': 0}]
            trend += [{
                'date': chart_date(insight.date),
                'visibility': insight[visibility],
                'engagement': insight.engagement,
            } for insight in post.insight_ids.sorted(lambda i: (i.date, i.id)) if insight.date >= published]
            name = post.account_id.display_name
            result.append({
                'id': post.id,
                'account': name,
                # the same account can have published this content twice
                'label': f'{name} ({published_label})' if accounts.count(post.account_id) > 1 else name,
                'published': published_label,
                'visibility': post[visibility],
                'likes': post.likes,
                'comments': post.comments,
                'engagement': post.engagement,
                'rate': post.engagement_rate,
                'trend': trend,
            })
        updates = [d for d in posts.mapped('last_insight_date') if d]
        return {
            'visibility_field': visibility,
            'totals': {name: sum(posts.mapped(name)) for name in (
                'views', 'impressions', 'reach', 'likes', 'comments', 'shares', 'saves', 'engagement')},
            'rate': self.avg_engagement_rate,
            'last_update': format_datetime(self.env, max(updates), dt_format='short') if updates else False,
            'posts': result,
        }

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
