from dateutil.relativedelta import relativedelta

import pytz

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import format_date

TRIAL_DAYS = 14
LIMIT_FIELDS = ('max_companies', 'max_accounts', 'max_users', 'max_ai')


class MedsosPlan(models.Model):
    """What a customer may use. Optional: a company without a subscription has no limits."""
    _name = 'medsos.plan'
    _description = 'Customer Plan'
    _order = 'sequence, price, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    currency_id = fields.Many2one('res.currency', required=True,
                                  default=lambda self: self.env.company.currency_id)
    price = fields.Monetary('Price per Month')
    max_companies = fields.Integer('Companies', default=1, help='0 = unlimited')
    max_accounts = fields.Integer('Social Media Accounts', default=5, help='0 = unlimited')
    max_users = fields.Integer('Users', default=2, help='0 = unlimited. Medsos managers are not counted.')
    max_ai = fields.Integer('AI Generations per Month', default=150, help='0 = unlimited')
    note = fields.Text('Notes')

    _limits_positive = models.Constraint(
        'CHECK(max_companies >= 0 AND max_accounts >= 0 AND max_users >= 0 AND max_ai >= 0)',
        'A limit cannot be negative.')


class MedsosSubscription(models.Model):
    """The plan of one customer, for one or more companies (an agency has one per client). Only
    managers read it; what customers see comes from ``_usage_data``.

    The limits are copied from the plan and can be changed per customer: a later change of the plan
    does not touch running subscriptions. No record rule: managers follow every customer."""
    _name = 'medsos.subscription'
    _description = 'Customer Subscription'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_end, name, id'

    name = fields.Char('Customer', required=True, tracking=True)
    active = fields.Boolean(default=True)
    plan_id = fields.Many2one('medsos.plan', required=True, ondelete='restrict', tracking=True)
    company_ids = fields.Many2many('res.company', string='Companies', tracking=True,
                                   help='The limits apply to these companies together.')
    trial = fields.Boolean('Free Trial', tracking=True)
    currency_id = fields.Many2one(related='plan_id.currency_id')
    price = fields.Monetary('Price per Month', compute='_compute_from_plan', store=True, readonly=False,
                            tracking=True, help='Can differ from the plan, for example for an early customer.')
    date_start = fields.Date('Start', default=fields.Date.context_today, required=True)
    date_end = fields.Date('Valid Until', tracking=True, help='Last day. Empty = no end.')
    max_companies = fields.Integer('Max. Companies', compute='_compute_from_plan', store=True, readonly=False,
                                   help='0 = unlimited')
    max_accounts = fields.Integer('Max. Accounts', compute='_compute_from_plan', store=True, readonly=False,
                                  help='0 = unlimited')
    max_users = fields.Integer('Max. Users', compute='_compute_from_plan', store=True, readonly=False,
                               help='0 = unlimited. Medsos managers are not counted.')
    max_ai = fields.Integer('Max. AI Generations', compute='_compute_from_plan', store=True, readonly=False,
                            help='0 = unlimited')
    note = fields.Text('Notes')

    state = fields.Selection([
        ('trial', 'Trial'),
        ('running', 'Active'),
        ('expired', 'Expired'),
    ], compute='_compute_state')
    company_count = fields.Integer('Companies Used', compute='_compute_usage')
    account_count = fields.Integer('Accounts Used', compute='_compute_usage')
    user_count = fields.Integer('Users Used', compute='_compute_usage')
    ai_count = fields.Integer('AI Used This Month', compute='_compute_usage')
    is_over_limit = fields.Boolean(compute='_compute_usage')

    _limits_positive = models.Constraint(
        'CHECK(max_companies >= 0 AND max_accounts >= 0 AND max_users >= 0 AND max_ai >= 0)',
        'A limit cannot be negative.')

    # ── Computed ──────────────────────────────────────────────────────
    @api.depends('plan_id')
    def _compute_from_plan(self):
        for rec in self:
            for name in ('price', *LIMIT_FIELDS):
                rec[name] = rec.plan_id[name]

    @api.depends('date_end', 'trial')
    def _compute_state(self):
        for rec in self:
            if rec.date_end and rec.date_end < rec._today():
                rec.state = 'expired'
            else:
                rec.state = 'trial' if rec.trial else 'running'

    @api.depends('company_ids', *LIMIT_FIELDS)
    def _compute_usage(self):
        for rec in self:
            rec.company_count = len(rec.company_ids)
            rec.account_count = rec._count_accounts()
            rec.user_count = rec._count_users()
            rec.ai_count = rec._count_ai()
            rec.is_over_limit = any(limit and used > limit for used, limit in (
                (rec.company_count, rec.max_companies), (rec.account_count, rec.max_accounts),
                (rec.user_count, rec.max_users), (rec.ai_count, rec.max_ai)))

    @api.constrains('company_ids', 'active', 'max_companies')
    def _check_companies(self):
        for rec in self.filtered('active'):
            if rec.max_companies and len(rec.company_ids) > rec.max_companies:
                raise ValidationError(self.env._(
                    '%(plan)s allows %(limit)s company(ies).', plan=rec.plan_id.name, limit=rec.max_companies))
            other = self.with_context(active_test=True).search([('id', '!=', rec.id), ('company_ids', 'in', rec.company_ids.ids)], limit=1)
            if other:
                raise ValidationError(self.env._(
                    'A company can have one subscription only: "%s" already covers one of these companies.',
                    other.name))

    @api.onchange('trial')
    def _onchange_trial(self):
        if self.trial and not self.date_end:
            self.date_end = (self.date_start or self._today()) + relativedelta(days=TRIAL_DAYS)

    @api.constrains('date_start', 'date_end')
    def _check_dates(self):
        if any(rec.date_end and rec.date_end < rec.date_start for rec in self):
            raise ValidationError(self.env._('The subscription cannot end before it starts.'))

    # ── Usage ─────────────────────────────────────────────────────────
    def _tz(self):
        """One time zone per customer, so that the month starts at the same moment for all users."""
        return pytz.timezone(self.company_ids[:1].partner_id.tz or self.env.user.tz or 'UTC')

    def _today(self):
        return pytz.utc.localize(fields.Datetime.now()).astimezone(self._tz()).date()

    def _count_accounts(self):
        return self.env['medsos.account'].sudo().with_context(active_test=True).search_count([
            ('company_id', 'in', self.company_ids.ids), ('state', '!=', 'disabled')])

    def _count_users(self):
        return self.env['res.users'].sudo().with_context(active_test=True).search_count([
            ('company_ids', 'in', self.company_ids.ids),
            ('all_group_ids', 'in', self.env.ref('medsos.group_medsos_user').id),
            ('all_group_ids', 'not in', self.env.ref('medsos.group_medsos_manager').id)])

    def _count_ai(self):
        start = self._tz().localize(fields.Datetime.to_datetime(self._today().replace(day=1)))
        return self.env['medsos.ai.usage'].sudo().search_count([
            ('company_id', 'in', self.company_ids.ids),
            ('date', '>=', start.astimezone(pytz.utc).replace(tzinfo=None))])

    # ── Checks, called where something is used ────────────────────────
    @api.model
    def _of(self, company):
        """The subscription of the company (sudo), empty when it has no limits."""
        # the caller may work with archived records: archived subscriptions and accounts never count
        Subscription = self.sudo().with_context(active_test=True)
        return Subscription.search([('company_ids', 'in', company.ids)], limit=1) if company else Subscription

    def _check_running(self):
        for rec in self:
            if rec.state == 'expired':
                raise UserError(self.env._(
                    'Your plan ended on %s. Your data is safe, and posts that are already scheduled are '
                    'still published. Renew the plan to continue.', format_date(self.env, rec.date_end)))

    @api.model
    def _check_ai(self, company, wanted=1):
        """Before calling the AI: raise when the plan has ended or the month is used up."""
        subscription = self._of(company)
        subscription._check_running()
        if subscription.max_ai:
            left = max(0, subscription.max_ai - subscription._count_ai())
            if wanted > left:
                raise UserError(self.env._(
                    'Your plan has %(left)s of %(limit)s AI generations left this month, and this needs '
                    '%(wanted)s. Choose fewer platforms, wait for next month, or ask for a larger plan.',
                    left=left, limit=subscription.max_ai, wanted=wanted))

    def _check_accounts(self):
        for rec in self:
            rec._check_running()
            if rec.max_accounts and rec._count_accounts() > rec.max_accounts:
                raise UserError(self.env._(
                    'Your plan allows %s social media accounts. Disconnect an account you no longer use, '
                    'select fewer accounts, or ask for a larger plan.', rec.max_accounts))

    @api.model
    def _ai_left_label(self, company):
        """Shown in the AI wizards; False without a limit."""
        subscription = self._of(company)
        if not subscription.max_ai:
            return False
        return self.env._('%(left)s of %(limit)s left this month',
                          left=max(0, subscription.max_ai - subscription._count_ai()), limit=subscription.max_ai)

    @api.model
    def _usage_data(self, company):
        """Plan of the company for the dashboard, without price or notes."""
        rec = self._of(company)
        if not rec:
            return False
        return {
            'name': rec.plan_id.name,
            'state': rec.state,
            'date_end': format_date(self.env, rec.date_end) if rec.date_end else False,
            'days_left': (rec.date_end - rec._today()).days if rec.date_end else False,
            'ai': [rec.ai_count, rec.max_ai],
            'accounts': [rec.account_count, rec.max_accounts],
            'users': [rec.user_count, rec.max_users],
        }

    # ── Buttons ───────────────────────────────────────────────────────
    def _renew(self, months):
        for rec in self:
            today = rec._today()
            # a late renewal starts today, an early one is added to the remaining days
            base = rec.date_end if rec.date_end and rec.date_end >= today else today - relativedelta(days=1)
            rec.write({'date_end': base + relativedelta(months=months), 'trial': False})

    def action_renew_month(self):
        self._renew(1)

    def action_renew_year(self):
        self._renew(12)

    def action_view_ai_usage(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('AI Usage'),
            'res_model': 'medsos.ai.usage',
            'view_mode': 'list,pivot',
            'domain': [('company_id', 'in', self.company_ids.ids)],
        }


