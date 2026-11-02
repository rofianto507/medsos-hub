from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError


class MedsosPublishWizard(models.TransientModel):
    _name = 'medsos.publish.wizard'
    _description = 'Schedule / Publish Generated Content'

    generated_id = fields.Many2one('medsos.generated', required=True, ondelete='cascade')
    platform_id = fields.Many2one(related='generated_id.platform_id')
    company_id = fields.Many2one(related='generated_id.company_id')
    account_ids = fields.Many2many(
        'medsos.account', string='Accounts',
        compute='_compute_account_ids', store=True, readonly=False,
        domain="[('platform_id', '=', platform_id), ('state', '=', 'connected'), "
               "('company_id', '=', company_id)]")
    mode = fields.Selection([
        ('schedule', 'Schedule'),
        ('now', 'Publish Now'),
    ], default='schedule', required=True)
    scheduled_date = fields.Datetime('Schedule From')
    interval_minutes = fields.Integer(
        'Interval Between Accounts (min)', default=0,
        help='Spread the posts: each next account is scheduled N minutes after the previous one.')

    @api.depends('generated_id')
    def _compute_account_ids(self):
        for wiz in self:
            used = wiz.generated_id.post_ids.filtered(
                lambda p: p.state not in ('cancelled', 'failed')).account_id
            wiz.account_ids = self.env['medsos.account'].search([
                ('platform_id', '=', wiz.generated_id.platform_id.id),
                ('state', '=', 'connected'),
                ('company_id', '=', wiz.generated_id.company_id.id),
                ('id', 'not in', used.ids),
            ])

    def action_confirm(self):
        self.ensure_one()
        generated = self.generated_id
        if not self.account_ids:
            raise UserError(self.env._('Select at least one account.'))
        wrong = self.account_ids.filtered(lambda a: a.platform_id != generated.platform_id)
        if wrong:
            raise UserError(self.env._('%(platform)s content can only be published to %(platform)s accounts.',
                                       platform=generated.platform_id.name))
        used = generated.post_ids.filtered(
            lambda p: p.state not in ('cancelled', 'failed')).account_id & self.account_ids
        if used:
            raise UserError(self.env._('Already has an active post for: %s.',
                                       ', '.join(used.mapped('name'))))
        if self.mode == 'schedule' and not self.scheduled_date:
            raise UserError(self.env._('Set the schedule date first.'))

        posts = self.env['medsos.post']
        for index, account in enumerate(self.account_ids.sorted('name')):
            posts |= self.env['medsos.post'].create({
                'generated_id': generated.id,
                'content_id': generated.content_id.id,
                'account_id': account.id,
                'post_type': generated.post_type,
                'caption': generated.caption,
                'link_url': generated.link_url,
                'media_ids': [fields.Command.set(generated.media_ids.ids)],
                'scheduled_date': (self.scheduled_date + timedelta(minutes=(self.interval_minutes or 0) * index))
                if self.mode == 'schedule' else False,
            })

        if self.mode == 'now':
            posts.action_publish_now()
        else:
            for post in posts:
                try:
                    with self.env.cr.savepoint():
                        post.action_schedule()
                except UserError as e:
                    post.message_post(body=self.env._('Not scheduled: %s', e))
        message, notif_type = self._result_message(posts)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': self.env._('Schedule / Publish'),
                'message': message,
                'type': notif_type,
                'sticky': notif_type != 'success',
                'next': {
                    'type': 'ir.actions.act_window',
                    'name': self.env._('Posts'),
                    'res_model': 'medsos.post',
                    'view_mode': 'list,kanban,calendar,form',
                    'views': [(False, 'list'), (False, 'kanban'), (False, 'calendar'), (False, 'form')],
                    'domain': [('id', 'in', posts.ids)],
                },
            },
        }

    def _result_message(self, posts):
        """Toast text and type that tell what really happened to the posts."""
        if self.mode == 'schedule':
            scheduled = len(posts.filtered(lambda p: p.state == 'scheduled'))
            if scheduled == len(posts):
                return self.env._('%s post(s) scheduled.', scheduled), 'success'
            return self.env._('%(ok)s of %(total)s post(s) scheduled, the others need attention.',
                              ok=scheduled, total=len(posts)), 'warning'
        published = len(posts.filtered(lambda p: p.state == 'published'))
        failed = len(posts.filtered(lambda p: p.state == 'failed'))
        if published == len(posts):
            return self.env._('%s post(s) published.', published), 'success'
        if failed:
            return self.env._('%(ok)s post(s) published, %(failed)s failed. Open the failed post to see why.',
                              ok=published, failed=failed), 'danger'
        return self.env._('%s post(s) published, the rest is still being processed by the platform.',
                          published), 'info'
