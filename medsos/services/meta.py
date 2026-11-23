"""Meta connectors: Facebook Pages, Instagram (Graph API) and Threads.

API references (verify the API version regularly, Meta deprecates versions ~every 2 years):
* Facebook Pages API : https://developers.facebook.com/docs/pages-api
* Instagram Graph   : https://developers.facebook.com/docs/instagram-platform/content-publishing
* Threads API       : https://developers.facebook.com/docs/threads
"""
import json
import logging
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from odoo import fields

from .base import BaseConnector, MedsosApiError, MedsosPublishPending

_logger = logging.getLogger(__name__)

THREADS_AUTHORIZE_URL = 'https://threads.com/oauth/authorize'
THREADS_GRAPH = 'https://graph.threads.com'

def _insight_values(data):
    """Convert a Graph ``/insights`` response to {metric_name: value}."""
    result = {}
    for item in data.get('data', []):
        name = item.get('name')
        if 'total_value' in item:
            value = item['total_value'].get('value')
        else:
            values = item.get('values') or [{}]
            value = values[-1].get('value')
        if isinstance(value, dict):  # breakdowns -> sum
            value = sum(v for v in value.values() if isinstance(v, (int, float)))
        result[name] = value or 0
    return result


class FacebookOAuth(BaseConnector):
    """"Connect Facebook" login flow: dialog -> code -> long-lived user token -> Page tokens.

    Uses a Facebook Login for Business configuration (``config_id``) when one is set on the
    platform, otherwise the classic ``scope`` list. Page tokens obtained from a long-lived user
    token do not expire.
    """
    default_base_url = 'https://graph.facebook.com'
    default_version = 'v26.0'

    def __init__(self, platform):  # pylint: disable=super-init-not-called
        self.platform = platform.sudo()
        self.env = platform.env

    @property
    def version(self):
        return self.platform.api_version or self.default_version

    def _app(self):
        if not (self.platform.app_id and self.platform.app_secret):
            raise MedsosApiError('Fill in the App ID and App Secret of the platform first '
                                 '(Configuration > Platforms > Facebook).')
        return self.platform.app_id, self.platform.app_secret

    def authorize_url(self, state, redirect_uri):
        app_id, _secret = self._app()
        params = {'client_id': app_id, 'redirect_uri': redirect_uri, 'state': state,
                  'response_type': 'code'}
        if self.platform.oauth_config_id:
            params['config_id'] = self.platform.oauth_config_id
        else:
            params['scope'] = self.platform.scopes or ''
        return f'https://www.facebook.com/{self.version}/dialog/oauth?{urlencode(params)}'

    def user_token(self, code, redirect_uri):
        """Exchange the dialog code for a long-lived user token."""
        app_id, secret = self._app()
        url = f'{self.base_url}/oauth/access_token'
        short = self._request('GET', url, params={
            'client_id': app_id, 'client_secret': secret, 'redirect_uri': redirect_uri, 'code': code,
        })['access_token']
        data = self._request('GET', url, params={
            'grant_type': 'fb_exchange_token', 'client_id': app_id, 'client_secret': secret,
            'fb_exchange_token': short,
        })
        return data.get('access_token') or short

    def user_id(self, user_token):
        """App-scoped ID of the user: Meta sends it back in data deletion requests."""
        return self._request('GET', f'{self.base_url}/me',
                             params={'access_token': user_token, 'fields': 'id'}).get('id')

    PAGE_FIELDS = 'id,name,category,access_token,picture{url},tasks'
    INSTAGRAM_FIELD = 'instagram_business_account{id,username,name,profile_picture_url}'

    def pages(self, user_token, instagram=True):
        """Pages the user manages, each with its own (non-expiring) Page token.

        With ``instagram``, a Page linked to an Instagram professional account also carries it
        under ``instagram`` (the Page token publishes to that account). Meta refuses the Instagram
        field when the login did not grant the Instagram permissions: the Pages are then listed
        without it, so connecting Facebook keeps working."""
        fields = f'{self.PAGE_FIELDS},{self.INSTAGRAM_FIELD}' if instagram else self.PAGE_FIELDS
        self.instagram_refused = False  # set when Meta refused the Instagram field (see below)
        try:
            pages = self._list_pages(user_token, fields)
        except MedsosApiError as e:
            if fields == self.PAGE_FIELDS:
                raise
            _logger.info('Facebook: Meta refused the Instagram field of the Pages: %s', e)
            self.instagram_refused = True
            fields = self.PAGE_FIELDS
            pages = self._list_pages(user_token, fields)
        # Pages owned by a business portfolio (e.g. a Page linked to Instagram) are left out of
        # me/accounts unless business_management is granted: read them one by one.
        known = {page['external_id'] for page in pages}
        for page_id in self._granted_page_ids(user_token):
            if page_id in known or len(pages) >= 500:
                continue
            # "tasks" only exists on me/accounts (the role of the user on the Page)
            page = None
            for page_fields in dict.fromkeys(f.replace(',tasks', '') for f in (fields, self.PAGE_FIELDS)):
                try:
                    page = self._request('GET', f'{self.base_url}/{page_id}',
                                         params={'access_token': user_token, 'fields': page_fields})
                    break
                except MedsosApiError as e:
                    _logger.info('Facebook Page %s could not be read: %s', page_id, e)
            if page and page.get('access_token'):
                pages.append(self._page_values(page))
                known.add(page_id)
        return pages

    def _granted_page_ids(self, user_token):
        """IDs of the Pages the user ticked in the login dialog (granular permissions)."""
        app_id, secret = self._app()
        try:
            data = self._request('GET', f'{self.base_url}/debug_token', params={
                'input_token': user_token, 'access_token': f'{app_id}|{secret}'}).get('data') or {}
        except MedsosApiError as e:
            _logger.info('Facebook token could not be inspected: %s', e)
            return []
        ids = []
        for scope in data.get('granular_scopes') or []:
            if scope.get('scope', '').startswith('pages_'):
                ids += [i for i in scope.get('target_ids') or [] if i not in ids]
        return ids

    @staticmethod
    def _page_values(page):
        instagram = page.get('instagram_business_account') or {}
        return {
            'external_id': page['id'],
            'name': page.get('name') or page['id'],
            'category': page.get('category'),
            'access_token': page.get('access_token'),
            'picture_url': ((page.get('picture') or {}).get('data') or {}).get('url'),
            'tasks': ', '.join(page.get('tasks') or []),
            'instagram': {
                'external_id': instagram['id'],
                'name': instagram.get('username') or instagram.get('name') or instagram['id'],
                'picture_url': instagram.get('profile_picture_url'),
            } if instagram.get('id') else None,
        }

    def _list_pages(self, user_token, fields):
        params = {'access_token': user_token, 'limit': 100, 'fields': fields}
        result, url = [], f'{self.base_url}/me/accounts'
        while url and len(result) < 500:
            data = self._request('GET', url, params=params)
            result += [self._page_values(page) for page in data.get('data', [])]
            url = (data.get('paging') or {}).get('next')
            params = None  # the "next" URL already carries every parameter
        return result


