"""X (Twitter) API v2 connector.

Uses an OAuth 2.0 user-context access token (authorization code flow with PKCE) with the scopes:
``tweet.read tweet.write users.read media.write offline.access``.
Access tokens last 2 hours; ``offline.access`` gives a refresh token, replaced on each refresh.
X bills the API per request (prepaid credits); a post that contains a URL costs more.
Reference: https://docs.x.com/x-api
"""
import base64
import hashlib
import secrets
from datetime import timedelta
from urllib.parse import urlencode

from odoo import fields

from .base import BaseConnector, MedsosApiError

AUTHORIZE_URL = 'https://x.com/i/oauth2/authorize'
TOKEN_URL = 'https://api.x.com/2/oauth2/token'
DEFAULT_SCOPES = 'tweet.read tweet.write users.read media.write offline.access'
PROFILE_FIELDS = 'public_metrics,profile_image_url,username,name'


def _basic_auth(client_id, client_secret):
    return 'Basic ' + base64.b64encode(f'{client_id}:{client_secret}'.encode()).decode()


def _token_headers(client_id, client_secret):
    """Confidential clients (with a secret) authenticate with HTTP Basic, public ones send client_id."""
    headers = {'Content-Type': 'application/x-www-form-urlencoded'}
    if client_secret:
        headers['Authorization'] = _basic_auth(client_id, client_secret)
    return headers


def _profile_values(data):
    metrics = data.get('public_metrics') or {}
    username = data.get('username')
    return {
        'external_id': data.get('id'),
        'username': username,
        'name': data.get('name') or username,
        'profile_url': f'https://x.com/{username}' if username else None,
        'followers_count': metrics.get('followers_count'),
        'following_count': metrics.get('following_count'),
        'media_count': metrics.get('tweet_count'),
        'avatar_url': data.get('profile_image_url'),
    }


class XOAuth(BaseConnector):
    """"Continue with X": OAuth 2.0 authorization code flow with PKCE -> tokens -> profile."""
    default_base_url = 'https://api.x.com'
    default_version = '2'
    uses_pkce = True

    def __init__(self, platform):  # pylint: disable=super-init-not-called
        self.platform = platform.sudo()
        self.env = platform.env

    def _app(self):
        client_id = (self.platform.app_id or '').strip()
        if not client_id:
            raise MedsosApiError('Fill in the OAuth 2.0 Client ID (and Client Secret) of the platform '
                                 'first (Configuration > Platforms > X).')
        return client_id, (self.platform.app_secret or '').strip()

    @staticmethod
    def new_code_verifier():
        return secrets.token_urlsafe(64)[:96]

    @staticmethod
    def code_challenge(verifier):
        digest = hashlib.sha256(verifier.encode('ascii')).digest()
        return base64.urlsafe_b64encode(digest).decode('ascii').rstrip('=')

    def authorize_url(self, state, redirect_uri, code_verifier=None):
        client_id, _secret = self._app()
        if not code_verifier:
            raise MedsosApiError('The X login needs a PKCE code verifier.')
        params = {
            'response_type': 'code',
            'client_id': client_id,
            'redirect_uri': redirect_uri,
            'scope': ' '.join((self.platform.scopes or DEFAULT_SCOPES).replace(',', ' ').split()),
            'state': state,
            'code_challenge': self.code_challenge(code_verifier),
            'code_challenge_method': 'S256',
        }
        return f'{AUTHORIZE_URL}?{urlencode(params)}'

    def user_token(self, code, redirect_uri, code_verifier=None):
        """Exchange the code (valid 30 seconds): returns the account token values."""
        client_id, secret = self._app()
        data = self._request('POST', TOKEN_URL, headers=_token_headers(client_id, secret), data={
            'code': code,
            'grant_type': 'authorization_code',
            'redirect_uri': redirect_uri,
            'code_verifier': code_verifier or '',
            'client_id': client_id,
        })
        if not data.get('access_token'):
            raise MedsosApiError(f'X did not return an access token: {data}')
        values = {'access_token': data['access_token'], 'refresh_token': data.get('refresh_token')}
        if data.get('expires_in'):
            values['token_expiry'] = fields.Datetime.now() + timedelta(seconds=int(data['expires_in']))
        return values

    def profile(self, access_token):
        data = self._request('GET', f'{self.base_url}/users/me', headers={
            'Authorization': f'Bearer {access_token}'}, params={'user.fields': PROFILE_FIELDS})
        user = data.get('data') or {}
        if not user.get('id'):
            raise MedsosApiError('X did not return the account profile.')
        return _profile_values(user)


