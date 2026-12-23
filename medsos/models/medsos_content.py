import io
import ipaddress
import os
from urllib.parse import quote, urlparse

from PIL import Image, ImageOps

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import html2plaintext

from ..services.video import video_info
from .medsos_youtube_sums import NO_DERIVED_METRIC_PLATFORMS


def _is_public_host(host):
    """False for localhost and private / local network addresses."""
    if not host or host == 'localhost' or host.endswith(('.localhost', '.local')):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return True  # a domain name
    return ip.is_global


# Image formats converted to JPEG for the platforms that accept JPEG only (Instagram)
JPEG_CONVERTIBLE = ('image/jpeg', 'image/png', 'image/webp', 'image/gif', 'image/bmp', 'image/tiff')
JPEG_COPY = 'Medsos JPEG copy'  # description of the converted attachments
JPEG_MAX_BYTES = 8 * 1024 * 1024  # Instagram refuses images over 8 MB


def _to_jpeg(raw):
    """JPEG bytes of an image: transparency is laid on white, the EXIF rotation is applied and a
    file over the Instagram limit is scaled down."""
    image = ImageOps.exif_transpose(Image.open(io.BytesIO(raw)))
    if image.mode in ('RGBA', 'LA') or (image.mode == 'P' and 'transparency' in image.info):
        image = image.convert('RGBA')
        flat = Image.new('RGB', image.size, (255, 255, 255))
        flat.paste(image, mask=image.getchannel('A'))
        image = flat
    else:
        image = image.convert('RGB')
    while True:
        out = io.BytesIO()
        image.save(out, 'JPEG', quality=92, optimize=True)
        if out.tell() <= JPEG_MAX_BYTES or max(image.size) <= 1080:
            return out.getvalue()
        image = image.resize((int(image.width * 0.8), int(image.height * 0.8)), Image.LANCZOS)


