"""TikTok Login Kit + Content Posting API + Display API connector.

Scopes: ``user.info.basic,user.info.profile,user.info.stats,video.publish``. Post insights
(``video/query``) also need ``video.list``: add it to the platform scopes once TikTok approved it.
Access tokens last 24 hours, refresh tokens 365 days and change on every refresh.
Direct Post guidelines: the user picks the privacy level and the interactions (nothing
preselected) and discloses commercial content on the post itself (``tiktok_*`` fields).
Media is pulled by TikTok from a public URL, so the URL prefix/domain must be verified
in the TikTok developer portal. Unaudited apps can only post with SELF_ONLY privacy, to
private accounts.
Reference: https://developers.tiktok.com/doc/content-posting-api-get-started
"""
from datetime import timedelta
from urllib.parse import urlencode

from odoo import fields

from .base import BaseConnector, MedsosApiError, MedsosPublishPending

TOKEN_URL = 'https://open.tiktokapis.com/v2/oauth/token/'
AUTHORIZE_URL = 'https://www.tiktok.com/v2/auth/authorize/'
PROFILE_FIELDS = ('open_id,avatar_url,display_name,username,follower_count,following_count,'
                  'video_count,profile_deep_link')
BASIC_PROFILE_FIELDS = 'open_id,avatar_url,display_name'
# Readable explanation of the TikTok error codes users meet most.
TIKTOK_ERROR_HINTS = {
    'unaudited_client_can_only_post_to_private_accounts':
        'The TikTok app is not audited yet: set the TikTok account to private in the TikTok app '
        '(Settings > Privacy > Private account) and choose "Only me".',
    'privacy_level_option_mismatch': 'This "Who Can View" choice is not allowed for this TikTok account.',
    'spam_risk_too_many_posts': 'The TikTok account reached its daily posting limit. Try again later.',
    'spam_risk_user_banned_from_posting': 'This TikTok account is not allowed to post at the moment.',
    'url_ownership_unverified': 'The domain of the media URL is not verified in the TikTok developer portal.',
    'frame_rate_check_failed': 'The video frame rate is not accepted: export it again at 30 FPS.',
    'duration_check_failed': 'The video is too long or too short for this TikTok account.',
    'picture_size_check_failed': 'The photo size is not accepted by TikTok.',
    'file_format_check_failed': 'TikTok does not accept this file format (use MP4/H.264 or JPEG/WEBP).',
    'access_token_invalid': 'The TikTok access token is invalid or expired. Connect the account again.',
    'scope_not_authorized': 'The TikTok account did not grant the permission needed. Connect the account again.',
}


def _token_values(data):
    """Account values from a TikTok token response (code exchange or refresh)."""
    if 'access_token' not in data:
        raise MedsosApiError(str(data.get('error_description') or data.get('error') or data))
    now = fields.Datetime.now()
    values = {'access_token': data['access_token'], 'refresh_token': data.get('refresh_token')}
    if data.get('expires_in'):
        values['token_expiry'] = now + timedelta(seconds=int(data['expires_in']))
    if data.get('refresh_expires_in'):
        values['refresh_token_expiry'] = now + timedelta(seconds=int(data['refresh_expires_in']))
    return values


def _profile_values(user):
    return {
        'external_id': user.get('open_id'),
        'username': user.get('username') or user.get('display_name'),
        'display_name': user.get('display_name') or user.get('username'),
        'profile_url': user.get('profile_deep_link'),
        'followers_count': user.get('follower_count'),
        'following_count': user.get('following_count'),
        'media_count': user.get('video_count'),
        'avatar_url': user.get('avatar_url'),
    }


