from odoo import api, fields, models


class MedsosContentCategory(models.Model):
    _name = 'medsos.content.category'
    _description = 'Content Category'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    description = fields.Text()
    color = fields.Integer('Color Index')
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', help='Leave empty to share the category with every company (partner).')

    _name_uniq = models.Constraint('UNIQUE(name, company_id)', 'Category name must be unique.')


class MedsosHashtag(models.Model):
    _name = 'medsos.hashtag'
    _description = 'Hashtag Library'
    _inherit = ['medsos.company.guard']
    _order = 'sequence, name'

    name = fields.Char('Hashtag', required=True, help='Without the # sign.')
    sequence = fields.Integer(default=10)
    platform_ids = fields.Many2many(
        'medsos.platform', string='Platforms',
        help='Leave empty to use the hashtag on every platform.')
    category_id = fields.Many2one('medsos.content.category', string='Category', check_company=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', default=lambda self: self.env.company,
        help='Leave empty to share the hashtag with every company (partner).')

    _check_company_auto = True
    _name_uniq = models.Constraint('UNIQUE(name, company_id)', 'Hashtag already exists.')

    @api.model
    def _normalize(self, value):
        return (value or '').strip().lstrip('#').replace(' ', '')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name'):
                vals['name'] = self._normalize(vals['name'])
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('name'):
            vals['name'] = self._normalize(vals['name'])
        return super().write(vals)

    def _is_for_platform(self, platform):
        self.ensure_one()
        return not self.platform_ids or platform in self.platform_ids
