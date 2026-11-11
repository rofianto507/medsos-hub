import base64
import hashlib
import json
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

import requests

from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged
from odoo.tools.misc import file_open

from odoo.addons.medsos.services import llm as llm_module
from odoo.addons.medsos.services.base import MedsosApiError
from odoo.addons.medsos.services.llm import CUSTOM_MODEL, LLMClient
from odoo.addons.medsos.services.meta import _fb_url
from odoo.addons.medsos.services.x import XOAuth


def _response(status=200, data=None, text=''):
    response = MagicMock()
    response.status_code = status
    response.text = text or json.dumps(data or {})
    response.json.return_value = data if data is not None else {}
    return response


@tagged('post_install', '-at_install')
class TestLLMClient(TransactionCase):

    def setUp(self):
        super().setUp()
        self.client = LLMClient('anthropic', 'test-model', 'key')

    def test_retry_on_server_error_then_success(self):
        responses = [_response(503), _response(500), _response(200, {'ok': True})]
        with patch.object(llm_module.requests, 'request', side_effect=responses) as request, \
                patch.object(llm_module.time, 'sleep') as sleep:
            data = self.client._request('post', 'https://x.test', {})
        self.assertEqual(data, {'ok': True})
        self.assertEqual(request.call_count, 3)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [2, 5])

    def test_retry_gives_up_after_all_delays(self):
        responses = [_response(503, {'error': {'message': 'overloaded'}}) for _i in range(4)]
        with patch.object(llm_module.requests, 'request', side_effect=responses) as request, \
                patch.object(llm_module.time, 'sleep'):
            with self.assertRaisesRegex(MedsosApiError, 'overloaded'):
                self.client._request('post', 'https://x.test', {})
        self.assertEqual(request.call_count, 4)

    def test_client_error_is_not_retried(self):
        with patch.object(llm_module.requests, 'request',
                          return_value=_response(401, {'error': {'message': 'bad key'}})) as request, \
                patch.object(llm_module.time, 'sleep') as sleep:
            with self.assertRaisesRegex(MedsosApiError, 'bad key'):
                self.client._request('post', 'https://x.test', {})
        self.assertEqual(request.call_count, 1)
        sleep.assert_not_called()

    def test_network_error(self):
        with patch.object(llm_module.requests, 'request', side_effect=requests.ConnectionError('down')):
            with self.assertRaisesRegex(MedsosApiError, 'Network error'):
                self.client._request('get', 'https://x.test', {})

    def test_api_key_is_required(self):
        with self.assertRaises(MedsosApiError):
            LLMClient('anthropic', 'm', '')
        with self.assertRaises(MedsosApiError):
            LLMClient('unknown', 'm', 'key')

    def test_resolve_model(self):
        resolve = llm_module.resolve_model
        self.assertEqual(resolve('openai', 'gpt-4o', ''), 'gpt-4o')
        self.assertEqual(resolve('openai', CUSTOM_MODEL, ' my-model '), 'my-model')
        self.assertEqual(resolve('openai', CUSTOM_MODEL, ''), llm_module.DEFAULT_MODELS['openai'])
        self.assertEqual(resolve('gemini', False, ''), llm_module.DEFAULT_MODELS['gemini'])

    def test_list_models_anthropic(self):
        data = {'data': [{'id': 'claude-a', 'display_name': 'Claude A'}, {'id': 'claude-b'}, {}]}
        with patch.object(LLMClient, '_request', return_value=data):
            models = self.client.list_models()
        self.assertEqual(models, [('claude-a', 'Claude A'), ('claude-b', 'claude-b')])

    def test_list_models_gemini_keeps_text_models_newest_first(self):
        def model(name, methods=('generateContent',)):
            return {'name': f'models/{name}', 'displayName': name.upper(),
                    'supportedGenerationMethods': list(methods)}
        data = {'models': [
            model('gemini-3.5-flash'), model('gemini-3.8-flash'),
            model('gemini-3.5-flash-image'),                      # image model
            model('gemini-embedding-001', ('embedContent',)),    # no text generation
            model('gemini-3.6-pro', ('countTokens',)),           # cannot generate
            model('palm-2'),                                      # not Gemini
        ]}
        client = LLMClient('gemini', 'm', 'key')
        with patch.object(LLMClient, '_request', return_value=data):
            ids = [mid for mid, _label in client.list_models()]
        self.assertEqual(ids, ['gemini-3.8-flash', 'gemini-3.5-flash'])

    def test_list_models_openai_skips_non_text_models(self):
        data = {'data': [{'id': 'gpt-4o'}, {'id': 'gpt-4o-mini'}, {'id': 'gpt-4o-audio-preview'},
                         {'id': 'o3-mini'}, {'id': 'text-embedding-3-small'}, {'id': 'whisper-1'}]}
        client = LLMClient('openai', 'm', 'key')
        with patch.object(LLMClient, '_request', return_value=data):
            ids = [mid for mid, _label in client.list_models()]
        self.assertEqual(ids, ['o3-mini', 'gpt-4o-mini', 'gpt-4o'])

    def test_complete_anthropic_joins_text_blocks(self):
        data = {'content': [{'type': 'text', 'text': 'Hello '}, {'type': 'other'}, {'type': 'text', 'text': 'world'}]}
        with patch.object(LLMClient, '_post', return_value=data):
            self.assertEqual(self.client.complete('s', 'u'), 'Hello world')

    def test_complete_gemini_without_answer(self):
        client = LLMClient('gemini', 'm', 'key')
        with patch.object(LLMClient, '_post', return_value={'candidates': []}):
            with self.assertRaises(MedsosApiError):
                client.complete('s', 'u')


