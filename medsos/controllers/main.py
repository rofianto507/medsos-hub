import logging

from markupsafe import escape

from odoo import http
from odoo.exceptions import UserError
from odoo.http import request

from ..services.base import MedsosApiError

_logger = logging.getLogger(__name__)


class MedsosOAuthController(http.Controller):

    @http.route('/medsos/oauth/<string:platform_code>/callback', type='http', auth='user',
                methods=['GET'], sitemap=False)
    def oauth_callback(self, platform_code, state=None, code=None, error=None,
                       error_description=None, **kwargs):
        """Return point of the platform login dialog (see medsos.connect.wizard)."""
        Wizard = request.env['medsos.connect.wizard'].sudo()
        wizard = Wizard.search([
            ('oauth_state', '=', state),
            ('create_uid', '=', request.env.uid),
            ('platform_id.code', '=', platform_code),
        ], limit=1) if state else Wizard
        if not wizard:
            return request.make_response(
                request.env._('This connection request has expired or is not yours. Start again '
                              'from Medsos > Accounts > "Connect Account" button.'),
                headers=[('Content-Type', 'text/plain; charset=utf-8')], status=400)
        wizard = wizard.with_user(request.env.user)  # the code exchange runs as the user
        wizard.sudo().oauth_state = False  # a state can be used only once
        if error or not code:
            wizard.error_message = error_description or error or request.env._(
                'The platform did not return an authorization code.')
        else:
            try:
                wizard._oauth_finish(code)
            except (MedsosApiError, UserError) as e:
                _logger.info('Medsos: OAuth connection failed: %s', e)
                wizard.error_message = str(e)
        action = request.env.ref('medsos.action_medsos_connect_wizard_select')
        return request.redirect(f'/odoo/action-{action.id}/{wizard.id}')