class MedsosContent(models.Model):
    _name = 'medsos.content'
    _description = 'Source Content'
    _inherit = ['medsos.company.guard', 'mail.thread', 'mail.activity.mixin']
    _order = 'create_date desc, id desc'
    _check_company_auto = True

    code = fields.Char('Reference', readonly=True, copy=False, default='/')
    name = fields.Char('Title', required=True, tracking=True)
    category_id = fields.Many2one('medsos.content.category', string='Category',
                                  tracking=True, check_company=True)
    hashtag_ids = fields.Many2many('medsos.hashtag', string='Hashtags', check_company=True)
    summary = fields.Text('Summary / Hook',
                          help='Short hook given to the AI as the main message of the content.')
    body = fields.Html('Body')
    cta = fields.Char('Call to Action')
    source_url = fields.Char('Link / Source URL')
    media_ids = fields.One2many('medsos.media', 'content_id', string='Media')
    media_count = fields.Integer(compute='_compute_media_count')
    cover_image = fields.Binary(compute='_compute_cover_image')
    cover_media_id = fields.Many2one('medsos.media', compute='_compute_cover_media_id',
                                     help='First media with a thumbnail, shown on the kanban card.')
    published_platforms = fields.Json(compute='_compute_published_platforms')
    user_id = fields.Many2one('res.users', string='Author', default=lambda self: self.env.user,
                              tracking=True)
    company_id = fields.Many2one('res.company', required=True,
                                 default=lambda self: self.env.company)
    color = fields.Integer('Color Index')
    active = fields.Boolean(default=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('ready', 'Ready'),
        ('done', 'Distributed'),
        ('cancel', 'Cancelled'),
    ], default='draft', required=True, tracking=True, copy=False,
        group_expand='_read_group_expand_state')

    generated_ids = fields.One2many('medsos.generated', 'content_id', string='Generated Content')
    generated_count = fields.Integer(compute='_compute_generated_count')
    post_ids = fields.One2many('medsos.post', 'content_id', string='Posts')
    post_count = fields.Integer(compute='_compute_post_counts')
    scheduled_post_count = fields.Integer(compute='_compute_post_counts')
    published_post_count = fields.Integer(compute='_compute_post_counts')

    # ── Aggregated analytics (from latest insight of each post) ──────
    total_impressions = fields.Integer(compute='_compute_analytics', store=True)
    total_reach = fields.Integer(compute='_compute_analytics', store=True)
    total_views = fields.Integer(compute='_compute_analytics', store=True)
    total_likes = fields.Integer(compute='_compute_analytics', store=True)
    total_comments = fields.Integer(compute='_compute_analytics', store=True)
    total_shares = fields.Integer(compute='_compute_analytics', store=True)
    total_saves = fields.Integer(compute='_compute_analytics', store=True)
    total_engagement = fields.Integer(compute='_compute_analytics', store=True)
    avg_engagement_rate = fields.Float('Avg. Engagement Rate (%)', digits=(16, 2),
                                       compute='_compute_analytics', store=True,
                                       aggregator='avg')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('code', '/') == '/':
                vals['code'] = self.env['ir.sequence'].next_by_code('medsos.content') or '/'
        return super().create(vals_list)

    @api.model
    def _plain_text(self, html):
        return html2plaintext(html or '').strip() if html else ''

    @api.depends('media_ids')
    def _compute_media_count(self):
        for rec in self:
            rec.media_count = len(rec.media_ids)

    @api.depends('media_ids.file', 'media_ids.media_type')
    def _compute_cover_image(self):
        for rec in self:
            image = rec.media_ids.filtered(lambda m: m.media_type == 'image' and m.file)[:1]
            rec.cover_image = image.file if image else False

    @api.model
    def _read_group_expand_state(self, states, domain):
        # always show every column in the kanban, even the empty ones
        return [key for key, _label in self._fields['state'].selection]

    @api.depends('media_ids.avatar_128', 'media_ids.sequence')
    def _compute_cover_media_id(self):
        for rec in self:
            rec.cover_media_id = rec.media_ids.sorted(lambda m: (m.sequence, m.id)).filtered(
                'avatar_128')[:1]

    @api.depends('post_ids.state', 'post_ids.platform_id', 'post_ids.platform_id.icon')
    def _compute_published_platforms(self):
        for rec in self:
            platforms = rec.post_ids.filtered(lambda p: p.state == 'published').platform_id
            rec.published_platforms = [{
                'id': p.id,
                'name': p.name,
                'has_icon': bool(p.icon),
                'icon_class': p.icon_class or 'fa-share-alt',
                'color': p.brand_color or '#6c757d',
            } for p in platforms.sorted(lambda p: (p.sequence, p.id))]

    @api.depends('generated_ids')
    def _compute_generated_count(self):
        for rec in self:
            rec.generated_count = len(rec.generated_ids)

    @api.depends('post_ids.state')
    def _compute_post_counts(self):
        for rec in self:
            rec.post_count = len(rec.post_ids)
            rec.scheduled_post_count = len(rec.post_ids.filtered(lambda p: p.state == 'scheduled'))
            rec.published_post_count = len(rec.post_ids.filtered(lambda p: p.state == 'published'))

    @api.depends('post_ids.state', 'post_ids.impressions', 'post_ids.reach', 'post_ids.views',
                 'post_ids.likes', 'post_ids.comments', 'post_ids.shares', 'post_ids.saves',
                 'post_ids.engagement', 'post_ids.engagement_rate')
    def _compute_analytics(self):
        for rec in self:
            # the numbers of YouTube are not added to those of the other platforms
            posts = rec.post_ids.filtered(
                lambda p: p.state == 'published' and p.platform_code not in NO_DERIVED_METRIC_PLATFORMS)
            rec.total_impressions = sum(posts.mapped('impressions'))
            rec.total_reach = sum(posts.mapped('reach'))
            rec.total_views = sum(posts.mapped('views'))
            rec.total_likes = sum(posts.mapped('likes'))
            rec.total_comments = sum(posts.mapped('comments'))
            rec.total_shares = sum(posts.mapped('shares'))
            rec.total_saves = sum(posts.mapped('saves'))
            rec.total_engagement = sum(posts.mapped('engagement'))
            rates = [r for r in posts.mapped('engagement_rate') if r]
            rec.avg_engagement_rate = sum(rates) / len(rates) if rates else 0.0

    # ── Actions ───────────────────────────────────────────────────────
    def action_set_ready(self):
        self.write({'state': 'ready'})

    def action_set_done(self):
        self.write({'state': 'done'})

    def action_cancel(self):
        self.write({'state': 'cancel'})

    def action_reset_draft(self):
        self.write({'state': 'draft'})

    def action_open_generate_wizard(self):
        self.ensure_one()
        if not self.summary and not self.body and not self.media_ids:
            raise UserError(self.env._('Fill in the summary, body or media before generating content.'))
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Generate Content'),
            'res_model': 'medsos.generate.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_content_id': self.id, 'dialog_size': 'extra-large'},
        }

    def action_open_image_wizard(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Generate Image'),
            'res_model': 'medsos.image.wizard',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {'default_content_id': self.id, 'dialog_size': 'extra-large'},
        }

    def action_view_media(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Media'),
            'res_model': 'medsos.media',
            'view_mode': 'list,form',
            'domain': [('content_id', '=', self.id)],
            'context': {'default_content_id': self.id},
        }

    def action_view_generated(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Generated Content'),
            'res_model': 'medsos.generated',
            'view_mode': 'list,form',
            'domain': [('content_id', '=', self.id)],
            'context': {'default_content_id': self.id},
        }

    def action_view_posts(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Posts'),
            'res_model': 'medsos.post',
            'view_mode': 'list,kanban,calendar,form',
            'domain': [('content_id', '=', self.id)],
            'context': {'default_content_id': self.id},
        }