@tagged('post_install', '-at_install')
class TestGenerateTopUp(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.platform = cls.env['medsos.platform'].search([('code', '=', 'facebook')])
        cls.content = cls.env['medsos.content'].create({'name': 'Top-up test', 'summary': 'Summary'})
        cls.wizard = cls.env['medsos.generate.wizard'].create({
            'content_id': cls.content.id, 'count': '3'})

    def _llm(self, *answers):
        llm = MagicMock()
        llm.complete.side_effect = [
            json.dumps({'variants': [{'caption': c} for c in captions]}) for captions in answers]
        return llm

    def test_missing_variants_are_requested_again(self):
        llm = self._llm(['A'], ['B', 'A'], ['C'])
        captions = self.wizard._generate_captions(llm, self.platform)
        self.assertEqual(captions, ['A', 'B', 'C'])
        self.assertEqual(llm.complete.call_count, 3)
        # the second request asks only for the missing ones and shows the existing captions
        _system, user = llm.complete.call_args_list[1].args
        self.assertIn('Write 2 caption variants now.', user)
        self.assertIn('---\nA', user)

    def test_stops_after_three_attempts(self):
        llm = self._llm(['A'], ['A'], ['A'])
        captions = self.wizard._generate_captions(llm, self.platform)
        self.assertEqual(captions, ['A'])
        self.assertEqual(llm.complete.call_count, 3)

    def test_extra_variants_are_cut(self):
        llm = self._llm(['A', 'B', 'C', 'D', 'E'])
        self.assertEqual(self.wizard._generate_captions(llm, self.platform), ['A', 'B', 'C'])
        self.assertEqual(llm.complete.call_count, 1)

    def test_provider_error_names_the_platform(self):
        llm = MagicMock()
        llm.complete.side_effect = MedsosApiError('quota exceeded')
        with self.assertRaisesRegex(UserError, 'Facebook.*quota exceeded'):
            self.wizard._generate_captions(llm, self.platform)

    def test_shortfall_warning(self):
        vals = self.wizard._build_line_vals(self.platform, 'Caption', 1, shortfall=2)
        self.assertIn('The AI wrote only 1 of the 3', vals['warning'])
        self.assertFalse(self.wizard._build_line_vals(self.platform, 'Caption', 1)['warning'])


@tagged('post_install', '-at_install')
class TestSettings(TransactionCase):

    def setUp(self):
        super().setUp()
        self.icp = self.env['ir.config_parameter'].sudo()

    def _settings(self, **values):
        return self.env['res.config.settings'].create({
            'medsos_llm_provider': 'anthropic', 'medsos_llm_api_key': ' key ', **values})

    def test_default_get_shows_unknown_saved_model_as_custom(self):
        self.icp.set_param('medsos.llm_provider', 'anthropic')
        self.icp.set_param('medsos.llm_model_anthropic', 'claude-future-9')
        values = self.env['res.config.settings'].default_get(
            ['medsos_llm_provider', 'medsos_llm_model_anthropic', 'medsos_llm_model_custom'])
        self.assertEqual(values['medsos_llm_model_anthropic'], CUSTOM_MODEL)
        self.assertEqual(values['medsos_llm_model_custom'], 'claude-future-9')

    def test_default_get_keeps_listed_model(self):
        self.icp.set_param('medsos.llm_model_anthropic', 'claude-haiku-5-5')
        values = self.env['res.config.settings'].default_get(['medsos_llm_model_anthropic'])
        self.assertEqual(values['medsos_llm_model_anthropic'], 'claude-haiku-5-5')

    def test_test_connection_success_and_failure(self):
        settings = self._settings()
        with patch.object(LLMClient, 'complete', return_value='{"ok": true}'):
            result = settings.action_medsos_test_llm()
        self.assertEqual(result['params']['type'], 'success')
        with patch.object(LLMClient, 'complete', side_effect=MedsosApiError('bad key')):
            result = settings.action_medsos_test_llm()
        self.assertEqual(result['params']['type'], 'danger')
        self.assertIn('bad key', result['params']['message'])
        self.assertTrue(result['params']['sticky'])

    def test_test_connection_uses_form_values_and_strips_key(self):
        settings = self._settings(medsos_llm_api_key=' secret ')
        client = settings._medsos_llm_client()
        self.assertEqual(client.api_key, 'secret')
        with self.assertRaises(UserError):
            self._settings(medsos_llm_api_key='  ')._medsos_llm_client()

    def test_load_models_stores_the_list(self):
        settings = self._settings()
        models = [('claude-a', 'Claude A'), ('claude-b', 'claude-b')]
        with patch.object(LLMClient, 'list_models', return_value=models):
            result = settings.action_medsos_load_models()
        self.assertEqual(result['params']['type'], 'success')
        stored = json.loads(self.icp.get_param('medsos.llm_models_anthropic'))
        self.assertEqual(stored, [['claude-a', 'Claude A (claude-a)'], ['claude-b', 'claude-b']])
        self.assertEqual(settings._medsos_model_options('anthropic')[0],
                         ('claude-a', 'Claude A (claude-a)'))

    def test_load_models_empty_or_error(self):
        settings = self._settings()
        with patch.object(LLMClient, 'list_models', return_value=[]):
            self.assertEqual(settings.action_medsos_load_models()['params']['type'], 'warning')
        with patch.object(LLMClient, 'list_models', side_effect=MedsosApiError('nope')):
            self.assertEqual(settings.action_medsos_load_models()['params']['type'], 'danger')


@tagged('post_install', '-at_install')
class TestGeneratedAndMedia(TransactionCase):

    def test_generated_with_active_post_cannot_be_deleted(self):
        platform = self.env['medsos.platform'].search([('code', '=', 'facebook')])
        account = self.env['medsos.account'].create({
            'name': 'FB test', 'platform_id': platform.id, 'external_id': 'fb1', 'state': 'connected'})
        content = self.env['medsos.content'].create({'name': 'Delete test'})
        generated = self.env['medsos.generated'].create({
            'content_id': content.id, 'platform_id': platform.id, 'caption': 'Hi'})
        post = self.env['medsos.post'].create({
            'generated_id': generated.id, 'account_id': account.id, 'caption': 'Hi',
            'scheduled_date': '2030-01-01 08:00:00'})
        post.action_schedule()
        with self.assertRaises(UserError):
            generated.unlink()
        post.action_cancel()
        generated.unlink()
        self.assertFalse(generated.exists())

    def test_image_thumbnail_is_computed(self):
        with file_open('medsos/static/description/icon.png', 'rb') as f:
            png = base64.b64encode(f.read())
        content = self.env['medsos.content'].create({'name': 'Thumb test'})
        image = self.env['medsos.media'].create({
            'content_id': content.id, 'name': 'img', 'file': png, 'file_name': 'a.png'})
        self.assertTrue(image.avatar_128)

    def test_video_thumbnail_is_kept_when_file_changes(self):
        with file_open('medsos/static/description/icon.png', 'rb') as f:
            frame = base64.b64encode(f.read())
        content = self.env['medsos.content'].create({'name': 'Video thumb test'})
        video = self.env['medsos.media'].create({
            'content_id': content.id, 'name': 'clip', 'media_type': 'video',
            'external_url': 'https://example.com/a.mp4', 'avatar_128': frame})
        self.assertTrue(video.avatar_128, 'The frame sent by the browser must be stored')

    def test_media_needs_file_or_url(self):
        content = self.env['medsos.content'].create({'name': 'No file test'})
        media = self.env['medsos.media'].create({
            'content_id': content.id, 'name': 'img', 'external_url': 'https://example.com/a.png'})
        with self.assertRaises(ValidationError):
            media.external_url = False


@tagged('post_install', '-at_install')
class TestConnectors(TransactionCase):

    def test_facebook_relative_permalink(self):
        self.assertEqual(_fb_url('/reel/123/'), 'https://www.facebook.com/reel/123/')
        self.assertEqual(_fb_url('https://www.facebook.com/p/1'), 'https://www.facebook.com/p/1')
        self.assertIsNone(_fb_url(None))

    def test_open_external_fixes_old_relative_links(self):
        platform = self.env['medsos.platform'].search([('code', '=', 'facebook')])
        account = self.env['medsos.account'].create({
            'name': 'FB link', 'platform_id': platform.id, 'external_id': 'fb2', 'state': 'connected'})
        post = self.env['medsos.post'].create({
            'account_id': account.id, 'caption': 'Hi', 'external_url': '/reel/1640138274415192/'})
        action = post.action_open_external()
        self.assertEqual(action['url'], 'https://www.facebook.com/reel/1640138274415192/')
        post.external_url = 'https://www.facebook.com/abc'
        self.assertEqual(post.action_open_external()['url'], 'https://www.facebook.com/abc')
        post.external_url = False
        with self.assertRaises(UserError):
            post.action_open_external()

    def test_x_pkce_challenge_and_authorize_url(self):
        platform = self.env['medsos.platform'].search([('code', '=', 'x')])
        platform.sudo().write({'app_id': ' client-id ', 'app_secret': 'secret'})
        oauth = XOAuth(platform)
        verifier = oauth.new_code_verifier()
        self.assertTrue(43 <= len(verifier) <= 128)
        expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        self.assertEqual(oauth.code_challenge(verifier), expected)
        url = oauth.authorize_url('state1', 'https://odoo.test/medsos/oauth/x/callback', verifier)
        query = parse_qs(urlparse(url).query)
        self.assertEqual(query['client_id'], ['client-id'])
        self.assertEqual(query['code_challenge_method'], ['S256'])
        self.assertEqual(query['code_challenge'], [expected])
        self.assertEqual(query['state'], ['state1'])
        self.assertNotIn(',', query['scope'][0], 'X scopes are separated by spaces')
        self.assertIn('offline.access', query['scope'][0].split())

    def test_x_requires_client_id(self):
        platform = self.env['medsos.platform'].search([('code', '=', 'x')])
        platform.sudo().write({'app_id': False, 'app_secret': False})
        with self.assertRaises(MedsosApiError):
            XOAuth(platform).authorize_url('s', 'https://odoo.test/cb', 'v')

    def test_x_wizard_without_verifier_asks_to_start_again(self):
        platform = self.env['medsos.platform'].search([('code', '=', 'x')])
        wizard = self.env['medsos.connect.wizard'].create({'platform_id': platform.id})
        # the controller catches this error and shows it to the user
        with self.assertRaisesRegex(MedsosApiError, 'expired'):
            wizard._oauth_finish('CODE')
