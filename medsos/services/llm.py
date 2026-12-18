"""LLM client used by the content generator.

Three providers are supported through their public REST APIs: Anthropic (Claude), Google
Gemini and OpenAI. The client only knows how to send a system + user prompt and return the
text answer; prompt building and JSON parsing stay in the generator.
"""
import json
import logging
import re
import time

import requests

from .base import MedsosApiError

_logger = logging.getLogger(__name__)

PROVIDERS = [
    ('anthropic', 'Anthropic (Claude)'),
    ('gemini', 'Google Gemini'),
    ('openai', 'OpenAI'),
]

DEFAULT_MODELS = {
    'anthropic': 'claude-sonnet-5-5',
    'gemini': 'gemini-3.5-flash-lite',
    'openai': 'gpt-4o-mini',
}

# Names of models that cannot write captions (images, audio, embeddings...), skipped in the model list.
GEMINI_SKIP = ('embedding', 'image', 'tts', 'audio', 'live', 'robotics', 'computer-use', 'aqa')
OPENAI_SKIP = ('audio', 'realtime', 'transcribe', 'tts', 'image', 'embedding', 'moderation', 'search',
               'instruct', 'vision', 'codex', 'deep-research')

RETRY_STATUS = (500, 502, 503, 504)
RETRY_DELAYS = (2, 5, 10)

CUSTOM_MODEL = 'custom'

# Models offered in Settings (label = what the user sees). "custom" lets the user type any name.
MODEL_CHOICES = {
    'anthropic': [
        ('claude-sonnet-5-5', 'Claude Sonnet 5.5 (balanced, recommended)'),
        ('claude-haiku-5-5', 'Claude Haiku 5.5 (fastest, cheapest)'),
        ('claude-opus-5-5', 'Claude Opus 5.5 (best quality)'),
        (CUSTOM_MODEL, 'Other (type the model name)'),
    ],
    'gemini': [
        ('gemini-3.5-flash-lite', 'Gemini 3.5 Flash-Lite (fastest, cheapest, recommended)'),
        ('gemini-3.6-flash', 'Gemini 3.6 Flash (balanced)'),
        ('gemini-3.8-flash', 'Gemini 3.8 Flash (best quality)'),
        (CUSTOM_MODEL, 'Other (type the model name)'),
    ],
    'openai': [
        ('gpt-4o-mini', 'GPT-4o mini (fast, cheap, recommended)'),
        ('gpt-4.1-mini', 'GPT-4.1 mini (balanced)'),
        ('gpt-4o', 'GPT-4o (best quality)'),
        (CUSTOM_MODEL, 'Other (type the model name)'),
    ],
}

CREATIVITY_LEVELS = [
    ('precise', 'Consistent'),
    ('balanced', 'Balanced'),
    ('creative', 'Creative'),
]
CREATIVITY_TEMPERATURE = {'precise': 0.3, 'balanced': 0.7, 'creative': 0.9}


def resolve_model(provider, choice, custom):
    """Model name from the Settings choice ('custom' = free text) or the provider default."""
    if choice == CUSTOM_MODEL:
        return (custom or '').strip() or DEFAULT_MODELS[provider]
    return choice or DEFAULT_MODELS[provider]