class ThreadsOAuth(BaseConnector):
    """"Connect Threads" login flow: dialog -> code -> short-lived token (1 hour) -> long-lived
    token (60 days, refreshed by the cron) -> profile of the user who logged in.

    Uses the *Threads* App ID and secret (App settings > Basic of the Meta app), not the
    Facebook ones.
    """
    default_base_url = THREADS_GRAPH
    default_version = 'v1.0'

    def __init__(self, platform):  # pylint: disable=super-init-not-called
        self.platform = platform.sudo()
        self.env = platform.env

    def _app(self):
        if not (self.platform.app_id and self.platform.app_secret):
            raise MedsosApiError('Fill in the Threads App ID and Threads App Secret of the platform '
                                 'first (Configuration > Platforms > Threads).')
        return self.platform.app_id.strip(), self.platform.app_secret.strip()

    def authorize_url(self, state, redirect_uri):
        app_id, _secret = self._app()
        params = {'client_id': app_id, 'redirect_uri': redirect_uri, 'response_type': 'code',
                  'scope': self.platform.scopes or 'threads_basic', 'state': state}
        return f'{THREADS_AUTHORIZE_URL}?{urlencode(params)}'

    def user_token(self, code, redirect_uri):
        """Exchange the dialog code: returns account values (long-lived token and its expiry)."""
        app_id, secret = self._app()
        short = self._request('POST', f'{THREADS_GRAPH}/oauth/access_token', data={
            'client_id': app_id, 'client_secret': secret, 'code': code,
            'grant_type': 'authorization_code', 'redirect_uri': redirect_uri,
        })
        token, expires_in = short['access_token'], 3600
        try:
            data = self._request('GET', f'{THREADS_GRAPH}/access_token', params={
                'grant_type': 'th_exchange_token', 'client_secret': secret, 'access_token': token,
            })
            token, expires_in = data['access_token'], data.get('expires_in') or expires_in
        except MedsosApiError as e:  # keep the 1-hour token rather than failing the login
            _logger.info('Threads: long-lived token exchange failed: %s', e)
        return {
            'access_token': token,
            'token_expiry': fields.Datetime.now() + timedelta(seconds=int(expires_in)),
            'external_id': str(short.get('user_id') or ''),
        }

    def profile(self, access_token):
        data = self._request('GET', f'{self.base_url}/me', params={
            'access_token': access_token,
            'fields': 'id,username,name,threads_profile_picture_url'})
        if not data.get('id'):
            raise MedsosApiError('Threads did not return the account profile.')
        return data


