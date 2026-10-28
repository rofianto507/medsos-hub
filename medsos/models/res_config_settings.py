from odoo import api, fields, models
from odoo.exceptions import UserError

from ..services.base import MedsosApiError
from ..services.llm import (
    CREATIVITY_LEVELS, CREATIVITY_TEMPERATURE, CUSTOM_MODEL, DEFAULT_MODELS, MODEL_CHOICES,
    PROVIDERS, LLMClient, resolve_model,
)
from ..services.prompts import TONES, VARIANT_COUNTS


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    medsos_llm_provider = fields.Selection(
        PROVIDERS, string='AI Provider', config_parameter='medsos.llm_provider', default='anthropic')
    medsos_llm_model_anthropic = fields.Selection(
        MODEL_CHOICES['anthropic'], string='AI Model', config_parameter='medsos.llm_model_anthropic',
        default=DEFAULT_MODELS['anthropic'])
    medsos_llm_model_gemini = fields.Selection(
        MODEL_CHOICES['gemini'], string='AI Model', config_parameter='medsos.llm_model_gemini',
        default=DEFAULT_MODELS['gemini'])
    medsos_llm_model_openai = fields.Selection(
        MODEL_CHOICES['openai'], string='AI Model', config_parameter='medsos.llm_model_openai',
        default=DEFAULT_MODELS['openai'])
    medsos_llm_model_custom = fields.Char(
        'Custom Model Name', config_parameter='medsos.llm_model_custom',
        help='Model name exactly as written in the documentation of the provider.')
    medsos_llm_model_is_custom = fields.Boolean(compute='_compute_medsos_llm_model_is_custom')
    medsos_llm_api_key = fields.Char(
        'AI API Key', config_parameter='medsos.llm_api_key',
        help='Stored as a system parameter. Source content is sent to this provider when you '
             'generate content.')
    medsos_llm_creativity = fields.Selection(
        CREATIVITY_LEVELS, string='AI Creativity', config_parameter='medsos.llm_creativity',
        default='creative')
    medsos_default_language = fields.Many2one(
        'res.lang', string='Default Caption Language', domain=[('active', '=', True)],
        config_parameter='medsos.default_language',
        help='Language preselected in the Generate Content window. Empty = same as the source content.')
    medsos_default_tone = fields.Selection(
        TONES, string='Default Tone', config_parameter='medsos.default_tone', default='informative')
    medsos_default_count = fields.Selection(
        VARIANT_COUNTS, string='Default Variants per Platform', config_parameter='medsos.default_count',
        default='3')

    @api.model
    def default_get(self, fields):
        """Show a model saved earlier that is no longer in the list as a custom model name."""
        res = super().default_get(fields)
        for provider, choices in MODEL_CHOICES.items():
            field = f'medsos_llm_model_{provider}'
            stored = res.get(field)
            if stored and stored not in dict(choices):
                res[field] = CUSTOM_MODEL
                if provider == res.get('medsos_llm_provider'):
                    res['medsos_llm_model_custom'] = stored
        return res

    @api.depends('medsos_llm_provider', 'medsos_llm_model_anthropic', 'medsos_llm_model_gemini',
                 'medsos_llm_model_openai')
    def _compute_medsos_llm_model_is_custom(self):
        for rec in self:
            choice = rec[f'medsos_llm_model_{rec.medsos_llm_provider}'] if rec.medsos_llm_provider else False
            rec.medsos_llm_model_is_custom = choice == CUSTOM_MODEL

    def _medsos_llm_client(self):
        """LLM client built from the values currently shown in the form (saved or not)."""
        self.ensure_one()
        provider = self.medsos_llm_provider or 'anthropic'
        model = resolve_model(
            provider, self[f'medsos_llm_model_{provider}'], self.medsos_llm_model_custom)
        level = self.medsos_llm_creativity or 'creative'
        try:
            return LLMClient(provider, model, (self.medsos_llm_api_key or '').strip(),
                             CREATIVITY_TEMPERATURE[level])
        except MedsosApiError as e:
            raise UserError(str(e)) from e

    def action_medsos_test_llm(self):
        """Send a tiny request to the chosen provider to check the key and the model."""
        self.ensure_one()
        client = self._medsos_llm_client()
        try:
            client.complete('You are a connection test. Answer with a short JSON object.',
                            'Reply with {"ok": true}', max_tokens=256)
        except MedsosApiError as e:
            return self._medsos_notify(
                self.env._('Connection failed'), str(e), 'danger', sticky=True)
        return self._medsos_notify(
            self.env._('Connection successful'),
            self.env._('%(provider)s answered with the model "%(model)s". You can generate content now.',
                       provider=dict(PROVIDERS)[client.provider], model=client.model),
            'success')

    def _medsos_notify(self, title, message, notif_type, sticky=False):
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'title': title, 'message': message, 'type': notif_type, 'sticky': sticky},
        }
