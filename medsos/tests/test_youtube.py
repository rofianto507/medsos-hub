import json
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from lxml import etree

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tools.safe_eval import datetime, safe_eval

from odoo.addons.medsos.services.base import MedsosApiError
from odoo.addons.medsos.services.youtube import YouTubeOAuth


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


def _comment(cid, text, parent=None):
    return {'id': cid, 'snippet': {'textOriginal': text, 'authorDisplayName': 'Ann',
                                   'publishedAt': '2026-11-16T10:30:00Z', 'likeCount': 2,
                                   **({'parentId': parent} if parent else {})}}


@tagged('post_install', '-at_install')
class TestYouTube(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.platform = cls.env['medsos.platform'].search([('code', '=', 'youtube')])
        cls.platform.sudo().write({'app_id': ' CID ', 'app_secret': ' SEC '})
        cls.account = cls.env['medsos.account'].create({
            'name': 'My Channel', 'platform_id': cls.platform.id, 'external_id': 'UC123',
            'state': 'connected', 'access_token': 'AT', 'refresh_token': 'RT',
            'token_expiry': fields.Datetime.now() + timedelta(minutes=50)})
        cls.content = cls.env['medsos.content'].create({'name': 'YouTube test'})

    def setUp(self):
        super().setUp()
        self.calls = []
        self.upload_error = None
        self.revoke_fails = False
        patcher = patch('odoo.addons.medsos.services.base.requests.request', side_effect=self._fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _fake(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        if url == 'https://oauth2.googleapis.com/revoke':
            if self.revoke_fails:
                return _Resp({'error': 'invalid_token'}, 400)
            return _Resp(None)
        if url == 'https://oauth2.googleapis.com/token':
            if kwargs['data']['grant_type'] == 'refresh_token':
                return _Resp({'access_token': 'AT-REFRESHED', 'expires_in': 3599})
            return _Resp({'access_token': 'AT-NEW', 'refresh_token': 'RT-NEW', 'expires_in': 3599})
        if url.endswith('/youtube/v3/channels'):
            return _Resp({'items': [{'id': 'UC123', 'snippet': {
                'title': 'My Channel', 'customUrl': '@mychannel',
                'thumbnails': {'default': {'url': 'https://img/a.png'}}},
                'statistics': {'subscriberCount': '120', 'videoCount': '7'}}]})
        if url.endswith('/upload/youtube/v3/videos'):
            if self.upload_error:
                return _Resp({'error': {'code': 403, 'message': 'The request cannot be completed.',
                                        'errors': [{'reason': self.upload_error}]}}, 403)
            return _Resp(None, 200, {'Location': 'https://upload.test/session1'})
        if url == 'https://upload.test/session1':
            return _Resp({'id': 'VID1', 'status': {'privacyStatus': 'public'}})
        if url.endswith('/youtube/v3/videos'):
            return _Resp({'items': [{'statistics': {'viewCount': '90', 'likeCount': '9', 'commentCount': '3'}}]})
        if url.endswith('/youtube/v3/commentThreads'):
            return _Resp({'items': [
                {'snippet': {'totalReplyCount': 1, 'topLevelComment': _comment('c1', 'Great!')},
                 'replies': {'comments': [_comment('c1.r1', 'Thanks', 'c1')]}},
                {'snippet': {'totalReplyCount': 2, 'topLevelComment': _comment('c2', 'Nice')},
                 'replies': {'comments': [_comment('c2.r1', 'one', 'c2')]}},
            ]})
        if url.endswith('/youtube/v3/comments'):
            return _Resp({'items': [_comment('c2.r1', 'one', 'c2'), _comment('c2.r2', 'two', 'c2')]})
        return _Resp({'error': {'message': f'unexpected {url}'}}, 404)

    def _post(self, caption='Hello', media=('video',), **vals):
        post = self.env['medsos.post'].create(dict({
            'account_id': self.account.id, 'content_id': self.content.id, 'caption': caption,
            'post_type': 'reel'}, **vals))
        for index, kind in enumerate(media):
            post.media_ids |= self.env['medsos.media'].create({
                'content_id': self.content.id, 'name': f'm{index}', 'media_type': kind,
                'external_url': f'https://example.com/m{index}'})
        return post

    def _publish(self, post, mimetype='video/mp4'):
        with patch.object(type(self.env['medsos.media']), '_get_binary', lambda s: (b'0123456789', mimetype)):
            return self.account._get_connector().publish(post)

    def test_authorize_url_asks_for_a_refresh_token(self):
        self.platform.sudo().scopes = False  # the default scopes of the connector
        url = YouTubeOAuth(self.platform).authorize_url('st', 'https://odoo.test/medsos/oauth/youtube/callback')
        parsed = urlparse(url)
        query = parse_qs(parsed.query)
        self.assertEqual(f'{parsed.scheme}://{parsed.netloc}{parsed.path}',
                         'https://accounts.google.com/o/oauth2/v2/auth')
        self.assertEqual(query['client_id'], ['CID'])
        self.assertEqual(query['access_type'], ['offline'])
        self.assertEqual(query['prompt'], ['consent'])
        self.assertEqual(query['scope'], ['https://www.googleapis.com/auth/youtube.force-ssl'])
        self.assertNotIn('include_granted_scopes', query)
        self.platform.sudo().app_secret = ''
        with self.assertRaises(MedsosApiError):
            YouTubeOAuth(self.platform).authorize_url('st', 'https://odoo.test/cb')

    def test_connect_wizard_creates_the_account(self):
        self.account.unlink()
        wizard = self.env['medsos.connect.wizard'].create({'platform_id': self.platform.id})
        self.assertTrue(wizard.oauth_supported)
        self.assertTrue(wizard.action_start()['url'].startswith('https://accounts.google.com/'))
        wizard._oauth_finish('CODE')
        line = wizard.line_ids
        self.assertEqual((line.external_id, line.name, line.sudo().access_token, line.sudo().refresh_token),
                         ('UC123', 'My Channel', 'AT-NEW', 'RT-NEW'))
        wizard.action_add()
        account = self.env['medsos.account'].search([('platform_id', '=', self.platform.id)])
        self.assertEqual((account.external_id, account.state), ('UC123', 'connected'))
        self.assertTrue(account.token_expiry > fields.Datetime.now() + timedelta(minutes=50))

    def test_no_refresh_token_is_refused(self):
        with patch('odoo.addons.medsos.services.base.requests.request',
                   return_value=_Resp({'access_token': 'A', 'expires_in': 3599})):
            with self.assertRaises(MedsosApiError):
                YouTubeOAuth(self.platform).user_token('CODE', 'https://odoo.test/cb')

    def test_fetch_profile(self):
        values = self.account._get_connector().fetch_profile()
        self.assertEqual((values['external_id'], values['username'], values['followers_count'],
                          values['media_count']), ('UC123', '@mychannel', 120, 7))
        self.assertEqual(values['profile_url'], 'https://www.youtube.com/@mychannel')

    def test_expiring_token_is_renewed_first(self):
        self.account.token_expiry = fields.Datetime.now() + timedelta(minutes=2)
        self.account._get_connector().fetch_profile()
        self.assertEqual(self.account.sudo().access_token, 'AT-REFRESHED')
        self.assertEqual(self.account.sudo().refresh_token, 'RT')  # Google keeps the same one
        channel_call = [c for c in self.calls if c[1].endswith('/channels')][0]
        self.assertEqual(channel_call[2]['headers']['Authorization'], 'Bearer AT-REFRESHED')

    def test_revoked_refresh_token_gives_a_clear_message(self):
        self.account.token_expiry = fields.Datetime.now() - timedelta(minutes=1)
        error = {'error': 'invalid_grant', 'error_description': 'Token has been expired or revoked.'}
        with patch('odoo.addons.medsos.services.base.requests.request', return_value=_Resp(error, 400)):
            with self.assertRaises(MedsosApiError) as ctx:
                self.account._get_connector().fetch_profile()
        self.assertIn('Connect the account again', str(ctx.exception))

    def test_publish_short(self):
        result = self._publish(self._post('Big news (soon)\nSecond line #odoo', link_url='https://a.com/p'))
        session = [c for c in self.calls if c[1].endswith('/upload/youtube/v3/videos')][0]
        self.assertEqual(session[2]['params'], {'uploadType': 'resumable', 'part': 'snippet,status'})
        self.assertEqual(session[2]['headers']['X-Upload-Content-Length'], '10')
        self.assertEqual(session[2]['headers']['Authorization'], 'Bearer AT')
        body = session[2]['json']
        self.assertEqual(body['snippet']['title'], 'Big news (soon)')
        self.assertTrue(body['snippet']['description'].endswith('#Shorts'))
        self.assertIn('https://a.com/p', body['snippet']['description'])
        self.assertEqual(body['status']['privacyStatus'], 'public')
        self.assertFalse(body['status']['selfDeclaredMadeForKids'])
        upload = [c for c in self.calls if c[1] == 'https://upload.test/session1'][0]
        self.assertEqual((upload[0], upload[2]['data']), ('PUT', b'0123456789'))
        self.assertEqual(upload[2]['headers']['Content-Type'], 'video/mp4')
        self.assertEqual(result['external_id'], 'VID1')
        self.assertEqual(result['external_url'], 'https://www.youtube.com/shorts/VID1')

    def test_regular_video_and_privacy(self):
        result = self._publish(self._post('A long video', post_type='video', youtube_privacy='unlisted'),
                               mimetype='application/octet-stream')
        session = [c for c in self.calls if c[1].endswith('/upload/youtube/v3/videos')][0]
        self.assertEqual(session[2]['json']['status']['privacyStatus'], 'unlisted')
        self.assertNotIn('#Shorts', session[2]['json']['snippet']['description'])
        self.assertEqual(session[2]['headers']['X-Upload-Content-Type'], 'video/mp4')
        self.assertEqual(result['external_url'], 'https://www.youtube.com/watch?v=VID1')

    def test_title_is_the_first_line_cut_at_100(self):
        post = self._post('x' * 150 + '\nrest')
        title = self.account._get_connector()._title(post)
        self.assertEqual(len(title), 100)
        self.assertTrue(title.endswith('…'))
        self.assertEqual(self.account._get_connector()._title(self._post('a <b> c')), 'a b c')

    def test_quota_error_is_explained(self):
        self.upload_error = 'quotaExceeded'
        with self.assertRaises(MedsosApiError) as ctx:
            self._publish(self._post())
        self.assertIn('quota', str(ctx.exception))

    def test_video_is_required(self):
        with self.assertRaises(MedsosApiError):
            self._publish(self._post(media=()))
        with self.assertRaises(Exception):
            self._post(media=('image',)).action_publish_now()  # the platform does not take images

    def test_insights(self):
        post = self._post()
        post.external_id = 'VID1'
        result = self.account._get_connector().fetch_insights(post)
        self.assertEqual((result['views'], result['likes'], result['comments']), (90, 9, 3))
        call = [c for c in self.calls if c[1].endswith('/youtube/v3/videos')][0]
        self.assertEqual(call[2]['params'], {'part': 'statistics', 'id': 'VID1'})

    def test_comments_with_all_replies(self):
        post = self._post()
        post.external_id = 'VID1'
        self.assertTrue(post.supports_comments)
        comments = self.account._get_connector().fetch_comments(post)
        self.assertEqual([c['external_id'] for c in comments], ['c1', 'c1.r1', 'c2', 'c2.r1', 'c2.r2'])
        self.assertEqual(comments[0]['reply_count'], 1)
        self.assertEqual(comments[1]['parent_external_id'], 'c1')
        self.assertEqual(comments[0]['message'], 'Great!')
        self.assertEqual(comments[0]['created_time'].isoformat(), '2026-11-16T10:30:00')
        self.assertEqual(comments[0]['permalink_url'], 'https://www.youtube.com/watch?v=VID1&lc=c1')

    def test_generate_wizard_posts_one_video_and_no_images(self):
        video = self.env['medsos.media'].create({
            'content_id': self.content.id, 'name': 'v', 'media_type': 'video', 'external_url': 'https://e.com/v'})
        video2 = video.copy({'name': 'v2'})
        image = self.env['medsos.media'].create({
            'content_id': self.content.id, 'name': 'i', 'media_type': 'image', 'external_url': 'https://e.com/i'})
        wizard = self.env['medsos.generate.wizard']
        media, reasons = wizard._media_plan(video | video2 | image, self.platform)
        self.assertEqual(media, video)
        self.assertEqual(len(reasons), 2)
        self.assertEqual(wizard._auto_post_type(media, self.platform), 'reel')

    def _token_badge(self, user=None):
        self.env.flush_all()
        self.env.invalidate_all()
        account = self.account.with_user(user) if user else self.account
        return account.token_status, account.token_note

    def test_the_expiry_of_a_self_renewed_token_is_not_announced(self):
        for delta in (timedelta(minutes=50), timedelta(hours=-3)):
            self.account.sudo().token_expiry = fields.Datetime.now() + delta
            self.assertEqual(self._token_badge(), ('valid', False), delta)
        partner = new_test_user(self.env, login='badge-partner', groups='medsos.group_medsos_user')
        self.assertEqual(self._token_badge(partner), ('valid', False))

    def test_the_expiry_of_the_refresh_token_is_still_announced(self):
        # Google gives the refresh token 7 days while the app is in "Testing"
        self.account.sudo().refresh_token_expiry = fields.Datetime.now() + timedelta(days=3, hours=1)
        status, note = self._token_badge()
        self.assertEqual(status, 'expiring')
        self.assertIn('3', note)
        self.account.sudo().refresh_token_expiry = fields.Datetime.now() - timedelta(days=1)
        self.assertEqual(self._token_badge()[0], 'expired')

    def test_without_a_refresh_token_the_access_token_expiry_counts(self):
        self.account.sudo().write({'refresh_token': False,
                                   'token_expiry': fields.Datetime.now() - timedelta(minutes=1)})
        self.assertEqual(self._token_badge()[0], 'expired')

    def test_other_platforms_keep_their_expiry_warning(self):
        platform = self.env['medsos.platform'].search([('code', '=', 'facebook')])
        account = self.env['medsos.account'].create({
            'name': 'Page', 'platform_id': platform.id, 'external_id': 'BADGE-PAGE', 'access_token': 'PT',
            'refresh_token': 'unused', 'token_expiry': fields.Datetime.now() - timedelta(days=1)})
        self.assertEqual(account.token_status, 'expired')

    def test_token_filters_leave_self_renewed_accounts_out(self):
        self.account.sudo().token_expiry = fields.Datetime.now() - timedelta(hours=3)
        arch = self.env.ref('medsos.view_medsos_account_search').arch
        domain = etree.fromstring(arch).find(".//filter[@name='token_expired']").get('domain')
        found = self.env['medsos.account'].search(safe_eval(domain, {'datetime': datetime}))
        self.assertNotIn(self.account, found)

    # ── Disconnecting and retention ───────────────────────────────────
    def _post_with_youtube_data(self, fetched_days_ago=0):
        post = self.env['medsos.post'].create({
            'account_id': self.account.id, 'content_id': self.content.id, 'caption': 'Hello',
            'external_id': 'VID1', 'state': 'published'})
        self.env['medsos.post.insight'].create({'post_id': post.id, 'views': 90, 'likes': 9})
        self.env['medsos.post.comment'].create({'post_id': post.id, 'external_id': 'c1', 'message': 'Hi'})
        post.write({'response_summary': 'Good',
                    'comments_fetched_date': fields.Datetime.now() - timedelta(days=fetched_days_ago)})
        self.account.write({'followers_count': 120, 'media_count': 7})
        return post

    def _revocations(self):
        return [c for c in self.calls if c[1] == 'https://oauth2.googleapis.com/revoke']

    def _assert_youtube_data_deleted(self, post):
        self.assertFalse(post.comment_ids)
        self.assertFalse(post.insight_ids)
        self.assertFalse(post.response_summary)
        self.assertEqual((post.views, post.likes), (0, 0))

    def test_archiving_revokes_the_access_and_deletes_the_data(self):
        post = self._post_with_youtube_data()
        self.account.action_archive()
        self.assertEqual(self._revocations()[0][2]['data'], {'token': 'RT'})
        account = self.account.sudo()
        self.assertFalse(account.access_token or account.refresh_token or account.token_expiry)
        self.assertEqual((account.followers_count, account.media_count, account.state), (0, 0, 'disabled'))
        self._assert_youtube_data_deleted(post)
        self.assertEqual((post.caption, post.external_id), ('Hello', 'VID1'))

    def test_data_is_deleted_even_when_google_refuses_the_revocation(self):
        post = self._post_with_youtube_data()
        self.revoke_fails = True
        self.account.action_archive()
        self.assertFalse(self.account.sudo().refresh_token)
        self._assert_youtube_data_deleted(post)

    def test_deleting_an_account_revokes_the_access(self):
        self.account.unlink()
        self.assertEqual(len(self._revocations()), 1)

    def test_other_changes_do_not_disconnect(self):
        post = self._post_with_youtube_data()
        self.account.write({'name': 'Renamed'})
        self.account.action_disable()
        self.assertFalse(self._revocations())
        self.assertTrue(post.comment_ids and post.insight_ids)

    def _partner(self, login='medsos-partner', **kwargs):
        return new_test_user(self.env, login=login, groups='medsos.group_medsos_user', **kwargs)

    def test_a_partner_can_disconnect_the_channel_of_their_company(self):
        post = self._post_with_youtube_data()
        self.account.with_user(self._partner()).action_disconnect()
        self.assertEqual(self._revocations()[0][2]['data'], {'token': 'RT'})
        account = self.account.sudo()
        self.assertFalse(account.access_token or account.refresh_token or account.token_expiry)
        self.assertEqual((account.state, account.token_status, account.active), ('disabled', 'none', True))
        self._assert_youtube_data_deleted(post)

    def test_a_partner_still_cannot_archive_or_edit_accounts(self):
        post = self._post_with_youtube_data()
        account = self.account.with_user(self._partner())
        for change in (account.action_archive, lambda: account.write({'name': 'Mine'}), account.unlink):
            with self.assertRaises(AccessError):
                change()
        self.assertFalse(self._revocations())
        self.assertEqual(self.account.sudo().refresh_token, 'RT')
        self.assertTrue(post.comment_ids and post.insight_ids)

    def test_a_partner_cannot_disconnect_another_company(self):
        post = self._post_with_youtube_data()
        company = self.env['res.company'].create({'name': 'Other partner'})
        outsider = self._partner('medsos-outsider', company_id=company.id,
                                 company_ids=[fields.Command.set(company.ids)])
        with self.assertRaises(AccessError):
            self.account.with_user(outsider).action_disconnect()
        self.assertFalse(self._revocations())
        self.assertEqual(self.account.sudo().refresh_token, 'RT')
        self.assertTrue(post.comment_ids)

    def test_users_without_medsos_access_cannot_disconnect(self):
        user = new_test_user(self.env, login='medsos-nobody', groups='base.group_user')
        with self.assertRaises(AccessError):
            self.account.with_user(user).action_disconnect()
        self.assertFalse(self._revocations())

    def test_disconnecting_or_archiving_other_platforms_removes_the_tokens(self):
        platform = self.env['medsos.platform'].search([('code', '=', 'facebook')])
        for index, method in enumerate(('action_disconnect', 'action_archive')):
            account = self.env['medsos.account'].create({
                'name': f'Page {index}', 'platform_id': platform.id, 'external_id': f'PAGE-{index}',
                'state': 'connected', 'access_token': 'PT', 'followers_count': 5,
                'token_expiry': fields.Datetime.now() + timedelta(days=30)})
            getattr(account, method)()
            self.assertFalse(account.sudo().access_token or account.sudo().token_expiry, method)
            # only YouTube data has to be removed with the access
            self.assertEqual((account.state, account.followers_count), ('disabled', 5), method)
        self.assertFalse(self._revocations())

    def test_old_comments_are_deleted_but_statistics_stay_while_authorized(self):
        post = self._post_with_youtube_data(fetched_days_ago=31)
        self.env['medsos.account']._cron_purge_youtube_data()
        self.assertFalse(post.comment_ids)
        self.assertFalse(post.response_summary)
        self.assertTrue(post.insight_ids)
        self.assertEqual(self.account.sudo().refresh_token, 'RT')

    def test_recent_comments_are_kept(self):
        post = self._post_with_youtube_data(fetched_days_ago=5)
        self.env['medsos.account']._cron_purge_youtube_data()
        self.assertTrue(post.comment_ids and post.insight_ids)

    def test_data_is_deleted_when_authorization_was_not_renewed_for_30_days(self):
        post = self._post_with_youtube_data()
        self.account.sudo().write({'state': 'error',
                                   'token_expiry': fields.Datetime.now() - timedelta(days=31)})
        self.env['medsos.account']._cron_purge_youtube_data()
        self.assertFalse(self.account.sudo().refresh_token)
        self._assert_youtube_data_deleted(post)

    def test_the_daily_cron_purges_too(self):
        post = self._post_with_youtube_data(fetched_days_ago=31)
        self.env['medsos.account'].search([('id', '!=', self.account.id)]).write({'state': 'draft'})
        with patch.object(self.env.cr, 'commit'):
            self.env['medsos.account']._cron_refresh_tokens()
        self.assertFalse(post.comment_ids)

    def test_outdated_quota_note_is_replaced(self):
        old = ('Mine. An upload costs 1,600 units of the 10,000 units a day (about 6 videos a day). Videos '
               'of a project that Google has not verified can be forced to private. Keep.')
        self.platform.write({'note': old})
        self.env['medsos.platform']._apply_youtube_note()
        self.assertTrue(self.platform.note.startswith('Mine. By default Google allows 100 uploads'))
        self.assertTrue(self.platform.note.endswith('Keep.'))

    # ── No derived metrics, nothing combined ──────────────────────────
    def test_no_engagement_is_computed(self):
        post = self._post_with_youtube_data()
        self.assertEqual((post.likes, post.views), (9, 90))
        self.assertEqual((post.engagement, post.engagement_rate), (0, 0.0))
        self.assertFalse(post.allows_derived_metrics)

    def test_comments_cannot_be_analyzed(self):
        post = self._post_with_youtube_data()
        with patch('odoo.addons.medsos.models.medsos_post.get_llm') as llm:
            try:
                post.action_analyze_comments()
                self.fail('analysis must be refused')
            except UserError as e:
                self.assertIn('YouTube', str(e))
        llm.assert_not_called()

    def test_dashboard_counts_the_post_but_not_its_numbers(self):
        post = self._post_with_youtube_data()
        post.published_date = fields.Datetime.now()
        data = self.env['medsos.dashboard'].get_dashboard_data(account_id=self.account.id)
        kpi = data['kpi']
        self.assertEqual((kpi['posts'], kpi['views'], kpi['engagement'], kpi['followers']), (1, 0, 0, 0))
        self.assertFalse(data['top_posts'] or data['by_platform'] or data['by_category'])
        self.assertEqual(sum(data['sentiment'].values()), 0)
        self.assertEqual(kpi['accounts'], 0)
        # its numbers are shown in their own panel, as YouTube reports them
        panel = data['youtube']
        self.assertEqual([c['name'] for c in panel['channels']], ['My Channel'])
        self.assertEqual((panel['videos'][0]['views'], panel['videos'][0]['likes'],
                          panel['videos'][0]['comments']), (90, 9, 0))

    def test_dashboard_counts_the_accounts_of_the_follower_total_only(self):
        self.account.followers_count = 9000
        platform = self.env['medsos.platform'].search([('code', '=', 'facebook')])
        self.env['medsos.account'].create({
            'name': 'Counted Page', 'platform_id': platform.id, 'external_id': 'COUNTED-PAGE',
            'state': 'connected', 'followers_count': 40})
        counted = self.env['medsos.account'].search(
            [('state', '!=', 'disabled'), ('platform_code', '!=', 'youtube')])
        kpi = self.env['medsos.dashboard'].get_dashboard_data()['kpi']
        self.assertEqual((kpi['accounts'], kpi['followers']),
                         (len(counted), sum(counted.mapped('followers_count'))))

    # ── Sums of lists, pivot tables and graphs ────────────────────────
    def _facebook_page(self, followers=40):
        platform = self.env['medsos.platform'].search([('code', '=', 'facebook')])
        return self.env['medsos.account'].create({
            'name': 'Sum Page', 'platform_id': platform.id, 'external_id': 'SUM-PAGE',
            'state': 'connected', 'followers_count': followers})

    def test_groups_and_pivots_add_up_the_other_platforms_only(self):
        page = self._facebook_page()
        facebook = self.env['medsos.post'].create({
            'account_id': page.id, 'content_id': self.content.id, 'caption': 'x', 'state': 'published',
            'external_id': 'SUM-FB', 'published_date': fields.Datetime.now()})
        self.env['medsos.post.insight'].create({'post_id': facebook.id, 'views': 100, 'likes': 10})
        self._post_with_youtube_data()  # YouTube: 90 views, 9 likes
        Post = self.env['medsos.post']
        domain = [('id', 'in', (facebook | self.env['medsos.post'].search(
            [('account_id', '=', self.account.id)])).ids)]
        # by platform: the group of YouTube adds nothing up, whatever the measure
        groups = dict((code, (views, likes)) for code, views, likes in Post._read_group(
            domain, ['platform_code'], ['views:sum', 'likes:sum']))
        self.assertEqual(groups['facebook'], (100, 10))
        self.assertFalse(any(groups['youtube']))
        # without grouping (the "Total" row of a pivot table): the other platforms only
        total = Post._read_group(domain, [], ['views:sum', 'likes:sum', 'engagement_rate:avg'])[0]
        self.assertEqual(total[:2], (100, 10))
        # the post itself still shows its own numbers
        self.assertEqual(self.env['medsos.post'].search([('account_id', '=', self.account.id)]).views, 90)

    def test_followers_of_youtube_are_not_added_to_those_of_other_platforms(self):
        self.account.followers_count = 9000
        page = self._facebook_page(followers=40)
        Account = self.env['medsos.account']
        domain = [('id', 'in', (self.account | page).ids)]
        self.assertEqual(Account._read_group(domain, [], ['followers_count:sum'])[0][0], 40)
        self.assertEqual(Account.search(domain).filtered(lambda a: a == self.account).followers_count, 9000)

    def test_totals_of_content_and_generated_content_leave_youtube_out(self):
        post = self._post_with_youtube_data()
        post.published_date = fields.Datetime.now()
        self.assertEqual((post.views, post.likes), (90, 9))
        generated = self.env['medsos.generated'].create({
            'content_id': self.content.id, 'platform_id': self.platform.id, 'caption': 'x'})
        post.generated_id = generated
        self.assertEqual((generated.total_views, generated.total_likes, generated.total_comments), (0, 0, 0))
        self.content.invalidate_recordset()
        self.assertEqual(self.content.total_views, 0)

    def test_posts_menu_has_no_pivot_and_public_response_leaves_youtube_out(self):
        self.assertNotIn('pivot', self.env.ref('medsos.action_medsos_post').view_mode)
        self.assertNotIn('graph', self.env.ref('medsos.action_medsos_post').view_mode)
        post = self._post_with_youtube_data()
        comments = self.env['medsos.post.comment'].search([('post_id', '=', post.id)])
        self.assertTrue(comments)
        action = self.env.ref('medsos.action_medsos_post_comment')
        self.assertFalse(comments.filtered_domain(safe_eval(action.domain)))

    def test_analytics_actions_leave_youtube_out(self):
        post = self._post_with_youtube_data()
        for xmlid, record in (('medsos.action_medsos_post_performance', post),
                              ('medsos.action_medsos_post_insight', post.insight_ids)):
            action = self.env.ref(xmlid)
            domain = safe_eval(action.domain)
            self.assertFalse(record.filtered_domain(domain), xmlid)

    def test_upgrade_removes_what_was_derived_before(self):
        post = self._post_with_youtube_data()
        post.comment_ids.sentiment = 'positive'
        post.insight_ids.impressions = 90
        self.env.cr.execute('UPDATE medsos_post_insight SET engagement = 12, engagement_rate = 13 '
                            'WHERE id = %s', [post.insight_ids.id])
        post.insight_ids.invalidate_recordset()
        self.env['medsos.post']._apply_derived_metric_rules()
        self.assertFalse(post.comment_ids.sentiment)
        self.assertFalse(post.response_summary)
        self.assertEqual((post.insight_ids.impressions, post.insight_ids.engagement,
                          post.insight_ids.engagement_rate), (0, 0, 0.0))
        self.assertTrue(post.comment_ids)

    def test_former_default_scopes_are_reduced_to_one(self):
        base = 'https://www.googleapis.com/auth/youtube'
        platform = self.platform.sudo()
        for former in (f'{base}.upload {base}.readonly {base}.force-ssl', f'{base}.upload {base}.readonly'):
            platform.scopes = former
            self.env['medsos.platform']._apply_youtube_scope()
            self.assertEqual(platform.scopes, f'{base}.force-ssl')
        platform.scopes = f'{base}.force-ssl {base}-nology'
        self.env['medsos.platform']._apply_youtube_scope()
        self.assertEqual(platform.scopes, f'{base}.force-ssl {base}-nology')

