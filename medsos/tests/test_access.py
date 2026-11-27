from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestSharedHashtags(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['res.company'].create({'name': 'Partner A'})
        cls.other = cls.env['res.company'].create({'name': 'Partner B'})
        cls.partner = new_test_user(
            cls.env, login='tag-partner', groups='medsos.group_medsos_user',
            company_id=cls.company.id, company_ids=[fields.Command.set(cls.company.ids)])
        cls.manager = new_test_user(cls.env, login='tag-manager', groups='medsos.group_medsos_manager')
        cls.shared = cls.env['medsos.hashtag'].create({'name': 'sharedtag', 'company_id': False})

    def _as_partner(self, records):
        return records.with_user(self.partner).with_company(self.company)

    def test_a_partner_uses_but_cannot_change_shared_hashtags(self):
        shared = self._as_partner(self.shared)
        self.assertEqual(shared.name, 'sharedtag')
        content = self._as_partner(self.env['medsos.content']).create({
            'name': 'With a shared tag', 'hashtag_ids': [fields.Command.set(self.shared.ids)]})
        self.assertEqual(content.hashtag_ids, self.shared)
        for vals in ({'name': 'changed'}, {'active': False}, {'company_id': self.company.id}):
            with self.assertRaises(AccessError):
                shared.write(vals)

    def test_a_partner_manages_the_hashtags_of_their_company(self):
        tag = self._as_partner(self.env['medsos.hashtag']).create({'name': '#mine'})
        self.assertEqual(tag.company_id, self.company)
        tag.write({'name': 'minetoo'})
        self.assertEqual(tag.name, 'minetoo')

    def test_a_partner_cannot_make_a_hashtag_shared_or_give_it_away(self):
        Tag = self._as_partner(self.env['medsos.hashtag'])
        with self.assertRaises(AccessError):
            Tag.create({'name': 'forall', 'company_id': False})
        for company_id in (False, self.other.id):
            tag = Tag.create({'name': f'move{company_id}'})
            with self.assertRaises(AccessError):
                tag.write({'company_id': company_id})
                self.env.flush_all()

    def test_a_manager_changes_shared_hashtags(self):
        shared = self.shared.with_user(self.manager)
        shared.write({'name': 'renamed'})
        self.assertEqual(shared.name, 'renamed')
        self.env['medsos.hashtag'].with_user(self.manager).create({'name': 'newshared', 'company_id': False})
        shared.unlink()


@tagged('post_install', '-at_install')
class TestCompanyBoundaries(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        companies = cls.env['res.company'].create([{'name': 'Partner A'}, {'name': 'Partner B'}])
        cls.company, cls.other = companies
        cls.partner = new_test_user(
            cls.env, login='bound-partner', groups='medsos.group_medsos_user',
            company_id=cls.company.id, company_ids=[fields.Command.set(cls.company.ids)])
        cls.platform = cls.env['medsos.platform'].search([('code', '=', 'facebook')])
        cls.mine, cls.theirs = cls._records(cls.company, 'a'), cls._records(cls.other, 'b')

    @classmethod
    def _records(cls, company, key):
        env = cls.env(context=dict(cls.env.context, allowed_company_ids=company.ids))
        content = env['medsos.content'].create({'name': key, 'company_id': company.id})
        account = env['medsos.account'].create({
            'name': key, 'platform_id': cls.platform.id, 'external_id': f'bound-{key}',
            'company_id': company.id})
        post = env['medsos.post'].create({'account_id': account.id, 'content_id': content.id})
        return {
            'content': content, 'account': account, 'post': post,
            'media': env['medsos.media'].create({
                'content_id': content.id, 'name': key, 'media_type': 'image',
                'external_url': 'https://example.com/a.jpg'}),
            'generated': env['medsos.generated'].create({
                'content_id': content.id, 'platform_id': cls.platform.id}),
            'insight': env['medsos.post.insight'].create({'post_id': post.id}),
            'comment': env['medsos.post.comment'].create({
                'post_id': post.id, 'external_id': f'bound-{key}', 'message': key}),
        }

    def _as_partner(self, record):
        return record.with_user(self.partner).with_context(allowed_company_ids=self.company.ids)

    def _assert_refused(self, name, vals):
        with self.assertRaises(AccessError, msg=name):
            self._as_partner(self.mine[name]).write(vals)
            self.env.flush_all()

    def test_a_partner_cannot_move_content_to_another_company(self):
        self._assert_refused('content', {'company_id': self.other.id})

    def test_a_partner_cannot_point_a_post_to_the_account_of_another_company(self):
        self._assert_refused('post', {'account_id': self.theirs['account'].id})
        self._assert_refused('post', {'account_id': self.theirs['account'].id, 'content_id': False})

    def test_a_partner_cannot_move_records_under_those_of_another_company(self):
        for name, parent in (('media', 'content'), ('generated', 'content'),
                             ('insight', 'post'), ('comment', 'post')):
            self._assert_refused(name, {f'{parent}_id': self.theirs[parent].id})

    def test_a_partner_can_still_change_their_own_records(self):
        second = self.env['medsos.content'].create({'name': 'second', 'company_id': self.company.id})
        self._as_partner(self.mine['content']).write({'name': 'new', 'company_id': self.company.id})
        self._as_partner(self.mine['media']).write({'content_id': second.id})
        self._as_partner(self.mine['post']).write({'account_id': self.mine['account'].id})
        self.env.flush_all()
        self.assertEqual(self.mine['media'].company_id, self.company)

    def test_archive_is_only_offered_to_those_who_can_archive(self):
        Account = self.env['medsos.account']
        self.assertTrue(Account.with_user(self.partner).fields_get(['active'])['active']['readonly'])
        manager = new_test_user(self.env, login='bound-manager', groups='medsos.group_medsos_manager')
        self.assertFalse(Account.with_user(manager).fields_get(['active'])['active']['readonly'])

