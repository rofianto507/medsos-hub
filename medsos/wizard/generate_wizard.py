from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

from ..models.medsos_post import POST_TYPES


class MedsosGenerateWizard(models.TransientModel):
    _name = 'medsos.generate.wizard'
    _description = 'Generate Posts from Content'

    content_id = fields.Many2one('medsos.content', required=True, ondelete='cascade')
    account_ids = fields.Many2many(
        'medsos.account', string='Target Accounts',
        compute='_compute_account_ids', store=True, readonly=False,
        domain="[('state', '!=', 'disabled')]")
    step = fields.Selection([('select', 'Select'), ('preview', 'Preview')], default='select')
    scheduled_date = fields.Datetime('Schedule From')
    interval_minutes = fields.Integer(
        'Interval Between Posts (min)', default=0,
        help='Spread the posts: each next post is scheduled N minutes after the previous one.')
    auto_schedule = fields.Boolean(
        'Schedule Immediately',
        help='Set the posts to "Scheduled" (when valid) instead of leaving them as drafts.')
    line_ids = fields.One2many('medsos.generate.wizard.line', 'wizard_id', string='Preview')

    @api.depends('content_id')
    def _compute_account_ids(self):
        for wiz in self:
            accounts = wiz.content_id.target_account_ids
            if not accounts:
                accounts = self.env['medsos.account'].search([('state', '=', 'connected')])
            wiz.account_ids = accounts

    # ── Generation helpers ────────────────────────────────────────────
    @api.model
    def _default_template(self, platform):
        Template = self.env['medsos.content.template']
        return (Template.search([('platform_id', '=', platform.id), ('is_default', '=', True)], limit=1)
                or Template.search([('platform_id', '=', platform.id)], limit=1))

    @api.model
    def _select_media(self, media, platform):
        if not platform.support_video:
            media = media.filtered(lambda m: m.media_type != 'video')
        if not platform.support_image:
            media = media.filtered(lambda m: m.media_type != 'image')
        videos = media.filtered(lambda m: m.media_type == 'video')
        if platform.code == 'tiktok' and videos:
            media = videos[:1]
        if not platform.support_carousel:
            media = media[:1]
        if platform.max_media_count:
            media = media[:platform.max_media_count]
        return media

    @api.model
    def _auto_post_type(self, template, media, platform):
        if template and template.post_type:
            return template.post_type
        if not media:
            return 'text'
        if len(media) > 1:
            return 'carousel'
        if media.media_type == 'video':
            return 'reel' if platform.code in ('instagram', 'facebook') else 'video'
        return 'feed'

    @api.model
    def _build_line_vals(self, content, account, template=None):
        platform = account.platform_id
        template = template or self._default_template(platform)
        all_media = content.media_ids.sorted(lambda m: (m.sequence, m.id))
        media = self._select_media(all_media, platform)
        warnings = []
        if template:
            rendered = template.render(content, account)
        else:
            rendered = {'caption': '\n\n'.join(filter(None, [content.name, content.summary])),
                        'truncated': False}
            warnings.append(self.env._('No template for %s, a basic caption was used.', platform.name))
        if rendered['truncated']:
            warnings.append(self.env._('Caption was shortened to fit the %s limit.', platform.name))
        if len(media) < len(all_media):
            warnings.append(self.env._('%(count)s media not used (platform restrictions).',
                                       count=len(all_media) - len(media)))
        if not media and not platform.support_text_only:
            warnings.append(self.env._('%s requires at least one media.', platform.name))
        if account.state != 'connected':
            warnings.append(self.env._('Account is not connected yet.'))
        return {
            'account_id': account.id,
            'template_id': template.id if template else False,
            'post_type': self._auto_post_type(template, media, platform),
            'caption': rendered['caption'],
            'media_ids': [fields.Command.set(media.ids)],
            'warning': '\n'.join(warnings) or False,
        }

    def _reopen(self):
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
            'name': self.env._('Generate Posts'),
        }

    # ── Buttons ───────────────────────────────────────────────────────
    def action_generate_preview(self):
        self.ensure_one()
        if not self.account_ids:
            raise UserError(self.env._('Select at least one target account.'))
        self.line_ids.unlink()
        lines = []
        for index, account in enumerate(self.account_ids.sorted(lambda a: (a.platform_id.sequence, a.name))):
            vals = self._build_line_vals(self.content_id, account)
            if self.scheduled_date:
                vals['scheduled_date'] = self.scheduled_date + timedelta(
                    minutes=(self.interval_minutes or 0) * index)
            lines.append(fields.Command.create(vals))
        self.write({'line_ids': lines, 'step': 'preview'})
        return self._reopen()

    def action_back(self):
        self.ensure_one()
        self.step = 'select'
        return self._reopen()

    def action_create_posts(self):
        self.ensure_one()
        lines = self.line_ids.filtered('include')
        if not lines:
            raise UserError(self.env._('Nothing to create: include at least one line.'))
        posts = self.env['medsos.post'].create([{
            'content_id': self.content_id.id,
            'account_id': line.account_id.id,
            'template_id': line.template_id.id,
            'post_type': line.post_type,
            'caption': line.caption,
            'link_url': self.content_id.source_url if (not line.template_id or line.template_id.include_link) else False,
            'media_ids': [fields.Command.set(line.media_ids.ids)],
            'scheduled_date': line.scheduled_date,
        } for line in lines])

        if self.auto_schedule:
            for post in posts.filtered('scheduled_date'):
                try:
                    with self.env.cr.savepoint():
                        post.action_schedule()
                except UserError as e:
                    post.message_post(body=self.env._('Not scheduled: %s', e))
        if self.content_id.state == 'draft':
            self.content_id.state = 'ready'

        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Generated Posts'),
            'res_model': 'medsos.post',
            'view_mode': 'list,kanban,calendar,form',
            'domain': [('id', 'in', posts.ids)],
        }


class MedsosGenerateWizardLine(models.TransientModel):
    _name = 'medsos.generate.wizard.line'
    _description = 'Generate Posts - Preview Line'

    wizard_id = fields.Many2one('medsos.generate.wizard', required=True, ondelete='cascade')
    include = fields.Boolean(default=True)
    account_id = fields.Many2one('medsos.account', required=True)
    platform_id = fields.Many2one(related='account_id.platform_id')
    template_id = fields.Many2one('medsos.content.template',
                                  domain="[('platform_id', '=', platform_id)]")
    post_type = fields.Selection(POST_TYPES, required=True, default='feed')
    caption = fields.Text()
    char_count = fields.Integer(compute='_compute_char_count')
    char_limit = fields.Integer(related='platform_id.max_caption_length')
    media_ids = fields.Many2many('medsos.media', string='Media')
    scheduled_date = fields.Datetime()
    warning = fields.Text()

    @api.depends('caption')
    def _compute_char_count(self):
        for line in self:
            line.char_count = len(line.caption or '')

    @api.onchange('template_id')
    def _onchange_template_id(self):
        if self.template_id and self.account_id and self.wizard_id.content_id:
            rendered = self.template_id.render(self.wizard_id.content_id, self.account_id)
            self.caption = rendered['caption']
            if self.template_id.post_type:
                self.post_type = self.template_id.post_type
