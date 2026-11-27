from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install')
class TestPublicPages(HttpCase):

    def test_home_page_needs_no_login_and_does_not_redirect(self):
        response = self.url_open('/medsos', allow_redirects=False)
        self.assertEqual(response.status_code, 200)
        for text in ('Medsos Hub', 'YouTube API Services', 'href="/medsos/privacy"', 'href="/medsos/terms"',
                     'https://www.youtube.com/t/terms'):
            self.assertIn(text, response.text)

    def test_legal_pages_link_to_the_home_page(self):
        for path in ('/medsos/privacy', '/medsos/terms', '/medsos/data-deletion'):
            response = self.url_open(path, allow_redirects=False)
            self.assertEqual(response.status_code, 200, path)
            self.assertIn('href="/medsos"', response.text, path)
