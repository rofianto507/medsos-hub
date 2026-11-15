"""LinkedIn connector: posts on a member profile with the Posts API.

OAuth 2.0 authorization code flow ("Sign In with LinkedIn using OpenID Connect" + "Share on
LinkedIn" products) with the scopes ``openid profile w_member_social``. The member ID (``sub`` of
the userinfo) is the author of the posts: ``urn:li:person:<sub>``.
Access tokens last 60 days; refresh tokens only exist for a few LinkedIn partners, so most accounts
have to be connected again when the token expires.
Posting on a Company Page needs ``w_organization_social`` (Community Management API approval)
and is not supported yet. Reading statistics needs restricted scopes: no insights for now.
Reference: https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/posts-api
"""
import logging
import re
import time
from datetime import timedelta
from urllib.parse import quote, urlencode

import requests

from odoo import fields
from odoo.exceptions import UserError

from .base import BaseConnector, MedsosApiError, MedsosPublishPending

_logger = logging.getLogger(__name__)

AUTHORIZE_URL = 'https://www.linkedin.com/oauth/v2/authorization'
TOKEN_URL = 'https://www.linkedin.com/oauth/v2/accessToken'
DEFAULT_SCOPES = 'openid profile w_member_social'
DEFAULT_API_URL = 'https://api.linkedin.com'
DEFAULT_API_VERSION = '202610'  # "Linkedin-Version" header (YYYYMM); LinkedIn retires old ones

# Characters with a meaning in the "little text format" of the commentary: all of them must be
# escaped with a backslash, otherwise LinkedIn cuts the text (e.g. at the first parenthesis).
RESERVED = set('|{}@[]()<>#\\*_~')
HASHTAG = re.compile(r'#[^\W_]+')


def _escape(text):
    return ''.join('\\' + c if c in RESERVED else c for c in text)


def escape_commentary(text):
    """Text of a post for the ``commentary`` field. ``#word`` stays a hashtag (LinkedIn turns it
    into one by itself), every other reserved character is escaped."""
    parts, position = [], 0
    for match in HASHTAG.finditer(text or ''):
        parts.append(_escape(text[position:match.start()]))
        parts.append(match.group())
        position = match.end()
    parts.append(_escape((text or '')[position:]))
    return ''.join(parts)


class LinkedInOAuth(BaseConnector):
    """"Continue with LinkedIn": authorization code -> access token -> member profile."""
    default_base_url = DEFAULT_API_URL

    def __init__(self, platform):  # pylint: disable=super-init-not-called
        self.platform = platform.sudo()
        self.env = platform.env

    def _app(self):
        client_id = (self.platform.app_id or '').strip()
        secret = (self.platform.app_secret or '').strip()
        if not (client_id and secret):
            raise MedsosApiError('Fill in the Client ID and Client Secret of the platform first '
                                 '(Configuration > Platforms > LinkedIn).')
        return client_id, secret

    def authorize_url(self, state, redirect_uri):
        client_id, _secret = self._app()
        params = {
            'response_type': 'code',
            'client_id': client_id,
            'redirect_uri': redirect_uri,
            'state': state,
            'scope': ' '.join((self.platform.scopes or DEFAULT_SCOPES).replace(',', ' ').split()),
        }
        return f'{AUTHORIZE_URL}?{urlencode(params)}'

    def user_token(self, code, redirect_uri):
        """Exchange the code (valid 30 minutes): returns the account token values."""
        client_id, secret = self._app()
        data = self._request('POST', TOKEN_URL, headers={
            'Content-Type': 'application/x-www-form-urlencoded'}, data={
                'grant_type': 'authorization_code',
                'code': code,
                'redirect_uri': redirect_uri,
                'client_id': client_id,
                'client_secret': secret,
            })
        if not data.get('access_token'):
            raise MedsosApiError(f'LinkedIn did not return an access token: {data}')
        return _token_values(data)

    def profile(self, access_token):
        """Member ID (``sub``), name and picture, from the OpenID Connect userinfo."""
        data = self._request('GET', f'{DEFAULT_API_URL}/v2/userinfo', headers={
            'Authorization': f'Bearer {access_token}'})
        if not data.get('sub'):
            raise MedsosApiError('LinkedIn did not return the member profile. Check that the app has '
                                 'the "Sign In with LinkedIn using OpenID Connect" product.')
        return data


