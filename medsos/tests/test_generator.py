import base64
import json
from unittest.mock import patch

from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged
from odoo.tools.misc import file_open

from odoo.addons.medsos.services.base import MedsosApiError
from odoo.addons.medsos.services.llm import LLMClient, parse_variants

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
        cls.fb_extra = cls.accounts.create({
            'name': 'Test facebook 2', 'platform_id': Platform.search([('code', '=', 'facebook')]).id,
            'external_id': 'ext_facebook_2', 'state': 'connected',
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
            'media_ids': [(0, 0, {'name': 'img1', 'file': png, 'file_name': 'a.png'}),
                          (0, 0, {'name': 'img2', 'file': png, 'file_name': 'b.png'})],
        })

    def _account(self, code):
        return self.accounts.filtered(lambda a: a.platform_code == code)

    def test_master_data(self):
        self.assertEqual(self.env['medsos.platform'].search_count([('code', 'in', CODES)]), 5)
        self.assertEqual(self.hashtags[0].name, 'Tag0', 'Hashtag must be stored without #')
        self.assertTrue(self.content.code.startswith('CNT/'))

    def _fake_llm(self, system, user, max_tokens=4096):
        """Stand-in for the LLM: one distinct caption per requested variant."""
        count = int(user.rsplit('Write ', 1)[1].split(' ', 1)[0])
        return json.dumps({'variants': [{'caption': f'Variant {i} #odoo'} for i in range(1, count + 1)]})

    def _generate(self, count=2):
        wizard = self.env['medsos.generate.wizard'].create({'content_id': self.content.id, 'count': str(count)})
        self.assertFalse(wizard.platform_ids, 'No platform is preselected')
        wizard.platform_ids = self.accounts.platform_id
        with patch.object(LLMClient, 'complete', side_effect=self._fake_llm),                 patch('odoo.addons.medsos.wizard.generate_wizard.get_llm',
                      return_value=LLMClient('anthropic', 'test-model', 'key')):
            wizard.action_generate_preview()
        self.assertEqual(len(wizard.line_ids), 5 * count)
        action = wizard.action_create_generated()
        return self.env['medsos.generated'].search(action['domain'])

    def test_generate_variants_per_platform(self):
        generated = self._generate(count=3)
        self.assertEqual(len(generated), 15)
        for code in CODES:
            variants = generated.filtered(lambda g: g.platform_code == code)
            self.assertEqual(sorted(variants.mapped('variant_no')), [1, 2, 3])
        self.assertFalse(generated.post_ids, 'Generating must not create posts yet')
        self.assertTrue(all(g.state == 'draft' and g.ai_model == 'test-model' for g in generated))
        self.assertEqual(self.content.state, 'ready')
        # links only for platforms with clickable links
        for g in generated:
            self.assertEqual(bool(g.link_url), g.platform_id.support_link)

    def test_prompt_follows_platform_rules(self):
        wizard = self.env['medsos.generate.wizard'].create({
            'content_id': self.content.id, 'count': '4', 'instruction': 'Mention the weekend only.'})
        x = self.env['medsos.platform'].search([('code', '=', 'x')])
        system, user = wizard._build_prompts(x)
        self.assertIn('exactly 4 different caption variants for X', system)
        self.assertIn('at most 280 characters', system)
        self.assertIn('Grand Opening Promo', user)
        self.assertIn('Mention the weekend only.', user)
        self.assertIn('same language as the source content', system)
        wizard.language_id = self.env['res.lang']._lang_get('en_US')
        self.assertIn('Write the captions in English', wizard._build_prompts(x)[0])
        x.ai_prompt = 'CUSTOM PROMPT'
        self.assertTrue(wizard._build_prompts(x)[0].startswith('CUSTOM PROMPT'))

    def test_parse_variants(self):
        fenced = '```json' + chr(10) + '{"variants": [{"caption": " A "}, {"caption": "B"}]}' + chr(10) + '```'
        self.assertEqual(parse_variants(fenced), ['A', 'B'])
        self.assertEqual(parse_variants('Here: {"variants": [{"caption": "A"}]} done'), ['A'])
        with self.assertRaises(MedsosApiError):
            parse_variants('not json at all')

    def test_generate_requires_api_key(self):
        self.env['ir.config_parameter'].sudo().set_param('medsos.llm_api_key', '')
        wizard = self.env['medsos.generate.wizard'].create({'content_id': self.content.id})
        with self.assertRaises(UserError):
            wizard.action_generate_preview()

    def test_publish_only_to_same_platform(self):
        fb_gen = self._generate(count=1).filtered(lambda g: g.platform_code == 'facebook')
        wizard = self.env['medsos.publish.wizard'].create({'generated_id': fb_gen.id})
        mine = self._account('facebook') | self.fb_extra
        self.assertLessEqual(mine, wizard.account_ids)
        self.assertEqual(set(wizard.account_ids.mapped('platform_code')), {'facebook'},
                         'Only Facebook accounts are proposed')
        wizard.write({'account_ids': [(6, 0, mine.ids)],
                      'scheduled_date': '2030-01-01 08:00:00', 'interval_minutes': 30})
        action = wizard.action_confirm()
        posts = self.env['medsos.post'].search(action['params']['next']['domain'])
        self.assertEqual(len(posts), 2)
        self.assertTrue(all(p.platform_code == 'facebook' and p.state == 'scheduled' for p in posts))
        self.assertEqual(len(set(posts.mapped('scheduled_date'))), 2, 'Posts must be spread in time')
        self.assertEqual(fb_gen.state, 'scheduled')
        # wrong platform is rejected, both by the wizard and by the model
        with self.assertRaises(UserError):
            self.env['medsos.publish.wizard'].create({
                'generated_id': fb_gen.id, 'account_ids': [(6, 0, self._account('x').ids)],
                'scheduled_date': '2030-01-01 08:00:00',
            }).action_confirm()
        with self.assertRaises(ValidationError):
            self.env['medsos.post'].create({
                'generated_id': fb_gen.id, 'account_id': self._account('x').id, 'caption': 'x',
            })
        # accounts that already have an active post cannot be used twice
        again = self.env['medsos.publish.wizard'].create({
            'generated_id': fb_gen.id, 'account_ids': [(6, 0, self.fb_extra.ids)],
            'scheduled_date': '2030-01-01 08:00:00',
        })
        with self.assertRaises(UserError):
            again.action_confirm()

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
        icp = self.env['ir.config_parameter'].sudo()
        icp.set_param('medsos.public_base_url', 'https://medsos.example.com')
        url = self.content.media_ids[0]._get_public_url()
        self.assertTrue(url.startswith('https://medsos.example.com/web/content/'))
        self.assertIn('access_token=', url)
        # platforms cannot download from a local address
        icp.set_param('medsos.public_base_url', 'http://localhost:8069')
        with self.assertRaises(UserError):
            self.content.media_ids[0]._get_public_url()
