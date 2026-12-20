from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

from ..models.medsos_dashboard import POST_FIELDS
from ..models.medsos_post import TIKTOK_PRIVACY
from ..models.medsos_youtube_sums import NO_DERIVED_METRIC_PLATFORMS
from ..services.base import MedsosApiError

# Best time to post: how far to look back, and how many posts make the answer meaningful.
BEST_TIME_DAYS = 90
BEST_TIME_MIN_POSTS = 5
BEST_TIME_MIN_PER_HOUR = 2

# Choices the user makes for TikTok (copied to every post created by the wizard).
TIKTOK_CHOICES = ('tiktok_privacy_level', 'tiktok_allow_comment', 'tiktok_allow_duet',
                  'tiktok_allow_stitch', 'tiktok_disclose_content', 'tiktok_brand_organic',
                  'tiktok_brand_content')


class MedsosPublishWizard(models.TransientModel):
    _name = 'medsos.publish.wizard'
    _description = 'Schedule / Publish Generated Content'

    generated_id = fields.Many2one('medsos.generated', required=True, ondelete='cascade')
    platform_id = fields.Many2one(related='generated_id.platform_id')
    company_id = fields.Many2one(related='generated_id.company_id')
    account_ids = fields.Many2many(
        'medsos.account', string='Accounts',
        compute='_compute_account_ids', store=True, readonly=False,
        domain="[('platform_id', '=', platform_id), ('state', '=', 'connected'), "
               "('company_id', '=', company_id)]")
    mode = fields.Selection([
        ('schedule', 'Schedule'),
        ('now', 'Publish Now'),
    ], default='schedule', required=True)
    scheduled_date = fields.Datetime(
        'Schedule From', default=lambda self: self._next_full_hour(fields.Datetime.now()))
    interval_minutes = fields.Integer(
        'Interval Between Accounts (min)', default=0,
        help='Spread the posts: each next account is scheduled N minutes after the previous one.')

    panel_data = fields.Json(
        compute='_compute_panel_data',
        help='What the panel of the wizard shows: preview, accounts, checks, best time.')

    # ── TikTok Direct Post settings (same meaning as on medsos.post) ──
    platform_code = fields.Selection(related='generated_id.platform_id.code')
    tiktok_privacy_level = fields.Selection(TIKTOK_PRIVACY, 'Who Can View')
    tiktok_allow_comment = fields.Boolean('Allow Comments')
    tiktok_allow_duet = fields.Boolean('Allow Duet')
    tiktok_allow_stitch = fields.Boolean('Allow Stitch')
    tiktok_disclose_content = fields.Boolean(
        'Disclose Post Content', help='Turn on if this post promotes yourself, a third party, or both.')
    tiktok_brand_organic = fields.Boolean(
        'Your Brand', help='You are promoting yourself or your own business. '
                           'The post is labeled "Promotional content".')
    tiktok_brand_content = fields.Boolean(
        'Branded Content', help='You are promoting another brand or a third party. '
                                'The post is labeled "Paid partnership".')
    tiktok_creator_nickname = fields.Char('TikTok Creator', compute='_compute_tiktok_info', store=True)
    tiktok_privacy_options = fields.Char(compute='_compute_tiktok_info', store=True)
    tiktok_comment_disabled = fields.Boolean(compute='_compute_tiktok_info', store=True)
    tiktok_duet_disabled = fields.Boolean(compute='_compute_tiktok_info', store=True)
    tiktok_stitch_disabled = fields.Boolean(compute='_compute_tiktok_info', store=True)
    tiktok_info_error = fields.Char(compute='_compute_tiktok_info', store=True)
    tiktok_privacy_hint = fields.Char('Allowed Viewers', compute='_compute_tiktok_hints')
    tiktok_is_video = fields.Boolean(compute='_compute_tiktok_hints')

    def _next_full_hour(self, now):
        """07:43 gives 08:00, in the user's time zone. An empty date would make the date picker
        propose the current hour (07:00), which has already passed."""
        local = fields.Datetime.context_timestamp(self, now)
        return now - timedelta(minutes=local.minute, seconds=now.second) + timedelta(hours=1)

    @api.depends('generated_id')
    def _compute_panel_data(self):
        Post = self.env['medsos.post']
        for wiz in self:
            generated = wiz.generated_id
            if not generated:
                wiz.panel_data = False
                continue
            platform = generated.platform_id
            wiz.panel_data = {
                'platform': {
                    'id': platform.id,
                    'name': platform.name,
                    'has_icon': bool(platform.icon),
                    'icon_class': platform.icon_class or 'fa fa-share-alt',
                    'color': platform.brand_color or '#71639e',
                },
                'caption': generated.caption or '',
                'link_url': generated.link_url or '',
                'media': [{
                    'id': media.id,
                    'is_video': media.media_type == 'video',
                    'has_thumbnail': bool(media.avatar_128),
                } for media in generated.media_ids.sorted(lambda m: (m.sequence, m.id))],
                'accounts': wiz._panel_accounts(),
                'errors': Post._content_errors(generated) or Post._video_errors(generated),
                'best_time': wiz._panel_best_time(),
            }

    def _panel_accounts(self):
        """Accounts of the platform, in the order the posts are scheduled (see ``action_confirm``).
        ``blocked`` tells why an account cannot be selected."""
        self.ensure_one()
        generated = self.generated_id
        post_of = {post.account_id.id: post for post in generated.post_ids.filtered(
            lambda p: p.state not in ('cancelled', 'failed'))}
        reasons = {
            'scheduled': self.env._('Already scheduled'),
            'published': self.env._('Already published'),
        }
        accounts = self.env['medsos.account'].search([
            ('platform_id', '=', generated.platform_id.id),
            ('state', 'in', ('connected', 'error')),
            ('company_id', '=', generated.company_id.id),
        ]).sorted('name')
        result = []
        for account in accounts:
            blocked = False
            if account.id in post_of:
                blocked = reasons.get(post_of[account.id].state) or self.env._('Already has a post')
            elif account.state != 'connected':
                blocked = self.env._('Needs to be reconnected')
            result.append({
                'id': account.id,
                'name': account.name,
                'has_avatar': bool(account.avatar),
                'stamp': int(account.write_date.timestamp()),
                'followers': account.followers_display if account.followers_count else False,
                'blocked': blocked,
                'warning': account.token_note or False,
            })
        return result

    def _panel_best_time(self):
        """Weekday (0 = Monday) and hour with the best average engagement on this platform, in the
        user's time zone; False when there are too few posts to tell."""
        self.ensure_one()
        platform = self.generated_id.platform_id
        if platform.code in NO_DERIVED_METRIC_PLATFORMS:
            return False
        posts = self.env['medsos.post'].search_read([
            ('platform_id', '=', platform.id),
            ('company_id', '=', self.generated_id.company_id.id),
            ('state', '=', 'published'),
            ('published_date', '>=', fields.Datetime.now() - timedelta(days=BEST_TIME_DAYS)),
        ], POST_FIELDS)
        if len(posts) < BEST_TIME_MIN_POSTS:
            return False
        cells = [cell for cell in self.env['medsos.dashboard']._best_time(posts)['cells']
                 if cell[3] >= BEST_TIME_MIN_PER_HOUR and cell[2] > 0]
        if not cells:
            return False
        hour, weekday = max(cells, key=lambda cell: cell[2])[:2]
        return {'weekday': weekday, 'hour': hour}

    @api.depends('account_ids', 'platform_code')
    def _compute_tiktok_info(self):
        """Ask TikTok what each selected creator may post (Direct Post guidelines).
        Several accounts: only the viewer options allowed for all of them are offered."""
        order = [code for code, _label in TIKTOK_PRIVACY]
        for wiz in self:
            nicknames, errors, options = [], [], None
            disabled = {'comment': False, 'duet': False, 'stitch': False}
            accounts = wiz.account_ids._origin if wiz.platform_code == 'tiktok' else []
            for account in accounts:
                try:
                    info = account._get_connector().creator_info()
                except MedsosApiError as e:
                    errors.append(f'{account.name}: {e}')
                    continue
                nicknames.append(info['nickname'] or account.name)
                allowed = set(info['privacy_options'])
                options = allowed if options is None else options & allowed
                for key in disabled:
                    disabled[key] = disabled[key] or info[f'{key}_disabled']
            wiz.tiktok_creator_nickname = ', '.join(nicknames)
            wiz.tiktok_privacy_options = ','.join(o for o in order if o in (options or ()))
            wiz.tiktok_comment_disabled = disabled['comment']
            wiz.tiktok_duet_disabled = disabled['duet']
            wiz.tiktok_stitch_disabled = disabled['stitch']
            wiz.tiktok_info_error = '\n'.join(errors)

    @api.depends('tiktok_privacy_options', 'generated_id.media_ids.media_type')
    def _compute_tiktok_hints(self):
        labels = dict(self._fields['tiktok_privacy_level']._description_selection(self.env))
        for wiz in self:
            options = [o for o in (wiz.tiktok_privacy_options or '').split(',') if o]
            wiz.tiktok_privacy_hint = ', '.join(labels.get(o, o) for o in options)
            wiz.tiktok_is_video = any(m.media_type == 'video' for m in wiz.generated_id.media_ids)

    @api.onchange('tiktok_disclose_content')
    def _onchange_tiktok_disclose_content(self):
        if not self.tiktok_disclose_content:
            self.tiktok_brand_organic = self.tiktok_brand_content = False

    @api.depends('generated_id')
    def _compute_account_ids(self):
        for wiz in self:
            used = wiz.generated_id.post_ids.filtered(
                lambda p: p.state not in ('cancelled', 'failed')).account_id
            wiz.account_ids = self.env['medsos.account'].search([
                ('platform_id', '=', wiz.generated_id.platform_id.id),
                ('state', '=', 'connected'),
                ('company_id', '=', wiz.generated_id.company_id.id),
                ('id', 'not in', used.ids),
            ])

    def action_confirm(self):
        self.ensure_one()
        generated = self.generated_id
        if not self.account_ids:
            raise UserError(self.env._('Select at least one account.'))
        wrong = self.account_ids.filtered(lambda a: a.platform_id != generated.platform_id)
        if wrong:
            raise UserError(self.env._('%(platform)s content can only be published to %(platform)s accounts.',
                                       platform=generated.platform_id.name))
        used = generated.post_ids.filtered(
            lambda p: p.state not in ('cancelled', 'failed')).account_id & self.account_ids
        if used:
            raise UserError(self.env._(
                'This content already has a post (draft, scheduled or published) for: %s. '
                'Cancel that post first, or generate a new variant to post it again.',
                ', '.join(used.mapped('name'))))
        if self.mode == 'schedule' and not self.scheduled_date:
            raise UserError(self.env._('Set the schedule date first.'))
        if self.platform_code == 'tiktok' and not self.tiktok_privacy_level:
            raise UserError(self.env._('Choose who can view the post on TikTok.'))
        tiktok_vals = {f: self[f] for f in TIKTOK_CHOICES} if self.platform_code == 'tiktok' else {}

        posts = self.env['medsos.post']
        for index, account in enumerate(self.account_ids.sorted('name')):
            posts |= self.env['medsos.post'].create({
                **tiktok_vals,
                'generated_id': generated.id,
                'content_id': generated.content_id.id,
                'account_id': account.id,
                'post_type': generated.post_type,
                'caption': generated.caption,
                'link_url': generated.link_url,
                'media_ids': [fields.Command.set(generated.media_ids.ids)],
                'scheduled_date': (self.scheduled_date + timedelta(minutes=(self.interval_minutes or 0) * index))
                if self.mode == 'schedule' else False,
            })

        if self.mode == 'now':
            posts.action_publish_now()
        else:
            for post in posts:
                try:
                    with self.env.cr.savepoint():
                        post.action_schedule()
                except UserError as e:
                    post.message_post(body=self.env._('Not scheduled: %s', e))
        message, notif_type = self._result_message(posts)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': self.env._('Schedule / Publish'),
                'message': message,
                'type': notif_type,
                'sticky': notif_type != 'success',
                'next': {
                    'type': 'ir.actions.act_window',
                    'name': self.env._('Posts'),
                    'res_model': 'medsos.post',
                    'view_mode': 'list,kanban,calendar,form',
                    'views': [(False, 'list'), (False, 'kanban'), (False, 'calendar'), (False, 'form')],
                    'domain': [('id', 'in', posts.ids)],
                },
            },
        }

    def _result_message(self, posts):
        """Toast text and type that tell what really happened to the posts."""
        if self.mode == 'schedule':
            scheduled = len(posts.filtered(lambda p: p.state == 'scheduled'))
            if scheduled == len(posts):
                return self.env._('%s post(s) scheduled.', scheduled), 'success'
            return self.env._('%(ok)s of %(total)s post(s) scheduled, the others need attention.',
                              ok=scheduled, total=len(posts)), 'warning'
        published = len(posts.filtered(lambda p: p.state == 'published'))
        failed = len(posts.filtered(lambda p: p.state == 'failed'))
        if published == len(posts):
            return self.env._('%s post(s) published.', published), 'success'
        if failed:
            return self.env._('%(ok)s post(s) published, %(failed)s failed. Open the failed post to see why.',
                              ok=published, failed=failed), 'danger'
        return self.env._('%s post(s) published, the rest is still being processed by the platform.',
                          published), 'info'
