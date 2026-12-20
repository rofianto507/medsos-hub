import logging
from datetime import timedelta

from odoo import api, fields, models
from odoo.tools import format_datetime

from .medsos_post import NO_INSIGHT_PLATFORMS
from .medsos_youtube_sums import NO_DERIVED_METRIC_PLATFORMS

_logger = logging.getLogger(__name__)

TOP_POSTS = 3
COMPARED_ACCOUNTS = 5
# The best time is only shown with this many posts in the period.
BEST_TIME_MIN_POSTS = 5


class MedsosAccountStat(models.Model):
    """Followers of an account, one row per day. Written by the server only (daily job, connection
    test). Not kept for YouTube: its API policies allow neither a longer history nor derived metrics."""
    _name = 'medsos.account.stat'
    _description = 'Account Follower History'
    _inherit = ['medsos.company.guard']
    _company_source = 'account_id'
    _order = 'date desc, id desc'
    _rec_name = 'date'

    account_id = fields.Many2one('medsos.account', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='account_id.company_id', store=True)
    date = fields.Date(required=True)
    followers_count = fields.Integer('Followers')
    media_count = fields.Integer('Total Posts on Platform')

    _account_date_uniq = models.Constraint(
        'UNIQUE(account_id, date)',
        'The followers of this day are already stored.')


