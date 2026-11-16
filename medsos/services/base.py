"""Base class for social media API connectors.

Every connector receives a ``medsos.account`` record and implements:

* ``fetch_profile()``   -> dict(username, profile_url, followers_count, following_count,
                                media_count, avatar_url, external_id)
* ``refresh_token()``   -> dict(access_token, refresh_token?, expires_in?)
* ``publish(post)``     -> dict(external_id, external_url, raw)
                           or raise ``MedsosPublishPending`` when the platform processes
                           the media asynchronously (the cron will call ``publish`` again).
* ``fetch_insights(post)`` -> dict(impressions, reach, views, likes, comments, shares,
                                   saves, clicks, raw)
"""
import logging
import time

import mimetypes

import requests

from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class MedsosApiError(Exception):
    """Error returned by a platform API (or a configuration problem)."""


class MedsosPublishPending(Exception):
    """The platform is still processing the media; publishing must be resumed later."""

    def __init__(self, message, container_id=None):
        super().__init__(message)
        self.container_id = container_id


class BaseConnector:
    timeout = 60
    default_base_url = ''
    default_version = ''

    def __init__(self, account):
        self.account = account.sudo()
        self.platform = self.account.platform_id
        self.env = account.env

    # ── Configuration helpers ─────────────────────────────────────────
    @property
    def token(self):
        if not self.account.access_token:
            raise MedsosApiError(f'Account "{self.account.name}" has no access token.')
        return self.account.access_token

    @property
    def base_url(self):
        url = (self.platform.api_base_url or self.default_base_url).rstrip('/')
        version = self.platform.api_version or self.default_version
        return f'{url}/{version}' if version else url

    @property
    def external_id(self):
        if not self.account.external_id:
            raise MedsosApiError(f'Account "{self.account.name}" has no platform account ID.')
        return self.account.external_id

    # ── HTTP ──────────────────────────────────────────────────────────
    def _extract_error(self, data, response):
        if isinstance(data, dict):
            err = data.get('error')
            if isinstance(err, dict):
                # Meta often answers a generic "Invalid parameter": add the detailed user message.
                parts = [err.get('message'), err.get('error_user_title'), err.get('error_user_msg')]
                text = ' - '.join(dict.fromkeys(p for p in parts if p))
                return text or str(err)
            if err:
                return f"{err}: {data.get('error_description', '')}".strip(': ')
            if data.get('detail'):
                return data['detail']
            if data.get('errors'):
                return str(data['errors'])
            if data.get('message'):  # LinkedIn: {"status": 403, "code": "ACCESS_DENIED", "message": "..."}
                return ' - '.join(str(p) for p in (data.get('code'), data['message']) if p)
        return f'HTTP {response.status_code}: {response.text[:500]}'

    def _request(self, method, url, **kwargs):
        kwargs.setdefault('timeout', self.timeout)
        try:
            response = requests.request(method, url, **kwargs)
        except requests.RequestException as e:
            raise MedsosApiError(f'Network error: {e}') from e
        try:
            data = response.json()
        except ValueError:
            data = {'raw': response.text}
        if response.status_code >= 400:
            _logger.info('Medsos API error %s %s -> %s', method, url, response.text[:1000])
            raise MedsosApiError(self._extract_error(data, response))
        return data

    def _send(self, method, url, **kwargs):
        """Like ``_request`` but returns the response: some APIs answer in the headers (new IDs,
        upload URLs)."""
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
            _logger.info('Medsos API error %s %s -> %s', method, url, response.text[:1000])
            raise MedsosApiError(self._extract_error(data, response))
        return response

    @staticmethod
    def _json(response):
        try:
            return response.json()
        except ValueError:
            return {}

    @staticmethod
    def _binary_with_type(media):
        """(bytes, mimetype) of the media: the uploaded file, or the download of its public URL."""
        try:
            return media._get_binary()
        except UserError:
            if not media.external_url:
                raise
        try:
            response = requests.get(media.external_url, timeout=120)
            response.raise_for_status()
        except requests.RequestException as e:
            raise MedsosApiError(f'Cannot download "{media.name}": {e}') from e
        mimetype = (response.headers.get('Content-Type') or '').split(';')[0].strip()
        return response.content, mimetype or mimetypes.guess_type(media.external_url)[0] or ''

    def _binary(self, media):
        return self._binary_with_type(media)[0]

    def _wait(self, check, attempts=10, delay=3):
        """Poll ``check()`` until it returns a truthy value or the attempts are exhausted."""
        for _i in range(attempts):
            result = check()
            if result:
                return result
            time.sleep(delay)
        return None

    # ── Helpers for posts ─────────────────────────────────────────────
    @staticmethod
    def _caption(post):
        caption = post.caption or ''
        if post.link_url and post.link_url not in caption:
            caption = f'{caption}\n\n{post.link_url}'.strip()
        return caption

    @staticmethod
    def _media(post):
        return post.media_ids.sorted(lambda m: (m.sequence, m.id))

    # ── Interface ─────────────────────────────────────────────────────
    def fetch_profile(self):
        raise NotImplementedError

    def refresh_token(self):
        raise MedsosApiError('Token refresh is not supported for this platform.')

    def publish(self, post):
        raise NotImplementedError

    def fetch_insights(self, post):
        raise NotImplementedError

    def fetch_comments(self, post, limit=500):
        """Comments (and replies) of a published post as a list of dicts with the keys
        ``external_id, parent_external_id, message, author_name, created_time (UTC naive datetime),
        like_count, reply_count, permalink_url``."""
        raise MedsosApiError('Reading comments is not supported yet for this platform.')
