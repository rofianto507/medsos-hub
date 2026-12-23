import re

from odoo import api, fields, models
from odoo.exceptions import UserError

from ..models.medsos_post import POST_TYPES, post_type_label
from ..services.base import MedsosApiError
from ..services.llm import PROVIDERS, get_llm, parse_variants
from ..services.prompts import TONES, VARIANT_COUNTS

SHOWN_LIMIT_MAX = 5000
HASHTAG_RE = re.compile(r'(?<!\w)#\w+', re.UNICODE)


class MedsosGenerateWizard(models.TransientModel):
    _name = 'medsos.generate.wizard'
    _description = 'Generate Content for Platforms'

    content_id = fields.Many2one('medsos.content', required=True, ondelete='cascade')
    platform_ids = fields.Many2many('medsos.platform', string='Platforms')
    language_id = fields.Many2one(
        'res.lang', string='Caption Language', domain=[('active', '=', True)],
        default=lambda self: self._default_language(),
        help='Language of the captions. Leave empty to write in the language of the source content.')
    count = fields.Selection(
        VARIANT_COUNTS, string='Variants per Platform', required=True,
        default=lambda self: self._default_choice('medsos.default_count', VARIANT_COUNTS, '3'),
        help='Number of different captions the AI writes for each selected platform.')
    tone = fields.Selection(
        TONES, default=lambda self: self._default_choice('medsos.default_tone', TONES, 'informative'))
    instruction = fields.Text(
        'Extra Instructions',
        help='Optional guidance added to the AI prompt, e.g. "mention the 20% discount" '
             'or "target small business owners".')
    media_mode = fields.Selection([
        ('same', 'Same media for every variant'),
        ('rotate', 'Different media per variant'),
    ], string='Media', default='same', required=True,
        help='"Different media per variant": each variant of a platform starts with another media '
             'of the source content (platforms that publish a single media use a different one per variant; '
             'carousels get another cover).')
    ai_info = fields.Char('AI Model', compute='_compute_ai_info',
                          help='Provider and model from Settings > Medsos that will write the captions.')
    step = fields.Selection([('select', 'Select'), ('preview', 'Preview')], default='select')
    lines_count = fields.Integer(compute='_compute_selected_count')
    selected_count = fields.Integer(compute='_compute_selected_count')
    line_ids = fields.One2many('medsos.generate.wizard.line', 'wizard_id', string='Preview')
    # One tab per platform in the preview: same lines as line_ids, filtered by platform code.
    line_facebook_ids = fields.One2many(
        'medsos.generate.wizard.line', 'wizard_id', domain=[('platform_code', '=', 'facebook')])
    line_instagram_ids = fields.One2many(
        'medsos.generate.wizard.line', 'wizard_id', domain=[('platform_code', '=', 'instagram')])
    line_threads_ids = fields.One2many(
        'medsos.generate.wizard.line', 'wizard_id', domain=[('platform_code', '=', 'threads')])
    line_x_ids = fields.One2many(
        'medsos.generate.wizard.line', 'wizard_id', domain=[('platform_code', '=', 'x')])
    line_tiktok_ids = fields.One2many(
        'medsos.generate.wizard.line', 'wizard_id', domain=[('platform_code', '=', 'tiktok')])
    line_youtube_ids = fields.One2many(
        'medsos.generate.wizard.line', 'wizard_id', domain=[('platform_code', '=', 'youtube')])
    line_linkedin_ids = fields.One2many(
        'medsos.generate.wizard.line', 'wizard_id', domain=[('platform_code', '=', 'linkedin')])

    ai_left = fields.Char('AI Generations', compute='_compute_ai_left')
    ai_cost = fields.Char('AI Cost', compute='_compute_ai_cost')

    @api.depends('platform_ids')
    def _compute_ai_cost(self):
        for wizard in self:
            count = len(wizard.platform_ids)
            wizard.ai_cost = self.env._(
                'This will use %(count)s of your AI generations (one per platform).', count=count) if count else False

    @api.depends('content_id.company_id')
    def _compute_ai_left(self):
        for wizard in self:
            wizard.ai_left = self.env['medsos.subscription']._ai_left_label(wizard.content_id.company_id)

    @api.depends('line_ids.include', 'line_facebook_ids.include', 'line_instagram_ids.include',
                 'line_threads_ids.include', 'line_x_ids.include', 'line_tiktok_ids.include',
                 'line_linkedin_ids.include', 'line_youtube_ids.include')
    def _compute_selected_count(self):
        for wizard in self:
            wizard.lines_count = len(wizard.line_ids)
            wizard.selected_count = len(wizard.line_ids.filtered('include'))

    def _compute_ai_info(self):
        icp = self.env['ir.config_parameter'].sudo()
        configured = bool(icp.get_param('medsos.llm_api_key'))
        try:
            llm = get_llm(self.env) if configured else None
        except MedsosApiError:
            llm = None
        if llm:
            provider = dict(PROVIDERS).get(llm.provider, llm.provider)
            info = f'{provider} · {llm.model}'
        else:
            info = self.env._('Not configured (Settings > Medsos)')
        for wizard in self:
            wizard.ai_info = info

    # ── Defaults (Settings > Medsos) ──────────────────────────────────
    @api.model
    def _default_choice(self, param, choices, fallback):
        value = self.env['ir.config_parameter'].sudo().get_param(param)
        return value if value in dict(choices) else fallback

    @api.model
    def _default_language(self):
        value = self.env['ir.config_parameter'].sudo().get_param('medsos.default_language')
        lang = self.env['res.lang'].browse(int(value)).exists() if value and value.isdigit() else False
        return lang.id if lang and lang.active else False

    # ── Media & post type ─────────────────────────────────────────────
    @api.model
    def _select_media(self, media, platform):
        return self._media_plan(media, platform)[0]

    @api.model
    def _media_plan(self, all_media, platform, offset=0):
        """Return (media to post on the platform, [(kind, reason) for each media left out]).

        ``offset`` rotates the order of the usable media, so that variants can start with
        another media.
        """
        Media = self.env['medsos.media']
        reasons = []
        pool = Media
        for media in all_media:
            if media.media_type == 'video' and not platform.support_video:
                reasons.append(('other', self.env._('%(name)s was not used: %(platform)s does not support video.',
                                          name=media.name, platform=platform.name)))
            elif media.media_type == 'image' and not platform.support_image:
                reasons.append(('other', self.env._('%(name)s was not used: %(platform)s does not support images.',
                                          name=media.name, platform=platform.name)))
            else:
                pool |= media
        videos = pool.filtered(lambda m: m.media_type == 'video')
        if platform.code in ('tiktok', 'linkedin', 'youtube') and videos:
            for media in pool - videos[:1]:
                reasons.append(('other', self.env._('%(name)s was not used: %(platform)s posts a single video.',
                                          name=media.name, platform=platform.name)))
            pool = videos[:1]
        if offset and len(pool) > 1:
            shift = offset % len(pool)
            pool = Media.browse(pool.ids[shift:] + pool.ids[:shift])
        limit = 1 if not platform.support_carousel else (platform.max_media_count or len(pool))
        for media in pool[limit:]:
            if not platform.support_carousel:
                reasons.append(('single', self.env._('%(name)s was not used: %(platform)s posts one media only.',
                                          name=media.name, platform=platform.name)))
            else:
                reasons.append(('other', self.env._('%(name)s was not used: %(platform)s allows at most %(max)s media.',
                                          name=media.name, platform=platform.name, max=limit)))
        return pool[:limit], reasons

    def _media_prompt_info(self, media):
        """Short description of the media of the post, for the AI prompt."""
        images = len(media.filtered(lambda m: m.media_type == 'image'))
        videos = len(media) - images
        parts = []
        if images:
            parts.append(f'{images} image(s)')
        if videos:
            parts.append(f'{videos} video(s)')
        text = ', '.join(parts) or 'none (text only post)'
        if len(media) > 1:
            text += ', shown together as a carousel'
        alts = [m.alt_text for m in media if m.alt_text]
        if alts:
            text += '. Descriptions: ' + '; '.join(alts)
        return text

    @api.model
    def _auto_post_type(self, media, platform):
        if not media:
            return 'text'
        if len(media) > 1:
            return 'carousel'
        if media.media_type == 'video':
            return 'reel' if platform.code in ('instagram', 'facebook', 'youtube') else 'video'
        return 'feed'

    # ── AI prompts ────────────────────────────────────────────────────
    def _language_rule(self):
        if self.language_id:
            return f'- Write the captions in {self.language_id.name}, whatever the language of the source content.'
        return '- Write in the same language as the source content.'

    def _build_prompts(self, platform, count=None, existing=()):
        """Return (system, user) prompts for one platform.

        ``count`` defaults to the wizard value; ``existing`` lists captions already written,
        used when the AI must complete a missing number of variants.
        """
        self.ensure_one()
        content = self.content_id
        count = count or int(self.count)
        limit = platform.max_caption_length
        system_lines = [
            platform._get_ai_prompt(),
            '',
            'Rules:',
            f'- Write exactly {count} different caption variants for {platform.name}.',
            '- Variants must differ clearly from each other (different hook, angle, structure '
            'and wording), not just reword the same sentences.',
            self._language_rule(),
            '- Use only facts from the source content. Never invent prices, dates, numbers or claims.',
        ]
        if limit:
            system_lines.append(f'- Each caption must be at most {limit} characters, including hashtags.')
        if platform.max_hashtags:
            system_lines.append(f'- Use at most {platform.max_hashtags} hashtags per caption.')
        if not platform.support_link:
            system_lines.append('- Do not include URLs in the caption.')
        system_lines += [
            '- Return ONLY a JSON object, with no text before or after it, in this exact shape: '
            '{"variants": [{"caption": "..."}]}',
        ]

        media = self._media_plan(content.media_ids.sorted(lambda m: (m.sequence, m.id)), platform)[0]
        if len(media) > 1:
            system_lines.insert(-1, '- The post shows several media in a row: the caption may invite readers to '
                                'swipe through them. Do not describe what the media show unless it is in '
                                'the source content.')
        elif media.filtered(lambda m: m.media_type == 'video'):
            system_lines.insert(-1, '- The post is a video: the caption may invite viewers to watch it. '
                                'Do not describe what the video shows unless it is in the source content.')

        body = self.env['medsos.content']._plain_text(content.body)
        hashtags = ' '.join('#' + h.name for h in content.hashtag_ids if h._is_for_platform(platform))
        user_lines = [
            f'Title: {content.name}',
            f'Summary / hook: {content.summary or "-"}',
            f'Full content: {body or "-"}',
            f'Call to action: {content.cta or "-"}',
            f'Link: {content.source_url if platform.support_link and content.source_url else "-"}',
            f'Category: {content.category_id.name or "-"}',
            f'Preferred hashtags (use or adapt them): {hashtags or "-"}',
            f'Tone: {dict(TONES).get(self.tone, self.tone)}',
            f'Media attached to the post: {self._media_prompt_info(media)}',
        ]
        if self.instruction:
            user_lines.append(f'Extra instructions: {self.instruction}')
        if existing:
            user_lines.append('Captions already written (do not repeat their hook or angle):')
            user_lines += [f'---\n{caption}' for caption in existing]
            user_lines.append('---')
        user_lines.append(f'Write {count} caption variants now.')
        return '\n'.join(system_lines), '\n'.join(user_lines)

    def _generate_captions(self, llm, platform, wanted=None, existing=()):
        """Captions for one platform. When the AI returns fewer variants than requested,
        the missing ones are requested again (at most twice). ``existing`` captions are
        given to the AI so that it does not repeat them."""
        wanted = wanted or int(self.count)
        captions = []
        for _attempt in range(3):
            system, user = self._build_prompts(
                platform, count=wanted - len(captions), existing=[*existing, *captions])
            try:
                answer = parse_variants(llm.complete(system, user))
            except MedsosApiError as e:
                raise UserError(self.env._('%(platform)s: %(error)s', platform=platform.name, error=e)) from e
            captions += [c for c in answer if c not in captions and c not in existing]
            if len(captions) >= wanted:
                break
        return captions[:wanted]

    def _build_line_vals(self, platform, caption, variant_no, shortfall=0):
        content = self.content_id
        all_media = content.media_ids.sorted(lambda m: (m.sequence, m.id))
        offset = variant_no - 1 if self.media_mode == 'rotate' else 0
        media, unused = self._media_plan(all_media, platform, offset)
        warnings = []
        if shortfall:
            warnings.append(self.env._('The AI wrote only %(got)s of the %(wanted)s requested variants. '
                                       'Click Regenerate to try again.',
                                       got=int(self.count) - shortfall, wanted=self.count))
        rotating = self.media_mode == 'rotate' and len(all_media) > 1
        warnings += [text for kind, text in unused if not (rotating and kind == 'single')]
        if not media and not platform.support_text_only:
            warnings.append(self.env._('%s requires at least one media.', platform.name))
        return {
            'platform_id': platform.id,
            'variant_no': variant_no,
            'post_type': self._auto_post_type(media, platform),
            'caption': caption,
            'media_ids': [fields.Command.set(media.ids)],
            'warning': '\n'.join(warnings) or False,
        }

    def _reopen(self):
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            # `views` is needed when this action is nested in a notification ("next"): the
            # server only completes it for actions returned directly by a button.
            'views': [(False, 'form')],
            'target': 'new',
            'name': self.env._('Generate Content'),
            'context': {'dialog_size': 'extra-large'},
        }

    def _reopen_with_message(self, message, notif_type='success'):
        """Show a toast, then reopen the wizard (a button that returns the wizard directly
        gives no feedback once the slow AI call is over)."""
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': self.env._('Generate Content'),
                'message': message,
                'type': notif_type,
                'next': self._reopen(),
            },
        }

    # ── Buttons ───────────────────────────────────────────────────────
    def action_generate_preview(self):
        self.ensure_one()
        if not self.platform_ids:
            raise UserError(self.env._('Select at least one platform.'))
        company = self.content_id.company_id
        self.env['medsos.subscription']._check_ai(company, len(self.platform_ids))
        try:
            llm = get_llm(self.env)
        except MedsosApiError as e:
            raise UserError(str(e)) from e
        lines = []
        for platform in self.platform_ids.sorted(lambda p: (p.sequence, p.id)):
            captions = self._generate_captions(llm, platform)
            shortfall = int(self.count) - len(captions)
            for number, caption in enumerate(captions, start=1):
                lines.append(fields.Command.create(
                    self._build_line_vals(platform, caption, number, shortfall)))
        self.line_ids.unlink()
        self.write({'line_ids': lines, 'step': 'preview'})
        self.line_ids.write({'ai_model': llm.model})
        self.env['medsos.ai.usage']._record(company, 'caption', self.platform_ids, llm.model)
        warned = len(self.line_ids.filtered(lambda l: l.warning or l.is_over_limit or l.is_over_hashtags))
        message = self.env._('%(count)s caption(s) generated for %(platforms)s platform(s).',
                             count=len(self.line_ids), platforms=len(self.platform_ids))
        if warned:
            return self._reopen_with_message(
                message + ' ' + self.env._('%s of them have a warning, please check.', warned), 'warning')
        return self._reopen_with_message(message)

    def action_select_all(self):
        self.line_ids.write({'include': True})
        return self._reopen()

    def action_unselect_all(self):
        self.line_ids.write({'include': False})
        return self._reopen()

    def action_back(self):
        self.ensure_one()
        self.step = 'select'
        return self._reopen()

    def action_create_generated(self):
        self.ensure_one()
        lines = self.line_ids.filtered('include')
        if not lines:
            raise UserError(self.env._('Nothing to create: include at least one line.'))
        content = self.content_id
        generated = self.env['medsos.generated'].create([{
            'content_id': content.id,
            'platform_id': line.platform_id.id,
            'variant_no': line.variant_no,
            'post_type': line.post_type,
            'caption': line.caption,
            'link_url': content.source_url if line.platform_id.support_link else False,
            'media_ids': [fields.Command.set(line.media_ids.ids)],
            'notes': line.warning,
            'ai_model': line.ai_model,
        } for line in lines])
        if content.state == 'draft':
            content.state = 'ready'
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Generated Content'),
            'res_model': 'medsos.generated',
            'view_mode': 'list,form',
            'domain': [('id', 'in', generated.ids)],
        }


