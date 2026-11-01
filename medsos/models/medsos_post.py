import json
import logging
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from ..services.base import MedsosApiError, MedsosPublishPending

_logger = logging.getLogger(__name__)

POST_TYPES = [
    ('feed', 'Feed Post'),
    ('carousel', 'Carousel'),
    ('reel', 'Reel / Short Video'),
    ('story', 'Story'),
    ('video', 'Video'),
    ('text', 'Text / Thread'),
]

# Platforms where several media in one post are not called a "carousel" in their own app.
MULTI_IMAGE_PLATFORMS = ('facebook', 'x')


def post_type_label(env, platform_code, post_type):
    """Name of the post type as the platform calls it (the stored value stays `carousel`)."""
    if post_type == 'carousel' and platform_code in MULTI_IMAGE_PLATFORMS:
        return env._('Multi-image Post')
    labels = dict(env['medsos.post']._fields['post_type']._description_selection(env))
    return labels.get(post_type, post_type or '')

INSIGHT_FIELDS = ('impressions', 'reach', 'views', 'likes', 'comments', 'shares', 'saves',
                  'clicks', 'engagement', 'engagement_rate')


class MedsosPost(models.Model):
    _name = 'medsos.post'
    _description = 'Social Media Post'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'scheduled_date desc, id desc'

    name = fields.Char(compute='_compute_name', store=True, readonly=False)
    content_id = fields.Many2one('medsos.content', string='Source Content', index=True,
                                 ondelete='set null', tracking=True)
    generated_id = fields.Many2one('medsos.generated', string='Generated Content', index=True,
                                   ondelete='set null', tracking=True)
    account_id = fields.Many2one('medsos.account', required=True, ondelete='restrict',
                                 index=True, tracking=True)
    platform_id = fields.Many2one(related='account_id.platform_id', store=True)
    platform_code = fields.Selection(related='account_id.platform_code', store=True)
    company_id = fields.Many2one(related='account_id.company_id', store=True)
    user_id = fields.Many2one('res.users', string='Responsible',
                              default=lambda self: self.env.user)
    color = fields.Integer(related='account_id.color')

    post_type = fields.Selection(POST_TYPES, default='feed', required=True)
    post_type_label = fields.Char(compute='_compute_post_type_label')
    caption = fields.Text()
    link_url = fields.Char('Link')
    media_ids = fields.Many2many('medsos.media', string='Media')
    char_count = fields.Integer('Characters', compute='_compute_char_count')
    char_limit = fields.Integer(related='platform_id.max_caption_length')
    is_over_limit = fields.Boolean(compute='_compute_char_count')

    state = fields.Selection([
        ('draft', 'Draft'),
        ('scheduled', 'Scheduled'),
        ('publishing', 'Publishing'),
        ('published', 'Published'),
        ('failed', 'Failed'),
        ('cancelled', 'Cancelled'),
    ], default='draft', required=True, tracking=True, copy=False, index=True)
    scheduled_date = fields.Datetime(tracking=True, copy=False)
    published_date = fields.Datetime(readonly=True, copy=False)
    external_id = fields.Char('Platform Post ID', readonly=True, copy=False)
    external_url = fields.Char('Post URL', readonly=True, copy=False)
    external_container_id = fields.Char(
        'Container / Publish ID', readonly=True, copy=False,
        help='Intermediate ID for asynchronous publishing (Instagram/Threads container, '
             'TikTok publish_id).')
    error_message = fields.Text(readonly=True, copy=False)
    retry_count = fields.Integer(readonly=True, copy=False)

    log_ids = fields.One2many('medsos.post.log', 'post_id', string='Logs')
    insight_ids = fields.One2many('medsos.post.insight', 'post_id', string='Insight History')
    last_insight_date = fields.Datetime(compute='_compute_latest_insight', store=True)

    # ── Latest metrics (copied from the newest insight snapshot) ─────
    impressions = fields.Integer(compute='_compute_latest_insight', store=True)
    reach = fields.Integer(compute='_compute_latest_insight', store=True)
    views = fields.Integer(compute='_compute_latest_insight', store=True)
    likes = fields.Integer(compute='_compute_latest_insight', store=True)
    comments = fields.Integer(compute='_compute_latest_insight', store=True)
    shares = fields.Integer(compute='_compute_latest_insight', store=True)
    saves = fields.Integer('Saves / Bookmarks', compute='_compute_latest_insight', store=True)
    clicks = fields.Integer(compute='_compute_latest_insight', store=True)
    engagement = fields.Integer(compute='_compute_latest_insight', store=True)
    engagement_rate = fields.Float('Engagement Rate (%)', digits=(16, 2),
                                   compute='_compute_latest_insight', store=True,
                                   aggregator='avg')

    @api.constrains('generated_id', 'account_id')
    def _check_account_platform(self):
        for rec in self.filtered('generated_id'):
            if rec.account_id.platform_id != rec.generated_id.platform_id:
                raise ValidationError(self.env._(
                    'Account "%(account)s" is not a %(platform)s account.',
                    account=rec.account_id.name, platform=rec.generated_id.platform_id.name))

    @api.depends('post_type', 'platform_code')
    def _compute_post_type_label(self):
        for rec in self:
            rec.post_type_label = post_type_label(self.env, rec.platform_code, rec.post_type)

    @api.depends('content_id.name', 'account_id.name')
    def _compute_name(self):
        for rec in self:
            if rec.content_id or rec.account_id:
                rec.name = ' - '.join(filter(None, [rec.content_id.name, rec.account_id.name]))

    @api.depends('caption', 'char_limit')
    def _compute_char_count(self):
        for rec in self:
            rec.char_count = len(rec.caption or '')
            rec.is_over_limit = bool(rec.char_limit and rec.char_count > rec.char_limit)

    @api.depends('insight_ids', 'insight_ids.date', *[f'insight_ids.{f}' for f in INSIGHT_FIELDS])
    def _compute_latest_insight(self):
        for rec in self:
            latest = rec.insight_ids.sorted(lambda i: (i.date, i.id), reverse=True)[:1]
            rec.last_insight_date = latest.date if latest else False
            for fname in INSIGHT_FIELDS:
                rec[fname] = latest[fname] if latest else 0

    # ── Validation ────────────────────────────────────────────────────
    def _check_publishable(self):
        for rec in self:
            platform = rec.platform_id
            errors = []
            if rec.account_id.state != 'connected':
                errors.append(self.env._('Account "%s" is not connected.', rec.account_id.name))
            if not rec.caption and not rec.media_ids:
                errors.append(self.env._('Caption or media is required.'))
            if rec.is_over_limit:
                errors.append(self.env._('Caption is %(count)s characters, the limit is %(limit)s.',
                                         count=rec.char_count, limit=rec.char_limit))
            videos = rec.media_ids.filtered(lambda m: m.media_type == 'video')
            if not rec.media_ids and not platform.support_text_only:
                errors.append(self.env._('%s requires at least one media.', platform.name))
            if videos and not platform.support_video:
                errors.append(self.env._('%s does not support video.', platform.name))
            if len(rec.media_ids) > 1 and not platform.support_carousel:
                errors.append(self.env._('%s supports only one media per post.', platform.name))
            if platform.max_media_count and len(rec.media_ids) > platform.max_media_count:
                errors.append(self.env._('%(platform)s allows at most %(count)s media.',
                                         platform=platform.name, count=platform.max_media_count))
            if rec.post_type == 'carousel' and len(rec.media_ids) < 2:
                errors.append(self.env._('A carousel needs at least 2 media.'))
            if rec.post_type in ('reel', 'video') and not videos:
                errors.append(self.env._('Post type "%s" needs a video.', rec.post_type))
            if errors:
                raise UserError('%s:\n- %s' % (rec.display_name, '\n- '.join(errors)))

    # ── Actions ───────────────────────────────────────────────────────
    def action_schedule(self):
        for rec in self:
            if not rec.scheduled_date:
                raise UserError(self.env._('Set the scheduled date of "%s" first.', rec.display_name))
            if rec.state not in ('draft', 'failed'):
                raise UserError(self.env._('Only draft or failed posts can be scheduled.'))
        self._check_publishable()
        self.write({'state': 'scheduled', 'error_message': False})

    def action_publish_now(self):
        for rec in self:
            if rec.state not in ('draft', 'scheduled', 'failed', 'publishing'):
                raise UserError(self.env._('Post "%s" cannot be published in its current state.',
                                           rec.display_name))
        self._check_publishable()
        for rec in self:
            rec._publish()
        # Return a notification instead of raising, so the failed state + log are kept.
        if len(self) == 1:
            if self.state == 'failed':
                message, notif_type = self.env._('Publishing failed: %s', self.error_message), 'danger'
            elif self.state == 'published':
                message, notif_type = self.env._('Post published.'), 'success'
            else:
                message, notif_type = self.env._('The platform is still processing the media. '
                                                 'Publishing will continue automatically.'), 'info'
        else:
            failed = self.filtered(lambda p: p.state == 'failed')
            message = self.env._('%(ok)s post(s) processed, %(failed)s failed.',
                                 ok=len(self) - len(failed), failed=len(failed))
            notif_type = 'warning' if failed else 'success'
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': self.env._('Publish'),
                'message': message,
                'type': notif_type,
                'sticky': notif_type == 'danger',
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    def action_cancel(self):
        if self.filtered(lambda p: p.state == 'published'):
            raise UserError(self.env._('Published posts cannot be cancelled.'))
        self.write({'state': 'cancelled'})

    def action_reset_draft(self):
        if self.filtered(lambda p: p.state == 'published'):
            raise UserError(self.env._('Published posts cannot be reset to draft.'))
        self.write({'state': 'draft', 'error_message': False, 'external_container_id': False})

    def action_fetch_insights(self):
        posts = self.filtered(lambda p: p.state == 'published' and p.external_id)
        if not posts:
            raise UserError(self.env._('Only published posts have insights.'))
        errors = []
        for post in posts:
            try:
                post._fetch_insights()
            except MedsosApiError as e:
                errors.append(f'{post.display_name}: {e}')
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': self.env._('Insights'),
                'message': '\n'.join(errors) if errors else self.env._('Insights updated.'),
                'type': 'warning' if errors else 'success',
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    def action_open_external(self):
        self.ensure_one()
        if not self.external_url:
            raise UserError(self.env._('This post has no public URL yet.'))
        return {'type': 'ir.actions.act_url', 'url': self.external_url, 'target': 'new'}

    # ── Core logic ────────────────────────────────────────────────────
    def _log(self, action, status, message, response=None):
        self.ensure_one()
        self.env['medsos.post.log'].sudo().create({
            'post_id': self.id,
            'action': action,
            'status': status,
            'message': message,
            'response': json.dumps(response, indent=2, default=str) if response else False,
        })

    def _publish(self):
        self.ensure_one()
        connector = self.account_id._get_connector()
        if self.media_ids._ensure_access_tokens():
            self.env.cr.commit()  # the platform fetches the media from another connection
        try:
            result = connector.publish(self)
        except MedsosPublishPending as pending:
            self.write({
                'state': 'publishing',
                'external_container_id': pending.container_id or self.external_container_id,
            })
            self._log('publish', 'info', str(pending))
            return False
        except (MedsosApiError, UserError) as e:
            self.write({
                'state': 'failed',
                'error_message': str(e),
                'retry_count': self.retry_count + 1,
            })
            self._log('publish', 'error', str(e))
            return False
        self.write({
            'state': 'published',
            'published_date': fields.Datetime.now(),
            'external_id': result.get('external_id'),
            'external_url': result.get('external_url'),
            'error_message': False,
        })
        self._log('publish', 'success', self.env._('Published.'), result.get('raw'))
        self.message_post(body=self.env._('Published to %s.', self.account_id.name))
        return True

    def _fetch_insights(self):
        self.ensure_one()
        connector = self.account_id._get_connector()
        try:
            metrics = connector.fetch_insights(self)
        except MedsosApiError as e:
            self._log('insight', 'error', str(e))
            raise
        raw = metrics.pop('raw', None)
        vals = {k: int(v or 0) for k, v in metrics.items()
                if k in self.env['medsos.post.insight']._fields}
        vals.update({
            'post_id': self.id,
            'followers_count': self.account_id.followers_count,
            'raw_data': json.dumps(raw, indent=2, default=str) if raw else False,
        })
        # Nothing changed since the last snapshot: only refresh its date (no duplicate rows).
        latest = self.insight_ids.sorted(lambda i: (i.date, i.id), reverse=True)[:1]
        metric_names = [k for k in vals if k in INSIGHT_FIELDS]
        if latest and all(latest[k] == vals[k] for k in metric_names):
            latest.write({'date': fields.Datetime.now(), 'followers_count': vals['followers_count'],
                          'raw_data': vals['raw_data']})
            return latest
        return self.env['medsos.post.insight'].create(vals)

    # ── Cron ──────────────────────────────────────────────────────────
    @api.model
    def _cron_publish_scheduled(self, batch_size=50):
        """Publish due scheduled posts and resume asynchronous publications."""
        now = fields.Datetime.now()
        posts = self.search([
            '|',
            '&', ('state', '=', 'scheduled'), ('scheduled_date', '<=', now),
            ('state', '=', 'publishing'),
        ], limit=batch_size, order='scheduled_date asc, id asc')
        for post in posts:
            try:
                post._check_publishable()
                post._publish()
            except UserError as e:
                post.write({'state': 'failed', 'error_message': str(e)})
                post._log('publish', 'error', str(e))
            except Exception as e:  # noqa: BLE001 - keep the cron alive
                self.env.cr.rollback()
                _logger.exception('Medsos: unexpected error while publishing %s', post.id)
                post.write({'state': 'failed', 'error_message': str(e)})
            self.env.cr.commit()

    @api.model
    def _cron_fetch_insights(self, batch_size=200):
        icp = self.env['ir.config_parameter'].sudo()
        days = int(icp.get_param('medsos.insight_days', 30))
        since = fields.Datetime.now() - timedelta(days=days)
        posts = self.search([
            ('state', '=', 'published'),
            ('external_id', '!=', False),
            ('published_date', '>=', since),
        ], limit=batch_size, order='last_insight_date asc, id asc')
        for post in posts:
            try:
                post._fetch_insights()
            except Exception as e:  # noqa: BLE001
                self.env.cr.rollback()
                _logger.warning('Medsos: insight fetch failed for post %s: %s', post.id, e)
            self.env.cr.commit()


class MedsosPostLog(models.Model):
    _name = 'medsos.post.log'
    _description = 'Post API Log'
    _order = 'date desc, id desc'

    post_id = fields.Many2one('medsos.post', required=True, ondelete='cascade', index=True)
    date = fields.Datetime(default=fields.Datetime.now, required=True)
    action = fields.Selection([
        ('publish', 'Publish'),
        ('insight', 'Insight'),
        ('other', 'Other'),
    ], required=True, default='other')
    status = fields.Selection([
        ('success', 'Success'),
        ('info', 'Info'),
        ('error', 'Error'),
    ], required=True, default='info')
    message = fields.Text()
    response = fields.Text('Raw Response')