class _MetaGraphConnector(BaseConnector):
    default_base_url = 'https://graph.facebook.com'
    default_version = 'v26.0'

    def _get(self, path, **params):
        params.setdefault('access_token', self.token)
        return self._request('GET', f'{self.base_url}/{path}', params=params)

    def _post(self, path, **data):
        data.setdefault('access_token', self.token)
        return self._request('POST', f'{self.base_url}/{path}', data=data)

    def _try_insights(self, path, metric_sets):
        """Try several metric lists (newest first) because Meta regularly deprecates metrics."""
        last_error = None
        for metrics in metric_sets:
            try:
                return _insight_values(self._get(path, metric=metrics)), None
            except MedsosApiError as e:
                last_error = e
        return {}, last_error

    def refresh_token(self):
        """Exchange the current token for a long-lived one (~60 days)."""
        app_id, app_secret = self.platform.app_id, self.platform.app_secret
        if not (app_id and app_secret):
            raise MedsosApiError('Fill in the App ID and App Secret on the platform first.')
        data = self._request('GET', f'{self.base_url}/oauth/access_token', params={
            'grant_type': 'fb_exchange_token',
            'client_id': app_id,
            'client_secret': app_secret,
            'fb_exchange_token': self.token,
        })
        return {'access_token': data['access_token'], 'expires_in': data.get('expires_in')}


