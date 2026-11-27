from odoo import api, fields, models

from ..services.prompts import default_prompt

INSTAGRAM_NOTE = ('Business/Creator account linked to a Facebook Page. Connect it with "Continue with '
                  'Facebook": the account appears next to its Page. Account ID = Instagram Business Account ID. '
                  'Media must be reachable through a public HTTPS URL. Images are sent as JPEG (PNG and WebP are '
                  'converted automatically).')
PREVIOUS_INSTAGRAM_NOTES = (
    'Business/Creator account linked to a Facebook Page. Connect it with "Continue with Facebook": the account '
    'appears next to its Page. Account ID = Instagram Business Account ID. Media must be reachable through a '
    'public HTTPS URL. Images: JPEG only.',
)
INSTAGRAM_SCOPES = ('instagram_basic,instagram_content_publish,instagram_manage_insights,'
                    'instagram_manage_comments,pages_show_list,pages_read_engagement')
# values of the versions that tried the Instagram Login and the Unified Login (neither is open to
# new Meta apps without a Page or a business portfolio): they are put back
DISCARDED_INSTAGRAM_SCOPES = ('instagram_basic,instagram_content_publish,instagram_manage_comments,'
                              'instagram_manage_insights')
DISCARDED_INSTAGRAM_NOTES = (
    'Business or Creator account, no Facebook Page needed.',
)
DISCARDED_INSTAGRAM_URLS = {
    'api_base_url': ('https://graph.instagram.com',),
    'auth_url': ('https://www.instagram.com/oauth/authorize',),
    'token_url': ('https://api.instagram.com/oauth/access_token',),
}

PLATFORM_CODES = [
    ('facebook', 'Facebook'),
    ('instagram', 'Instagram'),
    ('threads', 'Threads'),
    ('x', 'X (Twitter)'),
    ('tiktok', 'TikTok'),
    ('linkedin', 'LinkedIn'),
    ('youtube', 'YouTube'),
]

PROVIDER_BY_CODE = {
    'facebook': 'meta',
    'instagram': 'meta',
    'threads': 'meta',
    'linkedin': 'linkedin',
    'x': 'x',
    'tiktok': 'tiktok',
    'youtube': 'google',
}


DEFAULT_ICON = 'fa-share-alt'
DEFAULT_COLOR = '#6c757d'
BRANDING = {
    'facebook': ('fa-facebook', '#1877F2'),
    'instagram': ('fa-instagram', '#E4405F'),
    'threads': ('fa-at', '#101010'),
    'linkedin': ('fa-linkedin', '#0A66C2'),
    'youtube': ('fa-youtube-play', '#FF0000'),
    'x': ('fa-twitter', '#14171A'),
    'tiktok': ('fa-music', '#FE2C55'),
}

OUTDATED_YOUTUBE_NOTE = (
    'An upload costs 1,600 units of the 10,000 units a day (about 6 videos a day). Videos of a project '
    'that Google has not verified can be forced to private.')
YOUTUBE_NOTE_LIMITS = (
    'By default Google allows 100 uploads a day. YouTube can keep a video private depending on the '
    'channel settings. Archiving or deleting the account revokes the access and deletes the YouTube data.')

# Scopes of earlier versions: youtube.force-ssl alone covers them all.
FORMER_YOUTUBE_SCOPES = {f'https://www.googleapis.com/auth/{name}'
                         for name in ('youtube.upload', 'youtube.readonly', 'youtube.force-ssl')}
YOUTUBE_SCOPE = 'https://www.googleapis.com/auth/youtube.force-ssl'


