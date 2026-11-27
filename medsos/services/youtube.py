"""YouTube connector (YouTube Data API v3): uploads videos and Shorts to a channel.

Google OAuth 2.0 (authorization code flow, ``access_type=offline`` so that Google gives a refresh
token). Scopes: ``youtube.upload`` (post), ``youtube.readonly`` (channel, statistics) and
``youtube.force-ssl`` (reading the comments).
Access tokens last 1 hour and are renewed with the refresh token, which does not change. While the
Google Cloud OAuth app is in "Testing" status, refresh tokens expire after 7 days.
A Short is an ordinary upload: a vertical or square video of at most 3 minutes (``#Shorts`` is added
to the description). Uploads have their own daily quota (by default 100 ``videos.insert`` calls a
day), the other calls share 10,000 units a day. The privacy chosen on the post is a request:
YouTube can still keep a video private, depending on the channel settings.
Developer Policies: when the user disconnects, the token is revoked and the stored YouTube data is
deleted; data that could not be refreshed for 30 days is deleted too (see ``medsos.account``).
Reference: https://developers.google.com/youtube/v3/guides/using_resumable_upload_protocol
"""
import logging
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from odoo import fields

from .base import BaseConnector, MedsosApiError

_logger = logging.getLogger(__name__)

AUTHORIZE_URL = 'https://accounts.google.com/o/oauth2/v2/auth'
TOKEN_URL = 'https://oauth2.googleapis.com/token'
REVOKE_URL = 'https://oauth2.googleapis.com/revoke'
DEFAULT_API_URL = 'https://www.googleapis.com'
DEFAULT_API_VERSION = 'v3'
# youtube.force-ssl is the scope Google asks for reading comments (youtube.readonly is not enough)
DEFAULT_SCOPES = ('https://www.googleapis.com/auth/youtube.upload '
                  'https://www.googleapis.com/auth/youtube.readonly '
                  'https://www.googleapis.com/auth/youtube.force-ssl')
TITLE_LENGTH = 100
DESCRIPTION_BYTES = 5000
CATEGORY_ID = '22'  # "People & Blogs": a category is required, the user can change it in YouTube Studio

# Readable explanation of the errors users meet most (the "reason" of the Google error).
YOUTUBE_ERROR_HINTS = {
    'quotaExceeded': 'The daily quota of the YouTube API is used up (by default Google allows 100 uploads '
                     'a day). Try again tomorrow, or ask Google for more quota.',
    'uploadLimitExceeded': 'This YouTube channel reached its daily upload limit. Try again later.',
    'youtubeSignupRequired': 'This Google account has no YouTube channel yet. Create one on youtube.com.',
    'insufficientPermissions': 'The Google account did not grant every permission needed. '
                               'Connect the account again and allow all of them.',
    'forbidden': 'YouTube refused the request. Connect the account again with "Connect Account".',
    'commentsDisabled': 'Comments are turned off for this video.',
    'videoNotFound': 'The video was not found on YouTube (it may have been deleted).',
    'invalidVideoMetadata': 'YouTube did not accept the title or description of the video.',
    'authError': 'The YouTube access token is invalid or expired. Connect the account again.',
}