class TikTokOAuth(BaseConnector):
    """"Connect TikTok" login flow (Login Kit for Web): dialog -> code -> tokens -> profile."""
    default_base_url = 'https://open.tiktokapis.com'
    default_version = 'v2'

    def __init__(self, platform):  # pylint: disable=super-init-not-called
        self.platform = platform.sudo()
        self.env = platform.env

    def _app(self):
        if not (self.platform.app_id and self.platform.app_secret):
            raise MedsosApiError('Fill in the Client Key and Client Secret of the platform first '
                                 '(Configuration > Platforms > TikTok).')
        return self.platform.app_id.strip(), self.platform.app_secret.strip()

    def authorize_url(self, state, redirect_uri):
        client_key, _secret = self._app()
        params = {'client_key': client_key, 'scope': self.platform.scopes or '',
                  'response_type': 'code', 'redirect_uri': redirect_uri, 'state': state}
        return f'{AUTHORIZE_URL}?{urlencode(params)}'

    def user_token(self, code, redirect_uri):
        """Exchange the dialog code: returns account values (tokens and their expiry dates)."""
        client_key, secret = self._app()
        data = self._request('POST', TOKEN_URL, headers={
            'Content-Type': 'application/x-www-form-urlencoded'}, data={
            'client_key': client_key, 'client_secret': secret, 'code': code,
            'grant_type': 'authorization_code', 'redirect_uri': redirect_uri,
        })
        return _token_values(data)

    def profile(self, access_token):
        headers = {'Authorization': f'Bearer {access_token}'}
        user = {}
        for profile_fields in (PROFILE_FIELDS, BASIC_PROFILE_FIELDS):  # stats/profile scopes refused
            try:
                data = self._request('GET', f'{self.base_url}/user/info/', headers=headers,
                                     params={'fields': profile_fields})
            except MedsosApiError:
                continue
            user = (data.get('data') or {}).get('user') or {}
            break
        if not user.get('open_id'):
            raise MedsosApiError('TikTok did not return the account profile.')
        return _profile_values(user)