class MedsosAccount(models.Model):
    _inherit = 'medsos.account'

    stat_ids = fields.One2many('medsos.account.stat', 'account_id', string='Follower History')

    def _record_stat(self):
        """Store the followers of today (day of the company), or refresh the row of today."""
        self.ensure_one()
        if self.platform_code in NO_DERIVED_METRIC_PLATFORMS:
            return
        tz = self.company_id.partner_id.tz or self.env.user.tz or 'UTC'
        today = fields.Datetime.context_timestamp(self.with_context(tz=tz), fields.Datetime.now()).date()
        vals = {'followers_count': self.followers_count, 'media_count': self.media_count}
        # sudo: the history is read-only for users and managers
        Stat = self.env['medsos.account.stat'].sudo()
        stat = Stat.search([('account_id', '=', self.id), ('date', '=', today)], limit=1)
        if stat:
            stat.write(vals)
        else:
            Stat.create(dict(vals, account_id=self.id, date=today))

    # ── Statistics panel ──────────────────────────────────────────────
    def get_analytics_data(self, days=90):
        """Data of the Statistics tab (widget ``medsos_account_panel``) for the posts published in
        the last ``days`` days (0 = all). Runs with the rights of the user."""
        self.ensure_one()
        days = max(0, int(days or 0))
        derived = self.platform_code not in NO_DERIVED_METRIC_PLATFORMS
        reports = self.platform_code not in NO_INSIGHT_PLATFORMS
        posts = self._published_posts(days).sorted(lambda p: (p.published_date, p.id))
        # same order as the engagement rate: the first audience metric that has numbers
        visibility = next((f for f in ('reach', 'impressions', 'views') if any(posts.mapped(f))), 'views')
        data = {
            'derived': derived,
            'reports': reports,
            'followers': self.followers_count,
            'following': self.following_count if self.platform_code != 'facebook' else 0,
            'media_count': self.media_count,
            'last_sync': self._stat_date(self.last_sync),
            'published': len(posts),
            'visibility_field': visibility,
            'posts': [{
                'id': post.id,
                'caption': post.caption_preview or post.display_name,
                'cover': post.cover_media_id.id,
                'date': self._stat_date(post.published_date),
                'day': format_datetime(self.env, post.published_date, dt_format='d MMM'),
                'visibility': post[visibility],
                'engagement': post.engagement if derived else 0,
                'rate': post.engagement_rate if derived else 0,
                'likes': post.likes,
                'comments': post.comments,
                'views': post.views,
            } for post in posts] if reports else [],
            'activity': self._panel_activity(),
        }
        if derived and reports:
            ranked = posts.filtered('engagement').sorted(
                lambda p: (p.engagement, p[visibility], p.id), reverse=True)
            data.update({
                'visibility': sum(posts.mapped(visibility)),
                'engagement': sum(posts.mapped('engagement')),
                'rate': self._average_rate(posts),
                'top_ids': ranked[:TOP_POSTS].ids,
                'best_time': self._panel_best_time(posts),
                'comparison': self._panel_comparison(days),
                'growth': self._panel_growth(days),
            })
        else:
            # YouTube: videos may not be ranked, the newest ones are shown
            data['top_ids'] = posts[::-1][:TOP_POSTS].ids if reports else []
        return data

    def _published_posts(self, days):
        domain = [('account_id', 'in', self.ids), ('state', '=', 'published'), ('published_date', '!=', False)]
        if days:
            domain.append(('published_date', '>=', fields.Datetime.now() - timedelta(days=days)))
        return self.env['medsos.post'].search(domain)

    def _stat_date(self, date):
        return format_datetime(self.env, date, dt_format='short') if date else False

    @api.model
    def _average_rate(self, posts):
        """Same rule as ``avg_engagement_rate``: posts without interactions are left out."""
        rates = [rate for rate in posts.mapped('engagement_rate') if rate]
        return sum(rates) / len(rates) if rates else 0.0

    def _panel_activity(self):
        Post = self.env['medsos.post']
        domain = [('account_id', '=', self.id)]
        counts = dict(Post._read_group(domain, ['state'], ['__count']))
        upcoming = Post.search(domain + [('state', '=', 'scheduled'), ('scheduled_date', '!=', False)],
                               order='scheduled_date, id', limit=1)
        return {
            'last_post': self._stat_date(self.last_post_date),
            'next_post': self._stat_date(upcoming.scheduled_date),
            'next_id': upcoming.id,
            'scheduled': counts.get('scheduled', 0),
            'draft': counts.get('draft', 0),
            'failed': counts.get('failed', 0),
        }

    def _panel_best_time(self, posts):
        result = {'posts': len(posts), 'needed': BEST_TIME_MIN_POSTS, 'cells': [], 'max': 0}
        if len(posts) >= BEST_TIME_MIN_POSTS:
            best_time = self.env['medsos.dashboard']._best_time(posts.read(
                ['published_date', 'platform_code', 'reach', 'impressions', 'views', 'engagement']))
            if best_time['max']:
                result.update(cells=best_time['cells'], max=best_time['max'])
        return result

    def _panel_comparison(self, days):
        """Engagement rate next to the other accounts of the same platform and company."""
        others = self.search([('platform_id', '=', self.platform_id.id),
                              ('company_id', '=', self.company_id.id)]) | self
        posts = others._published_posts(days)
        rows = []
        for account, account_posts in posts.grouped('account_id').items():
            rate = self._average_rate(account_posts)
            if rate or account == self:
                rows.append({'id': account.id, 'name': account.name, 'rate': rate,
                             'posts': len(account_posts), 'current': account == self})
        rates = [row['rate'] for row in rows if not row['current']]
        if not rates or len(rows) == len(rates):  # nothing to compare with, or no post here
            return False
        rows.sort(key=lambda row: row['rate'], reverse=True)
        current = next(row for row in rows if row['current'])
        shown = [row for row in rows if not row['current']][:COMPARED_ACCOUNTS] + [current]
        return {
            'rows': sorted(shown, key=lambda row: row['rate'], reverse=True),
            'average': sum(rates) / len(rates),
            'others': len(rates),
        }

    def _panel_growth(self, days):
        domain = [('account_id', '=', self.id)]
        if days:
            domain.append(('date', '>=', fields.Date.context_today(self) - timedelta(days=days)))
        return [[fields.Date.to_string(stat.date), stat.followers_count]
                for stat in self.env['medsos.account.stat'].search(domain, order='date')]

    # ── Cron ──────────────────────────────────────────────────────────
    @api.model
    def _cron_refresh_profiles(self):
        """Once a day: followers, number of posts and picture of every connected account. A failure
        is only logged: the account keeps publishing, the token job decides about its state."""
        for account in self.search([('state', '=', 'connected')]):
            try:
                account._apply_profile(account._get_connector().fetch_profile())
                self.env.cr.commit()
            except Exception as e:  # noqa: BLE001 - keep cron alive for other accounts
                self.env.cr.rollback()
                _logger.warning('Medsos: profile refresh failed for %s: %s', account.name, e)