def _google_time(value):
    """'2026-11-01T18:22:02Z' -> naive UTC datetime (what Odoo stores)."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return None
    if parsed.tzinfo:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _token_values(data):
    """Account values from a Google token response (code exchange or refresh)."""
    if not data.get('access_token'):
        raise MedsosApiError(f'Google did not return an access token: {data}')
    values = {'access_token': data['access_token']}
    now = fields.Datetime.now()
    if data.get('expires_in'):
        values['token_expiry'] = now + timedelta(seconds=int(data['expires_in']))
    if data.get('refresh_token'):
        values['refresh_token'] = data['refresh_token']
    if data.get('refresh_token_expires_in'):  # only given while the app is in "Testing" status
        values['refresh_token_expiry'] = now + timedelta(seconds=int(data['refresh_token_expires_in']))
    return values


def _channel_values(item):
    snippet = item.get('snippet') or {}
    statistics = item.get('statistics') or {}
    thumbnails = snippet.get('thumbnails') or {}
    avatar = (thumbnails.get('medium') or thumbnails.get('default') or {}).get('url')
    handle = snippet.get('customUrl') or ''
    return {
        'external_id': item.get('id'),
        'username': handle or snippet.get('title'),
        'name': snippet.get('title') or item.get('id'),
        'profile_url': (f'https://www.youtube.com/{handle}' if handle.startswith('@')
                        else f"https://www.youtube.com/channel/{item.get('id')}"),
        'followers_count': None if statistics.get('hiddenSubscriberCount')
        else int(statistics.get('subscriberCount') or 0),
        'media_count': int(statistics.get('videoCount') or 0),
        'avatar_url': avatar,
    }


def _caption_text(text):
    """YouTube refuses ``<`` and ``>`` in titles and descriptions."""
    return (text or '').replace('<', '').replace('>', '')


class YouTubeOAuth(BaseConnector):
    """"Continue with YouTube": authorization code -> tokens -> channel of the Google account."""
    default_base_url = DEFAULT_API_URL
    default_version = DEFAULT_API_VERSION

    def __init__(self, platform):  # pylint: disable=super-init-not-called
        self.platform = platform.sudo()
        self.env = platform.env

    def _app(self):
        client_id = (self.platform.app_id or '').strip()
        secret = (self.platform.app_secret or '').strip()
        if not (client_id and secret):
            raise MedsosApiError('Fill in the Client ID and Client Secret of the platform first '
                                 '(Configuration > Platforms > YouTube).')
        return client_id, secret

    def authorize_url(self, state, redirect_uri):
        client_id, _secret = self._app()
        params = {
            'response_type': 'code',
            'client_id': client_id,
            'redirect_uri': redirect_uri,
            'state': state,
            'scope': ' '.join((self.platform.scopes or DEFAULT_SCOPES).replace(',', ' ').split()),
            'access_type': 'offline',   # give a refresh token
            'prompt': 'consent',        # ... every time (Google gives it only on the first consent)
            'include_granted_scopes': 'true',
        }
        return f'{AUTHORIZE_URL}?{urlencode(params)}'

    def user_token(self, code, redirect_uri):
        client_id, secret = self._app()
        data = self._request('POST', TOKEN_URL, data={
            'grant_type': 'authorization_code',
            'code': code,
            'redirect_uri': redirect_uri,
            'client_id': client_id,
            'client_secret': secret,
        })
        values = _token_values(data)
        if not values.get('refresh_token'):
            raise MedsosApiError(
                'Google did not return a refresh token. Remove the app at '
                'myaccount.google.com/permissions and connect the account again.')
        return values

    def profile(self, access_token):
        """The channel of the Google account (the one chosen on the Google consent screen)."""
        data = self._request('GET', f'{DEFAULT_API_URL}/youtube/{DEFAULT_API_VERSION}/channels', headers={
            'Authorization': f'Bearer {access_token}'}, params={'part': 'snippet,statistics', 'mine': 'true'})
        items = data.get('items') or []
        if not items:
            raise MedsosApiError('This Google account has no YouTube channel. Create a channel on '
                                 'youtube.com first, then connect again.')
        return _channel_values(items[0])


class YouTubeConnector(BaseConnector):
    default_base_url = DEFAULT_API_URL
    default_version = DEFAULT_API_VERSION
    upload_timeout = 900

    @property
    def _root(self):
        return (self.platform.api_base_url or self.default_base_url).rstrip('/')

    @property
    def _version(self):
        return (self.platform.api_version or self.default_version).strip()

    @property
    def base_url(self):
        return f'{self._root}/youtube/{self._version}'

    @property
    def upload_url(self):
        return f'{self._root}/upload/youtube/{self._version}/videos'

    @property
    def token(self):
        """The access token lasts 1 hour: renew it first when it is (almost) expired."""
        account = self.account
        expiry = account.token_expiry
        if (account.refresh_token and expiry
                and expiry < fields.Datetime.now() + timedelta(minutes=5)):
            account._refresh_token()
        return super().token

    def _headers(self):
        return {'Authorization': f'Bearer {self.token}'}

    def _extract_error(self, data, response):
        error = data.get('error') if isinstance(data, dict) else None
        if isinstance(error, dict):
            for item in error.get('errors') or []:
                hint = YOUTUBE_ERROR_HINTS.get(item.get('reason'))
                if hint:
                    return f"{hint} ({item['reason']})"
        return super()._extract_error(data, response)

    def _get(self, path, **params):
        return self._request('GET', f'{self.base_url}/{path}', headers=self._headers(), params=params)

    # ── Profile & token ───────────────────────────────────────────────
    def fetch_profile(self):
        data = self._get('channels', part='snippet,statistics', mine='true')
        items = data.get('items') or []
        if not items:
            raise MedsosApiError('This Google account has no YouTube channel.')
        values = _channel_values(items[0])
        values.pop('name', None)
        return values

    def refresh_token(self):
        client_id = (self.platform.app_id or '').strip()
        secret = (self.platform.app_secret or '').strip()
        if not (client_id and secret and self.account.refresh_token):
            raise MedsosApiError('Client ID, client secret and refresh token are required.')
        try:
            data = self._request('POST', TOKEN_URL, data={
                'grant_type': 'refresh_token',
                'refresh_token': self.account.refresh_token,
                'client_id': client_id,
                'client_secret': secret,
            })
        except MedsosApiError as e:
            if 'invalid_grant' in str(e):
                raise MedsosApiError(
                    'Google refused the refresh token: it was revoked or has expired (it lasts 7 days '
                    'while the Google Cloud app is in "Testing" status). Connect the account again '
                    'with "Connect Account".') from e
            raise
        return _token_values(data)

    def revoke_token(self):
        """Revoke the grant at Google. The refresh token is preferred: revoking it ends the whole
        grant, while the access token may already have expired."""
        token = self.account.refresh_token or self.account.access_token
        if token:
            self._send('POST', REVOKE_URL, data={'token': token})

    # ── Publish ───────────────────────────────────────────────────────
    @staticmethod
    def _title(post):
        """First line of the caption (YouTube needs a title of 100 characters at most)."""
        lines = [line.strip() for line in (post.caption or '').splitlines() if line.strip()]
        first = lines[0] if lines else (post.name or '')
        first = re.sub(r'\s+', ' ', _caption_text(first)).strip()
        return (first[:TITLE_LENGTH - 1].rstrip() + '…') if len(first) > TITLE_LENGTH else first

    def _description(self, post):
        text = _caption_text(self._caption(post))
        if post.post_type != 'video' and '#shorts' not in text.lower():
            text = f'{text}\n\n#Shorts'.strip()
        return text.encode('utf-8')[:DESCRIPTION_BYTES].decode('utf-8', 'ignore')

    def publish(self, post):
        videos = self._media(post).filtered(lambda m: m.media_type == 'video')
        if not videos:
            raise MedsosApiError('YouTube requires a video.')
        title = self._title(post)
        if not title:
            raise MedsosApiError('YouTube requires a title: write a caption first.')
        raw, mimetype = self._binary_with_type(videos[0])
        mimetype = mimetype if (mimetype or '').startswith('video/') else 'video/mp4'
        body = {
            'snippet': {'title': title, 'description': self._description(post), 'categoryId': CATEGORY_ID},
            'status': {'privacyStatus': post.youtube_privacy or 'public',
                       'selfDeclaredMadeForKids': False, 'embeddable': True},
        }
        # 1. the upload session (its URL is in the Location header)
        session = self._send(
            'POST', self.upload_url, params={'uploadType': 'resumable', 'part': 'snippet,status'},
            headers=dict(self._headers(), **{
                'Content-Type': 'application/json; charset=UTF-8',
                'X-Upload-Content-Length': str(len(raw)),
                'X-Upload-Content-Type': mimetype}), json=body)
        location = session.headers.get('Location')
        if not location:
            raise MedsosApiError(f'YouTube did not give an upload URL: {session.status_code} {session.text[:300]}')
        # 2. the file itself, in one request
        data = self._json(self._send(
            'PUT', location, headers=dict(self._headers(), **{'Content-Type': mimetype}),
            data=raw, timeout=self.upload_timeout))
        video_id = data.get('id')
        if not video_id:
            raise MedsosApiError(f'Unexpected response: {str(data)[:300]}')
        is_short = post.post_type != 'video'
        return {
            'external_id': video_id,
            'external_url': (f'https://www.youtube.com/shorts/{video_id}' if is_short
                             else f'https://www.youtube.com/watch?v={video_id}'),
            'raw': {'id': video_id, 'request': body, 'status': data.get('status')},
        }

    # ── Insights & comments ───────────────────────────────────────────
    def fetch_insights(self, post):
        data = self._get('videos', part='statistics', id=post.external_id)
        items = data.get('items') or []
        if not items:
            raise MedsosApiError('Video not found on YouTube (it may still be processing or have been deleted).')
        stats = items[0].get('statistics') or {}
        views = int(stats.get('viewCount') or 0)
        return {  # only what YouTube reports, under its own meaning
            'views': views,
            'likes': int(stats.get('likeCount') or 0),
            'comments': int(stats.get('commentCount') or 0),
            'raw': data,
        }

    @staticmethod
    def _comment_values(item, parent_id=None, reply_count=0, video_id=None):
        snippet = item.get('snippet') or {}
        return {
            'external_id': item['id'],
            'parent_external_id': parent_id,
            'message': snippet.get('textOriginal') or snippet.get('textDisplay') or '',
            'author_name': snippet.get('authorDisplayName'),
            'created_time': _google_time(snippet.get('publishedAt')),
            'like_count': int(snippet.get('likeCount') or 0),
            'reply_count': reply_count,
            'permalink_url': f"https://www.youtube.com/watch?v={video_id}&lc={item['id']}" if video_id else None,
        }

    def _replies(self, parent_id, video_id):
        """All replies of a comment (a thread only holds the first few)."""
        result, token = [], None
        while True:
            params = {'part': 'snippet', 'parentId': parent_id, 'maxResults': 100, 'textFormat': 'plainText'}
            if token:
                params['pageToken'] = token
            data = self._get('comments', **params)
            result.extend(self._comment_values(reply, parent_id=parent_id, video_id=video_id)
                          for reply in data.get('items', []))
            token = data.get('nextPageToken')
            if not token:
                return result

    def fetch_comments(self, post, limit=500):
        video_id = post.external_id
        result, token = [], None
        while len(result) < limit:
            params = {'part': 'snippet,replies', 'videoId': video_id, 'maxResults': 100,
                      'order': 'time', 'textFormat': 'plainText'}
            if token:
                params['pageToken'] = token
            data = self._get('commentThreads', **params)
            for thread in data.get('items', []):
                top = (thread.get('snippet') or {}).get('topLevelComment') or {}
                total = int((thread.get('snippet') or {}).get('totalReplyCount') or 0)
                result.append(self._comment_values(top, reply_count=total, video_id=video_id))
                inline = (thread.get('replies') or {}).get('comments') or []
                if total > len(inline):
                    result.extend(self._replies(top['id'], video_id))
                else:
                    result.extend(self._comment_values(reply, parent_id=top['id'], video_id=video_id)
                                  for reply in inline)
            token = data.get('nextPageToken')
            if not token:
                break
        return result[:limit]
