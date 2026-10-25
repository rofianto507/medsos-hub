"""TikTok Content Posting API + Display API connector.

Scopes: ``user.info.basic user.info.stats video.publish video.list``.
Media is pulled by TikTok from a public URL, so the URL prefix/domain must be verified
in the TikTok developer portal. Unaudited apps can only post with SELF_ONLY privacy.
Reference: https://developers.tiktok.com/doc/content-posting-api-get-started
"""
from .base import BaseConnector, MedsosApiError, MedsosPublishPending


class TikTokConnector(BaseConnector):
    default_base_url = 'https://open.tiktokapis.com'
    default_version = 'v2'

    def _headers(self):
        return {
            'Authorization': f'Bearer {self.token}',
            'Content-Type': 'application/json; charset=UTF-8',
        }

    def _call(self, method, path, **kwargs):
        data = self._request(method, f'{self.base_url}/{path}', headers=self._headers(), **kwargs)
        error = data.get('error') or {}
        if error.get('code') not in (None, 'ok'):
            raise MedsosApiError(f"{error.get('code')}: {error.get('message')}")
        return data.get('data') or {}

    def fetch_profile(self):
        user = self._call('GET', 'user/info/', params={
            'fields': 'open_id,avatar_url,display_name,username,follower_count,'
                      'following_count,video_count,profile_deep_link',
        }).get('user', {})
        return {
            'external_id': user.get('open_id'),
            'username': user.get('username') or user.get('display_name'),
            'profile_url': user.get('profile_deep_link'),
            'followers_count': user.get('follower_count'),
            'following_count': user.get('following_count'),
            'media_count': user.get('video_count'),
            'avatar_url': user.get('avatar_url'),
        }

    def refresh_token(self):
        client_key, client_secret = self.platform.app_id, self.platform.app_secret
        if not (client_key and client_secret and self.account.refresh_token):
            raise MedsosApiError('Client key, client secret and refresh token are required.')
        data = self._request('POST', f'{self.default_base_url}/v2/oauth/token/', headers={
            'Content-Type': 'application/x-www-form-urlencoded'}, data={
            'client_key': client_key,
            'client_secret': client_secret,
            'grant_type': 'refresh_token',
            'refresh_token': self.account.refresh_token,
        })
        if 'access_token' not in data:
            raise MedsosApiError(str(data.get('error_description') or data))
        return {
            'access_token': data['access_token'],
            'refresh_token': data.get('refresh_token'),
            'expires_in': data.get('expires_in'),
        }

    def _privacy_level(self):
        info = self._call('POST', 'post/publish/creator_info/query/')
        options = info.get('privacy_level_options') or ['SELF_ONLY']
        return 'PUBLIC_TO_EVERYONE' if 'PUBLIC_TO_EVERYONE' in options else options[0]

    def _init_publish(self, post):
        media = self._media(post)
        if not media:
            raise MedsosApiError('TikTok requires a video or at least one photo.')
        caption = self._caption(post)
        privacy = self._privacy_level()
        videos = media.filtered(lambda m: m.media_type == 'video')
        if videos:
            data = self._call('POST', 'post/publish/video/init/', json={
                'post_info': {'title': caption[:2200], 'privacy_level': privacy},
                'source_info': {'source': 'PULL_FROM_URL', 'video_url': videos[0]._get_public_url()},
            })
        else:
            data = self._call('POST', 'post/publish/content/init/', json={
                'media_type': 'PHOTO',
                'post_mode': 'DIRECT_POST',
                'post_info': {'title': (post.name or '')[:90], 'description': caption[:4000],
                              'privacy_level': privacy},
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
                raise MedsosApiError(f"TikTok publish failed: {status.get('fail_reason')}")
            return status if status.get('status') == 'PUBLISH_COMPLETE' else None

        status = self._wait(check, attempts=10, delay=3)
        if not status:
            raise MedsosPublishPending('TikTok is still processing the media.',
                                       container_id=publish_id)
        post_ids = status.get('publicaly_available_post_id') or status.get('publicly_available_post_id') or []
        video_id = str(post_ids[0]) if post_ids else publish_id
        username = self.account.username
        url = f'https://www.tiktok.com/@{username}/video/{video_id}' if (username and post_ids) else False
        return {'external_id': video_id, 'external_url': url, 'raw': status}

    def fetch_insights(self, post):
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
