import base64
import io

from PIL import Image

from odoo.exceptions import UserError
from odoo.tests import tagged

from .test_threads_tiktok import _ApiCase, _Resp

FB_GRAPH = 'https://graph.facebook.com'


@tagged('post_install', '-at_install')
class TestInstagramPageLogin(_ApiCase):
    """Instagram goes through its Facebook Page: "Continue with Facebook" lists the Instagram
    account next to the Page, and the Page token publishes to it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.facebook = cls.env['medsos.platform'].search([('code', '=', 'facebook')])
        cls.facebook.write({'app_id': 'METAAPP', 'app_secret': 'METASECRET', 'oauth_config_id': False})
        cls.platform = cls.env['medsos.platform'].search([('code', '=', 'instagram')])
        cls.account = cls.env['medsos.account'].create({
            'name': 'IG via Page', 'platform_id': cls.platform.id, 'external_id': '1784',
            'parent_external_id': 'PAGE1', 'state': 'connected', 'access_token': 'PAGETOKEN'})
        cls.content = cls.env['medsos.content'].create({'name': 'Instagram content'})

    def setUp(self):
        super().setUp()
        self.page_has_instagram = True
        self.refuse_instagram = False
        self.comments = {'data': []}
        self.env['ir.config_parameter'].sudo().set_param('medsos.public_base_url', 'https://erp.example.com')

    def _fake(self, method, url, kwargs):
        params = kwargs.get('params') or {}
        if url.endswith('/oauth/access_token'):
            return _Resp({'access_token': 'USERTOKEN'})
        if url.endswith('/me/accounts'):
            if self.refuse_instagram and 'instagram_business_account' in params.get('fields', ''):
                return _Resp({'error': {'message': '(#10) Application does not have permission'}}, 400)
            page = {'id': 'PAGE1', 'name': 'Kopi Senja', 'category': 'Cafe', 'access_token': 'PAGETOKEN',
                    'tasks': ['MANAGE']}
            if self.page_has_instagram and 'instagram_business_account' in params.get('fields', ''):
                page['instagram_business_account'] = {
                    'id': '1784', 'username': 'kopi', 'profile_picture_url': 'https://img/kopi'}
            return _Resp({'data': [page]})
        if url.endswith('/debug_token'):
            return _Resp({'data': {'granular_scopes': []}})
        if url.endswith('/me'):
            return _Resp({'id': 'FBUSER'})
        if url.endswith('/1784') and 'username' in params.get('fields', ''):
            return _Resp({'id': '1784', 'username': 'kopi', 'name': 'Kopi',
                          'followers_count': 10, 'follows_count': 2, 'media_count': 3})
        if url.endswith('/PAGE1') and 'followers_count' in params.get('fields', ''):
            return _Resp({'id': 'PAGE1', 'name': 'Kopi Senja', 'followers_count': 5})
        if url.endswith('/media') and method == 'POST':
            return _Resp({'id': 'C1'})
        if url.endswith('/C1'):
            return _Resp({'status_code': 'FINISHED'})
        if url.endswith('/media_publish'):
            return _Resp({'id': 'M1'})
        if url.endswith('/M1') and 'permalink' in params.get('fields', ''):
            return _Resp({'permalink': 'https://www.instagram.com/p/M1/', 'like_count': 4,
                          'comments_count': 1})
        if url.endswith('/M1/comments'):
            return _Resp(self.comments)
        if url.endswith('/M1/insights'):
            return _Resp({'data': [{'name': name, 'values': [{'value': value}]} for name, value in (
                ('reach', 50), ('saved', 2), ('shares', 1), ('views', 80), ('total_interactions', 8))]})
        return _Resp({'error': {'message': f'unexpected {url}'}}, 404)

    def _wizard(self):
        return self.env['medsos.connect.wizard'].create({'platform_id': self.facebook.id})

    def test_instagram_listed_next_to_its_page(self):
        wizard = self._wizard()
        wizard._oauth_finish('CODE')
        by_platform = {line.platform_id.code: line for line in wizard.line_ids}
        self.assertEqual(set(by_platform), {'facebook', 'instagram'})
        line = by_platform['instagram']
        self.assertEqual((line.external_id, line.name, line.parent_external_id, line.access_token),
                         ('1784', 'kopi', 'PAGE1', 'PAGETOKEN'))

    def test_page_without_instagram_gives_only_the_page(self):
        self.page_has_instagram = False
        wizard = self._wizard()
        wizard._oauth_finish('CODE')
        self.assertEqual(wizard.line_ids.mapped('platform_id.code'), ['facebook'])
        self.assertFalse(wizard.notice_message)  # a Page without Instagram is normal
        self.assertFalse(wizard.has_instagram)

    def test_refused_instagram_permissions_are_explained(self):
        self.refuse_instagram = True
        wizard = self._wizard()
        wizard._oauth_finish('CODE')
        self.assertEqual(wizard.line_ids.mapped('platform_id.code'), ['facebook'])
        self.assertIn('Instagram accounts could not be read', wizard.notice_message)

    def test_no_notice_when_the_instagram_account_is_found(self):
        wizard = self._wizard()
        wizard._oauth_finish('CODE')
        self.assertFalse(wizard.notice_message)
        self.assertTrue(wizard.has_instagram)

    def test_adding_creates_the_instagram_account(self):
        self.account.unlink()
        wizard = self._wizard()
        wizard._oauth_finish('CODE')
        wizard.action_add()
        account = self.env['medsos.account'].search([('platform_id', '=', self.platform.id),
                                                     ('external_id', '=', '1784')])
        self.assertEqual((account.access_token, account.state, account.parent_external_id,
                          account.fb_user_id), ('PAGETOKEN', 'connected', 'PAGE1', 'FBUSER'))

    def test_instagram_has_no_login_of_its_own(self):
        wizard = self.env['medsos.connect.wizard'].create({'platform_id': self.platform.id})
        self.assertFalse(wizard.oauth_supported)
        with self.assertRaises(Exception):
            wizard.action_start()

    def test_instagram_wizard_starts_the_facebook_login(self):
        wizard = self.env['medsos.connect.wizard'].create({'platform_id': self.platform.id})
        action = wizard.action_start_with_facebook()
        self.assertEqual(wizard.platform_code, 'facebook')
        self.assertTrue(action['url'].startswith('https://www.facebook.com/'))
        self.assertIn('client_id=METAAPP', action['url'])
        self.assertTrue(wizard.sudo().oauth_state)

    def test_publish_uses_the_page_token_on_the_facebook_host(self):
        media = self._media(self.content)
        post = self.env['medsos.post'].create({
            'account_id': self.account.id, 'content_id': self.content.id, 'caption': 'Hi',
            'media_ids': [(6, 0, media.ids)]})
        result = self.account._get_connector().publish(post)
        self.assertEqual(result['external_id'], 'M1')
        create = self._called('/1784/media', 'POST')[0]
        self.assertTrue(create[1].startswith(f'{FB_GRAPH}/v26.0/'))
        self.assertEqual(create[2]['data']['access_token'], 'PAGETOKEN')
        self.assertEqual(self._called('/1784/media_publish')[0][2]['data']['creation_id'], 'C1')

    def test_insights(self):
        post = self.env['medsos.post'].create({
            'account_id': self.account.id, 'content_id': self.content.id, 'caption': 'Hi',
            'external_id': 'M1'})
        values = self.account._get_connector().fetch_insights(post)
        self.assertEqual((values['likes'], values['reach'], values['saves'], values['views']),
                         (4, 50, 2, 80))

    def test_profile(self):
        profile = self.account._get_connector().fetch_profile()
        self.assertEqual((profile['external_id'], profile['username'], profile['followers_count']),
                         ('1784', 'kopi', 10))

    def test_platform_put_back_from_discarded_versions(self):
        self.platform.write({
            'api_base_url': 'https://graph.instagram.com',
            'auth_url': 'https://www.instagram.com/oauth/authorize',
            'token_url': 'https://custom.example/token',
            'scopes': 'instagram_basic,instagram_content_publish,instagram_manage_comments,'
                      'instagram_manage_insights',
            'note': 'Business or Creator account, no Facebook Page needed. Connect it with ...',
        })
        self.env['medsos.platform']._apply_instagram_page_login()
        self.assertEqual(self.platform.api_base_url, FB_GRAPH)
        self.assertEqual(self.platform.auth_url, 'https://www.facebook.com/v26.0/dialog/oauth')
        self.assertEqual(self.platform.token_url, 'https://custom.example/token')  # customized: kept
        self.assertIn('pages_show_list', self.platform.scopes)
        self.assertTrue(self.platform.note.startswith('Business/Creator account linked to a Facebook Page'))

    def test_customized_scopes_are_kept(self):
        self.platform.scopes = 'instagram_basic'
        self.env['medsos.platform']._apply_instagram_page_login()
        self.assertEqual(self.platform.scopes, 'instagram_basic')

    # ── Instagram accepts JPEG only: the other image formats are converted when the post is sent ──
    def _image(self, fmt='PNG', mode='RGBA', size=(40, 30), color=(255, 0, 0, 0), name='cover'):
        buffer = io.BytesIO()
        Image.new(mode, size, color).save(buffer, fmt)
        ext = {'PNG': 'png', 'JPEG': 'jpg', 'GIF': 'gif', 'BMP': 'bmp'}[fmt]
        return self.env['medsos.media'].create({
            'content_id': self.content.id, 'name': name, 'media_type': 'image',
            'file': base64.b64encode(buffer.getvalue()), 'file_name': f'{name}.{ext}'})

    def _post(self, media):
        return self.env['medsos.post'].create({
            'account_id': self.account.id, 'content_id': self.content.id, 'caption': 'Hi',
            'media_ids': [(6, 0, media.ids)]})

    def test_png_is_accepted_and_published_as_jpeg(self):
        media = self._image()
        post = self._post(media)
        post._check_publishable()  # no more "JPEG only" error
        self.assertTrue(post.media_ids._ensure_access_tokens(jpeg=True))  # copy created: commit needed
        self.account._get_connector().publish(post)
        url = self._called('/1784/media', 'POST')[0][2]['data']['image_url']
        copy = self.env['ir.attachment'].sudo().search([
            ('res_model', '=', 'medsos.media'), ('res_id', '=', media.id), ('description', '=', 'Medsos JPEG copy')])
        self.assertEqual((len(copy), copy.mimetype), (1, 'image/jpeg'))
        self.assertIn(f'/web/content/{copy.id}/cover.jpg?access_token={copy.access_token}', url)
        self.assertEqual(media._get_attachment().mimetype, 'image/png')  # the original is untouched

    def test_transparency_is_laid_on_white(self):
        media = self._image(color=(255, 0, 0, 0))
        image = Image.open(io.BytesIO(media._jpeg_attachment().raw))
        self.assertEqual(image.format, 'JPEG')
        self.assertTrue(all(channel > 240 for channel in image.getpixel((5, 5))))

    def test_jpeg_is_left_alone(self):
        media = self._image('JPEG', 'RGB', color=(0, 0, 255), name='photo')
        self.assertEqual(media._jpeg_attachment(), media._get_attachment())
        self.assertFalse(media.sudo()._jpeg_copy_exists())

    def test_gif_and_bmp_are_converted(self):
        for fmt, mode, color in (('BMP', 'RGB', (1, 2, 3)), ('GIF', 'P', 5)):
            media = self._image(fmt, mode, color=color, name=fmt.lower())
            self.assertEqual(media._jpeg_attachment().mimetype, 'image/jpeg')

    def test_the_copy_is_made_again_when_the_image_changes(self):
        media = self._image()
        first = media._jpeg_attachment()
        self.assertEqual(media._jpeg_attachment(), first)  # kept
        buffer = io.BytesIO()
        Image.new('RGBA', (60, 20), (0, 255, 0, 255)).save(buffer, 'PNG')
        media.file = base64.b64encode(buffer.getvalue())
        second = media._jpeg_attachment()
        self.assertNotEqual(second, first)
        copies = self.env['ir.attachment'].sudo().search([
            ('res_model', '=', 'medsos.media'), ('res_id', '=', media.id), ('description', '=', 'Medsos JPEG copy')])
        self.assertEqual(copies, second)  # the old copy is removed

    def test_other_platforms_keep_the_original_file(self):
        media = self._image()
        self.assertIn('/web/content/%d/' % media._get_attachment().id, media._get_public_url())

    def test_a_file_that_cannot_be_converted_is_refused(self):
        media = self._image()
        media._get_attachment().sudo().write({'mimetype': 'image/svg+xml'})
        with self.assertRaises(UserError):
            media._jpeg_attachment()
        with self.assertRaisesRegex(UserError, 'Instagram accepts JPEG images'):
            self._post(media)._check_publishable()

    def test_comments_are_read_with_their_replies(self):
        post = self.env['medsos.post'].create({
            'account_id': self.account.id, 'content_id': self.content.id, 'caption': 'Hi',
            'external_id': 'M1', 'state': 'published'})
        self.assertTrue(post.supports_comments)
        self.comments = {'data': [
            {'id': 'c1', 'text': 'Mantap', 'username': 'ann', 'timestamp': '2026-11-23T10:00:00+0000',
             'like_count': 2, 'replies': {'data': [
                 {'id': 'c1r1', 'text': 'Terima kasih', 'username': 'kopi',
                  'timestamp': '2026-11-23T11:00:00+0000', 'like_count': 0}]}},
            {'id': 'c2', 'text': 'Harga?', 'username': 'bob', 'timestamp': '2026-11-23T12:00:00+0000'}]}
        comments = self.account._get_connector().fetch_comments(post)
        self.assertEqual([(c['external_id'], c['parent_external_id']) for c in comments],
                         [('c1', None), ('c1r1', 'c1'), ('c2', None)])
        self.assertEqual((comments[0]['author_name'], comments[0]['reply_count'], comments[0]['like_count']),
                         ('ann', 1, 2))
        call = self._called('/M1/comments')[0]
        self.assertTrue(call[1].startswith(f'{FB_GRAPH}/v26.0/'))
        self.assertEqual(call[2]['params']['access_token'], 'PAGETOKEN')
