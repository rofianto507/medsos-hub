import json
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import TransactionCase, tagged

from odoo.addons.medsos.services.base import MedsosApiError, MedsosPublishPending
from odoo.addons.medsos.services.tiktok import TikTokOAuth


class _Resp:
    def __init__(self, data=None, status=200):
        self._data = data
        self.status_code = status
        self.headers = {}
        self.text = json.dumps(data) if data is not None else ''

    def json(self):
        if self._data is None:
            raise ValueError('no body')
        return self._data


class _ApiCase(TransactionCase):
    """Common part: the HTTP layer is replaced by ``self._fake`` and every call is recorded."""

    def setUp(self):
        super().setUp()
        self.calls = []
        patcher = patch('odoo.addons.medsos.services.base.requests.request', side_effect=self._route)
        patcher.start()
        self.addCleanup(patcher.stop)
        sleeper = patch('odoo.addons.medsos.services.base.time.sleep')
        sleeper.start()
        self.addCleanup(sleeper.stop)

    def _route(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self._fake(method, url, kwargs)

    def _fake(self, method, url, kwargs):
        raise NotImplementedError

    def _called(self, suffix, method=None):
        return [c for c in self.calls if c[1].endswith(suffix) and (not method or c[0] == method)]

    def _media(self, content, kind='image', count=1):
        media = self.env['medsos.media']
        for index in range(count):
            media |= media.create({'content_id': content.id, 'name': f'm{index}', 'media_type': kind,
                                   'external_url': f'https://example.com/m{index}'})
        return media


@tagged('post_install', '-at_install')
class TestThreads(_ApiCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.platform = cls.env['medsos.platform'].search([('code', '=', 'threads')])
        cls.account = cls.env['medsos.account'].create({
            'name': 'Threads test', 'platform_id': cls.platform.id, 'external_id': 'T1',
            'state': 'connected', 'access_token': 'AT'})
        cls.content = cls.env['medsos.content'].create({'name': 'Threads content'})

    def setUp(self):
        super().setUp()
        self.counter = 0
        self.status = ['FINISHED']
        self.insights_fail_with_shares = False

    def _fake(self, method, url, kwargs):
        data = kwargs.get('data') or {}
        params = kwargs.get('params') or {}
        if url.endswith('/T1/threads') and method == 'POST':
            self.counter += 1
            return _Resp({'id': f'C{self.counter}'})
        if url.endswith('/T1/threads_publish'):
            return _Resp({'id': 'M1'})
        if url.endswith('/M1') and 'permalink' in params.get('fields', ''):
            return _Resp({'permalink': 'https://www.threads.com/@u/post/M1'})
        if params.get('fields') == 'status,error_message':
            status = self.status.pop(0) if len(self.status) > 1 else self.status[0]
            return _Resp({'status': status})
        if url.endswith('/threads_insights'):
            return _Resp({'error': {'message': 'no scope'}}, 400)
        if url.endswith('/insights'):
            if 'shares' in params['metric'] and self.insights_fail_with_shares:
                return _Resp({'error': {'message': 'metric shares not supported'}}, 400)
            return _Resp({'data': [{'name': name, 'values': [{'value': value}]} for name, value in (
                ('views', 120), ('likes', 12), ('replies', 3), ('reposts', 2), ('quotes', 1))]})
        if url.endswith('/refresh_access_token'):
            return _Resp({'access_token': 'AT-NEW', 'expires_in': 5184000})
        if url.endswith('/me'):
            return _Resp({'id': 'T1', 'username': 'rofi', 'threads_profile_picture_url': 'https://img'})
        if url.endswith('/conversation'):
            return _Resp({'data': [
                {'id': 'r1', 'text': 'first', 'username': 'ann', 'timestamp': '2026-11-16T10:00:00+0000',
                 'replied_to': {'id': 'P1'}, 'permalink': 'https://t/r1'},
                {'id': 'r2', 'text': 'nested', 'username': 'bob', 'timestamp': '2026-11-16T11:00:00+0000',
                 'replied_to': {'id': 'r1'}}]})
        return _Resp({'error': {'message': f'unexpected {url} {data}'}}, 404)

    def _post(self, caption='Hello', media=None, **vals):
        return self.env['medsos.post'].create(dict({
            'account_id': self.account.id, 'content_id': self.content.id, 'caption': caption,
            'external_id': 'P1', 'media_ids': [(6, 0, (media or self.env['medsos.media']).ids)]}, **vals))

    def test_text_post(self):
        result = self.account._get_connector().publish(self._post('Hi there', link_url='https://a.com'))
        container = self._called('/T1/threads', 'POST')[0][2]['data']
        self.assertEqual((container['media_type'], container['text']), ('TEXT', 'Hi there\n\nhttps://a.com'))
        self.assertEqual(container['access_token'], 'AT')
        self.assertEqual(result['external_id'], 'M1')
        self.assertEqual(result['external_url'], 'https://www.threads.com/@u/post/M1')
        self.assertEqual(self._called('/T1/threads_publish')[0][2]['data']['creation_id'], 'C1')

    def test_image_and_video_containers(self):
        image = self._media(self.content, 'image')
        self.account._get_connector().publish(self._post(media=image))
        self.assertEqual(self._called('/T1/threads', 'POST')[0][2]['data']['image_url'], 'https://example.com/m0')
        self.calls.clear()
        video = self._media(self.content, 'video')
        self.account._get_connector().publish(self._post(media=video))
        data = self._called('/T1/threads', 'POST')[0][2]['data']
        self.assertEqual((data['media_type'], data['video_url']), ('VIDEO', 'https://example.com/m0'))

    def test_carousel_waits_for_every_item(self):
        media = self._media(self.content, 'image', count=2)
        self.account._get_connector().publish(self._post(media=media))
        posts = [c[2]['data'] for c in self._called('/T1/threads', 'POST')]
        self.assertEqual([p.get('is_carousel_item') for p in posts[:2]], ['true', 'true'])
        self.assertEqual((posts[2]['media_type'], posts[2]['children']), ('CAROUSEL', 'C1,C2'))
        waits = [c for c in self.calls if c[2].get('params', {}).get('fields') == 'status,error_message']
        self.assertGreaterEqual(len(waits), 3)  # both items, then the carousel

    def test_container_still_processing_gives_a_pending_publication(self):
        self.status = ['IN_PROGRESS']
        with self.assertRaises(MedsosPublishPending) as ctx:
            self.account._get_connector().publish(self._post())
        self.assertEqual(ctx.exception.container_id, 'C1')
        self.assertFalse(self._called('/T1/threads_publish'))

    def test_resumed_publication_reuses_the_container(self):
        post = self._post(external_container_id='C77')
        result = self.account._get_connector().publish(post)
        self.assertFalse(self._called('/T1/threads', 'POST'))
        self.assertEqual(self._called('/T1/threads_publish')[0][2]['data']['creation_id'], 'C77')
        self.assertEqual(result['external_id'], 'M1')

    def test_container_error_stops_the_publication(self):
        self.status = ['ERROR']
        with self.assertRaises(MedsosApiError):
            self.account._get_connector().publish(self._post())

    def test_insights_fall_back_to_the_older_metric_list(self):
        self.insights_fail_with_shares = True
        result = self.account._get_connector().fetch_insights(self._post())
        self.assertEqual((result['views'], result['likes'], result['comments'], result['shares']), (120, 12, 3, 3))
        self.assertEqual(result['impressions'], 120)

    def test_token_refresh_is_stored(self):
        self.account._refresh_token()
        self.assertEqual(self.account.sudo().access_token, 'AT-NEW')
        self.assertTrue(self.account.token_expiry > fields.Datetime.now() + timedelta(days=59))
        self.assertEqual(self._called('/refresh_access_token')[0][2]['params']['grant_type'], 'th_refresh_token')

    def test_profile_without_the_insight_permission(self):
        values = self.account._get_connector().fetch_profile()
        self.assertEqual((values['external_id'], values['username'], values['followers_count']), ('T1', 'rofi', None))
        self.assertEqual(values['profile_url'], 'https://www.threads.com/@rofi')

    def test_comments_are_a_tree(self):
        comments = self.account._get_connector().fetch_comments(self._post())
        by_id = {c['external_id']: c for c in comments}
        self.assertIsNone(by_id['r1']['parent_external_id'])   # a direct reply to the post
        self.assertEqual(by_id['r2']['parent_external_id'], 'r1')
        self.assertEqual(by_id['r1']['reply_count'], 1)
        self.assertEqual(by_id['r1']['created_time'].isoformat(), '2026-11-16T10:00:00')


@tagged('post_install', '-at_install')
class TestTikTok(_ApiCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.platform = cls.env['medsos.platform'].search([('code', '=', 'tiktok')])
        cls.platform.sudo().write({'app_id': 'CK', 'app_secret': 'CS'})
        cls.account = cls.env['medsos.account'].create({
            'name': 'TikTok test', 'platform_id': cls.platform.id, 'external_id': 'OPEN1', 'username': 'rofi',
            'state': 'connected', 'access_token': 'AT', 'refresh_token': 'RT',
            'token_expiry': fields.Datetime.now() + timedelta(hours=10)})
        cls.content = cls.env['medsos.content'].create({'name': 'TikTok content'})

    def setUp(self):
        super().setUp()
        self.publish_status = [{'status': 'PUBLISH_COMPLETE', 'publicaly_available_post_id': [7001]}]
        self.init_error = None

    @staticmethod
    def _ok(data):
        return _Resp({'data': data, 'error': {'code': 'ok', 'message': ''}})

    def _fake(self, method, url, kwargs):
        if url.endswith('/oauth/token/'):
            if kwargs['data']['grant_type'] == 'refresh_token':
                return _Resp({'access_token': 'AT-NEW', 'refresh_token': 'RT-NEW', 'expires_in': 86400,
                              'refresh_expires_in': 31536000})
            return _Resp({'error': 'invalid_grant', 'error_description': 'Code expired'}, 400)
        if url.endswith('/post/publish/creator_info/query/'):
            return self._ok({'creator_nickname': 'Rofi', 'privacy_level_options': ['SELF_ONLY', 'PUBLIC_TO_EVERYONE'],
                             'comment_disabled': True, 'max_video_post_duration_sec': 300})
        if url.endswith('/post/publish/video/init/') or url.endswith('/post/publish/content/init/'):
            if self.init_error:
                return _Resp({'error': {'code': self.init_error, 'message': 'generic'}}, 400)
            return self._ok({'publish_id': 'P1'})
        if url.endswith('/post/publish/status/fetch/'):
            status = self.publish_status.pop(0) if len(self.publish_status) > 1 else self.publish_status[0]
            return self._ok(status)
        if url.endswith('/video/query/'):
            return self._ok({'videos': [{'id': '7001', 'view_count': 500, 'like_count': 40,
                                         'comment_count': 5, 'share_count': 2}]})
        return _Resp({'error': {'code': 'not_found', 'message': f'unexpected {url}'}}, 404)

    def _post(self, caption='My clip', kind='video', privacy='PUBLIC_TO_EVERYONE', **vals):
        media = self._media(self.content, kind)
        return self.env['medsos.post'].create(dict({
            'account_id': self.account.id, 'content_id': self.content.id, 'caption': caption,
            'post_type': 'video', 'tiktok_privacy_level': privacy, 'tiktok_allow_comment': True,
            'media_ids': [(6, 0, media.ids)]}, **vals))

    # ── Publish ───────────────────────────────────────────────────────
    def test_publish_video(self):
        result = self.account._get_connector().publish(self._post())
        body = self._called('/post/publish/video/init/')[0][2]['json']
        self.assertEqual(body['source_info'], {'source': 'PULL_FROM_URL', 'video_url': 'https://example.com/m0'})
        self.assertEqual((body['post_info']['title'], body['post_info']['privacy_level']),
                         ('My clip', 'PUBLIC_TO_EVERYONE'))
        self.assertFalse(body['post_info']['disable_comment'])
        self.assertTrue(body['post_info']['disable_duet'])  # nothing is allowed unless the user chose it
        self.assertEqual(result['external_id'], '7001')
        self.assertEqual(result['external_url'], 'https://www.tiktok.com/@rofi/video/7001')
        headers = self._called('/post/publish/video/init/')[0][2]['headers']
        self.assertEqual(headers['Authorization'], 'Bearer AT')

    def test_publish_photos_use_the_content_endpoint(self):
        self.account._get_connector().publish(self._post(kind='image'))
        body = self._called('/post/publish/content/init/')[0][2]['json']
        self.assertEqual((body['media_type'], body['post_mode']), ('PHOTO', 'DIRECT_POST'))
        self.assertEqual(body['source_info']['photo_images'], ['https://example.com/m0'])

    def test_privacy_must_be_chosen(self):
        with self.assertRaises(MedsosApiError):
            self.account._get_connector().publish(self._post(privacy=False))
        self.assertFalse(self.calls)

    def test_private_post_has_no_public_id(self):
        self.publish_status = [{'status': 'PUBLISH_COMPLETE', 'publicaly_available_post_id': []}]
        post = self._post(privacy='SELF_ONLY')
        result = self.account._get_connector().publish(post)
        self.assertEqual((result['external_id'], result['external_url']), (False, False))
        post.external_id = False
        with self.assertRaises(MedsosApiError):
            self.account._get_connector().fetch_insights(post)

    def test_still_processing_then_resumed(self):
        self.publish_status = [{'status': 'PROCESSING_UPLOAD'}]
        post = self._post()
        with self.assertRaises(MedsosPublishPending) as ctx:
            self.account._get_connector().publish(post)
        self.assertEqual(ctx.exception.container_id, 'P1')
        self.calls.clear()
        self.publish_status = [{'status': 'PUBLISH_COMPLETE', 'publicaly_available_post_id': [7002]}]
        post.external_container_id = 'P1'
        result = self.account._get_connector().publish(post)
        self.assertFalse(self._called('/post/publish/video/init/'))  # no second upload
        self.assertEqual(result['external_id'], '7002')

    def test_failed_publication_gets_a_readable_reason(self):
        self.publish_status = [{'status': 'FAILED', 'fail_reason': 'duration_check_failed'}]
        with self.assertRaises(MedsosApiError) as ctx:
            self.account._get_connector().publish(self._post())
        self.assertIn('too long or too short', str(ctx.exception))

    def test_error_code_is_explained(self):
        self.init_error = 'spam_risk_too_many_posts'
        with self.assertRaises(MedsosApiError) as ctx:
            self.account._get_connector().publish(self._post())
        self.assertIn('daily posting limit', str(ctx.exception))
        self.assertIn('spam_risk_too_many_posts', str(ctx.exception))

    # ── Tokens ────────────────────────────────────────────────────────
    def test_token_is_renewed_when_almost_expired(self):
        self.account.token_expiry = fields.Datetime.now() + timedelta(minutes=2)
        self.account._get_connector().publish(self._post())
        self.assertEqual(self.account.sudo().access_token, 'AT-NEW')
        self.assertEqual(self.account.sudo().refresh_token, 'RT-NEW')  # it changes on every refresh
        self.assertTrue(self.account.refresh_token_expiry > fields.Datetime.now() + timedelta(days=360))
        data = self._called('/oauth/token/')[0][2]['data']
        self.assertEqual((data['grant_type'], data['refresh_token'], data['client_key']), ('refresh_token', 'RT', 'CK'))
        self.assertEqual(self._called('/post/publish/video/init/')[0][2]['headers']['Authorization'], 'Bearer AT-NEW')

    def test_valid_token_is_not_renewed(self):
        self.account._get_connector().publish(self._post())
        self.assertFalse(self._called('/oauth/token/'))

    def test_code_exchange_error_shows_the_description(self):
        with self.assertRaises(MedsosApiError) as ctx:
            TikTokOAuth(self.platform).user_token('CODE', 'https://odoo.test/cb')
        self.assertIn('Code expired', str(ctx.exception))

    # ── Insights ──────────────────────────────────────────────────────
    def test_insights(self):
        post = self._post()
        post.external_id = '7001'
        result = self.account._get_connector().fetch_insights(post)
        self.assertEqual((result['views'], result['likes'], result['comments'], result['shares']), (500, 40, 5, 2))
        self.assertEqual(self._called('/video/query/')[0][2]['json'], {'filters': {'video_ids': ['7001']}})

    # ── Pre-publish checks on the post ────────────────────────────────
    def _errors(self, post, **info):
        """``_tiktok_errors`` with the creator info of TikTok replaced by ``info``."""
        values = {'tiktok_privacy_options': 'SELF_ONLY,PUBLIC_TO_EVERYONE', 'tiktok_max_duration': 300}
        values.update(info)
        with patch.object(type(post), '_tiktok_refresh_info', lambda s: s.write(values)):
            return post._tiktok_errors()

    def test_creator_info_is_read_from_tiktok(self):
        post = self._post()
        post._tiktok_refresh_info()
        self.assertEqual((post.tiktok_creator_nickname, post.tiktok_privacy_options, post.tiktok_max_duration),
                         ('Rofi', 'SELF_ONLY,PUBLIC_TO_EVERYONE', 300))
        self.assertTrue(post.tiktok_comment_disabled)
        self.assertEqual(post.tiktok_privacy_hint, 'Only me, Everyone')

    def test_valid_post_has_no_errors(self):
        self.assertEqual(self._errors(self._post()), [])

    def test_privacy_level_not_allowed_for_the_account(self):
        post = self._post(privacy='MUTUAL_FOLLOW_FRIENDS')
        errors = self._errors(post)
        self.assertEqual(len(errors), 1)
        self.assertIn('does not allow', errors[0])
        self.assertEqual(len(self._errors(self._post(privacy=False))), 1)

    def test_disclosure_rules(self):
        post = self._post(tiktok_disclose_content=True)
        self.assertIn('Disclose Post Content', self._errors(post)[0])
        branded = self._post(privacy='SELF_ONLY', tiktok_disclose_content=True, tiktok_brand_content=True)
        self.assertIn('cannot be private', self._errors(branded)[0])

    def test_frame_rate_and_duration_of_the_video(self):
        post = self._post()
        info = {'fps': 12.0, 'duration': 400, 'width': 1080, 'height': 1920}
        with patch.object(type(post.media_ids), '_video_info', lambda s: info):
            errors = self._errors(post)
        self.assertEqual(len(errors), 2)
        self.assertIn('frames per second', errors[0])
        self.assertIn('up to 300 seconds', errors[1])
