import base64

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from ..services import imagegen


class MedsosBrand(models.Model):
    """Branding of one company (partner). It is the base of the generated images; it does not
    touch the colors or the logo of the company itself (those change every Odoo report)."""
    _name = 'medsos.brand'
    _inherit = ['medsos.company.guard']
    _description = 'Brand'
    _order = 'company_id'

    name = fields.Char('Brand Name', required=True, help='Shown in the footer of generated images.')
    company_id = fields.Many2one(
        'res.company', required=True, index=True, default=lambda self: self.env.company)
    logo = fields.Image(max_width=imagegen.MAX_LOGO_SIDE, max_height=imagegen.MAX_LOGO_SIDE,
                        help='Square or horizontal logo with a transparent background works best.')
    primary_color = fields.Char(default='#6D28D9', required=True)
    secondary_color = fields.Char(default='#EC4899', required=True,
                                  help='The gradient goes from the primary to the secondary color.')
    text_color = fields.Char(
        help='Leave empty to choose white or dark automatically, whichever reads better.')
    tagline = fields.Char()
    handle = fields.Char('Handle / Website', help='For example @mybrand or mybrand.com.')
    font = fields.Selection(
        [(key, value[0]) for key, value in imagegen.FONTS.items()], default='montserrat', required=True)
    text_align = fields.Selection([('left', 'Left'), ('center', 'Center')], default='left', required=True)
    logo_position = fields.Selection([
        ('top_left', 'Top left'),
        ('top_right', 'Top right'),
        ('bottom_left', 'Bottom left'),
        ('bottom_right', 'Bottom right'),
        ('none', 'No logo'),
    ], default='top_left', required=True)
    pattern = fields.Selection(
        [(key, label) for key, label in imagegen.PATTERNS.items()], default='bubbles', required=True,
        help='Pattern drawn over the gradient. It can be changed for each image.')
    show_footer = fields.Boolean(
        'Show Footer', default=True, help='Brand name, handle and tagline at the bottom of the image.')
    preview = fields.Image(compute='_compute_preview', max_width=540, max_height=540)

    _company_uniq = models.Constraint('UNIQUE(company_id)', 'This company already has a brand.')

    @api.constrains('primary_color', 'secondary_color', 'text_color')
    def _check_colors(self):
        for brand in self:
            for value in (brand.primary_color, brand.secondary_color, brand.text_color):
                if value and not imagegen.HEX_RE.match(value):
                    raise ValidationError(_('Colors must look like #RRGGBB, for example #6D28D9.'))

    @api.depends('name', 'logo', 'primary_color', 'secondary_color', 'text_color', 'tagline', 'handle',
                 'font', 'text_align', 'logo_position', 'show_footer', 'pattern')
    def _compute_preview(self):
        for brand in self:
            try:
                data = imagegen.render(
                    540, 540, _('Your headline appears here'), _('A supporting sentence from your content.'),
                    _('Learn more'), **brand._render_params())
                brand.preview = base64.b64encode(data)
            except Exception:  # a half-typed form must not break the screen
                brand.preview = False

    def _render_params(self):
        """Keyword arguments of imagegen.render() for this brand."""
        self.ensure_one()
        return {
            'color_a': self.primary_color,
            'color_b': self.secondary_color,
            'text_color': self.text_color or None,
            'font': self.font,
            'align': self.text_align,
            'logo': base64.b64decode(self.logo) if self.logo else None,
            'logo_position': self.logo_position,
            'brand_name': self.name or '',
            'tagline': self.tagline or '',
            'handle': self.handle or '',
            'show_footer': self.show_footer,
            'pattern': self.pattern,
        }

    @api.model
    def _for_company(self, company=None):
        """The brand of the company, or an empty recordset."""
        return self.search([('company_id', '=', (company or self.env.company).id)], limit=1)

    @api.model
    def action_open_brand(self):
        """Open the form of the brand of the current company; it is created on the first visit,
        from the name and the logo of the company, so nobody starts from an empty screen."""
        brand = self._for_company()
        if not brand:
            company = self.env.company
            brand = self.create({'name': company.name, 'company_id': company.id, 'logo': company.logo})
        return {
            'type': 'ir.actions.act_window',
            'name': _('Branding'),
            'res_model': self._name,
            'res_id': brand.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'current',
        }