class LLMClient:
    timeout = 120

    def __init__(self, provider, model, api_key, temperature=0.9):
        if provider not in dict(PROVIDERS):
            raise MedsosApiError(f'Unknown AI provider "{provider}".')
        if not api_key:
            raise MedsosApiError('The AI API key is not configured (Settings > Medsos).')
        self.provider = provider
        self.model = model or DEFAULT_MODELS[provider]
        self.api_key = api_key
        self.temperature = temperature

    # ── Public API ────────────────────────────────────────────────────
    def complete(self, system, user, max_tokens=4096):
        """Send the prompts and return the text answer of the model."""
        return getattr(self, f'_complete_{self.provider}')(system, user, max_tokens)

    # ── HTTP ──────────────────────────────────────────────────────────
    def _post(self, url, headers, payload):
        return self._request('post', url, headers, json=payload)

    def _request(self, method, url, headers, **kwargs):
        # Overloaded / unavailable servers (5xx) are usually back within seconds: retry a few times.
        for attempt, delay in enumerate(RETRY_DELAYS + (None,)):
            try:
                response = requests.request(method, url, headers=headers, timeout=self.timeout, **kwargs)
            except requests.RequestException as e:
                raise MedsosApiError(f'Network error while calling the AI provider: {e}') from e
            if response.status_code not in RETRY_STATUS or delay is None:
                break
            _logger.info('Medsos LLM %s on attempt %s, retrying in %ss', response.status_code, attempt + 1, delay)
            time.sleep(delay)
        try:
            data = response.json()
        except ValueError:
            data = {}
        if response.status_code >= 400:
            _logger.info('Medsos LLM error %s -> %s', url, response.text[:1000])
            err = data.get('error') if isinstance(data, dict) else None
            message = (err.get('message') if isinstance(err, dict) else err) \
                or f'HTTP {response.status_code}: {response.text[:300]}'
            raise MedsosApiError(f'AI provider error: {message}')
        return data

    # ── Model list ────────────────────────────────────────────────────
    def list_models(self):
        """Text models the key can use, as [(model id, label)], from the provider's own API."""
        return getattr(self, f'_list_models_{self.provider}')()

    def _list_models_anthropic(self):
        data = self._request(
            'get', 'https://api.anthropic.com/v1/models', {
                'x-api-key': self.api_key, 'anthropic-version': '2023-06-01'},
            params={'limit': 1000})
        return [(m['id'], m.get('display_name') or m['id']) for m in data.get('data', []) if m.get('id')]

    def _list_models_gemini(self):
        data = self._request(
            'get', 'https://generativelanguage.googleapis.com/v1beta/models',
            {'x-goog-api-key': self.api_key}, params={'pageSize': 1000})
        result = []
        for m in data.get('models', []):
            model_id = (m.get('name') or '').removeprefix('models/')
            if (model_id.startswith('gemini-')
                    and 'generateContent' in (m.get('supportedGenerationMethods') or [])
                    and not any(word in model_id for word in GEMINI_SKIP)):
                result.append((model_id, m.get('displayName') or model_id))
        return sorted(result, reverse=True)  # newest versions first

    def _list_models_openai(self):
        data = self._request('get', 'https://api.openai.com/v1/models',
                             {'Authorization': f'Bearer {self.api_key}'})
        result = []
        for m in data.get('data', []):
            model_id = m.get('id') or ''
            if (model_id.startswith(('gpt-', 'o1', 'o3', 'o4'))
                    and not any(word in model_id for word in OPENAI_SKIP)):
                result.append((model_id, model_id))
        return sorted(result, reverse=True)

    # ── Providers ─────────────────────────────────────────────────────
    def _complete_anthropic(self, system, user, max_tokens):
        data = self._post(
            'https://api.anthropic.com/v1/messages',
            {'x-api-key': self.api_key, 'anthropic-version': '2023-06-01'},
            {
                'model': self.model,
                'max_tokens': max_tokens,
                'temperature': self.temperature,
                'system': system,
                'messages': [{'role': 'user', 'content': user}],
            })
        return ''.join(b.get('text', '') for b in data.get('content', []) if b.get('type') == 'text')

    def _complete_gemini(self, system, user, max_tokens):
        data = self._post(
            f'https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent',
            {'x-goog-api-key': self.api_key},
            {
                'systemInstruction': {'parts': [{'text': system}]},
                'contents': [{'role': 'user', 'parts': [{'text': user}]}],
                'generationConfig': {
                    'temperature': self.temperature,
                    'maxOutputTokens': max_tokens,
                    'responseMimeType': 'application/json',
                },
            })
        candidates = data.get('candidates') or []
        if not candidates:
            raise MedsosApiError('The AI provider returned no answer (the request may have been blocked).')
        parts = (candidates[0].get('content') or {}).get('parts') or []
        return ''.join(p.get('text', '') for p in parts)

    def _complete_openai(self, system, user, max_tokens):
        data = self._post(
            'https://api.openai.com/v1/chat/completions',
            {'Authorization': f'Bearer {self.api_key}'},
            {
                'model': self.model,
                'temperature': self.temperature,
                'response_format': {'type': 'json_object'},
                'messages': [
                    {'role': 'system', 'content': system},
                    {'role': 'user', 'content': user},
                ],
            })
        choices = data.get('choices') or []
        if not choices:
            raise MedsosApiError('The AI provider returned no answer.')
        return (choices[0].get('message') or {}).get('content') or ''


