import importlib.util
import re

from odoo.tests import HttpCase, tagged
from odoo.tools import file_open, file_path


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

    def _texts(self):
        return {path: self.url_open(path).text
                for path in ('/medsos', '/medsos/privacy', '/medsos/terms', '/medsos/data-deletion')}

    def _set_operator(self, name, email):
        params = self.env['ir.config_parameter'].sudo()
        params.set_param('medsos.operator_name', name)
        params.set_param('medsos.contact_email', email)

    def test_the_pages_name_the_company_of_the_installation(self):
        self._set_operator(False, False)
        self.env.ref('base.main_company').write({'name': 'Buyer & Co', 'email': 'privacy@buyer.example'})
        texts = self._texts()
        for path, text in texts.items():
            self.assertIn('Operated by Buyer &amp; Co.', text, path)
            self.assertIn('mailto:privacy@buyer.example', text, path)
            # nothing of the publisher of the module on the server of a buyer
            self.assertNotIn('Sel Studio', text, path)
            self.assertNotIn('selstudio', text, path)
        self.assertIn('operated by Buyer &amp; Co, helps', texts['/medsos/privacy'])

    def test_the_operator_of_the_settings_comes_first(self):
        self._set_operator('Agency <One>', 'help@agency.example')
        texts = self._texts()
        self.assertIn('operated by Agency &lt;One&gt;, helps', texts['/medsos/privacy'])
        self.assertIn('mailto:help@agency.example', texts['/medsos/terms'])

    def test_without_an_email_no_empty_contact_is_shown(self):
        self._set_operator(False, False)
        self.env.ref('base.main_company').email = False
        self.assertNotIn('mailto:', self.url_open('/medsos/terms').text)

    def test_the_migration_keeps_the_pages_of_earlier_databases(self):
        path = file_path('medsos/migrations/19.0.1.2.0/post-migrate.py')
        spec = importlib.util.spec_from_file_location('medsos_post_migrate', path)
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)
        params = self.env['ir.config_parameter'].sudo()
        self._set_operator(False, 'kept@example.com')
        script.migrate(self.env.cr, '19.0.1.1.0')
        self.assertEqual(params.get_param('medsos.operator_name'), 'Sel Studio')
        self.assertEqual(params.get_param('medsos.contact_email'), 'kept@example.com')

    def test_the_store_page_has_no_external_link(self):
        with file_open('medsos/static/description/index.html') as page:
            html = page.read()
        self.assertFalse(re.findall(r'(?:href|src)="(?!mailto:)(?:https?:)?//[^"]*"', html))

    def test_every_page_shows_the_name_and_icon_of_the_app_at_the_top(self):
        for path, text in self._texts().items():
            header = re.search(r'<header>.*?</header>', text, re.S).group(0)
            self.assertIn('src="/medsos/static/description/icon.png"', header, path)
            self.assertIn('Medsos Hub</a>', header, path)
            self.assertIn('rel="icon" type="image/png" href="/medsos/static/description/favicon.png"', text, path)