class FacebookConnector(_MetaGraphConnector):
    """Publishes to a Facebook Page. ``account.access_token`` must be a Page access token."""

    def fetch_profile(self):
        data = self._get(self.external_id,
                         fields='id,name,username,link,followers_count,fan_count,picture{url}')
        # Pages expose no "following" count; the post count comes from the published_posts summary.
        media_count = None
        last_post_date = None
        try:
            posts = self._get(f'{self.external_id}/published_posts', summary='total_count',
                              fields='created_time', limit=1)
            media_count = (posts.get('summary') or {}).get('total_count')
            if posts.get('data'):
                last_post_date = _graph_time(posts['data'][0].get('created_time'))
        except MedsosApiError:
            pass
        return {
            'external_id': data.get('id'),
            'username': data.get('username') or data.get('name'),
            'profile_url': data.get('link'),
            'followers_count': data.get('followers_count') or data.get('fan_count'),
            'media_count': media_count,
            'last_post_date': last_post_date,
            'avatar_url': (data.get('picture') or {}).get('data', {}).get('url'),
        }

    def publish(self, post):
        page_id = self.external_id
        media = self._media(post)
        videos = media.filtered(lambda m: m.media_type == 'video')
        caption = post.caption or ''

        if videos:
            video = videos[0]
            url = f"https://graph-video.facebook.com/{self.platform.api_version or self.default_version}"
            data = self._request('POST', f'{url}/{page_id}/videos', data={
                'file_url': video._get_public_url(),
                'description': self._caption(post),
                'access_token': self.token,
            })
            post_id = data.get('id')
        elif len(media) == 1:
            data = self._post(f'{page_id}/photos', url=media._get_public_url(),
                              message=self._caption(post), published='true')
            post_id = data.get('post_id') or data.get('id')
        elif media:
            attached = {}
            for i, item in enumerate(media):
                photo = self._post(f'{page_id}/photos', url=item._get_public_url(),
                                   published='false')
                attached[f'attached_media[{i}]'] = json.dumps({'media_fbid': photo['id']})
            data = self._post(f'{page_id}/feed', message=self._caption(post), **attached)
            post_id = data.get('id')
        else:
            payload = {'message': caption}
            if post.link_url:
                payload['link'] = post.link_url
            data = self._post(f'{page_id}/feed', **payload)
            post_id = data.get('id')

        if not post_id:
            raise MedsosApiError(f'Unexpected response: {data}')
        permalink = f'https://www.facebook.com/{post_id}'
        try:
            permalink = _fb_url(self._get(post_id, fields='permalink_url').get('permalink_url')) or permalink
        except MedsosApiError:
            pass
        return {'external_id': post_id, 'external_url': permalink, 'raw': data}

    # Everything comes from /insights (read_insights): the reactions / comments fields of a post
    # need pages_read_user_content, and the post_impressions* metrics were removed by Meta.
    INSIGHT_METRICS = ('post_media_view', 'post_total_media_view_unique', 'post_clicks',
                       'post_reactions_by_type_total', 'post_activity_by_action_type')

    def _post_insights(self, post_id):
        """{metric: value} where value is a number or a {type: count} dict. Metrics Meta no
        longer knows are skipped (asked one by one when the combined call is refused)."""
        def parse(data):
            return {item['name']: ((item.get('values') or [{}])[-1].get('value') or 0)
                    for item in data.get('data', [])}
        try:
            return parse(self._get(f'{post_id}/insights', metric=','.join(self.INSIGHT_METRICS))), None
        except MedsosApiError as e:
            result, error = {}, e
        for metric in self.INSIGHT_METRICS:
            try:
                result.update(parse(self._get(f'{post_id}/insights', metric=metric)))
            except MedsosApiError as e:
                error = e
        return result, error

    def fetch_comments(self, post, limit=500):
        """Comments and replies of the post (needs pages_read_user_content)."""
        params = {'filter': 'stream', 'order': 'chronological', 'limit': 100,
                  'fields': 'id,message,from,created_time,like_count,comment_count,parent,permalink_url'}
        result = []
        while len(result) < limit:
            data = self._get(f'{post.external_id}/comments', **params)
            for item in data.get('data', []):
                result.append({
                    'external_id': item['id'],
                    'parent_external_id': (item.get('parent') or {}).get('id'),
                    'message': item.get('message') or '',
                    'author_name': (item.get('from') or {}).get('name'),
                    'created_time': _graph_time(item.get('created_time')),
                    'like_count': item.get('like_count') or 0,
                    'reply_count': item.get('comment_count') or 0,
                    'permalink_url': _fb_url(item.get('permalink_url')),
                })
            paging = data.get('paging') or {}
            after = (paging.get('cursors') or {}).get('after')
            if not (paging.get('next') and after):
                break
            params['after'] = after
        return result[:limit]

    def fetch_insights(self, post):
        metrics, error = self._post_insights(post.external_id)
        if error and not metrics:
            raise error

        def total(value):
            return sum(v for v in value.values() if isinstance(v, (int, float))) \
                if isinstance(value, dict) else (value or 0)

        actions = metrics.get('post_activity_by_action_type') or {}
        if not isinstance(actions, dict):
            actions = {}
        views = total(metrics.get('post_media_view'))
        return {
            'likes': total(metrics.get('post_reactions_by_type_total')) or actions.get('like', 0),
            'comments': actions.get('comment', 0),
            'shares': actions.get('share', 0),
            'views': views,
            'impressions': views,
            'reach': total(metrics.get('post_total_media_view_unique')),
            'clicks': total(metrics.get('post_clicks')),
            'raw': {'insights': metrics, 'insight_error': str(error or '')},
        }