def get_llm(env):
    """Build the LLM client from the Medsos settings (system parameters)."""
    icp = env['ir.config_parameter'].sudo()
    provider = icp.get_param('medsos.llm_provider') or 'anthropic'
    if provider not in DEFAULT_MODELS:
        provider = 'anthropic'
    # settings of the first version stored a free-text model / numeric temperature
    choice = icp.get_param(f'medsos.llm_model_{provider}') or icp.get_param('medsos.llm_model')
    level = icp.get_param('medsos.llm_creativity')
    if level in CREATIVITY_TEMPERATURE:
        temperature = CREATIVITY_TEMPERATURE[level]
    else:
        try:
            temperature = float(icp.get_param('medsos.llm_temperature') or 0.9)
        except ValueError:
            temperature = 0.9
    return LLMClient(
        provider=provider,
        model=resolve_model(provider, choice, icp.get_param('medsos.llm_model_custom')),
        api_key=icp.get_param('medsos.llm_api_key'),
        temperature=temperature,
    )


def parse_variants(text):
    """Extract the list of caption strings from the model answer.

    Expected answer: ``{"variants": [{"caption": "..."}, ...]}``. Markdown code fences and
    text around the JSON object are tolerated; a plain list of strings is accepted too.
    """
    text = (text or '').strip()
    text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text, flags=re.IGNORECASE)
    data = None
    try:
        data = json.loads(text)
    except ValueError:
        match = re.search(r'\{.*\}|\[.*\]', text, re.DOTALL)
        if match:
            try:
                data = json.loads(match.group(0))
            except ValueError:
                data = None
    if isinstance(data, dict):
        data = data.get('variants') or data.get('captions') or []
    if not isinstance(data, list):
        raise MedsosApiError('The AI answer could not be read (expected JSON with "variants").')
    result = []
    for item in data:
        caption = item.get('caption') if isinstance(item, dict) else item
        if isinstance(caption, str) and caption.strip():
            result.append(caption.strip())
    if not result:
        raise MedsosApiError('The AI answer contained no caption.')
    return result


def parse_image_text(text):
    """Read the answer of the image text suggestion: ``{"headline": "...", "support": "...",
    "cta": "..."}``. Returns a dict with the three keys (empty string when missing)."""
    text = re.sub(r'^```(?:json)?\s*|\s*```$', '', (text or '').strip(), flags=re.IGNORECASE)
    data = None
    try:
        data = json.loads(text)
    except ValueError:
        match = re.search(r'\{.*\}', text, re.DOTALL)
        if match:
            try:
                data = json.loads(match.group(0))
            except ValueError:
                data = None
    if not isinstance(data, dict) or not isinstance(data.get('headline'), str) or not data['headline'].strip():
        raise MedsosApiError('The AI answer could not be read (expected JSON with a "headline").')
    return {key: (data.get(key) or '').strip() if isinstance(data.get(key) or '', str) else ''
            for key in ('headline', 'support', 'cta')}


def parse_comment_analysis(text):
    """Read the answer of the comment analysis.

    Expected: ``{"summary": "...", "comments": [{"id": 1, "sentiment": "positive|neutral|negative"},
    ...]}``. Returns ``(summary, {id: sentiment})``.
    """
    text = (text or '').strip()
    text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text, flags=re.IGNORECASE)
    data = None
    try:
        data = json.loads(text)
    except ValueError:
        match = re.search(r'\{.*\}', text, re.DOTALL)
        if match:
            try:
                data = json.loads(match.group(0))
            except ValueError:
                data = None
    if not isinstance(data, dict):
        raise MedsosApiError('The AI answer could not be read (expected JSON with "comments").')
    labels = {}
    for item in data.get('comments') or []:
        if not isinstance(item, dict):
            continue
        try:
            number = int(item.get('id'))
        except (TypeError, ValueError):
            continue
        sentiment = str(item.get('sentiment') or '').strip().lower()
        if sentiment in ('positive', 'neutral', 'negative'):
            labels[number] = sentiment
    if not labels:
        raise MedsosApiError('The AI answer contained no comment label.')
    return str(data.get('summary') or '').strip(), labels
