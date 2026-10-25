import re

from odoo import fields, models
from odoo.tools import html2plaintext

from .medsos_post import POST_TYPES

DEFAULT_TEMPLATE = '{title}\n\n{summary}\n\n{cta}\n\n{link}\n\n{hashtags}'

PLACEHOLDER_HELP = """Available placeholders:
{title} {summary} {body} {cta} {link} {hashtags}
{account} {username} {category} {date}"""


class MedsosContentTemplate(models.Model):
    _name = 'medsos.content.template'
    _description = 'Caption Generator Template'
    _order = 'platform_id, sequence, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    platform_id = fields.Many2one('medsos.platform', required=True, ondelete='cascade')
    is_default = fields.Boolean('Default for Platform',
                                help='Used automatically by the generator for this platform.')
    post_type = fields.Selection(
        POST_TYPES, string='Preferred Post Type',
        help='Leave empty to let the generator decide based on the attached media.')
    caption_template = fields.Text(required=True, default=DEFAULT_TEMPLATE,
                                   help=PLACEHOLDER_HELP)
    tone = fields.Selection([
        ('informative', 'Informative'),
        ('formal', 'Formal'),
        ('casual', 'Casual'),
        ('persuasive', 'Persuasive'),
        ('humorous', 'Humorous'),
    ], default='informative',
        help='Writing tone. Reserved for the AI caption generator (roadmap).')
    use_body = fields.Boolean('Use Body when Summary is Empty', default=True)
    summary_max_length = fields.Integer(
        'Summary Max Length', default=0,
        help='Shorten the summary/body to this length. 0 = no limit (platform limit still applies).')
    cta = fields.Char('Default Call to Action', translate=True)
    include_link = fields.Boolean('Include Link', default=True)
    max_length = fields.Integer('Max Caption Length', help='0 = use the platform limit.')
    max_hashtags = fields.Integer('Max Hashtags', help='0 = use the platform limit.')
    extra_hashtags = fields.Char('Extra Hashtags',
                                 help='Space or comma separated, e.g. "#brand #promo".')
    note = fields.Text('Notes')

    # ── Rendering ─────────────────────────────────────────────────────
    @staticmethod
    def _shorten(text, limit):
        text = (text or '').strip()
        if not limit or len(text) <= limit:
            return text
        cut = text[:max(limit - 1, 0)]
        if ' ' in cut:
            cut = cut[:cut.rfind(' ')]
        return cut.rstrip(' ,.;:-') + '…'

    def _collect_hashtags(self, content, platform):
        tags = [h.name for h in content.hashtag_ids if h._is_for_platform(platform)]
        tags += [t.lstrip('#') for t in re.split(r'[\s,]+', self.extra_hashtags or '') if t.strip('#')]
        seen, result = set(), []
        for tag in tags:
            key = tag.lower()
            if key not in seen:
                seen.add(key)
                result.append(tag)
        limit = self.max_hashtags or platform.max_hashtags
        if limit:
            result = result[:limit]
        return ['#' + t for t in result]

    @staticmethod
    def _fill(template, values):
        text = template
        for key, value in values.items():
            text = text.replace('{%s}' % key, value or '')
        # collapse blank lines left by empty placeholders
        text = re.sub(r'[ \t]+\n', '\n', text)
        text = re.sub(r'\n{3,}', '\n\n', text)
        return text.strip()

    def render(self, content, account):
        """Build a caption for ``account`` from ``content``.

        :return: dict(caption, hashtags, truncated)
        """
        self.ensure_one()
        platform = account.platform_id
        limit = self.max_length or platform.max_caption_length or 0

        body = html2plaintext(content.body or '').strip() if content.body else ''
        summary = content.summary or (body if self.use_body else '')
        summary = self._shorten(summary, self.summary_max_length)
        hashtags = self._collect_hashtags(content, platform)
        link = content.source_url if (self.include_link and content.source_url) else ''

        values = {
            'title': content.name or '',
            'summary': summary,
            'body': body,
            'cta': content.cta or self.cta or '',
            'link': link,
            'hashtags': ' '.join(hashtags),
            'account': account.name or '',
            'username': ('@' + account.username) if account.username else '',
            'category': content.category_id.name or '',
            'date': fields.Date.to_string(fields.Date.context_today(self)),
        }
        caption = self._fill(self.caption_template or DEFAULT_TEMPLATE, values)
        truncated = False

        if limit and len(caption) > limit:
            truncated = True
            # 1) drop hashtags one by one from the end
            while hashtags and len(caption) > limit:
                hashtags.pop()
                values['hashtags'] = ' '.join(hashtags)
                caption = self._fill(self.caption_template or DEFAULT_TEMPLATE, values)
            # 2) shorten summary / body
            if len(caption) > limit:
                overflow = len(caption) - limit
                for key in ('body', 'summary'):
                    if values[key] and overflow > 0:
                        new_len = max(len(values[key]) - overflow - 1, 0)
                        values[key] = self._shorten(values[key], new_len) if new_len else ''
                        caption = self._fill(self.caption_template or DEFAULT_TEMPLATE, values)
                        overflow = len(caption) - limit
            # 3) hard cut as a last resort
            if len(caption) > limit:
                caption = self._shorten(caption, limit)

        return {'caption': caption, 'hashtags': ' '.join(hashtags), 'truncated': truncated}
