import json
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.medsos.models.medsos_post import NO_INSIGHT_PLATFORMS
from odoo.addons.medsos.services.base import MedsosApiError, MedsosPublishPending
from odoo.addons.medsos.services.linkedin import LinkedInOAuth, escape_commentary


class _Resp:
    def __init__(self, data=None, status=200, headers=None):
        self._data = data
        self.status_code = status
        self.headers = headers or {}
        self.text = json.dumps(data) if data is not None else ''

    def json(self):
        if self._data is None:
            raise ValueError('no body')
        return self._data


@tagged('post_install', '-at_install')
class TestLinkedIn(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.platform = cls.env['medsos.platform'].search([('code', '=', 'linkedin')])
        cls.platform.sudo().write({'app_id': ' CID ', 'app_secret': ' SEC '})
        cls.account = cls.env['medsos.account'].create({
            'name': 'Rofi LinkedIn', 'platform_id': cls.platform.id, 'external_id': 'abc123',
            'state': 'connected', 'access_token': 'AT',
            'token_expiry': fields.Datetime.now() + timedelta(days=30)})
        cls.content = cls.env['medsos.content'].create({'name': 'LinkedIn test'})

    def setUp(self):
        super().setUp()
        self.calls = []
        self.video_status = ['AVAILABLE']
        patcher = patch('odoo.addons.medsos.services.linkedin.requests.request', side_effect=self._fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        sleeper = patch('odoo.addons.medsos.services.linkedin.time.sleep')
        sleeper.start()
        self.addCleanup(sleeper.stop)

    def _fake(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        action = kwargs.get('params', {}).get('action')
        if url.endswith('/oauth/v2/accessToken'):
            return _Resp({'access_token': 'AT-NEW', 'expires_in': 5184000})
        if url.endswith('/v2/userinfo'):
            return _Resp({'sub': 'abc123', 'name': 'Rofi Anto', 'picture': None})
        if '/rest/images' in url and action == 'initializeUpload':
            return _Resp({'value': {'uploadUrl': f'https://upload.test/i{len(self.calls)}',
                                    'image': f'urn:li:image:{len(self.calls)}'}})
        if '/rest/images/' in url:
            return _Resp({'status': 'AVAILABLE'})
        if '/rest/videos' in url and action == 'initializeUpload':
            return _Resp({'value': {
                'video': 'urn:li:video:V1', 'uploadToken': 'TOKEN',
                'uploadInstructions': [{'uploadUrl': 'https://upload.test/v1', 'firstByte': 0, 'lastByte': 3},
                                       {'uploadUrl': 'https://upload.test/v2', 'firstByte': 4, 'lastByte': 9}]}})
        if '/rest/videos' in url and action == 'finalizeUpload':
            return _Resp({})
        if '/rest/videos/' in url:
            status = self.video_status.pop(0) if len(self.video_status) > 1 else self.video_status[0]
            return _Resp({'status': status})
        if url.startswith('https://upload.test/v'):
            return _Resp(None, 200, {'ETag': f'etag-{url[-1]}'})
        if url.startswith('https://upload.test/'):
            return _Resp(None, 201)
        if url.endswith('/rest/posts'):
            return _Resp(None, 201, {'x-restli-id': 'urn:li:share:99'})
        return _Resp({'message': f'unexpected {url}', 'code': 'NOT_FOUND'}, 404)

    def _post(self, caption='Hello', media=(), **vals):
        post = self.env['medsos.post'].create(dict({
            'account_id': self.account.id, 'content_id': self.content.id, 'caption': caption}, **vals))
        for index, kind in enumerate(media):
            post.media_ids |= self.env['medsos.media'].create({
                'content_id': self.content.id, 'name': f'm{index}', 'media_type': kind,
                'external_url': f'https://example.com/m{index}'})
        return post

    def _publish(self, post):
        with patch.object(type(self.env['medsos.media']), '_get_binary', lambda s: (b'0123456789', 'x/y')):
            return self.account._get_connector().publish(post)

    def _posts_body(self):
        return [c for c in self.calls if c[1].endswith('/rest/posts')][-1][2]['json']

    def test_escape_commentary(self):
        self.assertEqual(escape_commentary('Hi (you) #Odoo_tag [x] a|b @me ~ * <b> {c} \\'),
                         'Hi \\(you\\) #Odoo\\_tag \\[x\\] a\\|b \\@me \\~ \\* \\<b\\> \\{c\\} \\\\')
        self.assertEqual(escape_commentary('# alone and #tag2'), '\\# alone and #tag2')
        self.assertEqual(escape_commentary(''), '')
        self.assertEqual(escape_commentary('https://a.com/x_y?q=1'), 'https://a.com/x\\_y?q=1')

    def test_authorize_url(self):
        oauth = LinkedInOAuth(self.platform)
        url = oauth.authorize_url('st', 'https://odoo.test/medsos/oauth/linkedin/callback')
        parsed = urlparse(url)
        query = parse_qs(parsed.query)
        self.assertEqual(f'{parsed.scheme}://{parsed.netloc}{parsed.path}',
                         'https://www.linkedin.com/oauth/v2/authorization')
        self.assertEqual(query['client_id'], ['CID'])
        self.assertEqual(query['scope'], ['openid profile w_member_social'])
        self.assertEqual(query['state'], ['st'])
        self.platform.sudo().app_secret = ''
        with self.assertRaises(MedsosApiError):
            oauth.authorize_url('st', 'https://odoo.test/cb')

    def test_connect_wizard_creates_the_account(self):
        self.account.unlink()
        wizard = self.env['medsos.connect.wizard'].create({'platform_id': self.platform.id})
        self.assertTrue(wizard.oauth_supported)
        action = wizard.action_start()
        self.assertTrue(action['url'].startswith('https://www.linkedin.com/oauth/v2/authorization'))
        wizard._oauth_finish('CODE')
        line = wizard.line_ids
        self.assertEqual((line.external_id, line.name, line.sudo().access_token),
                         ('abc123', 'Rofi Anto', 'AT-NEW'))
        token_call = [c for c in self.calls if c[1].endswith('/accessToken')][0]
        self.assertEqual(token_call[2]['data']['client_secret'], 'SEC')
        self.assertEqual(token_call[2]['data']['code'], 'CODE')
        wizard.action_add()
        account = self.env['medsos.account'].search([('platform_id', '=', self.platform.id)])
        self.assertEqual((account.external_id, account.state, account.username),
                         ('abc123', 'connected', 'Rofi Anto'))
        self.assertTrue(account.token_expiry > fields.Datetime.now() + timedelta(days=59))

    def test_publish_text_escapes_the_commentary(self):
        result = self._publish(self._post('Big news (soon) #odoo', link_url='https://a.com/p'))
        body = self._posts_body()
        self.assertEqual(body['author'], 'urn:li:person:abc123')
        self.assertEqual(body['commentary'], 'Big news \\(soon\\) #odoo\n\nhttps://a.com/p')
        self.assertNotIn('content', body)
        self.assertEqual(body['visibility'], 'PUBLIC')
        self.assertEqual(result['external_id'], 'urn:li:share:99')
        self.assertEqual(result['external_url'], 'https://www.linkedin.com/feed/update/urn:li:share:99/')
        headers = [c for c in self.calls if c[1].endswith('/rest/posts')][0][2]['headers']
        self.assertEqual(headers['Authorization'], 'Bearer AT')
        self.assertEqual(headers['X-Restli-Protocol-Version'], '2.0.0')
        self.assertEqual(headers['Linkedin-Version'], '202610')

    def test_publish_images(self):
        self._publish(self._post(media=['image']))
        self.assertEqual(list(self._posts_body()['content']), ['media'])
        self._publish(self._post(media=['image', 'image', 'image']))
        images = self._posts_body()['content']['multiImage']['images']
        self.assertEqual(len(images), 3)
        self.assertTrue(all(i['id'].startswith('urn:li:image:') for i in images))
        uploads = [c for c in self.calls if c[0] == 'PUT']
        self.assertEqual(len(uploads), 4)
        self.assertEqual(uploads[0][2]['data'], b'0123456789')

    def test_publish_video_uploads_parts_and_finalizes(self):
        self._publish(self._post(media=['video'], post_type='video'))
        self.assertEqual(self._posts_body()['content'], {'media': {'id': 'urn:li:video:V1'}})
        parts = [c for c in self.calls if c[1].startswith('https://upload.test/v')]
        self.assertEqual([c[2]['data'] for c in parts], [b'0123', b'456789'])
        self.assertNotIn('Authorization', parts[0][2]['headers'])
        finalize = [c for c in self.calls if c[2].get('params', {}).get('action') == 'finalizeUpload'][0]
        self.assertEqual(finalize[2]['json']['finalizeUploadRequest'], {
            'video': 'urn:li:video:V1', 'uploadToken': 'TOKEN', 'uploadedPartIds': ['etag-1', 'etag-2']})

    def test_publish_video_still_processing_resumes_later(self):
        self.video_status = ['PROCESSING']
        post = self._post(media=['video'], post_type='video')
        with self.assertRaises(MedsosPublishPending) as pending:
            self._publish(post)
        self.assertEqual(pending.exception.container_id, 'urn:li:video:V1')
        # next cron run: the video is known, nothing is uploaded again
        self.video_status = ['AVAILABLE']
        post.external_container_id = 'urn:li:video:V1'
        self.calls.clear()
        self._publish(post)
        self.assertFalse([c for c in self.calls if c[0] == 'PUT'])
        self.assertEqual(self._posts_body()['content']['media']['id'], 'urn:li:video:V1')

    def test_publish_video_processing_failed(self):
        self.video_status = ['PROCESSING_FAILED']
        with self.assertRaisesRegex(MedsosApiError, 'could not process the video'):
            self._publish(self._post(media=['video'], post_type='video'))

    def test_video_and_images_cannot_be_mixed(self):
        post = self._post(media=['video', 'image'])
        with self.assertRaisesRegex(UserError, 'either one video or images'):
            post._check_publishable()
        with self.assertRaises(MedsosApiError):
            self._publish(post)

    def test_api_error_message(self):
        def fail(method, url, **kwargs):
            return _Resp({'status': 403, 'code': 'ACCESS_DENIED', 'message': 'Not enough permissions'}, 403)
        with patch('odoo.addons.medsos.services.linkedin.requests.request', side_effect=fail):
            with self.assertRaisesRegex(MedsosApiError, 'ACCESS_DENIED - Not enough permissions'):
                self._publish(self._post('Hello'))

    def test_expired_token_asks_to_connect_again(self):
        self.account.token_expiry = fields.Datetime.now() - timedelta(days=1)
        with self.assertRaisesRegex(MedsosApiError, 'Connect the account again'):
            self._publish(self._post('Hello'))
        self.assertFalse([c for c in self.calls if c[1].endswith('/rest/posts')])

    def test_refresh_token_of_partners(self):
        self.account.write({'refresh_token': 'RT', 'token_expiry': fields.Datetime.now() - timedelta(hours=1)})
        self._publish(self._post('Hello'))  # refreshed first, then published
        self.assertEqual(self.account.sudo().access_token, 'AT-NEW')
        data = [c for c in self.calls if c[1].endswith('/accessToken')][0][2]['data']
        self.assertEqual((data['grant_type'], data['refresh_token']), ('refresh_token', 'RT'))

    def test_cron_does_not_touch_tokens_it_cannot_renew(self):
        self.account.token_expiry = fields.Datetime.now() + timedelta(days=3)
        with patch.object(self.env.cr, 'commit'):  # the cron commits after each account
            self.env['medsos.account']._cron_refresh_tokens()
            self.assertEqual(self.account.state, 'connected')
            self.assertFalse([c for c in self.calls if c[1].endswith('/accessToken')])
            self.account.token_expiry = fields.Datetime.now() - timedelta(days=1)
            self.env['medsos.account']._cron_refresh_tokens()
        self.assertEqual(self.account.state, 'error')
        self.assertIn('Connect the account again', self.account.last_error)

    def test_token_note_warns_before_expiry(self):
        self.account.token_expiry = fields.Datetime.now() + timedelta(days=3)
        self.assertEqual(self.account.token_status, 'expiring')
        self.assertIn('day', self.account.token_note)

    def test_no_insights(self):
        post = self._post('Hello', state='published', external_id='urn:li:share:99')
        with self.assertRaisesRegex(UserError, 'no statistics'):
            post.action_fetch_insights()
        self.assertFalse(self.env['medsos.post'].search([
            ('id', '=', post.id), ('platform_code', 'not in', NO_INSIGHT_PLATFORMS)]))

    def test_platform_and_generator_rules(self):
        self.assertEqual((self.platform.max_caption_length, self.platform.provider), (3000, 'linkedin'))
        wizard = self.env['medsos.generate.wizard'].create({'content_id': self.content.id, 'count': '2'})
        system, _user = wizard._build_prompts(self.platform)
        self.assertIn('LinkedIn', system)
        self.assertIn('at most 3000 characters', system)
        medias = self.env['medsos.media'].create([
            {'content_id': self.content.id, 'name': 'v', 'media_type': 'video', 'external_url': 'https://a/v'},
            {'content_id': self.content.id, 'name': 'i', 'media_type': 'image', 'external_url': 'https://a/i'}])
        selected, reasons = wizard._media_plan(medias, self.platform)
        self.assertEqual(selected, medias[0])
        self.assertIn('LinkedIn posts a single video', reasons[0][1])