def _graph_time(value):
    """'2026-11-01T18:22:02+0000' -> naive UTC datetime (what Odoo stores)."""
    if not value:
        return None
    try:
        parsed = datetime.strptime(value, '%Y-%m-%dT%H:%M:%S%z')
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc).replace(tzinfo=None)


def _fb_url(url):
    """Facebook returns some permalinks (reels) without the domain: '/reel/123/'."""
    if url and url.startswith('/'):
        return 'https://www.facebook.com' + url
    return url


class _ContainerMixin:
    """Two-step publishing used by Instagram and Threads: create container -> publish."""

    container_endpoint = ''
    publish_endpoint = ''
    status_fields = ''

    def _container_status(self, container_id):
        raise NotImplementedError

    def _create_container(self, post):
        raise NotImplementedError

    def _wait_container(self, container_id, attempts=10):
        def check():
            status = self._container_status(container_id)
            if status in ('ERROR', 'EXPIRED'):
                raise MedsosApiError(f'Media container {container_id} status: {status}')
            return status in ('FINISHED', 'PUBLISHED') and status
        return self._wait(check, attempts=attempts, delay=3)

    def publish(self, post):
        container_id = post.external_container_id or self._create_container(post)
        if not self._wait_container(container_id):
            raise MedsosPublishPending(
                'Media is still being processed by the platform.', container_id=container_id)
        data = self._post(f'{self.external_id}/{self.publish_endpoint}', creation_id=container_id)
        media_id = data.get('id')
        if not media_id:
            raise MedsosApiError(f'Unexpected response: {data}')
        permalink = False
        try:
            permalink = self._get(media_id, fields='permalink').get('permalink')
        except MedsosApiError:
            pass
        return {'external_id': media_id, 'external_url': permalink, 'raw': data}