class MedsosLegalController(http.Controller):
    """Public pages that Meta asks for in App Review: privacy policy, terms and data deletion."""

    LEGAL_CSS = """
:root{--brand:#5b4a8a;--bg:#f5f4f8;--text:#262432;--muted:#6b687a}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);line-height:1.7;
font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
header{background:var(--brand);color:#fff}
header .bar{max-width:820px;margin:0 auto;padding:1rem 1.25rem;display:flex;flex-wrap:wrap;
gap:.5rem 1.5rem;align-items:center;justify-content:space-between}
header .brand{font-weight:700;font-size:1.15rem;letter-spacing:.2px}
nav a{color:#fff;text-decoration:none;opacity:.8;margin-left:1.1rem;padding:.25rem 0;
border-bottom:2px solid transparent}
nav a:hover,nav a.active{opacity:1;border-bottom-color:#fff}
main{max-width:820px;margin:1.75rem auto;background:#fff;border-radius:12px;
padding:2rem 2.25rem;box-shadow:0 1px 3px rgba(0,0,0,.08)}
h1{margin:0 0 1rem;font-size:1.9rem;color:var(--brand)}
h2{margin:2rem 0 .5rem;font-size:1.15rem}
a{color:var(--brand)}
li{margin:.25rem 0}
footer{max-width:820px;margin:0 auto 2rem;padding:0 1.25rem;color:var(--muted);font-size:.9rem}
@media(max-width:600px){main{margin:1rem .75rem;padding:1.25rem}nav a{margin:0 1rem 0 0}}
"""

    def _page(self, title, body, path=''):
        params = request.env['ir.config_parameter'].sudo()
        contact = params.get_param('medsos.contact_email') or 'support@selstudio.id'
        links = ''.join(
            f'<a href="{url}"{" class=active" if url == path else ""}>{label}</a>'
            for url, label in (('/medsos/privacy', 'Privacy Policy'),
                               ('/medsos/terms', 'Terms of Service'),
                               ('/medsos/data-deletion', 'Data Deletion')))
        html = (
            '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"/>'
            '<meta name="viewport" content="width=device-width, initial-scale=1"/>'
            f'<title>{escape(title)} - Medsos Hub</title><style>{self.LEGAL_CSS}</style></head>'
            f'<body><header><div class="bar"><span class="brand">Medsos Hub</span>'
            f'<nav>{links}</nav></div></header>'
            f'<main><h1>{escape(title)}</h1>{body}</main>'
            f'<footer>Operated by Sel Studio. Contact: '
            f'<a href="mailto:{escape(contact)}">{escape(contact)}</a>. '
            'Last updated: November 2026.</footer></body></html>')
        return request.make_response(html, headers=[('Content-Type', 'text/html; charset=utf-8')])

    @http.route('/medsos/privacy', type='http', auth='public', methods=['GET'], sitemap=False)
    def privacy(self, **kwargs):
        return self._page('Privacy Policy', """
<p>Medsos Hub, operated by Sel Studio, helps businesses write, schedule and publish social media
content and read how it performs. This page explains which data the app uses.</p>
<h2>Data we receive from Facebook</h2>
<ul>
<li>The Pages you choose to connect: ID, name, profile picture, category and follower count.</li>
<li>A Page access token, used only to publish posts and read statistics on those Pages.</li>
<li>For posts published through the app: reach, views, clicks, reactions and public comments
(author name, text and date), used to show analytics and a sentiment summary.</li>
</ul>
<p>We do not receive your Facebook password, your personal timeline, friends list or private messages.</p>
<h2>How the data is used</h2>
<ul>
<li>To publish and schedule the posts you create.</li>
<li>To show performance statistics and a summary of public comments to the Page owner.</li>
<li>Comment text may be sent to an AI service to summarise sentiment. It is not used to
train AI models or for advertising.</li>
</ul>
<h2>Sharing and storage</h2>
<p>Data is stored on the server of the Medsos Hub operator and is visible only to the users
of the business that connected the Page. We do not sell data and do not share it with third parties,
except the processors needed to run the service (hosting and the AI service above).</p>
<h2>Retention and deletion</h2>
<p>Access tokens and statistics are kept while the account is connected. You can disconnect a
Page or ask us to delete your data at any time, see
<a href="/medsos/data-deletion">Data Deletion</a>.</p>
""", path="/medsos/privacy")

    @http.route('/medsos/terms', type='http', auth='public', methods=['GET'], sitemap=False)
    def terms(self, **kwargs):
        return self._page('Terms of Service', """
<p>By using Medsos Hub you agree to these terms.</p>
<h2>Use of the service</h2>
<ul>
<li>You may connect only Pages and accounts that you own or are authorised to manage.</li>
<li>You are responsible for the content you publish and must follow the terms of Facebook,
Instagram, Threads, X and TikTok and applicable law.</li>
<li>AI-generated captions are suggestions: review them before publishing.</li>
</ul>
<h2>Availability</h2>
<p>The service is provided as is. Features depend on the platforms' APIs, which can change or
limit access without notice.</p>
<h2>Termination</h2>
<p>You may stop using the service and disconnect your accounts at any time. We may suspend
access that breaks these terms or the rules of a connected platform.</p>
""", path="/medsos/terms")

    @http.route('/medsos/data-deletion', type='http', auth='public', methods=['GET'],
                sitemap=False)
    def data_deletion(self, **kwargs):
        return self._page('Data Deletion Instructions', """
<p>You can remove the data Medsos Hub holds about your Facebook Pages in either way:</p>
<h2>1. Delete it yourself</h2>
<ol>
<li>Log in to Medsos Hub and open <strong>Medsos &gt; Accounts</strong>.</li>
<li>Open the Page and delete (or archive) the account. Its access token is removed.</li>
<li>Posts, statistics and comments of that account can be deleted from the Posts and
Public Response menus.</li>
</ol>
<h2>2. Remove the app from Facebook</h2>
<ol>
<li>On Facebook, go to <strong>Settings &amp; privacy &gt; Settings &gt; Business integrations</strong>
(or Apps and websites).</li>
<li>Select <strong>Medsos Hub</strong> and click <strong>Remove</strong>. The access to your Pages
is revoked immediately.</li>
</ol>
<h2>3. Ask us</h2>
<p>Email us from the address linked to your account and we delete your data within 30 days.</p>
""", path="/medsos/data-deletion")
