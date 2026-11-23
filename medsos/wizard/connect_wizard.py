import secrets

from odoo import api, fields, models
from odoo.exceptions import UserError

from ..services.base import MedsosApiError
from ..services.linkedin import LinkedInOAuth
from ..services.meta import FacebookOAuth, ThreadsOAuth
from ..services.tiktok import TikTokOAuth
from ..services.x import XOAuth
from ..services.youtube import YouTubeOAuth

# Platforms that can be connected with the login flow (others: paste a token on the account).
OAUTH_CLASSES = {'facebook': FacebookOAuth, 'threads': ThreadsOAuth, 'tiktok': TikTokOAuth, 'x': XOAuth,
                 'linkedin': LinkedInOAuth, 'youtube': YouTubeOAuth}
OAUTH_PLATFORMS = tuple(OAUTH_CLASSES)


class MedsosConnectWizard(models.TransientModel):
    """Connect business accounts by logging in to the platform (OAuth).

    1. "Continue with Facebook" opens the Facebook login dialog.
    2. Facebook calls back /medsos/oauth/<platform>/callback (controllers/main.py), which reads
       the Pages of the user and comes back to this wizard.
    3. The user ticks the Pages to add: an account is created (or updated) for each of them.
    """
    _name = 'medsos.connect.wizard'
    _description = 'Connect Social Media Accounts'

    platform_id = fields.Many2one(
        'medsos.platform', required=True, default=lambda self: self._default_platform())
    platform_code = fields.Selection(related='platform_id.code')
    company_id = fields.Many2one(
        'res.company', string='Company (Partner)', required=True,
        default=lambda self: self.env.company,
        domain=lambda self: [('id', 'in', self.env.user.company_ids.ids)],
        help='The new accounts belong to this company: only its users see them.')
    oauth_supported = fields.Boolean(compute='_compute_oauth_supported')
    has_instagram = fields.Boolean(compute='_compute_has_instagram')
    step = fields.Selection([('start', 'Start'), ('select', 'Select')], default='start')
    oauth_state = fields.Char(copy=False, groups='medsos.group_medsos_manager')
    # PKCE secret of the login in progress (X): sent again when the code is exchanged
    oauth_code_verifier = fields.Char(copy=False, groups='medsos.group_medsos_manager')
    error_message = fields.Text(readonly=True)
    notice_message = fields.Text(readonly=True)
    fb_user_id = fields.Char(copy=False, groups='medsos.group_medsos_manager')
    line_ids = fields.One2many('medsos.connect.wizard.line', 'wizard_id', string='Pages')
    selected_count = fields.Integer(compute='_compute_selected_count')

    @api.model
    def _default_platform(self):
        return self.env['medsos.platform'].search([('code', 'in', OAUTH_PLATFORMS)], limit=1)

    @api.depends('platform_code')
    def _compute_oauth_supported(self):
        for wizard in self:
            wizard.oauth_supported = wizard.platform_code in OAUTH_PLATFORMS

    @api.depends('line_ids.platform_code')
    def _compute_has_instagram(self):
        """True when an Instagram account was found next to the Pages."""
        for wizard in self:
            wizard.has_instagram = any(line.platform_code == 'instagram' for line in wizard.line_ids)

    @api.depends('platform_id')
    def _compute_display_name(self):
        for wizard in self:
            if wizard.platform_code == 'facebook':
                wizard.display_name = self.env._('Connect %s Pages', wizard.platform_id.name)
            else:
                wizard.display_name = self.env._('Connect %s Account', wizard.platform_id.name or '')

    @api.depends('line_ids.selected')
    def _compute_selected_count(self):
        for wizard in self:
            wizard.selected_count = len(wizard.line_ids.filtered('selected'))

    def _oauth(self):
        self.ensure_one()
        return OAUTH_CLASSES[self.platform_code](self.platform_id)

    def _check_company_allowed(self):
        """Medsos users (partners) may connect their own Pages, but only into a company of theirs:
        accounts are written with sudo below."""
        self.ensure_one()
        if self.company_id not in self.env.user.company_ids:
            raise UserError(self.env._('You cannot add accounts to the company %s.', self.company_id.name))

    def action_add_manually(self):
        """Platforms without a login flow yet: open a new account to paste the token in."""
        self.ensure_one()
        if not self.env.user.has_group('medsos.group_medsos_manager'):
            raise UserError(self.env._('Only a Medsos manager can add an account manually.'))
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('New Account'),
            'res_model': 'medsos.account',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'current',
            'context': {'default_platform_id': self.platform_id.id,
                        'default_company_id': self.company_id.id},
        }

    def action_start_with_facebook(self):
        """Instagram has no login of its own: its accounts come with their Facebook Page, so the
        Facebook login is started instead."""
        self.ensure_one()
        facebook = self.env['medsos.platform'].search([('code', '=', 'facebook')], limit=1)
        if not facebook:
            raise UserError(self.env._('The Facebook platform is not available.'))
        self.platform_id = facebook
        return self.action_start()

    def action_start(self):
        """Open the login dialog of the platform in the same tab."""
        self.ensure_one()
        if not self.oauth_supported:
            raise UserError(self.env._('Logging in is not available yet for %s: add the account manually.',
                                       self.platform_id.name))
        self._check_company_allowed()
        state = secrets.token_urlsafe(32)
        oauth = self._oauth()
        vals = {'oauth_state': state, 'error_message': False, 'oauth_code_verifier': False}
        extra = {}
        if getattr(oauth, 'uses_pkce', False):
            vals['oauth_code_verifier'] = extra['code_verifier'] = oauth.new_code_verifier()
        self.sudo().write(vals)
        try:
            url = oauth.authorize_url(state, self.platform_id._oauth_redirect_uri(), **extra)
        except MedsosApiError as e:
            raise UserError(str(e)) from e
        return {'type': 'ir.actions.act_url', 'url': url, 'target': 'self'}

    def _oauth_finish(self, code):
        """Called by the callback controller with the code given by the platform."""
        self.ensure_one()
        if self.platform_code == 'tiktok':
            return self._oauth_finish_tiktok(code)
        if self.platform_code == 'threads':
            return self._oauth_finish_threads(code)
        if self.platform_code == 'x':
            return self._oauth_finish_x(code)
        if self.platform_code == 'linkedin':
            return self._oauth_finish_linkedin(code)
        if self.platform_code == 'youtube':
            return self._oauth_finish_youtube(code)
        oauth = self._oauth()
        user_token = oauth.user_token(code, self.platform_id._oauth_redirect_uri())
        pages = oauth.pages(user_token)
        try:
            fb_user_id = oauth.user_id(user_token)
        except MedsosApiError:
            fb_user_id = False
        if not pages:
            raise MedsosApiError(
                'No Page was found. In the login dialog, select at least one Page and allow every '
                'permission, then try again.')
        instagram = self.env['medsos.platform'].sudo().search([('code', '=', 'instagram')], limit=1)
        entries = []  # (platform, values): a Page, then the Instagram account linked to it
        for page in pages:
            linked = page.pop('instagram', None)
            entries.append((self.platform_id, page))
            if linked and instagram:
                entries.append((instagram, dict(
                    linked, category=self.env._('Instagram account'), access_token=page['access_token'],
                    tasks=page['tasks'], parent_external_id=page['external_id'])))
        self._set_lines(entries)
        self.sudo().fb_user_id = fb_user_id
        if oauth.instagram_refused:
            self.sudo().notice_message = self.env._(
                'Instagram accounts could not be read, so only the Pages are listed. The Instagram permissions '
                'may not be approved yet for the Meta app, or were not allowed in the login dialog.')

    def _oauth_finish_tiktok(self, code):
        """TikTok gives access to one account: the one the user logged in with."""
        oauth = self._oauth()
        redirect_uri = self.platform_id._oauth_redirect_uri()
        tokens = oauth.user_token(code, redirect_uri)
        profile = oauth.profile(tokens['access_token'])
        self._set_lines([(self.platform_id, dict(
            tokens, external_id=profile['external_id'],
            name=profile['display_name'] or profile['external_id'],
            category=profile['username'] and f"@{profile['username']}",
            picture_url=profile['avatar_url']))])

    def _oauth_finish_threads(self, code):
        """Threads gives access to one profile: the one the user logged in with."""
        oauth = self._oauth()
        tokens = oauth.user_token(code, self.platform_id._oauth_redirect_uri())
        profile = oauth.profile(tokens['access_token'])
        username = profile.get('username')
        self._set_lines([(self.platform_id, dict(
            tokens, external_id=profile['id'],
            name=profile.get('name') or username or profile['id'],
            category=username and f'@{username}',
            picture_url=profile.get('threads_profile_picture_url')))])

    def _oauth_finish_x(self, code):
        """X gives access to one account: the one the user logged in with (PKCE login)."""
        oauth = self._oauth()
        verifier = self.sudo().oauth_code_verifier
        self.sudo().oauth_code_verifier = False  # a verifier can be used only once
        if not verifier:
            raise MedsosApiError('This X login has expired. Click "Continue with X" again.')
        tokens = oauth.user_token(code, self.platform_id._oauth_redirect_uri(), code_verifier=verifier)
        profile = oauth.profile(tokens['access_token'])
        username = profile.get('username')
        self._set_lines([(self.platform_id, dict(
            tokens, external_id=profile['external_id'],
            name=profile.get('name') or username or profile['external_id'],
            category=username and f'@{username}',
            picture_url=profile.get('avatar_url')))])

    def _oauth_finish_linkedin(self, code):
        """LinkedIn gives access to one member profile: the one the user logged in with."""
        oauth = self._oauth()
        tokens = oauth.user_token(code, self.platform_id._oauth_redirect_uri())
        profile = oauth.profile(tokens['access_token'])
        self._set_lines([(self.platform_id, dict(
            tokens, external_id=profile['sub'],
            name=profile.get('name') or profile['sub'],
            category=self.env._('Personal profile'),
            picture_url=profile.get('picture')))])

    def _oauth_finish_youtube(self, code):
        """Google gives access to one channel: the one chosen on the consent screen."""
        oauth = self._oauth()
        tokens = oauth.user_token(code, self.platform_id._oauth_redirect_uri())
        channel = oauth.profile(tokens['access_token'])
        self._set_lines([(self.platform_id, dict(
            tokens, external_id=channel['external_id'], name=channel['name'],
            category=channel['username'] if str(channel['username']).startswith('@')
            else self.env._('YouTube channel'),
            picture_url=channel['avatar_url']))])

    def _set_lines(self, entries):
        """Store the accounts found, as (platform, values) pairs, for the user to pick."""
        Account = self.env['medsos.account'].sudo().with_context(active_test=False)
        lines = []
        for platform, values in entries:
            account = Account.search([('platform_id', '=', platform.id),
                                      ('external_id', '=', values['external_id'])], limit=1)
            if not account:
                connected = False
            elif account.company_id == self.company_id:
                connected = account.name
            else:  # no company name: the user may not be allowed to know the other partner
                connected = self.env._('Connected in another company')
            lines.append(fields.Command.create(dict(
                values, platform_id=platform.id, account_id=account.id, connected_info=connected,
                selected=True)))
        # sudo: the tokens are stored on the lines, fields reserved to managers
        self.sudo().line_ids.unlink()
        self.sudo().write({'line_ids': lines, 'step': 'select', 'error_message': False,
                            'notice_message': False})

    def action_add(self):
        self.ensure_one()
        lines = self.line_ids.filtered('selected')
        if not lines:
            raise UserError(self.env._('Select at least one Page.'))
        self._check_company_allowed()
        elsewhere = lines.sudo().filtered(
            lambda l: l.account_id and l.account_id.company_id != self.company_id)
        if elsewhere:
            raise UserError(self.env._(
                'These Pages are already connected in another company: %(pages)s. Switch them off, '
                'or ask your Medsos manager.', pages=', '.join(elsewhere.mapped('name'))))
        # sudo: Medsos users (partners) only read accounts; the company was checked above
        Account = self.env['medsos.account'].sudo().with_context(active_test=False)
        accounts = Account
        for line in lines.sudo():
            vals = {'access_token': line.access_token, 'refresh_token': line.refresh_token,
                    'token_expiry': line.token_expiry, 'refresh_token_expiry': line.refresh_token_expiry,
                    'active': True, 'state': 'draft', 'last_error': False}
            if self.platform_code == 'facebook':
                vals['fb_user_id'] = self.sudo().fb_user_id
            account = line.account_id
            if account:
                account.write(vals)
            else:
                account = Account.create(dict(
                    vals, name=line.name, platform_id=line.platform_id.id,
                    account_type='page' if line.platform_code == 'facebook' else 'business',
                    external_id=line.external_id, parent_external_id=line.parent_external_id,
                    company_id=self.company_id.id))
            accounts |= account
        failed = []
        for account in accounts:
            try:
                account._apply_profile(account._get_connector().fetch_profile())
            except MedsosApiError as e:
                account.write({'state': 'error', 'last_error': str(e)})
                failed.append(account.name)
        self.line_ids.unlink()  # the Page tokens are now stored on the accounts only
        if failed:
            message = self.env._('%(ok)s account(s) connected, %(failed)s with an error: %(names)s.',
                                 ok=len(accounts) - len(failed), failed=len(failed),
                                 names=', '.join(failed))
        else:
            message = self.env._('%s account(s) connected.', len(accounts))
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': self.env._('Connect Accounts'),
                'message': message,
                'type': 'warning' if failed else 'success',
                'next': self._accounts_action(),
            },
        }

    def _accounts_action(self):
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Accounts'),
            'res_model': 'medsos.account',
            'view_mode': 'kanban,list,form',
            'views': [(False, 'kanban'), (False, 'list'), (False, 'form')],
            'target': 'main',
        }

    def action_back_to_accounts(self):
        self.line_ids.unlink()
        return self._accounts_action()

    def action_restart(self):
        self.ensure_one()
        self.line_ids.unlink()
        self.write({'step': 'start', 'error_message': False})
        return self.action_start()


