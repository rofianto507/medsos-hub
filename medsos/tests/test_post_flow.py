from datetime import datetime, timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.medsos.services.base import MedsosApiError, MedsosPublishPending


class _FakeConnector:
    """Stands in for the API connector: each call answers with the next prepared outcome."""

    def __init__(self):
        self.publish_outcomes = []   # dict (result), or an exception to raise
        self.insight_outcomes = []
        self.comment_outcomes = []
        self.published = []

    @staticmethod
    def _next(outcomes, default):
        outcome = outcomes.pop(0) if len(outcomes) > 1 else (outcomes[0] if outcomes else default)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def publish(self, post):
        self.published.append((post.id, post.external_container_id))
        return dict(self._next(self.publish_outcomes, {'external_id': 'EXT1', 'external_url': 'https://x/1',
                                                       'raw': {'ok': True}}))

    def fetch_insights(self, post):
        return dict(self._next(self.insight_outcomes, {'likes': 1}))

    def fetch_comments(self, post, limit=500):
        return list(self._next(self.comment_outcomes, []))


@tagged('post_install', '-at_install')
class TestPostFlow(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.platform = cls.env['medsos.platform'].search([('code', '=', 'threads')])
        cls.account = cls.env['medsos.account'].create({
            'name': 'Flow account', 'platform_id': cls.platform.id, 'external_id': 'T1',
            'state': 'connected', 'access_token': 'AT'})
        cls.content = cls.env['medsos.content'].create({'name': 'Flow content'})

    def setUp(self):
        super().setUp()
        # the crons work on every post of the database: set the real ones aside (rolled back at the end)
        self.env['medsos.post'].search([('state', 'in', ('scheduled', 'publishing', 'published'))]).write(
            {'state': 'cancelled'})
        self.fake = _FakeConnector()
        patcher = patch.object(type(self.env['medsos.account']), '_get_connector', lambda s: self.fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _post(self, **vals):
        return self.env['medsos.post'].create(dict({
            'account_id': self.account.id, 'content_id': self.content.id, 'caption': 'Hello',
            'post_type': 'text'}, **vals))

    def _logs(self, post, action=None):
        return post.log_ids.filtered(lambda l: not action or l.action == action)

    # ── Publish ───────────────────────────────────────────────────────
    def test_publish_success(self):
        post = self._post()
        self.assertTrue(post._publish())
        self.assertEqual((post.state, post.external_id, post.external_url), ('published', 'EXT1', 'https://x/1'))
        self.assertTrue(post.published_date)
        log = self._logs(post, 'publish')
        self.assertEqual((log.status, len(log)), ('success', 1))
        self.assertIn('"ok": true', log.response)

    def test_publish_api_error_marks_the_post_failed(self):
        self.fake.publish_outcomes = [MedsosApiError('boom')]
        post = self._post()
        self.assertFalse(post._publish())
        self.assertEqual((post.state, post.error_message, post.retry_count), ('failed', 'boom', 1))
        self.assertEqual(self._logs(post, 'publish').status, 'error')
        # a failed post can be tried again
        self.fake.publish_outcomes = [{'external_id': 'EXT2', 'external_url': False, 'raw': None}]
        self.assertTrue(post._publish())
        self.assertEqual((post.state, post.external_id, post.error_message), ('published', 'EXT2', False))

    def test_publish_pending_keeps_the_container_and_resumes(self):
        self.fake.publish_outcomes = [MedsosPublishPending('still processing', container_id='C9'),
                                      {'external_id': 'EXT3', 'external_url': False, 'raw': None}]
        post = self._post()
        self.assertFalse(post._publish())
        self.assertEqual((post.state, post.external_container_id), ('publishing', 'C9'))
        self.assertEqual(self._logs(post, 'publish').status, 'info')
        self.assertTrue(post._publish())
        self.assertEqual(self.fake.published[-1], (post.id, 'C9'))  # the second try sees the container
        self.assertEqual(post.state, 'published')

    def test_publish_now_guards_and_notification(self):
        post = self._post()
        action = post.action_publish_now()
        self.assertEqual(action['params']['type'], 'success')
        with self.assertRaises(UserError):  # already published
            post.action_publish_now()
        self.fake.publish_outcomes = [MedsosApiError('nope')]
        failed = self._post()
        action = failed.action_publish_now()
        self.assertEqual((action['params']['type'], action['params']['sticky']), ('danger', True))
        self.assertIn('nope', action['params']['message'])

    def test_publish_refuses_a_disconnected_account_or_empty_post(self):
        self.account.state = 'error'
        with self.assertRaises(UserError):
            self._post().action_publish_now()
        self.account.state = 'connected'
        with self.assertRaises(UserError):
            self._post(caption=False).action_publish_now()
        self.assertFalse(self.fake.published)

    def test_over_limit_caption_is_refused(self):
        post = self._post(caption='x' * (self.platform.max_caption_length + 1))
        self.assertTrue(post.is_over_limit)
        with self.assertRaises(UserError):
            post.action_publish_now()

    # ── Schedule / cancel / reset ─────────────────────────────────────
    def test_schedule_needs_a_date_and_a_draft(self):
        post = self._post()
        with self.assertRaises(UserError):
            post.action_schedule()
        post.scheduled_date = fields.Datetime.now() + timedelta(hours=1)
        post.action_schedule()
        self.assertEqual(post.state, 'scheduled')
        with self.assertRaises(UserError):  # not a draft any more
            post.action_schedule()

    def test_cancel_and_reset(self):
        post = self._post(state='failed', error_message='x', external_container_id='C1')
        post.action_reset_draft()
        self.assertEqual((post.state, post.error_message, post.external_container_id), ('draft', False, False))
        post.action_cancel()
        self.assertEqual(post.state, 'cancelled')
        published = self._post()
        published._publish()
        with self.assertRaises(UserError):
            published.action_cancel()
        with self.assertRaises(UserError):
            published.action_reset_draft()

    # ── Cron: publish ─────────────────────────────────────────────────
    def test_cron_publishes_only_due_posts(self):
        now = fields.Datetime.now()
        due = self._post(state='scheduled', scheduled_date=now - timedelta(minutes=5))
        later = self._post(state='scheduled', scheduled_date=now + timedelta(hours=2))
        draft = self._post(scheduled_date=now - timedelta(minutes=5))
        with patch.object(self.env.cr, 'commit'):
            self.env['medsos.post']._cron_publish_scheduled()
        self.assertEqual((due.state, later.state, draft.state), ('published', 'scheduled', 'draft'))

    def test_cron_resumes_posts_still_publishing(self):
        post = self._post(state='publishing', external_container_id='C5')
        with patch.object(self.env.cr, 'commit'):
            self.env['medsos.post']._cron_publish_scheduled()
        self.assertEqual(self.fake.published, [(post.id, 'C5')])
        self.assertEqual(post.state, 'published')

    def test_cron_one_failure_does_not_stop_the_others(self):
        now = fields.Datetime.now()
        bad = self._post(state='scheduled', scheduled_date=now - timedelta(minutes=9))
        good = self._post(state='scheduled', scheduled_date=now - timedelta(minutes=8))
        self.fake.publish_outcomes = [MedsosApiError('first fails'), {'external_id': 'OK', 'raw': None}]
        with patch.object(self.env.cr, 'commit'):
            self.env['medsos.post']._cron_publish_scheduled()
        self.assertEqual((bad.state, good.state), ('failed', 'published'))
        self.assertEqual(bad.error_message, 'first fails')

    def test_cron_marks_a_post_failed_when_it_is_no_longer_publishable(self):
        post = self._post(state='scheduled', scheduled_date=fields.Datetime.now() - timedelta(minutes=1))
        self.account.state = 'error'
        with patch.object(self.env.cr, 'commit'):
            self.env['medsos.post']._cron_publish_scheduled()
        self.assertEqual(post.state, 'failed')
        self.assertIn('not connected', post.error_message)
        self.assertEqual(self._logs(post, 'publish').status, 'error')

    # ── Insights ──────────────────────────────────────────────────────
    def _published(self, **vals):
        return self._post(state='published', external_id='E1', published_date=fields.Datetime.now(), **vals)

    def test_fetch_insights_creates_a_snapshot_with_engagement(self):
        self.account.followers_count = 500
        post = self._published()
        self.fake.insight_outcomes = [{'views': 1000, 'likes': 40, 'comments': 6, 'shares': 4,
                                       'unknown_metric': 9, 'raw': {'a': 1}}]
        insight = post._fetch_insights()
        self.assertEqual((insight.views, insight.likes, insight.followers_count), (1000, 40, 500))
        self.assertEqual((insight.engagement, round(insight.engagement_rate, 1)), (50, 5.0))
        self.assertEqual((post.views, post.engagement), (1000, 50))

    def test_same_numbers_only_refresh_the_snapshot(self):
        post = self._published()
        self.fake.insight_outcomes = [{'views': 10, 'likes': 1}]
        first = post._fetch_insights()
        first.date = fields.Datetime.now() - timedelta(days=1)
        again = post._fetch_insights()
        self.assertEqual(again, first)
        self.assertEqual(len(post.insight_ids), 1)
        self.assertGreater(first.date, fields.Datetime.now() - timedelta(minutes=1))
        self.fake.insight_outcomes = [{'views': 20, 'likes': 1}]
        post._fetch_insights()
        self.assertEqual(len(post.insight_ids), 2)
        self.assertEqual(post.views, 20)

    def test_insight_error_is_logged_and_raised(self):
        post = self._published()
        self.fake.insight_outcomes = [MedsosApiError('metric gone')]
        try:  # (assertRaises would undo the log written by the call)
            post._fetch_insights()
            self.fail('the error must be raised')
        except MedsosApiError:
            pass
        log = self._logs(post, 'insight')
        self.assertEqual((log.status, log.message), ('error', 'metric gone'))

    def test_fetch_insights_action_reports_unsupported_and_errors(self):
        draft = self._post()
        with self.assertRaises(UserError):
            draft.action_fetch_insights()
        post = self._published()
        self.fake.insight_outcomes = [MedsosApiError('metric gone')]
        action = post.action_fetch_insights()
        self.assertEqual(action['params']['type'], 'warning')
        self.assertIn('metric gone', action['params']['message'])

    def test_cron_insights_skips_old_unsupported_and_unpublished(self):
        recent = self._published()
        old = self._published()
        old.published_date = fields.Datetime.now() - timedelta(days=90)
        no_id = self._post(state='published', published_date=fields.Datetime.now())
        linkedin = self.env['medsos.platform'].search([('code', '=', 'linkedin')])
        linkedin_account = self.env['medsos.account'].create({
            'name': 'LI', 'platform_id': linkedin.id, 'external_id': 'L1', 'state': 'connected',
            'access_token': 'AT'})
        li_post = self.env['medsos.post'].create({
            'account_id': linkedin_account.id, 'content_id': self.content.id, 'caption': 'x',
            'state': 'published', 'external_id': 'urn:li:share:1', 'published_date': fields.Datetime.now()})
        self.fake.insight_outcomes = [{'views': 5}]
        with patch.object(self.env.cr, 'commit'):
            self.env['medsos.post']._cron_fetch_insights()
        self.assertTrue(recent.insight_ids)
        self.assertFalse(old.insight_ids | no_id.insight_ids | li_post.insight_ids)

    def test_cron_insights_keeps_going_after_an_error(self):
        first, second = self._published(), self._published()
        self.fake.insight_outcomes = [MedsosApiError('x'), {'views': 7}]
        with patch.object(self.env.cr, 'commit'), patch.object(self.env.cr, 'rollback'):
            self.env['medsos.post']._cron_fetch_insights()
        self.assertEqual((len(first.insight_ids), len(second.insight_ids)), (0, 1))
        # the real rollback of the cron drops the log of the failed fetch: the cron writes it again
        self.assertTrue(self._logs(first, 'insight').filtered(lambda l: l.status == 'error'))

    # ── Comments ──────────────────────────────────────────────────────
    @staticmethod
    def _comment(cid, text, parent=None, likes=0):
        return {'external_id': cid, 'parent_external_id': parent, 'message': text, 'author_name': 'Ann',
                'created_time': datetime(2026, 11, 16, 10, 0), 'like_count': likes, 'reply_count': 0,
                'permalink_url': None}

    def test_fetch_comments_stores_links_and_updates(self):
        post = self._published()
        self.fake.comment_outcomes = [[self._comment('c1', 'Great'), self._comment('c1r', 'Thanks', 'c1')]]
        self.assertEqual(post._fetch_comments(), 2)
        reply = post.comment_ids.filtered(lambda c: c.external_id == 'c1r')
        self.assertEqual(reply.parent_id.external_id, 'c1')
        self.assertTrue(post.comments_fetched_date)
        # known comments are refreshed, only the new one counts
        self.fake.comment_outcomes = [[self._comment('c1', 'Great', likes=5), self._comment('c1r', 'Thanks', 'c1'),
                                       self._comment('c2', 'New one')]]
        self.assertEqual(post._fetch_comments(), 1)
        self.assertEqual(len(post.comment_ids), 3)
        self.assertEqual(post.comment_ids.filtered(lambda c: c.external_id == 'c1').like_count, 5)

    def test_comment_error_is_logged_and_raised(self):
        post = self._published()
        self.fake.comment_outcomes = [MedsosApiError('no permission')]
        try:
            post._fetch_comments()
            self.fail('the error must be raised')
        except MedsosApiError:
            pass
        self.assertEqual(self._logs(post, 'comment').status, 'error')

    def test_only_some_platforms_read_comments(self):
        self.assertTrue(self._post().supports_comments)  # threads
        x = self.env['medsos.platform'].search([('code', '=', 'x')])
        account = self.env['medsos.account'].create({
            'name': 'X', 'platform_id': x.id, 'external_id': 'X1', 'state': 'connected', 'access_token': 'AT'})
        post = self.env['medsos.post'].create({
            'account_id': account.id, 'content_id': self.content.id, 'caption': 'x'})
        self.assertFalse(post.supports_comments)
