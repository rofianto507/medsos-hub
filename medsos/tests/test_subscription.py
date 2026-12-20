from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, TransactionCase, new_test_user, tagged

from ..wizard import generate_wizard

GET_LLM = f'{generate_wizard.__name__}.get_llm'


class FakeLLM:
    provider, model = 'gemini', 'fake'

    def complete(self, system, user, max_tokens=4096):
        return '["One caption"]'


@tagged('post_install', '-at_install')
class TestSubscription(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company, cls.second, cls.free = cls.env['res.company'].create(
            [{'name': 'Customer A'}, {'name': 'Customer A branch'}, {'name': 'No plan'}])
        cls.facebook = cls.env['medsos.platform'].search([('code', '=', 'facebook')])
        cls.threads = cls.env['medsos.platform'].search([('code', '=', 'threads')])
        cls.plan = cls.env['medsos.plan'].create({
            'name': 'Small', 'price': 10, 'max_companies': 2, 'max_accounts': 2, 'max_users': 1, 'max_ai': 3})
        cls.subscription = cls.env['medsos.subscription'].create({
            'name': 'Customer', 'plan_id': cls.plan.id,
            'company_ids': [fields.Command.set((cls.company | cls.second).ids)]})
        cls.user = new_test_user(
            cls.env, login='plan-user', groups='medsos.group_medsos_user',
            company_id=cls.company.id, company_ids=[fields.Command.set(cls.company.ids)])

    def _account(self, key, company=None, **vals):
        return self.env['medsos.account'].create({
            'name': key, 'platform_id': self.facebook.id, 'external_id': f'plan-{key}',
            'company_id': (company or self.company).id, **vals})

    def _wizard(self, platforms, company=None):
        env = self.env(context=dict(self.env.context, allowed_company_ids=(company or self.company).ids))
        content = env['medsos.content'].create({'name': 'Promo', 'company_id': (company or self.company).id})
        return env['medsos.generate.wizard'].create({
            'content_id': content.id, 'count': '1', 'platform_ids': [fields.Command.set(platforms.ids)]})

    def _expire(self):
        today = fields.Date.today()
        self.subscription.write({'date_start': today - timedelta(days=40), 'date_end': today - timedelta(days=3)})

    def test_accounts_are_counted_over_all_companies(self):
        first = self._account('1')
        self._account('2', self.second)
        with self.assertRaises(UserError):
            self._account('3')
        first.action_disable()
        self._account('4')
        with self.assertRaises(UserError):
            first.action_reset()

    def test_ai_is_limited_per_month(self):
        with patch(GET_LLM, return_value=FakeLLM()):
            wizard = self._wizard(self.facebook | self.threads)
            wizard.action_generate_preview()
            self.assertEqual(self.subscription._count_ai(), 2)
            with self.assertRaises(UserError):  # 2 wanted, 1 left
                wizard.action_generate_preview()
            self.env['medsos.ai.usage'].search([('company_id', '=', self.company.id)]).write(
                {'date': fields.Datetime.now() - timedelta(days=40)})
            self.assertEqual(self.subscription._count_ai(), 0)
            wizard.action_generate_preview()

    def test_no_subscription_means_no_limit(self):
        for number in range(4):
            self._account(f'free{number}', self.free)
        with patch(GET_LLM, return_value=FakeLLM()):
            for _number in range(3):
                self._wizard(self.facebook | self.threads, self.free).action_generate_preview()
        self.assertFalse(self.env['medsos.subscription']._usage_data(self.free))

    def test_expired_plan_stops_new_work_only(self):
        account = self._account('1', state='connected')
        post = self.env['medsos.post'].create({
            'account_id': account.id, 'caption': 'Hi', 'scheduled_date': fields.Datetime.now()})
        self._expire()
        self.assertEqual(self.subscription.state, 'expired')
        with self.assertRaises(UserError):
            post.action_schedule()
        with self.assertRaises(UserError):
            self._account('2')
        with patch(GET_LLM, return_value=FakeLLM()), self.assertRaises(UserError):
            self._wizard(self.facebook).action_generate_preview()
        account.write({'state': 'error'})  # the jobs can still change the account
        self.subscription.action_renew_month()
        self.assertEqual(self.subscription.state, 'running')
        post.account_id.state = 'connected'
        post.action_schedule()

    def test_users_are_limited_but_managers_are_not(self):
        vals = {'company_id': self.company.id, 'company_ids': [fields.Command.set(self.company.ids)]}
        with self.assertRaises(ValidationError):
            new_test_user(self.env, login='plan-user2', groups='medsos.group_medsos_user', **vals)
        new_test_user(self.env, login='plan-staff', groups='medsos.group_medsos_manager', **vals)
        self.user.write({'name': 'Still editable'})

    def test_one_subscription_per_company_and_price_is_kept(self):
        with self.assertRaises(ValidationError):
            self.env['medsos.subscription'].create({
                'name': 'Twice', 'plan_id': self.plan.id, 'company_ids': [fields.Command.set(self.company.ids)]})
        with self.assertRaises(ValidationError):
            self.subscription.company_ids |= self.free
        self.subscription.price = 5
        self.plan.write({'price': 20, 'max_ai': 1})
        self.assertEqual((self.subscription.price, self.subscription.max_ai), (5, 3))

    def test_renewal_is_added_to_the_remaining_days(self):
        end = fields.Date.today() + timedelta(days=10)
        self.subscription.date_end = end
        self.subscription.action_renew_month()
        self.assertEqual(self.subscription.date_end, fields.Date.add(end, months=1))

    def test_customers_see_their_usage_but_not_the_subscription(self):
        Subscription = self.env['medsos.subscription'].with_user(self.user)
        with self.assertRaises(AccessError):
            Subscription.search([]).read(['price'])
        with self.assertRaises(AccessError):
            self.env['medsos.ai.usage'].with_user(self.user).search([])
        data = self.env['medsos.dashboard'].with_user(self.user).with_context(
            allowed_company_ids=self.company.ids).get_dashboard_data()['plan']
        self.assertEqual((data['name'], data['ai'], data['users']), ('Small', [0, 3], [1, 1]))
        self.assertNotIn('price', data)

    def test_a_trial_ends_by_itself(self):
        form = Form(self.env['medsos.subscription'])
        form.name, form.plan_id, form.trial = 'Trial', self.plan, True
        trial = form.save()
        self.assertEqual(trial.date_end, fields.Date.add(trial.date_start, days=14))
        self.assertEqual(trial.state, 'trial')