class MedsosConnectWizardLine(models.TransientModel):
    _name = 'medsos.connect.wizard.line'
    _description = 'Page Found While Connecting'
    _order = 'name'

    wizard_id = fields.Many2one('medsos.connect.wizard', required=True, ondelete='cascade')
    selected = fields.Boolean('Add', default=True)
    platform_id = fields.Many2one('medsos.platform', required=True, readonly=True)
    platform_code = fields.Selection(related='platform_id.code')
    external_id = fields.Char('Account ID', readonly=True)
    parent_external_id = fields.Char('Page ID', readonly=True,
                                     help='The Facebook Page linked to an Instagram account.')
    name = fields.Char('Name', readonly=True)
    category = fields.Char(readonly=True)
    tasks = fields.Char('Your Access', readonly=True)
    picture_url = fields.Char(readonly=True)
    access_token = fields.Char(readonly=True, groups='medsos.group_medsos_manager')
    refresh_token = fields.Char(readonly=True, groups='medsos.group_medsos_manager')
    token_expiry = fields.Datetime(readonly=True)
    refresh_token_expiry = fields.Datetime(readonly=True)
    account_id = fields.Many2one('medsos.account', readonly=True)
    # shown instead of account_id: the account may belong to a company the user cannot read
    connected_info = fields.Char('Already Connected As', readonly=True)