class MedsosAiUsage(models.Model):
    """One row per AI generation, written by the server for every company."""
    _name = 'medsos.ai.usage'
    _description = 'AI Usage'
    _order = 'date desc, id desc'
    _rec_name = 'date'

    date = fields.Datetime(default=fields.Datetime.now, required=True, index=True)
    company_id = fields.Many2one('res.company', required=True, ondelete='cascade', index=True)
    user_id = fields.Many2one('res.users', default=lambda self: self.env.user, ondelete='set null')
    platform_id = fields.Many2one('medsos.platform', ondelete='set null')
    kind = fields.Selection([
        ('caption', 'Caption'),
        ('image', 'Image Text'),
        ('comments', 'Comment Analysis'),
    ], required=True)
    ai_model = fields.Char('AI Model')

    @api.model
    def _record(self, company, kind, platforms=None, ai_model=False):
        """One generation per platform, or a single one without platforms."""
        self.sudo().create([{
            'company_id': company.id, 'kind': kind, 'platform_id': platform and platform.id,
            'ai_model': ai_model, 'user_id': self.env.uid,
        } for platform in (platforms or [False])])


class ResUsers(models.Model):
    _inherit = 'res.users'

    @api.constrains('company_ids', 'group_ids', 'active')
    def _check_medsos_plan_users(self):
        """A new Medsos user must fit in the plan of each of the companies."""
        if not self.env.ref('medsos.group_medsos_manager', raise_if_not_found=False):
            return  # the module is being installed
        Subscription = self.env['medsos.subscription'].sudo().with_context(active_test=True)
        users = self.sudo().filtered(
            lambda u: u.active and u.has_group('medsos.group_medsos_user')
            and not u.has_group('medsos.group_medsos_manager'))
        if not users:
            return
        for subscription in Subscription.search([('company_ids', 'in', users.company_ids.ids)]):
            if subscription.max_users and subscription._count_users() > subscription.max_users:
                raise ValidationError(self.env._(
                    'The plan of "%(customer)s" allows %(limit)s user(s).',
                    customer=subscription.name, limit=subscription.max_users))
