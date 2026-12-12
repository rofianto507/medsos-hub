from datetime import datetime, timedelta

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestDashboard(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Platform = cls.env['medsos.platform']
        cls.threads = Platform.search([('code', '=', 'threads')])
        cls.x = Platform.search([('code', '=', 'x')])
        Account = cls.env['medsos.account']
        cls.acc_threads = Account.create({
            'name': 'Dash Threads', 'platform_id': cls.threads.id, 'external_id': 'T', 'state': 'connected',
            'followers_count': 100})
        cls.acc_x = Account.create({
            'name': 'Dash X', 'platform_id': cls.x.id, 'external_id': 'X', 'state': 'connected',
            'followers_count': 50})
        cls.category = cls.env['medsos.content.category'].create({'name': 'Promo dash'})
        cls.content = cls.env['medsos.content'].create({'name': 'Dash content', 'category_id': cls.category.id})
        cls.today = fields.Date.context_today(cls.env['medsos.dashboard'])
        cls.dashboard = cls.env['medsos.dashboard']

    def _post(self, account, days_ago, reach=0, likes=0, comments=0, shares=0, hour=10, **vals):
        """A published post, ``days_ago`` days before today (UTC noon-ish, away from day borders)."""
        published = datetime.combine(self.today - timedelta(days=days_ago), datetime.min.time()).replace(hour=hour)
        post = self.env['medsos.post'].create(dict({
            'account_id': account.id, 'content_id': self.content.id, 'caption': 'Dash post',
            'state': 'published', 'external_id': f'E{days_ago}{reach}{likes}', 'published_date': published}, **vals))
        if reach or likes or comments or shares:
            self.env['medsos.post.insight'].create({
                'post_id': post.id, 'reach': reach, 'likes': likes, 'comments': comments, 'shares': shares})
        return post

    def _data(self, days=30, **kwargs):
        return self.dashboard.get_dashboard_data(
            date_from=self.today - timedelta(days=days - 1), date_to=self.today, **kwargs)

    # ── KPI ───────────────────────────────────────────────────────────
    def test_kpi_totals_and_rate(self):
        self._post(self.acc_threads, 1, reach=1000, likes=40, comments=10)
        self._post(self.acc_x, 2, reach=500, likes=20, shares=5)
        kpi = self._data(platform_id=False)['kpi']
        self.assertGreaterEqual(kpi['posts'], 2)
        data = self._data(account_id=self.acc_threads.id)['kpi']
        self.assertEqual((data['posts'], data['reach'], data['engagement']), (1, 1000, 50))
        self.assertEqual(data['engagement_rate'], 5.0)
        self.assertEqual((data['followers'], data['accounts']), (100, 1))

    def test_posts_without_reach_are_left_out_of_the_rate(self):
        self._post(self.acc_threads, 1, reach=200, likes=20)      # 10 %
        self._post(self.acc_threads, 2, likes=500)                # no base: counted in engagement only
        kpi = self._data(account_id=self.acc_threads.id)['kpi']
        self.assertEqual(kpi['engagement'], 520)
        self.assertEqual(kpi['engagement_rate'], 10.0)

    def test_period_filters_on_the_publish_date(self):
        self._post(self.acc_threads, 3, reach=100, likes=10)
        self._post(self.acc_threads, 40, reach=900, likes=90)   # outside the 30 days
        kpi = self._data(days=30, account_id=self.acc_threads.id)['kpi']
        self.assertEqual((kpi['posts'], kpi['reach']), (1, 100))
        wide = self._data(days=60, account_id=self.acc_threads.id)['kpi']
        self.assertEqual((wide['posts'], wide['reach']), (2, 1000))

    def test_unpublished_posts_do_not_count(self):
        self._post(self.acc_threads, 1, reach=100, likes=10, state='failed')
        self.assertEqual(self._data(account_id=self.acc_threads.id)['kpi']['posts'], 0)

    def test_delta_against_the_previous_period(self):
        self._post(self.acc_threads, 2, reach=200, likes=20)    # current: 7 days
        self._post(self.acc_threads, 9, reach=100, likes=10)    # previous 7 days
        delta = self._data(days=7, account_id=self.acc_threads.id)['kpi']['delta']
        self.assertEqual((delta['reach'], delta['posts'], delta['engagement']), (100.0, 0.0, 100.0))
        # nothing before: no comparison
        only = self._data(days=7, account_id=self.acc_x.id)['kpi']['delta']
        self.assertIsNone(only['reach'])

    def test_wrong_order_of_dates_is_swapped_and_range_is_capped(self):
        data = self.dashboard.get_dashboard_data(date_from=self.today, date_to=self.today - timedelta(days=5))
        self.assertEqual(data['date_from'], fields.Date.to_string(self.today - timedelta(days=5)))
        wide = self.dashboard.get_dashboard_data(date_from=self.today - timedelta(days=5000), date_to=self.today)
        span = (fields.Date.to_date(wide['date_to']) - fields.Date.to_date(wide['date_from'])).days
        self.assertLess(span, 3 * 366)

    # ── Sections ──────────────────────────────────────────────────────
    def test_by_platform_is_sorted_by_engagement(self):
        self._post(self.acc_threads, 1, reach=100, likes=5)
        self._post(self.acc_x, 1, reach=100, likes=50)
        rows = [r for r in self._data()['by_platform'] if r['id'] in (self.threads.id, self.x.id)]
        self.assertEqual([r['name'] for r in rows][:2], [self.x.name, self.threads.name])

    def test_trend_buckets_by_day_week_and_month(self):
        self._post(self.acc_threads, 1, reach=100, likes=10)
        trend = self._data(days=30, account_id=self.acc_threads.id)['trend']
        self.assertEqual((trend['unit'], len(trend['labels'])), ('day', 30))
        self.assertEqual((sum(trend['reach']), sum(trend['posts'])), (100, 1))
        self.assertEqual(self._data(days=120)['trend']['unit'], 'week')
        self.assertEqual(self._data(days=300)['trend']['unit'], 'month')

    def test_best_time_picks_the_cell_with_most_engagement(self):
        self._post(self.acc_threads, 1, reach=100, likes=5, hour=9)
        best = self._post(self.acc_threads, 2, reach=100, likes=80, hour=15)
        cells = self._data(account_id=self.acc_threads.id)['best_time']
        local = self.dashboard._local(best.published_date)
        self.assertEqual(cells['best'][:2], [local.hour, local.weekday()])
        self.assertEqual(cells['posts'], 2)

    def test_by_category_and_top_posts(self):
        top = self._post(self.acc_threads, 1, reach=100, likes=90)
        self._post(self.acc_threads, 2, reach=100, likes=3)
        data = self._data(account_id=self.acc_threads.id)
        self.assertEqual(data['by_category'][0]['name'], 'Promo dash')
        self.assertEqual(data['by_category'][0]['posts'], 2)
        self.assertEqual(data['top_posts'][0]['id'], top.id)
        self.assertLessEqual(len(data['top_posts']), 5)

    def test_sentiment_counts_labeled_comments(self):
        post = self._post(self.acc_threads, 1, reach=100, likes=1)
        Comment = self.env['medsos.post.comment']
        for index, sentiment in enumerate(('positive', 'positive', 'negative', False)):
            Comment.create({'post_id': post.id, 'external_id': f'c{index}', 'message': 'm',
                            'sentiment': sentiment})
        sentiment = self._data(account_id=self.acc_threads.id)['sentiment']
        self.assertEqual((sentiment['positive'], sentiment['negative'], sentiment['neutral']), (2, 1, 0))

    def test_queue_lists_scheduled_posts(self):
        self.env['medsos.post'].create({
            'account_id': self.acc_threads.id, 'content_id': self.content.id, 'caption': 'Soon',
            'state': 'scheduled', 'scheduled_date': fields.Datetime.now() + timedelta(hours=3)})
        queue = self._data(account_id=self.acc_threads.id)['queue']
        self.assertEqual(queue['scheduled'], 1)
        self.assertEqual([p['name'] for p in queue['upcoming']], ['Dash content - Dash Threads'])

    # ── Access ────────────────────────────────────────────────────────
    def test_only_medsos_users_can_open_the_dashboard(self):
        outsider = self.env['res.users'].create({
            'name': 'Outsider', 'login': 'dash_outsider', 'group_ids': [(6, 0, [self.env.ref('base.group_user').id])]})
        with self.assertRaises(AccessError):
            self.dashboard.with_user(outsider).get_dashboard_data()
        member = self.env['res.users'].create({
            'name': 'Member', 'login': 'dash_member',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id,
                                  self.env.ref('medsos.group_medsos_user').id])]})
        self.assertIn('kpi', self.dashboard.with_user(member).get_dashboard_data())

    # ── YouTube panel ─────────────────────────────────────────────────
    def _youtube(self, name='Panel Channel', subscribers=120):
        platform = self.env['medsos.platform'].search([('code', '=', 'youtube')])
        return self.env['medsos.account'].create({
            'name': name, 'platform_id': platform.id, 'external_id': f'YT-{name}', 'state': 'connected',
            'followers_count': subscribers, 'media_count': 7})

    def _video(self, channel, days_ago, views, likes=0, comments=0):
        post = self._post(channel, days_ago)
        self.env['medsos.post.insight'].create({
            'post_id': post.id, 'views': views, 'likes': likes, 'comments': comments})
        return post

    def test_youtube_panel_shows_each_channel_and_video_as_reported(self):
        first, second = self._youtube('Panel One', 500), self._youtube('Panel Two', 30)
        self._video(first, 3, views=1000, likes=50, comments=4)
        self._video(second, 1, views=200, likes=9, comments=1)
        panel = self._data()['youtube']
        channels = {c['name']: c for c in panel['channels']}
        self.assertEqual((channels['Panel One']['subscribers'], channels['Panel One']['published']), (500, 1))
        self.assertEqual((channels['Panel Two']['subscribers'], channels['Panel Two']['videos']), (30, 7))
        # newest first, every video with its own numbers: nothing is added up
        self.assertEqual([(v['account'], v['views'], v['likes'], v['comments']) for v in panel['videos']
                          if v['account'].startswith('Panel')],
                         [('Panel Two', 200, 9, 1), ('Panel One', 1000, 50, 4)])
        self.assertTrue(all(set(v) == {'id', 'title', 'account', 'date', 'views', 'likes', 'comments'}
                            for v in panel['videos']))
        self.assertNotIn('views', panel)
        self.assertNotIn('left_out_platforms', self._data())

    def test_youtube_never_enters_the_combined_numbers(self):
        self._post(self.acc_threads, 1, reach=1000, likes=40, comments=10)
        before = self._data(account_id=self.acc_threads.id)['kpi']
        self._video(self._youtube(), 1, views=5000, likes=300, comments=40)
        kpi = self._data()['kpi']
        self.assertEqual((before['reach'], before['views'], before['engagement']), (1000, 0, 50))
        for key in ('reach', 'views', 'engagement'):
            self.assertEqual(kpi[key], self._data(platform_id=False)['kpi'][key])
        # one more published post is counted (it is our own data), its numbers are not
        self.assertEqual(self._data(account_id=self.acc_threads.id)['kpi']['views'], before['views'])

    def test_youtube_panel_follows_the_filters(self):
        channel = self._youtube()
        self._video(channel, 2, views=10)
        platform = self.env['medsos.platform'].search([('code', '=', 'youtube')])
        self.assertTrue(self._data(platform_id=platform.id)['youtube'])
        self.assertTrue(self._data(account_id=channel.id)['youtube'])
        # another platform or another account: no YouTube panel
        self.assertIsNone(self._data(platform_id=self.threads.id)['youtube'])
        self.assertIsNone(self._data(account_id=self.acc_threads.id)['youtube'])
        # a period without video: the channel is shown, the list says so
        old = self._data(days=1)['youtube']
        self.assertEqual((len(old['channels']), old['videos'], old['published']), (1, [], 0))

    def test_no_youtube_panel_without_a_connected_channel(self):
        self.env['medsos.account'].search([('platform_code', '=', 'youtube')]).write({'state': 'disabled'})
        self.assertIsNone(self._data()['youtube'])

    def test_youtube_panel_lists_the_latest_videos_only(self):
        channel = self._youtube()
        for day in range(1, 11):
            self._video(channel, day, views=day)
        panel = self._data()['youtube']
        self.assertEqual((len(panel['videos']), panel['published']), (8, 10))

