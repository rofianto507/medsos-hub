import base64
import hashlib
import hmac
import json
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
    """Public pages the platforms ask for in their app reviews: home page, privacy policy, terms and
    data deletion."""

    LEGAL_CSS = """
:root{--brand:#5b4a8a;--bg:#f5f4f8;--text:#262432;--muted:#6b687a}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);line-height:1.7;
font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
header{background:var(--brand);color:#fff}
header .bar{max-width:820px;margin:0 auto;padding:1rem 1.25rem;display:flex;flex-wrap:wrap;
gap:.5rem 1.5rem;align-items:center;justify-content:space-between}
header .brand{display:flex;align-items:center;gap:.65rem;font-weight:700;font-size:1.15rem;letter-spacing:.2px;
color:#fff;text-decoration:none}
header .brand img{width:38px;height:38px;background:#fff;border-radius:9px;padding:3px}
nav{display:flex;flex-wrap:wrap;row-gap:.25rem}
nav a{color:#fff;text-decoration:none;white-space:nowrap;opacity:.8;margin-left:1.1rem;padding:.25rem 0;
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

    HOME_CSS = """
.wrap{max-width:1040px;margin:0 auto;padding:0 1.25rem}
header .bar{max-width:1040px}footer{max-width:1040px;text-align:center}
.hero{background:linear-gradient(135deg,#5b4a8a 0%,#7a62b8 60%,#9a82d6 100%);color:#fff;
text-align:center;padding:3.5rem 0 4rem}
.hero .logo{width:92px;height:92px;background:#fff;border-radius:22px;padding:10px;
box-shadow:0 10px 30px rgba(0,0,0,.2)}
.hero h1{color:#fff;font-size:2.7rem;line-height:1.2;margin:1.1rem 0 .4rem}
.hero p{max-width:660px;margin:0 auto;font-size:1.15rem;opacity:.95}
.actions{margin-top:1.7rem;display:flex;gap:.8rem;justify-content:center;flex-wrap:wrap}
.btn{display:inline-block;padding:.7rem 1.4rem;border-radius:999px;text-decoration:none;font-weight:600;
border:2px solid #fff;color:#fff}
.btn.solid{background:#fff;color:var(--brand)}
.chips{display:flex;flex-wrap:wrap;gap:.6rem;justify-content:center;list-style:none;padding:0;
margin:-1.4rem auto 0}
.chips li{background:#fff;border-radius:999px;padding:.45rem 1rem;font-weight:600;font-size:.95rem;
box-shadow:0 4px 14px rgba(38,36,50,.12);margin:0}
.chips li::before{content:"";display:inline-block;width:.65rem;height:.65rem;border-radius:50%;
margin-right:.5rem;background:var(--dot)}
section{margin:3.25rem 0}
section>h2,.panel h2{text-align:center;font-size:1.65rem;color:var(--brand);margin:0 0 .4rem}
.lead{text-align:center;color:var(--muted);max-width:640px;margin:0 auto 1.6rem}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:1rem}
.card{background:#fff;border-radius:14px;padding:1.4rem;box-shadow:0 1px 4px rgba(38,36,50,.09)}
.card h3{margin:0 0 .3rem;font-size:1.08rem}
.card p{margin:0;color:var(--muted)}
.num{display:inline-flex;width:2.2rem;height:2.2rem;border-radius:50%;background:#efebf8;
color:var(--brand);font-weight:700;align-items:center;justify-content:center;margin-bottom:.7rem}
.shot{overflow:hidden;border-radius:14px;border:1px solid #e3e0ec;background:#fff;
box-shadow:0 14px 40px rgba(38,36,50,.14)}
/* the image has a frame and a menu bar around the screen: only the screen is shown */
.shot img{display:block;width:105.87%;max-width:none;margin:-6.13% 0 -3% -2.93%}
.panel{background:#fff;border-radius:16px;padding:2rem 2.25rem;box-shadow:0 1px 4px rgba(38,36,50,.09)}
.panel ul{display:grid;grid-template-columns:1fr 1fr;gap:.7rem 1.5rem;list-style:none;padding:0}
.panel li{background:var(--bg);border-radius:10px;padding:.8rem 1rem;margin:0}
.panel .note{text-align:center;margin-bottom:0}
@media(max-width:800px){.grid{grid-template-columns:1fr}.panel ul{grid-template-columns:1fr}
.hero h1{font-size:2.1rem}.panel{padding:1.4rem 1.1rem}}
"""

    @staticmethod
    def _operator():
        """Who runs this installation, named on the public pages: set in Settings > Medsos, else
        taken from the main company."""
        params = request.env['ir.config_parameter'].sudo()
        company = request.env.ref('base.main_company').sudo()
        return (params.get_param('medsos.operator_name') or company.name,
                params.get_param('medsos.contact_email') or company.email or '')

    def _page(self, title, body, path='', landing=False):
        operator, email = self._operator()
        contact = (f' Contact: <a href="mailto:{escape(email)}">{escape(email)}</a>.' if email else '')
        links = ''.join(
            f'<a href="{url}"{" class=active" if url == path else ""}>{label}</a>'
            for url, label in (('/medsos', 'Home'),
                               ('/medsos/privacy', 'Privacy Policy'),
                               ('/medsos/terms', 'Terms of Service'),
                               ('/medsos/data-deletion', 'Data Deletion')))
        html = (
            '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"/>'
            '<meta name="viewport" content="width=device-width, initial-scale=1"/>'
            f'<title>{escape(title if title == "Medsos Hub" else f"{title} - Medsos Hub")}</title>'
            '<link rel="icon" type="image/png" href="/medsos/static/description/favicon.png"/>'
            '<link rel="apple-touch-icon" href="/medsos/static/description/apple-touch-icon.png"/>'
            f'<style>{self.LEGAL_CSS}{self.HOME_CSS if landing else ""}</style></head>'
            # app reviews (TikTok) ask for the icon of the app at the top of the website, the privacy
            # policy and the terms, the same one as the tab icon
            '<body><header><div class="bar"><a class="brand" href="/medsos">'
            '<img src="/medsos/static/description/icon.png" alt="Medsos Hub logo"/>Medsos Hub</a>'
            f'<nav>{links}</nav></div></header>'
            + (body if landing else f'<main><h1>{escape(title)}</h1>{body}</main>') +
            f'<footer>Operated by {escape(operator)}.{contact} '
            'Last updated: November 2026.</footer></body></html>')
        return request.make_response(html, headers=[('Content-Type', 'text/html; charset=utf-8')])

    # Google asks for a home page that needs no login and does not redirect.
    @http.route('/medsos', type='http', auth='public', methods=['GET'], sitemap=False)
    def home(self, **kwargs):
        return self._page('Medsos Hub', """
<div class="hero"><div class="wrap">
<img class="logo" src="/medsos/static/description/icon.png" alt="Medsos Hub logo"/>
<h1>Medsos Hub</h1>
<p>A social media management app for businesses. Write your content once, adapt it for each platform,
publish it to your own accounts and follow the response, all in one place.</p>
<div class="actions">
<a class="btn solid" href="/web/login">Log in to Medsos Hub</a>
<a class="btn" href="#youtube-data">How we use your YouTube data</a>
</div>
</div></div>
<div class="wrap">
<ul class="chips" aria-label="Supported platforms">
<li style="--dot:#1877f2">Facebook Pages</li><li style="--dot:#e4405f">Instagram</li>
<li style="--dot:#101010">Threads</li><li style="--dot:#101010">X</li>
<li style="--dot:#fe2c55">TikTok</li><li style="--dot:#0a66c2">LinkedIn</li>
<li style="--dot:#ff0000">YouTube</li>
</ul>

<section>
<h2>What you can do</h2>
<p class="lead">From the first draft to the published post. Nothing is published without your action.</p>
<div class="grid">
<div class="card"><h3>One content, many captions</h3>
<p>Prepare text, images and videos once, with optional AI caption suggestions that you review and edit
before publishing.</p></div>
<div class="card"><h3>Publish and schedule</h3>
<p>Publish now or at a chosen time to the accounts you connected, and see every post on a calendar.</p></div>
<div class="card"><h3>Follow the response</h3>
<p>See the statistics and public comments of the posts published through the app, as far as each platform
allows it.</p></div>
</div>
</section>

<section>
<h2>How it works</h2>
<p class="lead">You stay in control of every account and every post.</p>
<div class="grid">
<div class="card"><span class="num">1</span><h3>Connect your accounts</h3>
<p>Sign in on the platform itself and choose what to share. Medsos Hub never sees your password.</p></div>
<div class="card"><span class="num">2</span><h3>Prepare your posts</h3>
<p>Add your media and captions. Each platform's limits are checked before a post is accepted.</p></div>
<div class="card"><span class="num">3</span><h3>Publish and review</h3>
<p>Publish or schedule, then open a post to read how your audience responds.</p></div>
</div>
</section>

<section>
<h2>Your publishing calendar</h2>
<p class="lead">Every scheduled and published post in one view. The screen shows sample data.</p>
<div class="shot"><img src="/medsos/static/description/calendar_screenshot.png" loading="lazy"
alt="Publishing calendar of Medsos Hub with scheduled posts of sample accounts"/></div>
</section>

<section class="panel" id="youtube-data">
<h2>How Medsos Hub uses your YouTube data</h2>
<p class="lead">Medsos Hub uses YouTube API Services. After you connect your channel with your Google
account, it uses that access only to:</p>
<ul>
<li>Show which channel is connected: name, handle, picture, subscriber and video counts.</li>
<li>Upload the videos you prepare and choose to publish.</li>
<li>Show the views, likes and comment counts of those videos.</li>
<li>List the public comments of those videos.</li>
</ul>
<p class="note">It does not edit or delete your videos or comments. You can disconnect the channel at any
time. Read the <a href="/medsos/privacy">Privacy Policy</a>, the
<a href="/medsos/terms">Terms of Service</a> and the <a href="/medsos/data-deletion">Data Deletion</a>
instructions. YouTube features are also subject to the
<a href="https://www.youtube.com/t/terms">YouTube Terms of Service</a> and the
<a href="http://www.google.com/policies/privacy">Google Privacy Policy</a>.</p>
</section>
</div>
""", path='/medsos', landing=True)

    @http.route('/medsos/privacy', type='http', auth='public', methods=['GET'], sitemap=False)
    def privacy(self, **kwargs):
        return self._page('Privacy Policy', """
<p>Medsos Hub, operated by __OPERATOR__, helps businesses write, schedule and publish social media
content and read how it performs. This page explains which data the app uses.</p>
<h2>Data we receive from Facebook</h2>
<ul>
<li>The Pages you choose to connect: ID, name, profile picture, category and follower count.</li>
<li>A Page access token, used only to publish posts and read statistics on those Pages.</li>
<li>For posts published through the app: reach, views, clicks, reactions and public comments
(author name, text and date), used to show analytics and a sentiment summary.</li>
</ul>
<p>We do not receive your Facebook password, your personal timeline, friends list or private messages.</p>
<h2>Data we receive from TikTok</h2>
<p>When you connect a TikTok account with "Continue with TikTok" (TikTok Login Kit), you choose which
permissions Medsos Hub gets. With them the app receives:</p>
<ul>
<li>Basic profile (<code>user.info.basic</code>, <code>user.info.profile</code>): open ID, display name,
username, avatar and profile link, used to show which account is connected.</li>
<li>Account statistics (<code>user.info.stats</code>): follower, following, like and video counts,
used in the analytics of the account.</li>
<li>Posting (<code>video.publish</code>): the right to publish the videos and photos you prepare in the
app to your TikTok account, with the privacy level, interaction settings and content disclosure you
choose for each post. Nothing is posted without your action.</li>
<li>An access token and a refresh token, used only for the actions above and renewed automatically.</li>
</ul>
<p>We do not receive your TikTok password, your private messages, or videos of other users.</p>
<p>You can stop this access at any time: delete or archive the account in Medsos Hub (its
tokens are then removed), or revoke the permission in the TikTok app under Settings and privacy,
Security &amp; permissions, Apps and services permissions. To have the stored data deleted, follow the
<a href="/medsos/data-deletion">Data Deletion</a> instructions. TikTok features are also subject to the
<a href="https://www.tiktok.com/legal/page/global/terms-of-service/en">TikTok Terms of Service</a> and the
<a href="https://www.tiktok.com/legal/page/global/privacy-policy/en">TikTok Privacy Policy</a>.</p>
<h2>Data we receive from Instagram</h2>
<p>When you connect a Facebook Page with "Continue with Facebook", the Instagram professional (Business or
Creator) account linked to that Page can be connected too. You choose the Page and the permissions
Medsos Hub gets. With them the app receives:</p>
<ul>
<li>Basic profile (<code>instagram_basic</code>): account ID, username, name, profile picture and
public counts (followers, following, posts), used to show which account is connected. Also the like and
comment counts of the posts published through the app, used in the analytics.</li>
<li>Posting (<code>instagram_content_publish</code>): the right to publish the photos, videos,
carousels, reels and stories you prepare in the app to your Instagram account. Nothing is posted without
your action.</li>
<li>Comments (<code>instagram_manage_comments</code>): the app only reads the public comments of
the posts it published (username, text and date), for the comment summary. It does not post, hide or
delete comments.</li>
<li>The access token of the linked Page, used only for the actions above.</li>
</ul>
<p>We do not receive your Instagram password or your direct messages, and we do not read posts of other
accounts.</p>
<h2>Data we receive from Threads</h2>
<p>When you connect a Threads profile with "Continue with Threads", you choose which permissions
Medsos Hub gets. With them the app receives:</p>
<ul>
<li>Basic profile (<code>threads_basic</code>): Threads user ID, username, name and profile picture,
used to show which profile is connected.</li>
<li>Posting (<code>threads_content_publish</code>): the right to publish the posts you prepare in the
app to your Threads profile. Nothing is posted without your action.</li>
<li>Insights (<code>threads_manage_insights</code>): views, likes, replies, reposts, quotes and shares of
the posts published through the app, and your follower count, used in the analytics.</li>
<li>Replies (<code>threads_read_replies</code>): the public replies to those posts (username, text and
date), used to show a summary of the public response.</li>
<li>An access token, used only for the actions above and renewed automatically.</li>
</ul>
<p>We do not receive your Threads or Instagram password, your private messages, or posts of other
profiles beyond the replies to your own posts.</p>
<h2>Data we receive from X</h2>
<p>When you connect an X account with "Continue with X" (OAuth 2.0), you authorize Medsos Hub with these
scopes:</p>
<ul>
<li>Profile (<code>users.read</code>): user ID, name, username, profile picture and public counts
(followers, following, posts), used to show which account is connected.</li>
<li>Posting (<code>tweet.write</code>, <code>media.write</code>): the right to publish the posts and
images you prepare in the app to your X account. Nothing is posted without your action.</li>
<li>Post metrics (<code>tweet.read</code>): impressions, likes, replies, reposts, quotes, bookmarks and
clicks of the posts published through the app, used in the analytics.</li>
<li>An access token and a refresh token (<code>offline.access</code>), used only for the actions above
and renewed automatically.</li>
</ul>
<p>We do not receive your X password, your direct messages, or posts of other accounts.</p>
<h2>Data we receive from LinkedIn</h2>
<p>When you connect a LinkedIn profile with "Continue with LinkedIn" (Sign In with LinkedIn using OpenID
Connect), you choose which permissions Medsos Hub gets. With them the app receives:</p>
<ul>
<li>Basic profile (<code>openid</code>, <code>profile</code>): member ID, name and profile picture, used to
show which profile is connected.</li>
<li>Posting (<code>w_member_social</code>): the right to publish the posts, images and videos you prepare in
the app on your LinkedIn profile. Nothing is posted without your action.</li>
<li>An access token, used only for the actions above. It expires after 60 days and you connect the
profile again to renew it.</li>
</ul>
<p>We do not receive your LinkedIn password, your email address, your connections or your messages, and
we do not read your feed.</p>
<h2>Data we receive from YouTube (Google)</h2>
<p>Medsos Hub uses <strong>YouTube API Services</strong>. By connecting a YouTube channel you also agree
to the <a href="https://www.youtube.com/t/terms">YouTube Terms of Service</a>, and Google handles your
data as described in the <a href="http://www.google.com/policies/privacy">Google Privacy Policy</a>.</p>
<p>When you connect a YouTube channel with "Continue with YouTube" (Google sign-in), Medsos Hub asks
for one permission, <code>youtube.force-ssl</code>. It is the only permission that lets an app read
comments, and it also covers the upload and the statistics. Google describes it as being able to see,
edit and permanently delete your videos, ratings, comments and captions. Medsos Hub does not edit or
delete anything: it uses the permission only for the following.</p>
<ul>
<li>Channel information: channel ID, name, handle, profile picture and public counts (subscribers,
videos), used to show which channel is connected.</li>
<li>Uploading the videos you prepare in the app to your channel. Nothing is uploaded without your
action.</li>
<li>Video statistics: views, likes and comment counts of the videos published through the app, shown on
each post as YouTube reports them. The app does not compute other metrics from them and does not
combine them with data of other sources.</li>
<li>Comments: the app only reads the public comments of the videos it published and lists them on the
post. YouTube comments are not analysed, scored or sent to an AI service. The app does not post, edit,
moderate or delete comments.</li>
<li>An access token and a refresh token, used only for the actions above and renewed automatically.</li>
</ul>
<p>We do not receive your Google password or your email address, and we do not read your Gmail, Drive or
private videos. The use and transfer to any other app of information received from Google APIs by Medsos
Hub adheres to the
<a href="https://developers.google.com/terms/api-services-user-data-policy">Google API Services User Data
Policy</a>, including the Limited Use requirements.</p>
<p><strong>Storage and deletion of YouTube data.</strong> The data is stored on the server of the Medsos
Hub operator. When you disconnect the channel in Medsos Hub (the <strong>Disconnect</strong> button on
the account, or archiving or deleting it), the app
revokes its access at Google right away and deletes the tokens, the channel picture and counts, the video
statistics and the comments. The posts you wrote stay, including their link to the
video, and so does the channel name and ID on the disconnected account; ask us to delete those too and we do
it within 7 calendar days. You can also revoke the access on the
<a href="https://security.google.com/settings/security/permissions">Google security settings page</a>;
data that can no longer be refreshed is deleted within 30 days, and so are comments that were not
refreshed for 30 days. Medsos Hub shows no advertising and uses no third-party tracking: the web
application only uses the cookies it needs to work, such as the login session cookie. Questions and complaints: use the contact
address at the bottom of this page.</p>
<h2>How the data is used</h2>
<ul>
<li>To publish and schedule the posts you create.</li>
<li>To show performance statistics and a summary of public comments to the Page owner.</li>
<li>Comment text may be sent to an AI service to summarise sentiment (not for YouTube). It is not used to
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
""".replace('__OPERATOR__', str(escape(self._operator()[0]))), path="/medsos/privacy")

    @http.route('/medsos/terms', type='http', auth='public', methods=['GET'], sitemap=False)
    def terms(self, **kwargs):
        return self._page('Terms of Service', """
<p>By using Medsos Hub you agree to these terms.</p>
<h2>Use of the service</h2>
<ul>
<li>You may connect only Pages and accounts that you own or are authorised to manage.</li>
<li>You are responsible for the content you publish and must follow the terms of Facebook,
Instagram, Threads, X, LinkedIn, YouTube and TikTok and applicable law.</li>
<li>AI-generated captions are suggestions: review them before publishing.</li>
</ul>
<h2>YouTube</h2>
<p>Medsos Hub uses YouTube API Services to upload videos to your channel and to read their statistics
and comments. By using these features you agree to be bound by the
<a href="https://www.youtube.com/t/terms">YouTube Terms of Service</a>. See also the
<a href="http://www.google.com/policies/privacy">Google Privacy Policy</a> and our
<a href="/medsos/privacy">Privacy Policy</a>.</p>
<h2>Availability</h2>
<p>The service is provided as is. Features depend on the platforms' APIs, which can change or
limit access without notice.</p>
<h2>Termination</h2>
<p>You may stop using the service and disconnect your accounts at any time. We may suspend
access that breaks these terms or the rules of a connected platform.</p>
""", path="/medsos/terms")

    @http.route(['/medsos/data-deletion', '/medsos/datadeletion', '/medsos/deletion'],
                type='http', auth='public', methods=['GET'], sitemap=False)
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
<h2>TikTok accounts</h2>
<ol>
<li>In Medsos Hub, open <strong>Medsos &gt; Accounts</strong>, open the TikTok account and delete (or
archive) it. Its access and refresh tokens are removed.</li>
<li>In the TikTok app, go to <strong>Settings and privacy &gt; Security &amp; permissions &gt; Apps and
services permissions</strong>, select <strong>Medsos Hub</strong> and remove access. The tokens stop
working immediately.</li>
<li>Or email us as described above and we delete your TikTok data within 30 days.</li>
</ol>
<h2>Instagram accounts</h2>
<ol>
<li>In Medsos Hub, open <strong>Medsos &gt; Accounts</strong>, open the Instagram account and delete (or
archive) it. Its access token is removed.</li>
<li>On Facebook or in the Meta Business Suite, remove <strong>Medsos Hub</strong> from your connected apps
(<strong>Settings &gt; Business integrations</strong>). The access is revoked and Medsos Hub removes the
token it holds.</li>
<li>Or email us as described above and we delete your Instagram data within 30 days.</li>
</ol>
<h2>Threads profiles</h2>
<ol>
<li>In Medsos Hub, open <strong>Medsos &gt; Accounts</strong>, open the Threads profile and delete (or
archive) it. Its access token is removed.</li>
<li>In Threads, go to <strong>Settings &gt; Account &gt; Website permissions</strong>, select
<strong>Medsos Hub</strong> and remove it. The access is revoked immediately and Medsos Hub removes
the token it holds.</li>
<li>Or email us as described above and we delete your Threads data within 30 days.</li>
</ol>
<h2>X accounts</h2>
<ol>
<li>In Medsos Hub, open <strong>Medsos &gt; Accounts</strong>, open the X account and delete (or archive)
it. Its access and refresh tokens are removed.</li>
<li>On X, go to <strong>Settings and privacy &gt; Security and account access &gt; Apps and
sessions &gt; Connected apps</strong>, select <strong>Medsos Hub</strong> and revoke access. The tokens
stop working immediately.</li>
<li>Or email us as described above and we delete your X data within 30 days.</li>
</ol>
<h2>LinkedIn profiles</h2>
<ol>
<li>In Medsos Hub, open <strong>Medsos &gt; Accounts</strong>, open the LinkedIn profile and delete (or
archive) it. Its access token is removed.</li>
<li>On LinkedIn, go to <strong>Settings &amp; Privacy &gt; Data privacy &gt; Permitted services</strong>,
select <strong>Medsos Hub</strong> and remove it. The token stops working immediately.</li>
<li>Or email us as described above and we delete your LinkedIn data within 30 days.</li>
</ol>
<h2>YouTube channels</h2>
<ol>
<li>In Medsos Hub, open <strong>Medsos &gt; Accounts</strong>, open the YouTube channel and click
<strong>Disconnect</strong> (a Medsos manager can also archive or delete the account). The access is revoked at Google, and the tokens, channel picture and counts, video
statistics and comments are deleted right away.</li>
<li>Or open the <a href="https://security.google.com/settings/security/permissions">Google security
settings page</a>, select <strong>Medsos Hub</strong> and remove access. The tokens stop working
immediately, and the stored YouTube data is deleted within 30 days.</li>
<li>Or email us as described above and we delete your YouTube data within 7 calendar days.</li>
</ol>
""", path="/medsos/data-deletion")

    # ── Data deletion callback (Meta calls it when a user removes the app) ──
    @staticmethod
    def _b64decode(value):
        return base64.urlsafe_b64decode(value + '=' * (-len(value) % 4))

    def _parse_signed_request(self, signed_request, secret):
        """Return the payload of a Meta signed_request, or None when the signature is wrong."""
        try:
            sig_b64, payload_b64 = signed_request.split('.', 1)
            expected = hmac.new(secret.encode(), payload_b64.encode(), hashlib.sha256).digest()
            if not hmac.compare_digest(self._b64decode(sig_b64), expected):
                return None
            return json.loads(self._b64decode(payload_b64))
        except (ValueError, TypeError, AttributeError):
            return None

    @http.route('/medsos/deletion/callback', type='http', auth='public', methods=['POST'],
                csrf=False, sitemap=False)
    def deletion_callback(self, signed_request=None, **kwargs):
        env = request.env(su=True)
        platform = env['medsos.platform'].search([('code', '=', 'facebook')], limit=1)
        payload = (self._parse_signed_request(signed_request, platform.app_secret)
                   if signed_request and platform.app_secret else None)
        if not payload or not payload.get('user_id'):
            return request.make_json_response({'error': 'invalid signed_request'}, status=400)
        user_id = str(payload['user_id'])
        # the Instagram accounts connected next to a Page belong to the same Meta app and user
        platforms = platform | env['medsos.platform'].search([('code', '=', 'instagram')], limit=1)
        accounts = env['medsos.account'].with_context(active_test=False).search([
            ('platform_id', 'in', platforms.ids), ('fb_user_id', '=', user_id)])
        # the Page tokens are the personal data we hold: remove them and stop using the accounts
        accounts.write({'access_token': False, 'refresh_token': False, 'token_expiry': False,
                        'state': 'disabled', 'active': False})
        deletion = env['medsos.deletion.request'].create({
            'platform_user_id': user_id, 'account_count': len(accounts)})
        _logger.info('Medsos: data deletion request %s, %s account(s) disconnected',
                     deletion.code, len(accounts))
        base_url = env['ir.config_parameter'].get_param('web.base.url', '').rstrip('/')
        return request.make_json_response({
            'url': f'{base_url}/medsos/deletion/status?code={deletion.code}',
            'confirmation_code': deletion.code})

    # ── Threads: uninstall and data deletion callbacks (Threads use case settings) ──
    def _threads_disconnect(self, signed_request):
        """Check the signed_request with the Threads App secret, then remove the tokens of the
        Threads profile it names. Returns (env, user_id, accounts), or None when it is invalid."""
        env = request.env(su=True)
        platform = env['medsos.platform'].search([('code', '=', 'threads')], limit=1)
        secret = (platform.app_secret or '').strip()
        payload = self._parse_signed_request(signed_request, secret) if signed_request and secret else None
        if not payload or not payload.get('user_id'):
            return None
        user_id = str(payload['user_id'])
        accounts = env['medsos.account'].with_context(active_test=False).search([
            ('platform_id', '=', platform.id), ('external_id', '=', user_id)])
        accounts.write({'access_token': False, 'refresh_token': False, 'token_expiry': False,
                        'state': 'disabled', 'active': False})
        return env, user_id, accounts

    @http.route('/medsos/threads/uninstall', type='http', auth='public', methods=['POST'],
                csrf=False, sitemap=False)
    def threads_uninstall(self, signed_request=None, **kwargs):
        result = self._threads_disconnect(signed_request)
        if not result:
            return request.make_json_response({'error': 'invalid signed_request'}, status=400)
        _logger.info('Medsos: Threads app removed by a user, %s account(s) disconnected', len(result[2]))
        return request.make_json_response({'success': True})

    @http.route('/medsos/threads/deletion', type='http', auth='public', methods=['POST'],
                csrf=False, sitemap=False)
    def threads_deletion(self, signed_request=None, **kwargs):
        result = self._threads_disconnect(signed_request)
        if not result:
            return request.make_json_response({'error': 'invalid signed_request'}, status=400)
        env, user_id, accounts = result
        deletion = env['medsos.deletion.request'].create({
            'platform_user_id': user_id, 'account_count': len(accounts)})
        _logger.info('Medsos: Threads data deletion request %s, %s account(s) disconnected',
                     deletion.code, len(accounts))
        base_url = env['ir.config_parameter'].get_param('web.base.url', '').rstrip('/')
        return request.make_json_response({
            'url': f'{base_url}/medsos/deletion/status?code={deletion.code}',
            'confirmation_code': deletion.code})

    @http.route('/medsos/deletion/status', type='http', auth='public', methods=['GET'],
                sitemap=False)
    def deletion_status(self, code=None, **kwargs):
        deletion = request.env['medsos.deletion.request'].sudo().search(
            [('code', '=', code or '')], limit=1)
        if not deletion:
            body = '<p>No data deletion request was found for this code.</p>'
        else:
            body = (f'<p>Your request <strong>{escape(deletion.code)}</strong> was received on '
                    f'{escape(str(deletion.request_date))} (UTC).</p>'
                    f'<p>{deletion.account_count} connected account(s) were disconnected and their '
                    'access tokens deleted. Statistics and comments already stored can be removed on '
                    'request, see <a href="/medsos/data-deletion">Data Deletion</a>.</p>')
        return self._page('Data Deletion Status', body)
