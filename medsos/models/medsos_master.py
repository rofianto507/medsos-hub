from odoo import api, fields, models


class MedsosContentCategory(models.Model):
    _name = 'medsos.content.category'
    _description = 'Content Category / Pillar'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    description = fields.Text()
    color = fields.Integer('Color Index')
    active = fields.Boolean(default=True)

    _name_uniq = models.Constraint('UNIQUE(name)', 'Category name must be unique.')


class MedsosTag(models.Model):
    _name = 'medsos.tag'
    _description = 'Content Tag'
    _order = 'name'

    name = fields.Char(required=True)
    color = fields.Integer('Color Index')

    _name_uniq = models.Constraint('UNIQUE(name)', 'Tag name must be unique.')


class MedsosHashtag(models.Model):
    _name = 'medsos.hashtag'
    _description = 'Hashtag Library'
    _order = 'sequence, name'

    name = fields.Char('Hashtag', required=True, help='Without the # sign.')
    sequence = fields.Integer(default=10)
    platform_ids = fields.Many2many(
        'medsos.platform', string='Platforms',
        help='Leave empty to use the hashtag on every platform.')
    category_id = fields.Many2one('medsos.content.category', string='Category')
    active = fields.Boolean(default=True)

    _name_uniq = models.Constraint('UNIQUE(name)', 'Hashtag already exists.')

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