class XConnector(BaseConnector):
    default_base_url = 'https://api.x.com'
    default_version = '2'

    @property
    def token(self):
        """The access token lasts 2 hours: refresh it first when it is (almost) expired."""
        account = self.account
        expiry = account.token_expiry
        if (account.refresh_token and expiry
                and expiry < fields.Datetime.now() + timedelta(minutes=5)):
            account._refresh_token()
        return super().token

    def _headers(self):
        return {'Authorization': f'Bearer {self.token}'}

    def fetch_profile(self):
        data = self._request('GET', f'{self.base_url}/users/me', headers=self._headers(), params={
            'user.fields': PROFILE_FIELDS,
        }).get('data', {})
        return _profile_values(data)

    def refresh_token(self):
        client_id = (self.platform.app_id or '').strip()
        client_secret = (self.platform.app_secret or '').strip()
        if not client_id:
            raise MedsosApiError('Fill in the Client ID on the platform first.')
        if not self.account.refresh_token:
            raise MedsosApiError('This account has no refresh token (scope offline.access). '
                                 'Connect the account again.')
        data = self._request('POST', TOKEN_URL, headers=_token_headers(client_id, client_secret), data={
            'grant_type': 'refresh_token',
            'refresh_token': self.account.refresh_token,
            'client_id': client_id,
        })
        return {
            'access_token': data['access_token'],
            'refresh_token': data.get('refresh_token'),
            'expires_in': data.get('expires_in'),
        }

    def _upload_image(self, media):
        raw, mimetype = media._get_binary()
        data = self._request(
            'POST', f'{self.base_url}/media/upload', headers=self._headers(),
            files={'media': (media.file_name or 'image', raw, mimetype)},
            data={'media_category': 'tweet_image'},
        )
        media_id = (data.get('data') or {}).get('id') or data.get('media_id_string')
        if not media_id:
            raise MedsosApiError(f'Media upload failed: {data}')
        return media_id

    def publish(self, post):
        media = self._media(post)
        if media.filtered(lambda m: m.media_type == 'video'):
            # Chunked video upload (INIT/APPEND/FINALIZE) is planned for a next version.
            raise MedsosApiError('Video upload to X is not supported yet in this version.')
        payload = {'text': self._caption(post)}
        if media:
            payload['media'] = {'media_ids': [self._upload_image(m) for m in media[:4]]}
        data = self._request('POST', f'{self.base_url}/tweets', headers=self._headers(),
                             json=payload)
        tweet_id = (data.get('data') or {}).get('id')
        if not tweet_id:
            raise MedsosApiError(f'Unexpected response: {data}')
        username = self.account.username or 'i/web'
        return {
            'external_id': tweet_id,
            'external_url': f'https://x.com/{username}/status/{tweet_id}',
            'raw': data,
        }

    def fetch_insights(self, post):
        url = f'{self.base_url}/tweets/{post.external_id}'
        try:  # non-public metrics are only available for the author's own tweets < 30 days
            data = self._request('GET', url, headers=self._headers(), params={
                'tweet.fields': 'public_metrics,non_public_metrics'})
        except MedsosApiError:
            data = self._request('GET', url, headers=self._headers(), params={
                'tweet.fields': 'public_metrics'})
        tweet = data.get('data', {})
        public = tweet.get('public_metrics', {})
        private = tweet.get('non_public_metrics', {})
        return {
            'impressions': public.get('impression_count') or private.get('impression_count', 0),
            'views': public.get('impression_count', 0),
            'likes': public.get('like_count', 0),
            'comments': public.get('reply_count', 0),
            'shares': public.get('retweet_count', 0) + public.get('quote_count', 0),
            'saves': public.get('bookmark_count', 0),
            'clicks': private.get('url_link_clicks', 0) + private.get('user_profile_clicks', 0),
            'raw': data,
        }