class TikTokConnector(BaseConnector):
    default_base_url = 'https://open.tiktokapis.com'
    default_version = 'v2'

    @property
    def token(self):
        """The access token is short-lived (24 hours): refresh it first when it is (almost) expired."""
        account = self.account
        expiry = account.token_expiry
        if (account.refresh_token and expiry
                and expiry < fields.Datetime.now() + timedelta(minutes=5)):
            account._refresh_token()
        return super().token

    def _headers(self):
        return {
            'Authorization': f'Bearer {self.token}',
            'Content-Type': 'application/json; charset=UTF-8',
        }

    def _extract_error(self, data, response):
        """TikTok puts the useful part in the error code, the message is often generic."""
        error = data.get('error') if isinstance(data, dict) else None
        if isinstance(error, dict) and error.get('code'):
            code = error['code']
            hint = TIKTOK_ERROR_HINTS.get(code)
            return f'{hint} ({code})' if hint else f"{code}: {error.get('message') or ''}".strip(': ')
        return super()._extract_error(data, response)

    def _call(self, method, path, **kwargs):
        data = self._request(method, f'{self.base_url}/{path}', headers=self._headers(), **kwargs)
        error = data.get('error') or {}
        if error.get('code') not in (None, 'ok'):
            raise MedsosApiError(f"{error.get('code')}: {error.get('message')}")
        return data.get('data') or {}

    def fetch_profile(self):
        try:
            user = self._call('GET', 'user/info/', params={'fields': PROFILE_FIELDS}).get('user', {})
        except MedsosApiError:  # user.info.profile / user.info.stats not granted
            user = self._call('GET', 'user/info/', params={'fields': BASIC_PROFILE_FIELDS}).get('user', {})
        return _profile_values(user)

    def refresh_token(self):
        """Returns account values; the refresh token itself changes on every refresh."""
        client_key = (self.platform.app_id or '').strip()
        client_secret = (self.platform.app_secret or '').strip()
        if not (client_key and client_secret and self.account.refresh_token):
            raise MedsosApiError('Client key, client secret and refresh token are required.')
        data = self._request('POST', TOKEN_URL, headers={
            'Content-Type': 'application/x-www-form-urlencoded'}, data={
            'client_key': client_key,
            'client_secret': client_secret,
            'grant_type': 'refresh_token',
            'refresh_token': self.account.refresh_token,
        })
        return _token_values(data)

    def creator_info(self):
        """What the creator may post right now (Direct Post guidelines: query it before posting).
        Raises when the creator cannot post at the moment (e.g. daily limit reached)."""
        info = self._call('POST', 'post/publish/creator_info/query/')
        return {
            'nickname': info.get('creator_nickname') or info.get('creator_username') or '',
            'privacy_options': info.get('privacy_level_options') or [],
            'comment_disabled': bool(info.get('comment_disabled')),
            'duet_disabled': bool(info.get('duet_disabled')),
            'stitch_disabled': bool(info.get('stitch_disabled')),
            'max_duration': int(info.get('max_video_post_duration_sec') or 0),
        }

    @staticmethod
    def _post_info(post, is_video):
        """Settings chosen by the user on the post: nothing is picked for them."""
        if not post.tiktok_privacy_level:
            raise MedsosApiError('Choose who can view the post on TikTok first.')
        info = {
            'privacy_level': post.tiktok_privacy_level,
            'disable_comment': not post.tiktok_allow_comment or post.tiktok_comment_disabled,
            'brand_organic_toggle': bool(post.tiktok_disclose_content and post.tiktok_brand_organic),
            'brand_content_toggle': bool(post.tiktok_disclose_content and post.tiktok_brand_content),
        }
        if is_video:
            info['disable_duet'] = not post.tiktok_allow_duet or post.tiktok_duet_disabled
            info['disable_stitch'] = not post.tiktok_allow_stitch or post.tiktok_stitch_disabled
        return info

    def _init_publish(self, post):
        media = self._media(post)
        if not media:
            raise MedsosApiError('TikTok requires a video or at least one photo.')
        caption = self._caption(post)
        videos = media.filtered(lambda m: m.media_type == 'video')
        if videos:
            data = self._call('POST', 'post/publish/video/init/', json={
                'post_info': dict(self._post_info(post, True), title=caption[:2200]),
                'source_info': {'source': 'PULL_FROM_URL', 'video_url': videos[0]._get_public_url()},
            })
        else:
            data = self._call('POST', 'post/publish/content/init/', json={
                'media_type': 'PHOTO',
                'post_mode': 'DIRECT_POST',
                'post_info': dict(self._post_info(post, False), title=(post.name or '')[:90],
                                  description=caption[:4000]),
                'source_info': {
                    'source': 'PULL_FROM_URL',
                    'photo_cover_index': 0,
                    'photo_images': [m._get_public_url() for m in media[:35]],
                },
            })
        publish_id = data.get('publish_id')
        if not publish_id:
            raise MedsosApiError(f'Unexpected response: {data}')
        return publish_id

    def publish(self, post):
        publish_id = post.external_container_id or self._init_publish(post)

        def check():
            status = self._call('POST', 'post/publish/status/fetch/', json={'publish_id': publish_id})
            if status.get('status') == 'FAILED':
                reason = status.get('fail_reason') or ''
                hint = TIKTOK_ERROR_HINTS.get(reason)
                raise MedsosApiError(f'TikTok publish failed: {hint} ({reason})' if hint
                                     else f'TikTok publish failed: {reason}')
            return status if status.get('status') == 'PUBLISH_COMPLETE' else None

        status = self._wait(check, attempts=10, delay=3)
        if not status:
            raise MedsosPublishPending('TikTok is still processing the media.',
                                       container_id=publish_id)
        post_ids = status.get('publicaly_available_post_id') or status.get('publicly_available_post_id') or []
        # Private ("Only me") posts get no public video ID: nothing to link to or read insights from.
        video_id = str(post_ids[0]) if post_ids else False
        username = self.account.username
        url = f'https://www.tiktok.com/@{username}/video/{video_id}' if (username and video_id) else False
        return {'external_id': video_id, 'external_url': url, 'raw': status}

    def fetch_insights(self, post):
        if not str(post.external_id or '').isdigit():
            raise MedsosApiError('TikTok gives no public video ID for private ("Only me") posts, '
                                 'so their insights are not available.')
        data = self._call('POST', 'video/query/', params={
            'fields': 'id,title,view_count,like_count,comment_count,share_count,share_url',
        }, json={'filters': {'video_ids': [post.external_id]}})
        videos = data.get('videos') or []
        if not videos:
            raise MedsosApiError('Video not found (it may still be private or under review).')
        video = videos[0]
        return {
            'views': video.get('view_count', 0),
            'impressions': video.get('view_count', 0),
            'likes': video.get('like_count', 0),
            'comments': video.get('comment_count', 0),
            'shares': video.get('share_count', 0),
            'raw': data,
        }