class InstagramConnector(_ContainerMixin, _MetaGraphConnector):
    """Instagram Business / Creator account through the Facebook Graph API.

    ``account.external_id`` = Instagram Business Account ID,
    ``account.access_token`` = Page (or user) token with instagram_content_publish permission.
    The account is linked to a Facebook Page: "Continue with Facebook" lists it next to its Page.
    Meta offers no Instagram login without a Page or a business portfolio to new apps (the
    Instagram Login and the Unified Login were both tried), so the Page is required.
    """

    publish_endpoint = 'media_publish'

    def fetch_profile(self):
        data = self._get(self.external_id, fields='id,username,name,profile_picture_url,'
                                                  'followers_count,follows_count,media_count')
        return {
            'external_id': data.get('id'),
            'username': data.get('username'),
            'profile_url': f"https://www.instagram.com/{data.get('username')}" if data.get('username') else None,
            'followers_count': data.get('followers_count'),
            'following_count': data.get('follows_count'),
            'media_count': data.get('media_count'),
            'avatar_url': data.get('profile_picture_url'),
        }

    def _container_status(self, container_id):
        return self._get(container_id, fields='status_code').get('status_code')

    def _media_payload(self, item, **extra):
        payload = dict(extra)
        if item.media_type == 'video':
            payload.setdefault('media_type', 'VIDEO')
            payload['video_url'] = item._get_public_url()
        else:
            payload['image_url'] = item._get_public_url(jpeg=True)  # Instagram accepts JPEG only
        return payload

    def _create_container(self, post):
        ig_id = self.external_id
        media = self._media(post)
        if not media:
            raise MedsosApiError('Instagram requires at least one image or video.')
        caption = self._caption(post)

        if post.post_type == 'story':
            payload = self._media_payload(media[0], media_type='STORIES')
        elif len(media) > 1:
            children = []
            for item in media:
                child = self._post(f'{ig_id}/media',
                                   **self._media_payload(item, is_carousel_item='true'))
                if item.media_type == 'video' and not self._wait_container(child['id'], attempts=20):
                    raise MedsosApiError('A carousel video is still processing, try again later.')
                children.append(child['id'])
            payload = {'media_type': 'CAROUSEL', 'children': ','.join(children), 'caption': caption}
        elif media.media_type == 'video':
            payload = self._media_payload(media, media_type='REELS', caption=caption)
        else:
            payload = self._media_payload(media, caption=caption)

        data = self._post(f'{ig_id}/media', **payload)
        if not data.get('id'):
            raise MedsosApiError(f'Unexpected response: {data}')
        return data['id']

    def fetch_comments(self, post, limit=500):
        """Comments of the media with their replies (needs instagram_manage_comments).
        Instagram gives the username and the text only, no display name."""
        reply_fields = 'id,text,username,timestamp,like_count'
        params = {'limit': 50, 'fields': f'{reply_fields},replies{{{reply_fields}}}'}
        result = []

        def item_values(item, parent_id=None, reply_count=0):
            return {
                'external_id': item['id'],
                'parent_external_id': parent_id,
                'message': item.get('text') or '',
                'author_name': item.get('username'),
                'created_time': _graph_time(item.get('timestamp')),
                'like_count': item.get('like_count') or 0,
                'reply_count': reply_count,
                'permalink_url': None,
            }

        while len(result) < limit:
            data = self._get(f'{post.external_id}/comments', **params)
            for item in data.get('data', []):
                replies = (item.get('replies') or {}).get('data', [])
                result.append(item_values(item, reply_count=len(replies)))
                result.extend(item_values(reply, parent_id=item['id']) for reply in replies)
            paging = data.get('paging') or {}
            after = (paging.get('cursors') or {}).get('after')
            if not (paging.get('next') and after):
                break
            params['after'] = after
        return result[:limit]

    def fetch_insights(self, post):
        media_id = post.external_id
        base = self._get(media_id, fields='like_count,comments_count,permalink')
        metrics, error = self._try_insights(f'{media_id}/insights', [
            'reach,saved,shares,views,total_interactions',
            'reach,saved,shares',
            'reach',
        ])
        views = metrics.get('views', 0)
        return {
            'likes': base.get('like_count', 0),
            'comments': base.get('comments_count', 0),
            'reach': metrics.get('reach', 0),
            'saves': metrics.get('saved', 0),
            'shares': metrics.get('shares', 0),
            'views': views,
            'impressions': views,  # Instagram replaced "impressions" with "views"
            'raw': {'fields': base, 'insights': metrics, 'insight_error': str(error or '')},
        }


