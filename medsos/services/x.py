"""X (Twitter) API v2 connector.

Uses an OAuth 2.0 user-context access token with the scopes:
``tweet.read tweet.write users.read media.write offline.access``.
Reference: https://docs.x.com/x-api
"""
import base64

from .base import BaseConnector, MedsosApiError


class XConnector(BaseConnector):
    default_base_url = 'https://api.x.com'
    default_version = '2'

    def _headers(self):
        return {'Authorization': f'Bearer {self.token}'}

    def fetch_profile(self):
        data = self._request('GET', f'{self.base_url}/users/me', headers=self._headers(), params={
            'user.fields': 'public_metrics,profile_image_url,username,name',
        }).get('data', {})
        metrics = data.get('public_metrics', {})
        return {
            'external_id': data.get('id'),
            'username': data.get('username'),
            'profile_url': f"https://x.com/{data.get('username')}" if data.get('username') else None,
            'followers_count': metrics.get('followers_count'),
            'following_count': metrics.get('following_count'),
            'media_count': metrics.get('tweet_count'),
            'avatar_url': data.get('profile_image_url'),
        }

    def refresh_token(self):
        client_id, client_secret = self.platform.app_id, self.platform.app_secret
        if not client_id:
            raise MedsosApiError('Fill in the Client ID on the platform first.')
        if not self.account.refresh_token:
            raise MedsosApiError('This account has no refresh token (scope offline.access).')
        headers = {'Content-Type': 'application/x-www-form-urlencoded'}
        if client_secret:  # confidential client
            basic = base64.b64encode(f'{client_id}:{client_secret}'.encode()).decode()
            headers['Authorization'] = f'Basic {basic}'
        data = self._request('POST', f'{self.default_base_url}/2/oauth2/token', headers=headers, data={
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