class MedsosMedia(models.Model):
    _name = 'medsos.media'
    _inherit = ['medsos.company.guard']
    _company_source = 'content_id'
    _description = 'Content Media'
    _order = 'sequence, id'

    content_id = fields.Many2one('medsos.content', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='content_id.company_id', store=True)
    name = fields.Char(required=True, default='Media')
    sequence = fields.Integer(default=10)
    media_type = fields.Selection([
        ('image', 'Image'),
        ('video', 'Video'),
    ], required=True, default='image')
    file = fields.Binary(attachment=True)
    file_name = fields.Char()
    avatar_128 = fields.Image(
        'Preview', compute='_compute_avatar_128', store=True, readonly=False, attachment=True,
        max_width=640, max_height=640,
        help='Thumbnail shown in the gallery and the lists (up to 640 px: tall images such as stories stay sharp too). '
             'Named avatar_128 so the avatar tags widget can use it. '
             'Computed from image files; for videos the browser captures a frame on upload.')
    alt_text = fields.Char('Alt Text')
    duration = fields.Integer('Duration (s)', help='Video duration in seconds.')
    video_url = fields.Char(compute='_compute_video_url')
    ai_generated = fields.Boolean(
        'Generated Image', readonly=True, copy=False, help='Image made by the Generate Image wizard.')

    @api.depends('file', 'media_type', 'write_date')
    def _compute_video_url(self):
        """Address the video player of the media form plays the uploaded file from."""
        for rec in self:
            if rec.id and rec.file and rec.media_type == 'video':
                stamp = fields.Datetime.to_string(rec.write_date or fields.Datetime.now())
                rec.video_url = '/web/content/medsos.media/%d/file?unique=%s' % (
                    rec.id, stamp.replace(' ', '').replace(':', '').replace('-', ''))
            else:
                rec.video_url = False

    @api.depends('file', 'media_type')
    def _compute_avatar_128(self):
        for rec in self:
            if rec.media_type == 'image':
                rec.avatar_128 = rec.file
            elif not rec.file:
                rec.avatar_128 = False
            else:
                # video: keep the frame the browser captured on upload
                rec.avatar_128 = rec.avatar_128

    @api.constrains('file')
    def _check_source(self):
        for rec in self:
            if not rec.file:
                raise ValidationError(self.env._('Media "%s" needs a file.', rec.name))

    @api.constrains('file')
    def _check_file_type(self):
        for rec in self.filtered('file'):
            mimetype = rec._get_attachment().mimetype or ''
            if not mimetype.startswith(('image/', 'video/')):
                raise ValidationError(self.env._(
                    '"%(name)s" is not an image or a video (%(type)s). Only images and videos can be used.',
                    name=rec.name, type=mimetype or '?'))

    @api.onchange('file_name')
    def _onchange_file_name(self):
        if self.file_name:
            ext = self.file_name.rsplit('.', 1)[-1].lower()
            if ext in ('mp4', 'mov', 'avi', 'webm', 'mkv'):
                self.media_type = 'video'
            elif ext in ('jpg', 'jpeg', 'png', 'gif', 'webp'):
                self.media_type = 'image'
            if not self.name or self.name == 'Media':
                self.name = self.file_name

    def _get_attachment(self):
        self.ensure_one()
        return self.env['ir.attachment'].sudo().search([
            ('res_model', '=', self._name),
            ('res_id', '=', self.id),
            ('res_field', '=', 'file'),
        ], limit=1)

    def _video_info(self):
        """Frame rate, size and duration of the uploaded video file (None when unknown)."""
        self.ensure_one()
        attachment = self._get_attachment()
        if self.media_type != 'video' or not attachment:
            return None
        if attachment.store_fname:
            try:
                with open(attachment._full_path(attachment.store_fname), 'rb') as stream:
                    return video_info(stream)
            except OSError:
                return None
        return video_info(io.BytesIO(attachment.raw or b''))

    def _jpeg_attachment(self):
        """The file of an image as a JPEG (the file itself when it already is one). The converted
        copy is kept and made again when the image changes."""
        self.ensure_one()
        attachment = self._get_attachment()
        if not attachment or attachment.mimetype == 'image/jpeg':
            return attachment
        if attachment.mimetype not in JPEG_CONVERTIBLE:
            raise UserError(self.env._('"%(name)s" is %(type)s, which cannot be converted to JPEG.',
                                       name=self.name, type=attachment.mimetype or '?'))
        Attachment = self.env['ir.attachment'].sudo()
        name = f'{self.id}-{attachment.checksum}.jpg'
        copies = Attachment.search([('res_model', '=', self._name), ('res_id', '=', self.id),
                                    ('res_field', '=', False), ('description', '=', JPEG_COPY)])
        copy = copies.filtered(lambda a: a.name == name)[:1]
        (copies - copy).unlink()  # copies of an earlier version of the image
        if not copy:
            try:
                raw = _to_jpeg(attachment.raw)
            except (OSError, ValueError) as e:
                raise UserError(self.env._('"%(name)s" cannot be converted to JPEG: %(error)s',
                                           name=self.name, error=e)) from e
            copy = Attachment.create({
                'name': name, 'raw': raw, 'mimetype': 'image/jpeg', 'description': JPEG_COPY,
                'res_model': self._name, 'res_id': self.id,
            })
        return copy

    def _jpeg_copy_exists(self):
        self.ensure_one()
        checksum = self._get_attachment().checksum
        return bool(self.env['ir.attachment'].sudo().search_count([
            ('res_model', '=', self._name), ('res_id', '=', self.id), ('res_field', '=', False),
            ('description', '=', JPEG_COPY), ('name', '=', f'{self.id}-{checksum}.jpg')]))

    def _get_public_url(self, check_reachable=True, jpeg=False):
        """Public URL the platform servers can download the media from.

        ``check_reachable``: refuse a localhost / private address, which the platform cannot
        download from (it then answers with an unclear "invalid image" error).
        ``jpeg``: for the platforms that accept JPEG only: an image of another format is served as
        a JPEG copy."""
        self.ensure_one()
        if jpeg and self.media_type == 'image':
            attachment = self._jpeg_attachment()
        else:
            attachment = self._get_attachment()
        if not attachment:
            raise UserError(self.env._('Media "%s" has no file.', self.name))
        icp = self.env['ir.config_parameter'].sudo()
        base_url = icp.get_param('medsos.public_base_url') or icp.get_param('web.base.url')
        if check_reachable and not _is_public_host(urlparse(base_url).hostname):
            raise UserError(self.env._(
                'Media "%(name)s" cannot be sent: the platform downloads it from %(url)s, which is not '
                'reachable from the internet. Set the system parameter "medsos.public_base_url" to a '
                'public HTTPS address of this Odoo.',
                name=self.name, url=base_url))
        token = attachment.generate_access_token()[0]
        filename = self.file_name or attachment.name or 'media'
        if attachment.mimetype == 'image/jpeg' and not filename.lower().endswith(('.jpg', '.jpeg')):
            filename = os.path.splitext(filename)[0] + '.jpg'
        return f"{base_url.rstrip('/')}/web/content/{attachment.id}/{quote(filename)}?access_token={token}"

    def _ensure_access_tokens(self, jpeg=False):
        """Create the access token of the hosted files (and the JPEG copies of the images when
        ``jpeg``). Returns True when something was created: the platform downloads the file while
        this transaction is still open, so it must be committed before the platform is called
        (otherwise it gets a 404)."""
        created = False
        for rec in self.filtered('file'):
            if jpeg and rec.media_type == 'image':
                existed = rec._get_attachment().mimetype == 'image/jpeg' or rec._jpeg_copy_exists()
                attachment = rec._jpeg_attachment()
                created = created or not existed
            else:
                attachment = rec._get_attachment()
            if attachment and not attachment.access_token:
                attachment.generate_access_token()
                created = True
        return created

    def action_open_file(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': self._get_public_url(check_reachable=False),
                'target': 'new'}

    def _get_binary(self):
        """Raw bytes + mimetype (used by APIs that require direct upload, e.g. X)."""
        self.ensure_one()
        attachment = self._get_attachment()
        if not attachment:
            raise UserError(self.env._('Media "%s" must be uploaded as a file for this platform.',
                                       self.name))
        return attachment.raw, attachment.mimetype