class MedsosGenerateWizardLine(models.TransientModel):
    _name = 'medsos.generate.wizard.line'
    _description = 'Generate Content - Preview Line'
    _order = 'id'

    wizard_id = fields.Many2one('medsos.generate.wizard', required=True, ondelete='cascade')
    include = fields.Boolean(default=True)
    content_id = fields.Many2one(related='wizard_id.content_id')
    platform_id = fields.Many2one('medsos.platform', required=True)
    platform_code = fields.Selection(related='platform_id.code')
    variant_no = fields.Integer('Variant', default=1)
    post_type = fields.Selection(POST_TYPES, required=True, default='feed')
    post_type_label = fields.Char(compute='_compute_post_type_label')
    caption = fields.Text()
    char_count = fields.Integer(compute='_compute_char_count')
    char_limit = fields.Integer(related='platform_id.max_caption_length')
    is_over_limit = fields.Boolean(compute='_compute_char_count')
    show_limit = fields.Boolean(
        compute='_compute_char_count',
        help='The limit is only shown when it is tight enough to matter (e.g. 280 for X, not 63,206).')
    char_percent = fields.Integer(compute='_compute_char_count')
    hashtag_count = fields.Integer(compute='_compute_char_count')
    hashtag_limit = fields.Integer(related='platform_id.max_hashtags')
    is_over_hashtags = fields.Boolean(compute='_compute_char_count')
    needs_media = fields.Boolean(compute='_compute_needs_media')
    media_ids = fields.Many2many('medsos.media', string='Media')
    ai_model = fields.Char('AI Model')
    warning = fields.Text()

    @api.depends('platform_id.support_text_only')
    def _compute_needs_media(self):
        for line in self:
            line.needs_media = not line.platform_id.support_text_only

    def action_regenerate(self):
        """Rewrite only this caption (the other captions of the platform are not repeated)."""
        self.ensure_one()
        wizard = self.wizard_id
        company = wizard.content_id.company_id
        self.env['medsos.subscription']._check_ai(company)
        try:
            llm = get_llm(self.env)
        except MedsosApiError as e:
            raise UserError(str(e)) from e
        others = wizard.line_ids.filtered(lambda l: l.platform_id == self.platform_id).mapped('caption')
        captions = wizard._generate_captions(llm, self.platform_id, wanted=1, existing=others)
        if not captions:
            raise UserError(self.env._('The AI returned no new caption. Please try again.'))
        vals = wizard._build_line_vals(self.platform_id, captions[0], self.variant_no)
        self.write({'caption': captions[0], 'warning': vals['warning'], 'ai_model': llm.model})
        self.env['medsos.ai.usage']._record(company, 'caption', self.platform_id, llm.model)
        return wizard._reopen_with_message(self.env._('Caption #%s rewritten.', self.variant_no))

    @api.depends('post_type', 'platform_code')
    def _compute_post_type_label(self):
        for line in self:
            line.post_type_label = post_type_label(self.env, line.platform_code, line.post_type)

    @api.depends('caption', 'platform_id.max_caption_length', 'platform_id.max_hashtags')
    def _compute_char_count(self):
        for line in self:
            line.char_count = len(line.caption or '')
            limit = line.char_limit
            line.is_over_limit = bool(limit and line.char_count > limit)
            line.show_limit = bool(limit and limit <= SHOWN_LIMIT_MAX)
            line.char_percent = min(100, round(line.char_count * 100 / limit)) if limit else 0
            line.hashtag_count = len(HASHTAG_RE.findall(line.caption or ''))
            line.is_over_hashtags = bool(line.hashtag_limit and line.hashtag_count > line.hashtag_limit)
