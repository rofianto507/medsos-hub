import base64

from odoo import api, fields, models
from odoo.exceptions import UserError

from ..services import imagegen
from ..services.base import MedsosApiError
from ..services.llm import PROVIDERS, get_llm, parse_image_text

SYSTEM_PROMPT = """You write the text of a social media image (a graphic with a gradient background).
Pick or condense the most fitting sentences of the source content into three short pieces:
- headline: the main sentence, at most 12 words, a strong hook.
- support: one short supporting sentence, at most 20 words (may be empty).
- cta: a call to action of at most 4 words (may be empty).
Rules:
- Use only facts from the source content. Never invent prices, dates, numbers or claims.
- Write in the same language as the source content.
- Plain text only: no emoji, no hashtags, no quotation marks, no markdown.
- The brand name and tagline are context for the tone only; do not copy the tagline.
- Return ONLY a JSON object, with no text before or after it, in this exact shape:
{"headline": "...", "support": "...", "cta": "..."}"""


class MedsosImageWizard(models.TransientModel):
    _name = 'medsos.image.wizard'
    _description = 'Generate an Image from a Content'

    content_id = fields.Many2one('medsos.content', required=True, ondelete='cascade')
    brand_id = fields.Many2one('medsos.brand', compute='_compute_brand_id')
    color_mode = fields.Selection(
        lambda self: self._color_modes(), string='Colors', required=True,
        default=lambda self: 'brand' if self._default_has_brand() else imagegen.DEFAULT_PRESET,
        help='"Brand" uses the colors of the Branding of the company.')
    size = fields.Selection(
        [(key, value[0]) for key, value in imagegen.SIZES.items()], required=True, default='square')
    layout = fields.Selection(
        [(key, label) for key, label in imagegen.LAYOUTS.items()], string='Style', required=True, default='bold')
    pattern = fields.Selection(
        [(key, label) for key, label in imagegen.PATTERNS.items()], required=True,
        default=lambda self: self._default_brand_value('pattern', 'bubbles'))
    text_size = fields.Selection(
        [('small', 'Small'), ('medium', 'Medium'), ('large', 'Large')], required=True, default='medium')
    logo_position = fields.Selection([
        ('brand', 'As in Branding'),
        ('top_left', 'Top left'),
        ('top_right', 'Top right'),
        ('bottom_left', 'Bottom left'),
        ('bottom_right', 'Bottom right'),
        ('none', 'No logo'),
    ], required=True, default='brand')
    show_footer = fields.Boolean(
        'Show Footer', default=lambda self: self._default_show_footer(),
        help='Brand name, handle and tagline at the bottom of the image.')
    instruction = fields.Text(
        'Extra Instructions', help='Optional guidance for the AI, e.g. "focus on the discount".')
    headline = fields.Text()
    support = fields.Text('Supporting Text')
    cta = fields.Char('Call to Action')
    previous_headlines = fields.Text(readonly=True, help='Earlier suggestions, so the AI does not repeat them.')
    suggest_count = fields.Integer('Suggestions', readonly=True, default=0)
    swatches = fields.Json(compute='_compute_swatches')
    ai_info = fields.Char('AI Model', compute='_compute_ai_info')
    ai_left = fields.Char('AI Generations', compute='_compute_ai_left')
    ai_ready = fields.Boolean(compute='_compute_ai_info')
    preview = fields.Image(compute='_compute_preview', store=True, max_width=720, max_height=720)

    # ── Defaults and options ──────────────────────────────────────────
    @api.model
    def _color_modes(self):
        return [('brand', self.env._('Brand (default)')), ('brand_reverse', self.env._('Brand, reversed'))] \
            + [(key, value[0]) for key, value in imagegen.PRESETS.items()]

    @api.model
    def _default_has_brand(self):
        content = self.env['medsos.content'].browse(self.env.context.get('default_content_id'))
        return bool(content.exists() and self.env['medsos.brand']._for_company(content.company_id))

    @api.model
    def _default_brand_value(self, name, fallback):
        """Value of a field of the brand of the content, for the defaults of the wizard."""
        content = self.env['medsos.content'].browse(self.env.context.get('default_content_id'))
        brand = self.env['medsos.brand']._for_company(content.company_id) if content.exists() else False
        return brand[name] if brand else fallback

    @api.model
    def _default_show_footer(self):
        return self._default_brand_value('show_footer', True)

    @api.depends('content_id')
    def _compute_brand_id(self):
        Brand = self.env['medsos.brand']
        for wizard in self:
            wizard.brand_id = Brand._for_company(wizard.content_id.company_id) if wizard.content_id else False

    @api.depends('brand_id.primary_color', 'brand_id.secondary_color')
    def _compute_swatches(self):
        """The gradients offered by the color buttons: the brand ones (when there is a brand), then the presets."""
        for wizard in self:
            items = []
            brand = wizard.brand_id
            if brand:
                items += [
                    {'key': 'brand', 'label': self.env._('Brand'),
                     'a': brand.primary_color, 'b': brand.secondary_color},
                    {'key': 'brand_reverse', 'label': self.env._('Reversed'),
                     'a': brand.secondary_color, 'b': brand.primary_color},
                ]
            items += [{'key': key, 'label': value[0], 'a': value[1], 'b': value[2]}
                      for key, value in imagegen.PRESETS.items()]
            wizard.swatches = items

    def _compute_ai_left(self):
        for wizard in self:
            wizard.ai_left = self.env['medsos.subscription']._ai_left_label(wizard.content_id.company_id)

    def _compute_ai_info(self):
        configured = bool(self.env['ir.config_parameter'].sudo().get_param('medsos.llm_api_key'))
        try:
            llm = get_llm(self.env) if configured else None
        except MedsosApiError:
            llm = None
        info = f'{dict(PROVIDERS).get(llm.provider, llm.provider)} · {llm.model}' if llm \
            else self.env._('Not configured (Settings > Medsos)')
        for wizard in self:
            wizard.ai_info = info
            wizard.ai_ready = bool(llm)

    # ── Rendering ─────────────────────────────────────────────────────
    def _render_kwargs(self):
        """Colors and style of the image: the brand when asked (and available), else a preset."""
        self.ensure_one()
        brand = self.brand_id
        params = brand._render_params() if brand else {}
        if self.color_mode in ('brand', 'brand_reverse') and brand:
            if self.color_mode == 'brand_reverse':
                params['color_a'], params['color_b'] = params['color_b'], params['color_a']
        else:
            preset = imagegen.PRESETS.get(self.color_mode) or imagegen.PRESETS[imagegen.DEFAULT_PRESET]
            params['color_a'], params['color_b'] = preset[1], preset[2]
            params['text_color'] = None
        params['layout'] = self.layout
        params['pattern'] = self.pattern
        params['text_scale'] = self.text_size
        params['show_footer'] = self.show_footer
        if self.logo_position != 'brand':
            params['logo_position'] = self.logo_position
        return params

    def _render(self):
        self.ensure_one()
        _label, width, height = imagegen.SIZES[self.size]
        return imagegen.render(width, height, self.headline, self.support, self.cta, **self._render_kwargs())

    @api.depends('headline', 'support', 'cta', 'color_mode', 'size', 'brand_id', 'layout', 'text_size',
                 'logo_position', 'show_footer', 'pattern')
    def _compute_preview(self):
        for wizard in self:
            if not imagegen.clean_text(wizard.headline):
                wizard.preview = False
                continue
            try:
                wizard.preview = base64.b64encode(wizard._render())
            except Exception:  # a half-typed form must not break the screen
                wizard.preview = False

    # ── AI suggestion ─────────────────────────────────────────────────
    def _build_prompts(self):
        self.ensure_one()
        content = self.content_id
        body = self.env['medsos.content']._plain_text(content.body)
        user_lines = [
            f'Title: {content.name}',
            f'Summary / hook: {content.summary or "-"}',
            f'Full content: {body or "-"}',
            f'Call to action of the content: {content.cta or "-"}',
        ]
        if self.brand_id:
            user_lines.append(f'Brand: {self.brand_id.name}; tagline: {self.brand_id.tagline or "-"}')
        if self.instruction:
            user_lines.append(f'Extra instructions (follow them, using only facts from the content): {self.instruction}')
        if self.previous_headlines:
            user_lines.append('Headlines already suggested (write a clearly different one):')
            user_lines += [f'- {line}' for line in self.previous_headlines.splitlines() if line]
        user_lines.append('Write the image text now.')
        return SYSTEM_PROMPT, '\n'.join(user_lines)

    def action_suggest(self):
        """One AI call: one suggestion of text. Pressing it again asks for a different one."""
        self.ensure_one()
        company = self.content_id.company_id
        self.env['medsos.subscription']._check_ai(company)
        try:
            llm = get_llm(self.env)
            text = parse_image_text(llm.complete(*self._build_prompts()))
        except MedsosApiError as e:
            raise UserError(str(e)) from e
        self.env['medsos.ai.usage']._record(company, 'image', ai_model=llm.model)
        previous = [line for line in (self.previous_headlines or '').splitlines() if line]
        if self.headline:
            previous.append(' '.join(self.headline.split()))
        self.write({**text, 'previous_headlines': '\n'.join(previous[-5:]),
                    'suggest_count': self.suggest_count + 1})
        return self._reopen()

    def _reopen(self):
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'name': self.env._('Generate Image'),
            'context': {'dialog_size': 'extra-large'},
        }

    # ── Result ────────────────────────────────────────────────────────
    def action_add_media(self):
        """Render the image once at its final size and add it to the media of the content."""
        self.ensure_one()
        if not imagegen.clean_text(self.headline):
            raise UserError(self.env._('Write or suggest a headline first.'))
        content = self.content_id
        data = self._render()
        last = max(content.media_ids.mapped('sequence') or [0])
        self.env['medsos.media'].create({
            'content_id': content.id,
            'name': imagegen.clean_text(self.headline)[:60],
            'media_type': 'image',
            'file': base64.b64encode(data),
            'file_name': f'generated-{fields.Datetime.now():%Y%m%d-%H%M%S}.jpg',
            'alt_text': imagegen.clean_text(self.headline),
            'sequence': last + 10,
            'ai_generated': True,
        })
        return {'type': 'ir.actions.client', 'tag': 'soft_reload'}