class MedsosPlatform(models.Model):
    _name = 'medsos.platform'
    _description = 'Social Media Platform'
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    code = fields.Selection(PLATFORM_CODES, required=True,
                            help='Technical code used to select the API connector.')
    provider = fields.Selection([
        ('meta', 'Meta Graph API'),
        ('x', 'X API v2'),
        ('tiktok', 'TikTok API'),
        ('linkedin', 'LinkedIn API'),
        ('google', 'YouTube Data API'),
    ], compute='_compute_provider', store=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    color = fields.Integer('Color Index')
    icon = fields.Image(max_width=128, max_height=128)
    icon_class = fields.Char(
        'Icon Class', default=DEFAULT_ICON,
        help='Font Awesome icon shown on account cards without a photo, e.g. fa-youtube-play.')
    brand_color = fields.Char('Brand Color', default=DEFAULT_COLOR, help='Hex color of the platform, e.g. #1877F2.')
    website_url = fields.Char('Website')

    # ── API configuration (developer app) ─────────────────────────────
    api_base_url = fields.Char('API Base URL')
    api_version = fields.Char('API Version',
                              help='e.g. v23.0 for Meta Graph API. Update when the platform '
                                   'deprecates the version.')
    auth_url = fields.Char('OAuth Authorize URL')
    token_url = fields.Char('OAuth Token URL')
    scopes = fields.Char('OAuth Scopes')
    app_id = fields.Char('App ID / Client Key', groups='medsos.group_medsos_manager')
    app_secret = fields.Char('App Secret / Client Secret', groups='medsos.group_medsos_manager')
    redirect_uri = fields.Char(
        'Redirect URI', help='Leave empty to use the callback URL of this Odoo (shown below).')
    oauth_config_id = fields.Char(
        'Login Configuration ID',
        help='Facebook Login for Business: ID of the configuration (token type, permissions) '
             'created in the Meta app. When empty, the OAuth Scopes are requested instead.')
    oauth_callback_url = fields.Char(
        'Callback URL', compute='_compute_oauth_callback_url',
        help='Register this URL as a valid OAuth redirect URI in the developer app.')

    # ── Content specification ─────────────────────────────────────────
    max_caption_length = fields.Integer('Max Caption Length', default=2200)
    max_hashtags = fields.Integer('Max Hashtags', default=30)
    max_media_count = fields.Integer('Max Media per Post', default=10)
    max_video_duration = fields.Integer('Max Video Duration (s)')
    support_text_only = fields.Boolean('Text-only Post', default=True)
    support_image = fields.Boolean('Image', default=True)
    support_video = fields.Boolean('Video', default=True)
    support_carousel = fields.Boolean('Carousel / Multi Media', default=True)
    support_link = fields.Boolean('Clickable Link in Caption', default=True)
    recommended_ratio = fields.Char('Recommended Aspect Ratio')
    ai_prompt = fields.Text(
        'AI Prompt',
        help='Instructions given to the AI that describe the style of this platform. '
             'Leave empty to use the built-in prompt.')
    note = fields.Text('Notes')

    account_ids = fields.One2many('medsos.account', 'platform_id', string='Accounts')
    account_count = fields.Integer(compute='_compute_account_count')

    _code_uniq = models.Constraint('UNIQUE(code)', 'Platform code must be unique.')

    @api.depends('code')
    def _compute_provider(self):
        for rec in self:
            rec.provider = PROVIDER_BY_CODE.get(rec.code)

    @api.depends('redirect_uri', 'code')
    def _compute_oauth_callback_url(self):
        for rec in self:
            rec.oauth_callback_url = rec._oauth_redirect_uri()

    def _oauth_redirect_uri(self):
        self.ensure_one()
        if self.redirect_uri:
            return self.redirect_uri
        base_url = self.env['ir.config_parameter'].sudo().get_param('web.base.url') or ''
        return f"{base_url.rstrip('/')}/medsos/oauth/{self.code}/callback" if self.code else False

    def _compute_account_count(self):
        data = dict(self.env['medsos.account']._read_group(
            [('platform_id', 'in', self.ids)], ['platform_id'], ['__count']))
        for rec in self:
            rec.account_count = data.get(rec, 0)

    @api.model
    def _apply_branding(self):
        """Give the built-in platforms their icon and color (records are noupdate, so a data
        block cannot do it); values the user already changed are kept."""
        for code, (icon, color) in BRANDING.items():
            platform = self.search([('code', '=', code)], limit=1)
            if not platform:
                continue
            vals = {}
            if not platform.icon_class or platform.icon_class == DEFAULT_ICON:
                vals['icon_class'] = icon
            if not platform.brand_color or platform.brand_color == DEFAULT_COLOR:
                vals['brand_color'] = color
            if vals:
                platform.write(vals)

    @api.model
    def _apply_youtube_scope(self):
        """The platform records are "noupdate": replace the former default scopes, but leave a list
        the user extended with other scopes alone."""
        for platform in self.search([('code', '=', 'youtube')]):
            scopes = set((platform.scopes or '').replace(',', ' ').split())
            if scopes and scopes != {YOUTUBE_SCOPE} and scopes <= FORMER_YOUTUBE_SCOPES:
                platform.scopes = YOUTUBE_SCOPE

    @api.model
    def _apply_youtube_note(self):
        """The platform records are "noupdate": replace the outdated quota sentences of the note,
        keeping anything else the user wrote."""
        for platform in self.search([('code', '=', 'youtube')]):
            note = platform.note or ''
            if OUTDATED_YOUTUBE_NOTE in note:
                platform.note = note.replace(OUTDATED_YOUTUBE_NOTE, YOUTUBE_NOTE_LIMITS)

    @api.model
    def _apply_instagram_page_login(self):
        """Put the Instagram platform back to its Facebook Login values (records are noupdate).
        Only the values of the discarded versions are replaced, so credentials and customized
        values are kept."""
        platform = self.search([('code', '=', 'instagram')], limit=1)
        if not platform:
            return
        vals = {}
        facebook = {
            'api_base_url': 'https://graph.facebook.com',
            'auth_url': 'https://www.facebook.com/v26.0/dialog/oauth',
            'token_url': 'https://graph.facebook.com/v26.0/oauth/access_token',
        }
        for name, discarded in DISCARDED_INSTAGRAM_URLS.items():
            if platform[name] in discarded:
                vals[name] = facebook[name]
        scopes = platform.scopes or ''
        if 'instagram_business_' in scopes or scopes == DISCARDED_INSTAGRAM_SCOPES:
            vals['scopes'] = INSTAGRAM_SCOPES
        if (platform.note or '').startswith(DISCARDED_INSTAGRAM_NOTES) or platform.note in PREVIOUS_INSTAGRAM_NOTES:
            vals['note'] = INSTAGRAM_NOTE
        if vals:
            platform.write(vals)

    def _get_ai_prompt(self):
        self.ensure_one()
        return (self.ai_prompt or '').strip() or default_prompt(self.code)

    def action_load_default_prompt(self):
        for rec in self:
            rec.ai_prompt = default_prompt(rec.code)

    def action_view_accounts(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.name,
            'res_model': 'medsos.account',
            'view_mode': 'list,kanban,form',
            'domain': [('platform_id', '=', self.id)],
            'context': {'default_platform_id': self.id},
        }