class ThreadsConnector(_ContainerMixin, _MetaGraphConnector):
    """Threads API. ``account.external_id`` = Threads user ID (or ``me``).

    Long-lived tokens last 60 days; they can be refreshed once they are 24 hours old (the cron
    refreshes the ones expiring within 7 days). Text: 500 characters, carousel: 2-20 items,
    250 posts per 24 hours.
    """

    default_base_url = THREADS_GRAPH
    default_version = 'v1.0'
    publish_endpoint = 'threads_publish'

    def fetch_profile(self):
        data = self._get('me', fields='id,username,name,threads_profile_picture_url')
        followers = None
        try:  # needs threads_manage_insights
            insights = self._get(f"{data['id']}/threads_insights", metric='followers_count')
            followers = _insight_values(insights).get('followers_count')
        except MedsosApiError as e:
            _logger.info('Threads: followers count not available: %s', e)
        return {
            'external_id': data.get('id'),
            'username': data.get('username'),
            'profile_url': f"https://www.threads.com/@{data.get('username')}" if data.get('username') else None,
            'followers_count': followers,
            'avatar_url': data.get('threads_profile_picture_url'),
        }

    def refresh_token(self):
        data = self._request('GET', f'{THREADS_GRAPH}/refresh_access_token', params={
            'grant_type': 'th_refresh_token',
            'access_token': self.token,
        })
        return {'access_token': data['access_token'], 'expires_in': data.get('expires_in')}

    def fetch_comments(self, post, limit=500):
        """Replies of the post at every depth (``conversation``, needs threads_read_replies)."""
        params = {'fields': 'id,text,username,timestamp,permalink,replied_to,has_replies,is_reply',
                  'reverse': 'false', 'limit': 50}
        result = []
        while len(result) < limit:
            data = self._get(f'{post.external_id}/conversation', **params)
            items = data.get('data', [])
            reply_counts = {}
            for item in items:
                parent = (item.get('replied_to') or {}).get('id')
                if parent:
                    reply_counts[parent] = reply_counts.get(parent, 0) + 1
            for item in items:
                parent = (item.get('replied_to') or {}).get('id')
                result.append({
                    'external_id': item['id'],
                    'parent_external_id': parent if parent and parent != post.external_id else None,
                    'message': item.get('text') or '',
                    'author_name': item.get('username'),
                    'created_time': _graph_time(item.get('timestamp')),
                    'like_count': 0,
                    'reply_count': reply_counts.get(item['id'], 0),
                    'permalink_url': item.get('permalink'),
                })
            after = ((data.get('paging') or {}).get('cursors') or {}).get('after')
            if not ((data.get('paging') or {}).get('next') and after):
                break
            params['after'] = after
        return result[:limit]

    def _container_status(self, container_id):
        return self._get(container_id, fields='status,error_message').get('status')

    def _item_payload(self, item, **extra):
        if item.media_type == 'video':
            return dict(extra, media_type='VIDEO', video_url=item._get_public_url())
        return dict(extra, media_type='IMAGE', image_url=item._get_public_url())

    def _create_container(self, post):
        user_id = self.external_id
        media = self._media(post)
        text = self._caption(post)
        if len(media) > 1:
            children = [
                self._post(f'{user_id}/threads', **self._item_payload(m, is_carousel_item='true'))['id']
                for m in media
            ]
            # Threads refuses the carousel ("Invalid parameter") while an item is still processing.
            for child in children:
                if not self._wait_container(child, attempts=20):
                    raise MedsosApiError('A carousel item is still processing, try again later.')
            payload = {'media_type': 'CAROUSEL', 'children': ','.join(children), 'text': text}
        elif media:
            payload = self._item_payload(media, text=text)
        else:
            payload = {'media_type': 'TEXT', 'text': text}
        data = self._post(f'{user_id}/threads', **payload)
        if not data.get('id'):
            raise MedsosApiError(f'Unexpected response: {data}')
        return data['id']

    def fetch_insights(self, post):
        metrics, error = self._try_insights(f'{post.external_id}/insights', [
            'views,likes,replies,reposts,quotes,shares',
            'views,likes,replies,reposts,quotes',
        ])
        if error and not metrics:
            raise error
        return {
            'views': metrics.get('views', 0),
            'impressions': metrics.get('views', 0),
            'likes': metrics.get('likes', 0),
            'comments': metrics.get('replies', 0),
            'shares': metrics.get('reposts', 0) + metrics.get('quotes', 0) + metrics.get('shares', 0),
            'raw': metrics,
        }