def _token_values(data):
    values = {'access_token': data['access_token']}
    now = fields.Datetime.now()
    if data.get('expires_in'):
        values['token_expiry'] = now + timedelta(seconds=int(data['expires_in']))
    if data.get('refresh_token'):
        values['refresh_token'] = data['refresh_token']
        if data.get('refresh_token_expires_in'):
            values['refresh_token_expiry'] = now + timedelta(seconds=int(data['refresh_token_expires_in']))
    return values


class LinkedInConnector(BaseConnector):
    default_base_url = DEFAULT_API_URL
    default_version = DEFAULT_API_VERSION
    timeout = 120

    @property
    def base_url(self):
        # the version is sent in a header, not in the path
        return (self.platform.api_base_url or self.default_base_url).rstrip('/')

    @property
    def token(self):
        """Refuse an expired token with a clear message (LinkedIn only answers "401")."""
        account = self.account
        if account.token_expiry and account.token_expiry < fields.Datetime.now():
            if account.refresh_token:
                account._refresh_token()
            else:
                raise MedsosApiError('The LinkedIn access token has expired (it lasts 60 days). '
                                     'Connect the account again with "Connect Account".')
        return super().token

    def _headers(self):
        return {
            'Authorization': f'Bearer {self.token}',
            'X-Restli-Protocol-Version': '2.0.0',
            'Linkedin-Version': (self.platform.api_version or self.default_version).strip(),
        }

    def _call(self, method, url, **kwargs):
        """Like ``_request`` but returns the response: the new post ID is in a header."""
        kwargs.setdefault('timeout', self.timeout)
        try:
            response = requests.request(method, url, **kwargs)
        except requests.RequestException as e:
            raise MedsosApiError(f'Network error: {e}') from e
        if response.status_code >= 400:
            try:
                data = response.json()
            except ValueError:
                data = {'raw': response.text}
            _logger.info('Medsos LinkedIn error %s %s -> %s', method, url, response.text[:1000])
            raise MedsosApiError(self._extract_error(data, response))
        return response

    @staticmethod
    def _json(response):
        try:
            return response.json()
        except ValueError:
            return {}

    @property
    def author(self):
        return f'urn:li:person:{self.external_id}'

    # ── Profile & token ───────────────────────────────────────────────
    def fetch_profile(self):
        data = self._json(self._call('GET', f'{self.base_url}/v2/userinfo', headers={
            'Authorization': f'Bearer {self.token}'}))
        if not data.get('sub'):
            raise MedsosApiError('LinkedIn did not return the member profile.')
        return {
            'external_id': data['sub'],
            'username': data.get('name'),
            'avatar_url': data.get('picture'),
        }

    def refresh_token(self):
        """Only LinkedIn partners get a refresh token: the others connect the account again."""
        client_id = (self.platform.app_id or '').strip()
        secret = (self.platform.app_secret or '').strip()
        if not self.account.refresh_token:
            raise MedsosApiError('LinkedIn does not renew this token automatically. '
                                 'Connect the account again with "Connect Account".')
        data = self._request('POST', TOKEN_URL, headers={
            'Content-Type': 'application/x-www-form-urlencoded'}, data={
                'grant_type': 'refresh_token',
                'refresh_token': self.account.refresh_token,
                'client_id': client_id,
                'client_secret': secret,
            })
        if not data.get('access_token'):
            raise MedsosApiError(f'LinkedIn did not return an access token: {data}')
        return _token_values(data)

    # ── Media ─────────────────────────────────────────────────────────
    @staticmethod
    def _binary(media):
        """Bytes of the media: the uploaded file, or the download of its public URL."""
        try:
            return media._get_binary()[0]
        except UserError:
            if not media.external_url:
                raise
        try:
            response = requests.get(media.external_url, timeout=120)
            response.raise_for_status()
        except requests.RequestException as e:
            raise MedsosApiError(f'Cannot download "{media.name}": {e}') from e
        return response.content

    def _initialize(self, kind, body):
        data = self._json(self._call(
            'POST', f'{self.base_url}/rest/{kind}', params={'action': 'initializeUpload'},
            headers=self._headers(), json={'initializeUploadRequest': body}))
        return data.get('value') or {}

    def _status(self, kind, urn):
        data = self._json(self._call(
            'GET', f"{self.base_url}/rest/{kind}/{quote(urn, safe='')}", headers=self._headers()))
        return data.get('status')

    def _upload_image(self, media):
        value = self._initialize('images', {'owner': self.author})
        if not (value.get('uploadUrl') and value.get('image')):
            raise MedsosApiError(f'LinkedIn did not accept the image "{media.name}": {value}')
        self._call('PUT', value['uploadUrl'], headers={'Authorization': f'Bearer {self.token}'},
                   data=self._binary(media))
        urn = value['image']
        if self._poll('images', urn, attempts=10, delay=2) != 'AVAILABLE':
            raise MedsosApiError(f'LinkedIn could not process the image "{media.name}".')
        return urn

    def _poll(self, kind, urn, attempts, delay):
        """Status of an uploaded asset once LinkedIn is done with it ('AVAILABLE' or
        'PROCESSING_FAILED'), None while it is still busy."""
        for attempt in range(attempts):
            status = self._status(kind, urn)
            if status in ('AVAILABLE', 'PROCESSING_FAILED'):
                return status
            if attempt < attempts - 1:
                time.sleep(delay)
        return None

    def _upload_video(self, media):
        raw = self._binary(media)
        value = self._initialize('videos', {
            'owner': self.author, 'fileSizeBytes': len(raw),
            'uploadCaptions': False, 'uploadThumbnail': False})
        urn = value.get('video')
        if not (urn and value.get('uploadInstructions')):
            raise MedsosApiError(f'LinkedIn did not accept the video "{media.name}": {value}')
        etags = []
        for part in value['uploadInstructions']:
            # no Authorization header on the upload URLs of videos
            response = self._call(
                'PUT', part['uploadUrl'], headers={'Content-Type': 'application/octet-stream'},
                data=raw[part['firstByte']:part['lastByte'] + 1])
            etags.append(response.headers.get('ETag') or response.headers.get('etag'))
        self._call('POST', f'{self.base_url}/rest/videos', params={'action': 'finalizeUpload'},
                   headers=self._headers(), json={'finalizeUploadRequest': {
                       'video': urn, 'uploadToken': value.get('uploadToken') or '',
                       'uploadedPartIds': etags}})
        return urn

    def _wait_video(self, urn):
        """Wait a little for the video: it can be processed for minutes (the cron comes back)."""
        status = self._poll('videos', urn, attempts=10, delay=3)
        if status == 'PROCESSING_FAILED':
            raise MedsosApiError('LinkedIn could not process the video. Reset the post to draft '
                                 'and try again, with another file if it fails again.')
        if status != 'AVAILABLE':
            raise MedsosPublishPending('LinkedIn is still processing the video.', container_id=urn)

    # ── Publish ───────────────────────────────────────────────────────
    def _content(self, post):
        """The ``content`` of the post: one video, one image or several images."""
        media = self._media(post)
        videos = media.filtered(lambda m: m.media_type == 'video')
        if videos:
            if len(media) > 1:
                raise MedsosApiError('LinkedIn posts either one video or images, not both.')
            urn = post.external_container_id or self._upload_video(videos)
            self._wait_video(urn)
            return {'media': {'id': urn, **({'altText': videos.alt_text} if videos.alt_text else {})}}
        if not media:
            return None
        images = [(self._upload_image(m), m.alt_text) for m in media]
        entries = [{'id': urn, **({'altText': alt} if alt else {})} for urn, alt in images]
        if len(entries) == 1:
            return {'media': entries[0]}
        return {'multiImage': {'images': entries}}

    def publish(self, post):
        content = self._content(post)
        body = {
            'author': self.author,
            'visibility': 'PUBLIC',
            'distribution': {'feedDistribution': 'MAIN_FEED', 'targetEntities': [],
                             'thirdPartyDistributionChannels': []},
            'lifecycleState': 'PUBLISHED',
            'isReshareDisabledByAuthor': False,
        }
        text = self._caption(post)
        if text:
            body['commentary'] = escape_commentary(text)
        if content:
            body['content'] = content
        response = self._call('POST', f'{self.base_url}/rest/posts', headers=self._headers(), json=body)
        urn = response.headers.get('x-restli-id')
        if not urn:
            raise MedsosApiError(f'Unexpected response: {response.status_code} {response.text[:300]}')
        return {
            'external_id': urn,
            'external_url': f'https://www.linkedin.com/feed/update/{urn}/',
            'raw': {'id': urn, 'request': body},
        }

    def fetch_insights(self, post):
        raise MedsosApiError('LinkedIn gives no statistics to this kind of access yet.')
