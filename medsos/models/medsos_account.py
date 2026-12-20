import base64
import logging
from datetime import timedelta

import requests

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from ..services import get_connector
from ..services.base import MedsosApiError

_logger = logging.getLogger(__name__)

# The platform cannot renew the token (no refresh token for most apps): connect the account again.
MANUAL_RENEWAL_PLATFORMS = ('linkedin',)
# Their connectors renew the short-lived access token (YouTube: 1 hour, X: 2 hours, TikTok: 24 hours)
# with the refresh token whenever it is used: its expiry is nothing to warn about.
AUTO_RENEWED_PLATFORMS = ('youtube', 'x', 'tiktok')
# YouTube API Services Developer Policies: API data that cannot be refreshed is kept 30 days at most.
YOUTUBE_RETENTION_DAYS = 30


class MedsosAccount(models.Model):
    _name = 'medsos.account'
    _description = 'Social Media Business Account'
    _inherit = ['medsos.youtube.sums', 'mail.thread', 'mail.activity.mixin']
    _order = 'platform_id, name'
    _youtube_summed_fields = ('followers_count', 'following_count', 'media_count')

    name = fields.Char(required=True, tracking=True)
    platform_id = fields.Many2one('medsos.platform', required=True, ondelete='restrict',
                                  tracking=True)
    platform_code = fields.Selection(related='platform_id.code', store=True)
    account_type = fields.Selection([
        ('page', 'Facebook Page'),
        ('business', 'Business Account'),
        ('creator', 'Creator Account'),
        ('personal', 'Personal Account'),
    ], default='business', required=True)
    external_id = fields.Char(
        'Platform Account ID', copy=False, tracking=True,
        help='Facebook Page ID, Instagram Business Account ID, Threads User ID, '
             'X User ID or TikTok Open ID.')
    parent_external_id = fields.Char(
        'Parent ID', help='e.g. the Facebook Page ID linked to an Instagram Business account.')
    username = fields.Char()
    profile_url = fields.Char('Profile URL')
    avatar = fields.Image(max_width=256, max_height=256)
    color = fields.Integer('Color Index')
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', required=True,
                                 default=lambda self: self.env.company)

    # ── Credentials (restricted to managers, read with sudo by connectors) ──
    access_token = fields.Char(copy=False, groups='medsos.group_medsos_manager')
    refresh_token = fields.Char(copy=False, groups='medsos.group_medsos_manager')
    token_expiry = fields.Datetime('Token Expiry', copy=False)
    refresh_token_expiry = fields.Datetime(
        'Refresh Token Expiry', copy=False,
        help='Short-lived access tokens (TikTok: 24 hours) are renewed automatically until this date.')
    token_status = fields.Selection([
        ('none', 'No Token'),
        ('valid', 'Valid'),
        ('expiring', 'Expiring Soon'),
        ('expired', 'Expired'),
    ], compute='_compute_token_status')
    token_note = fields.Char(compute='_compute_token_status',
                             help='Short warning shown on the card when the token needs attention.')
    platform_icon_class = fields.Char(related='platform_id.icon_class')
    platform_brand_color = fields.Char(related='platform_id.brand_color')
    platform_has_icon = fields.Boolean(compute='_compute_platform_has_icon')
    followers_display = fields.Char(compute='_compute_followers_display')

    state = fields.Selection([
        ('draft', 'Not Connected'),
        ('connected', 'Connected'),
        ('error', 'Error'),
        ('disabled', 'Disabled'),
    ], default='draft', required=True, tracking=True, copy=False)
    last_error = fields.Text(copy=False)
    last_sync = fields.Datetime('Last Sync', copy=False)

    # ── Profile statistics ────────────────────────────────────────────
    followers_count = fields.Integer('Platform Followers', copy=False)
    following_count = fields.Integer('Following', copy=False)
    media_count = fields.Integer('Total Posts on Platform', copy=False)
    fb_user_id = fields.Char('Platform User ID', copy=False, groups='medsos.group_medsos_manager',
                             help='ID of the person who connected this account (used for data deletion requests).')
    platform_last_post_date = fields.Datetime('Last Post on Platform', copy=False)

    post_ids = fields.One2many('medsos.post', 'account_id', string='Posts')
    post_count = fields.Integer(compute='_compute_post_stats')
    published_count = fields.Integer(compute='_compute_post_stats')
    scheduled_count = fields.Integer(compute='_compute_post_stats')
    last_post_date = fields.Datetime(compute='_compute_post_stats')
    total_reach = fields.Integer(compute='_compute_post_stats')
    total_engagement = fields.Integer(compute='_compute_post_stats')
    avg_engagement_rate = fields.Float('Avg. Engagement Rate (%)', digits=(16, 2),
                                       compute='_compute_post_stats')

    _external_uniq = models.Constraint(
        'UNIQUE(platform_id, external_id)',
        'This platform account is already registered.')

    @api.depends('platform_code', 'access_token', 'refresh_token', 'token_expiry', 'refresh_token_expiry')
    def _compute_token_status(self):
        now = fields.Datetime.now()
        # sudo: the tokens are reserved to managers, only their presence is used
        has_token = {rec.id: bool(rec.access_token) for rec in self.sudo()}
        renews_itself = {rec.id: rec.platform_code in AUTO_RENEWED_PLATFORMS and bool(rec.refresh_token)
                         for rec in self.sudo()}
        for rec in self:
            rec.token_note = False
            # a short-lived token is renewed automatically: the refresh token decides, and without an
            # expiry date of its own (Google in production, X) there is nothing to warn about. A
            # renewal that fails puts the account in "Error".
            expiry = rec.refresh_token_expiry or (not renews_itself.get(rec.id) and rec.token_expiry)
            if not has_token.get(rec.id):
                rec.token_status = 'none'
                rec.token_note = self.env._('No token')
            elif not expiry:
                rec.token_status = 'valid'
            elif expiry < now:
                rec.token_status = 'expired'
                rec.token_note = self.env._('Token expired')
            elif expiry < now + timedelta(days=7):
                rec.token_status = 'expiring'
                days = max(1, (expiry - now).days)
                rec.token_note = self.env._('Token expires in %s day(s)', days)
            else:
                rec.token_status = 'valid'

    @api.depends('platform_id.icon')
    def _compute_platform_has_icon(self):
        for rec in self:
            rec.platform_has_icon = bool(rec.platform_id.icon)

    @api.depends('followers_count')
    def _compute_followers_display(self):
        for rec in self:
            count = rec.followers_count
            if count >= 1_000_000:
                text = f'{count / 1_000_000:.1f}M'
            elif count >= 1000:
                text = f'{count / 1000:.1f}K'
            else:
                text = str(count)
            rec.followers_display = text.replace('.0', '')

    @api.depends('post_ids.state', 'post_ids.reach', 'post_ids.engagement',
                 'post_ids.published_date', 'platform_last_post_date')
    def _compute_post_stats(self):
        for rec in self:
            published = rec.post_ids.filtered(lambda p: p.state == 'published')
            rec.post_count = len(rec.post_ids)
            rec.published_count = len(published)
            rec.scheduled_count = len(rec.post_ids.filtered(lambda p: p.state == 'scheduled'))
            # the platform date also covers posts made outside Odoo
            dates = published.mapped('published_date') + ([rec.platform_last_post_date]
                                                          if rec.platform_last_post_date else [])
            rec.last_post_date = max(dates) if dates else False
            rec.total_reach = sum(published.mapped('reach'))
            rec.total_engagement = sum(published.mapped('engagement'))
            rates = [r for r in published.mapped('engagement_rate') if r]
            rec.avg_engagement_rate = sum(rates) / len(rates) if rates else 0.0

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        """The web client offers "Archive" whenever the field "active" is not read-only, also to
        users who may only read accounts. They disconnect with the button instead."""
        res = super().fields_get(allfields, attributes)
        if 'readonly' in res.get('active', {}) and not self.has_access('write'):
            res['active']['readonly'] = True
        return res

    # ── Plan of the customer ──────────────────────────────────────────
    def _in_use(self):
        """The accounts that count for the plan: (account, company) pairs."""
        return {(a.id, a.company_id.id) for a in self if a.active and a.state != 'disabled'}

    def _check_plan(self, added):
        companies = self.env['res.company'].browse({company_id for _account_id, company_id in added})
        for company in companies:
            self.env['medsos.subscription']._of(company)._check_accounts()

    @api.model_create_multi
    def create(self, vals_list):
        accounts = super().create(vals_list)
        accounts._check_plan(accounts._in_use())
        return accounts

    # ── Disconnecting ─────────────────────────────────────────────────
    def write(self, vals):
        if not {'active', 'state', 'company_id'} & vals.keys():
            return super().write(vals)
        before = self._in_use()
        result = self._write_disconnecting(vals)
        self._check_plan(self._in_use() - before)
        return result

    def _write_disconnecting(self, vals):
        if 'active' in vals and not vals['active']:
            archived = self.filtered('active')
            if archived:
                # the caller must be allowed to archive before anything is removed
                archived.check_access('write')
                archived._disconnect()
        return super().write(vals)

    def unlink(self):
        # an account with posts cannot be deleted: do not revoke its access before that error
        youtube = self.filtered(lambda a: a.platform_code == 'youtube' and not a.post_ids)
        if youtube:
            youtube.check_access('unlink')
            youtube._disconnect()
        return super().unlink()

    def action_disconnect(self):
        """The "Disconnect" button. Medsos users (partners) connect their own accounts, so they can
        also disconnect them, although they only read accounts: reading is checked here, with the
        company rule, and the change itself is made with sudo."""
        if not self.env.user.has_group('medsos.group_medsos_user'):
            raise AccessError(self.env._('Only Medsos users can disconnect an account.'))
        self.check_access('read')
        self._disconnect()
        return self._notify(
            self.env._('Disconnected'),
            self.env._('The access tokens were removed. Use "Connect Account" to connect again.'))

    def _disconnect(self):
        """Remove the access to the accounts. The caller checks the access rights first.
        YouTube: the access is also revoked at Google right away and the data received from the
        YouTube API is deleted."""
        for account in self.sudo():
            vals = {'access_token': False, 'refresh_token': False, 'token_expiry': False,
                    'refresh_token_expiry': False, 'state': 'disabled', 'last_error': False}
            if account.platform_code == 'youtube':
                if account.access_token or account.refresh_token:
                    try:
                        account._get_connector().revoke_token()
                    except MedsosApiError as e:
                        # already revoked or Google unreachable: the local copy is deleted anyway
                        _logger.warning('Medsos: could not revoke the YouTube access of %s: %s',
                                        account.name, e)
                account._delete_youtube_data()
                vals.update({'avatar': False, 'followers_count': 0, 'following_count': 0,
                             'media_count': 0, 'platform_last_post_date': False})
            account.write(vals)

    def _delete_youtube_data(self):
        """Statistics, comments and the summary made from them. The posts stay: their text and
        video are the user's own."""
        posts = self.env['medsos.post'].sudo().with_context(active_test=False).search(
            [('account_id', 'in', self.ids)])
        posts.comment_ids.unlink()
        posts.insight_ids.unlink()
        posts.write({'response_summary': False, 'comments_analyzed_date': False,
                     'comments_fetched_date': False})

    # ── Connector helpers ─────────────────────────────────────────────
    def _get_connector(self):
        self.ensure_one()
        return get_connector(self)

    def _notify(self, title, message, notif_type='success'):
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': title,
                'message': message,
                'type': notif_type,
                'sticky': False,
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    def _apply_profile(self, profile):
        vals = {
            'state': 'connected',
            'last_error': False,
            'last_sync': fields.Datetime.now(),
        }
        for key in ('username', 'profile_url', 'followers_count', 'following_count',
                    'media_count', 'external_id', 'platform_last_post_date'):
            src = 'last_post_date' if key == 'platform_last_post_date' else key
            if profile.get(src) not in (None, ''):
                vals[key] = profile[src]
        if profile.get('avatar_url'):
            try:
                resp = requests.get(profile['avatar_url'], timeout=15)
                if resp.ok:
                    vals['avatar'] = base64.b64encode(resp.content)
            except requests.RequestException as e:
                _logger.info('Medsos: cannot download avatar for %s: %s', self.name, e)
        self.write(vals)
        if profile.get('followers_count') is not None:
            self._record_stat()

    def action_test_connection(self):
        self.ensure_one()
        try:
            profile = self._get_connector().fetch_profile()
        except MedsosApiError as e:
            self.write({'state': 'error', 'last_error': str(e)})
            return self._notify(self.env._('Connection Failed'), str(e), 'danger')
        self._apply_profile(profile)
        return self._notify(self.env._('Connected'),
                            self.env._('Account %s is connected.', self.name))

    def action_refresh_token(self):
        self.ensure_one()
        try:
            self._refresh_token()
        except MedsosApiError as e:
            self.write({'state': 'error', 'last_error': str(e)})
            return self._notify(self.env._('Token Refresh Failed'), str(e), 'danger')
        return self._notify(self.env._('Token Refreshed'),
                            self.env._('A new access token has been stored.'))

    def _refresh_token(self):
        self.ensure_one()
        result = self._get_connector().refresh_token()
        vals = {'access_token': result['access_token']}
        for key in ('refresh_token', 'token_expiry', 'refresh_token_expiry'):
            if result.get(key):
                vals[key] = result[key]
        if result.get('expires_in'):
            vals['token_expiry'] = fields.Datetime.now() + timedelta(seconds=int(result['expires_in']))
        self.sudo().write(vals)

    def action_disable(self):
        self.write({'state': 'disabled'})

    def action_reset(self):
        self.write({'state': 'draft', 'last_error': False})

    def action_view_posts(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Posts'),
            'res_model': 'medsos.post',
            'view_mode': 'list,kanban,calendar,form',
            'domain': [('account_id', '=', self.id)],
            'context': {'default_account_id': self.id},
        }

    # ── Cron ──────────────────────────────────────────────────────────
    @api.model
    def _cron_purge_youtube_data(self):
        """Delete YouTube data that was not refreshed for 30 days: channels whose authorization
        could not be renewed (for example revoked on the Google security page), and comments of
        posts that are no longer fetched."""
        limit_date = fields.Datetime.now() - timedelta(days=YOUTUBE_RETENTION_DAYS)
        lost = self.sudo().search([
            ('platform_code', '=', 'youtube'),
            ('token_expiry', '!=', False),
            ('token_expiry', '<', limit_date),
        ])
        if lost:
            lost._delete_youtube_data()
            lost.write({'access_token': False, 'refresh_token': False, 'token_expiry': False,
                        'refresh_token_expiry': False, 'avatar': False, 'followers_count': 0,
                        'following_count': 0, 'media_count': 0, 'platform_last_post_date': False})
        stale = self.env['medsos.post'].sudo().search([
            ('platform_code', '=', 'youtube'),
            ('comments_fetched_date', '!=', False),
            ('comments_fetched_date', '<', limit_date),
        ])
        if stale:
            stale.comment_ids.unlink()
            stale.write({'response_summary': False, 'comments_analyzed_date': False,
                         'comments_fetched_date': False})

    @api.model
    def _cron_refresh_tokens(self):
        """Refresh tokens that expire within the next 7 days."""
        limit_date = fields.Datetime.now() + timedelta(days=7)
        accounts = self.search([
            ('state', '=', 'connected'),
            ('token_expiry', '!=', False),
            ('token_expiry', '<', limit_date),
        ])
        for account in accounts:
            if account.platform_code in MANUAL_RENEWAL_PLATFORMS and not account.sudo().refresh_token:
                # nothing to renew with: the card warns 7 days before, the account is switched to
                # "Error" only when the token has really expired
                if account.token_expiry < fields.Datetime.now():
                    account.write({'state': 'error', 'last_error': self.env._(
                        'The access token has expired. Connect the account again with "Connect Account".')})
                    self.env.cr.commit()
                continue
            try:
                account._refresh_token()
                self.env.cr.commit()
            except Exception as e:  # noqa: BLE001 - keep cron alive for other accounts
                self.env.cr.rollback()
                account.write({'state': 'error', 'last_error': str(e)})
                self.env.cr.commit()
                _logger.warning('Medsos: token refresh failed for %s: %s', account.name, e)
        # called from here: the cron record is "noupdate", so existing databases keep its code
        self._cron_purge_youtube_data()
