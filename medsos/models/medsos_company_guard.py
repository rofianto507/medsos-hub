from odoo import models


class MedsosCompanyGuard(models.AbstractModel):
    """Record rules are checked on the values a record had before a change. Without a second check, a
    user could move a record to another company (partner), for example by pointing a post to the
    account of another company, which would then publish it."""
    _name = 'medsos.company.guard'
    _description = 'Keep records inside the allowed companies'

    # the field that decides the company of the record
    _company_source = 'company_id'

    def write(self, vals):
        result = super().write(vals)
        if self._company_source in vals:
            self.check_access('write')
        return result
