import base64

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged
from odoo.tools.misc import file_open

CODES = ('facebook', 'instagram', 'threads', 'x', 'tiktok')


@tagged('post_install', '-at_install')
class TestMedsosGenerator(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Platform = cls.env['medsos.platform']
        cls.accounts = cls.env['medsos.account']
        for code in CODES:
            platform = Platform.search([('code', '=', code)])
            cls.accounts |= cls.accounts.create({
                'name': f'Test {code}', 'platform_id': platform.id,
                'external_id': f'ext_{code}', 'username': f'user_{code}', 'state': 'connected',
            })
        cls.hashtags = cls.env['medsos.hashtag'].create([{'name': f'#Tag{i}'} for i in range(12)])
        with file_open('medsos/static/description/icon.png', 'rb') as f:
            png = base64.b64encode(f.read())
        cls.content = cls.env['medsos.content'].create({
            'name': 'Grand Opening Promo',
            'summary': 'Big discount up to 50% for all products this weekend only. ' * 8,
            'body': '<p>Long body text</p>' * 5,
            'source_url': 'https://example.com/promo',
            'cta': 'Visit us now!',
            'hashtag_ids': [(6, 0, cls.hashtags.ids)],
            'target_account_ids': [(6, 0, cls.accounts.ids)],
            'media_ids': [(0, 0, {'name': 'img1', 'file': png, 'file_name': 'a.png'}),
                          (0, 0, {'name': 'img2', 'file': png, 'file_name': 'b.png'})],
        })

    def _account(self, code):
        return self.accounts.filtered(lambda a: a.platform_code == code)

    def test_master_data(self):
        self.assertEqual(self.env['medsos.platform'].search_count([('code', 'in', CODES)]), 5)
        self.assertEqual(self.hashtags[0].name, 'Tag0', 'Hashtag must be stored without #')
        self.assertTrue(self.content.code.startswith('CNT/'))

    def test_generate_posts_respects_limits(self):
        wizard = self.env['medsos.generate.wizard'].create({
            'content_id': self.content.id,
            'scheduled_date': '2030-01-01 08:00:00',
            'interval_minutes': 30,
            'auto_schedule': True,
        })
        self.assertEqual(len(wizard.account_ids), 5)
        wizard.action_generate_preview()
        self.assertEqual(len(wizard.line_ids), 5)
        for line in wizard.line_ids:
            self.assertLessEqual(line.char_count, line.char_limit)
        action = wizard.action_create_posts()
        posts = self.env['medsos.post'].search(action['domain'])
        self.assertEqual(len(posts), 5)
        self.assertTrue(all(p.state == 'scheduled' for p in posts))
        self.assertEqual(len(set(posts.mapped('scheduled_date'))), 5, 'Posts must be spread in time')
        x_post = posts.filtered(lambda p: p.platform_code == 'x')
        self.assertLessEqual(len(x_post.caption), 280)
        self.assertLessEqual(x_post.caption.count('#'), 2)
        self.assertEqual(self.content.state, 'ready')

    def test_engagement_computation(self):
        post = self.env['medsos.post'].create({
            'account_id': self._account('facebook').id, 'content_id': self.content.id,
            'caption': 'Hello', 'state': 'published', 'external_id': '123',
        })
        self.env['medsos.post.insight'].create({
            'post_id': post.id, 'reach': 1000, 'impressions': 1500,
            'likes': 50, 'comments': 10, 'shares': 5, 'saves': 5,
        })
        self.assertEqual(post.engagement, 70)
        self.assertAlmostEqual(post.engagement_rate, 7.0)
        self.assertEqual(self.content.total_reach, 1000)
        self.assertAlmostEqual(self.content.avg_engagement_rate, 7.0)

    def test_instagram_requires_media(self):
        post = self.env['medsos.post'].create({
            'account_id': self._account('instagram').id,
            'caption': 'Only text', 'scheduled_date': '2030-01-01 08:00:00',
        })
        with self.assertRaises(UserError):
            post.action_schedule()

    def test_media_public_url(self):
        url = self.content.media_ids[0]._get_public_url()
        self.assertIn('/web/content/', url)
        self.assertIn('access_token=', url)
