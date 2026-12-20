from collections import defaultdict
from datetime import datetime, time, timedelta

import pytz
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError

from .medsos_post import NO_DERIVED_METRIC_PLATFORMS

# Longest period the dashboard accepts (days); wider requests are cut to this.
MAX_RANGE_DAYS = 3 * 366
TOP_POST_LIMIT = 5
YOUTUBE_VIDEO_LIMIT = 8
QUEUE_LIMIT = 6
POST_FIELDS = ['account_id', 'platform_id', 'platform_code', 'content_id', 'published_date', 'reach',
               'impressions', 'views', 'engagement']


class MedsosDashboard(models.AbstractModel):
    """Data for the Medsos KPI dashboard (client action ``medsos_dashboard``).

    Metrics are the latest values of the posts *published* in the chosen period (the period
    filters on ``published_date``). Every search runs with the user's rights, so record rules
    (multi-company) apply as everywhere else.
    """
    _name = 'medsos.dashboard'
    _description = 'Medsos Dashboard'

    # ── Helpers ───────────────────────────────────────────────────────
    def _check_access(self):
        # An AbstractModel has no access rights of its own: check the group explicitly.
        if not self.env.su and not self.env.user.has_group('medsos.group_medsos_user'):
            raise AccessError(self.env._('Only Medsos users can open the dashboard.'))

    def _tz(self):
        return pytz.timezone(self.env.user.tz or self.env.company.partner_id.tz or 'UTC')

    def _utc_range(self, d_from, d_to):
        """Local dates (inclusive) → naive UTC datetimes [start, end)."""
        tz = self._tz()
        start = tz.localize(datetime.combine(d_from, time.min)).astimezone(pytz.utc)
        end = tz.localize(datetime.combine(d_to + timedelta(days=1), time.min)).astimezone(pytz.utc)
        return start.replace(tzinfo=None), end.replace(tzinfo=None)

    def _local(self, dt):
        return pytz.utc.localize(dt).astimezone(self._tz())

    @staticmethod
    def _rate(engagement, base):
        return round(engagement / base * 100.0, 2) if base else 0.0

    @staticmethod
    def _base(post):
        # Same base as the insight snapshot: reach, else impressions, else views.
        return post['reach'] or post['impressions'] or post['views']

    @staticmethod
    def _delta(current, previous):
        """Change against the previous period in %, or None when there is nothing to compare."""
        if not previous:
            return None
        return round((current - previous) / previous * 100.0, 1)

    def _post_domain(self, platform_id, account_id):
        domain = [('state', '=', 'published')]
        if platform_id:
            domain.append(('platform_id', '=', platform_id))
        if account_id:
            domain.append(('account_id', '=', account_id))
        return domain

    @staticmethod
    def _combinable(posts):
        """The posts whose numbers may be added to those of other posts."""
        return [p for p in posts if p['platform_code'] not in NO_DERIVED_METRIC_PLATFORMS]

    def _totals(self, posts):
        count = len(posts)  # the number of posts is our own data: every platform counts
        posts = self._combinable(posts)
        reach = sum(p['reach'] for p in posts)
        views = sum(p['impressions'] or p['views'] for p in posts)
        engagement = sum(p['engagement'] for p in posts)
        rated = [p for p in posts if self._base(p)]
        rate = self._rate(sum(p['engagement'] for p in rated), sum(self._base(p) for p in rated))
        return {'posts': count, 'reach': reach, 'views': views,
                'engagement': engagement, 'engagement_rate': rate}

    def _buckets(self, d_from, d_to):
        """Trend buckets: days up to 2 months, weeks up to ~6 months, months beyond."""
        days = (d_to - d_from).days + 1
        if days <= 62:
            unit, starts, cur = 'day', [], d_from
            while cur <= d_to:
                starts.append(cur)
                cur += timedelta(days=1)
        elif days <= 190:
            unit, cur = 'week', d_from - timedelta(days=d_from.weekday())
            starts = []
            while cur <= d_to:
                starts.append(cur)
                cur += timedelta(days=7)
        else:
            unit, cur = 'month', d_from.replace(day=1)
            starts = []
            while cur <= d_to:
                starts.append(cur)
                cur += relativedelta(months=1)
        return unit, starts

    @staticmethod
    def _bucket_of(day, unit):
        if unit == 'week':
            return day - timedelta(days=day.weekday())
        if unit == 'month':
            return day.replace(day=1)
        return day

    @staticmethod
    def _bucket_label(start, unit):
        if unit == 'month':
            return start.strftime('%m/%Y')
        return start.strftime('%d/%m')

    # ── Main entry point ──────────────────────────────────────────────
    @api.model
    def get_dashboard_data(self, date_from=None, date_to=None, platform_id=None, account_id=None):
        self._check_access()
        today = fields.Date.context_today(self)
        d_to = fields.Date.to_date(date_to) if date_to else today
        d_from = fields.Date.to_date(date_from) if date_from else d_to - timedelta(days=29)
        if d_from > d_to:
            d_from, d_to = d_to, d_from
        d_from = max(d_from, d_to - timedelta(days=MAX_RANGE_DAYS - 1))
        platform_id = int(platform_id) if platform_id else False
        account_id = int(account_id) if account_id else False

        Post = self.env['medsos.post']
        base_domain = self._post_domain(platform_id, account_id)
        start, end = self._utc_range(d_from, d_to)
        period = [('published_date', '>=', start), ('published_date', '<', end)]
        posts = Post.search_read(base_domain + period, POST_FIELDS, order='published_date')

        # Previous period of the same length, for the change indicator on the KPI cards.
        length = (d_to - d_from).days + 1
        p_start, p_end = self._utc_range(d_from - timedelta(days=length), d_from - timedelta(days=1))
        prev_posts = Post.search_read(
            base_domain + [('published_date', '>=', p_start), ('published_date', '<', p_end)],
            POST_FIELDS)

        totals, prev = self._totals(posts), self._totals(prev_posts)

        Account = self.env['medsos.account']
        acc_domain = [('state', '!=', 'disabled')]
        if platform_id:
            acc_domain.append(('platform_id', '=', platform_id))
        if account_id:
            acc_domain.append(('id', '=', account_id))
        accounts = Account.search(acc_domain)

        counted = accounts.filtered(lambda a: a.platform_code not in NO_DERIVED_METRIC_PLATFORMS)
        # "accounts" is shown under the follower total: only the accounts that are part of it
        kpi = dict(totals, followers=sum(counted.mapped('followers_count')),
                   accounts=len(counted))
        metric_posts = self._combinable(posts)
        metric_domain = base_domain + period + [('platform_code', 'not in', NO_DERIVED_METRIC_PLATFORMS)]
        kpi['delta'] = {key: self._delta(totals[key], prev[key])
                        for key in ('posts', 'reach', 'views', 'engagement', 'engagement_rate')}

        return {
            'date_from': fields.Date.to_string(d_from),
            'date_to': fields.Date.to_string(d_to),
            'utc_from': fields.Datetime.to_string(start),
            'utc_to': fields.Datetime.to_string(end),
            'platform_id': platform_id,
            'account_id': account_id,
            'kpi': kpi,
            'plan': self.env['medsos.subscription']._usage_data(self.env.company),
            'trend': self._trend(posts, d_from, d_to),
            'by_platform': self._by_platform(metric_posts),
            'best_time': self._best_time(metric_posts),
            'by_category': self._by_category(metric_posts),
            'sentiment': self._sentiment(metric_domain),
            'top_posts': self._top_posts(metric_domain),
            'youtube': self._youtube_panel(platform_id, account_id, period),
            'queue': self._queue(platform_id, account_id),
            'platforms': self._platform_options(),
            'accounts': [{'id': a.id, 'name': a.name, 'platform_id': a.platform_id.id}
                         for a in Account.search([], order='name')],
        }

    # ── Sections ──────────────────────────────────────────────────────
    def _youtube_panel(self, platform_id, account_id, period):
        """The YouTube numbers, as YouTube reports them: one card per channel and the videos of the
        period. YouTube API policies do not allow to add them to those of other platforms, to compute
        metrics from them or to rank them: nothing is summed here, every figure is shown on its own.
        """
        domain = [('platform_code', '=', 'youtube'), ('state', '!=', 'disabled')]
        if platform_id:
            domain.append(('platform_id', '=', platform_id))
        if account_id:
            domain.append(('id', '=', account_id))
        channels = self.env['medsos.account'].search(domain)
        if not channels:
            return None
        Post = self.env['medsos.post']
        post_domain = [('state', '=', 'published'), ('account_id', 'in', channels.ids)] + period
        counts = {channel.id: count for channel, count in Post._read_group(
            post_domain, ['account_id'], ['__count'])}
        videos = Post.search(post_domain, order='published_date desc, id desc', limit=YOUTUBE_VIDEO_LIMIT)
        return {
            'channels': [{
                'id': channel.id,
                'name': channel.name,
                'avatar': '/web/image/medsos.account/%d/avatar/96x96?unique=%s' % (
                    channel.id, fields.Datetime.to_string(channel.write_date)[-8:].replace(':', ''))
                if channel.avatar else '',
                'username': channel.username if channel.username != channel.name else '',
                'subscribers': channel.followers_count,
                'videos': channel.media_count,
                'published': counts.get(channel.id, 0),
            } for channel in channels],
            'videos': [{
                'id': video.id,
                'title': ((video.caption or '').strip().split('\n')[0] or video.display_name)[:90],
                'account': video.account_id.name,
                'date': fields.Datetime.to_string(
                    self._local(video.published_date).replace(tzinfo=None))[:16] if video.published_date else '',
                'views': video.views,
                'likes': video.likes,
                'comments': video.comments,
            } for video in videos],
            'published': sum(counts.values()),
        }

    def _trend(self, posts, d_from, d_to):
        unit, starts = self._buckets(d_from, d_to)
        index = {s: i for i, s in enumerate(starts)}
        reach, engagement, count = [0] * len(starts), [0] * len(starts), [0] * len(starts)
        for post in posts:
            day = self._local(post['published_date']).date()
            i = index.get(self._bucket_of(day, unit))
            if i is None:
                continue
            reach[i] += post['reach']
            engagement[i] += post['engagement']
            count[i] += 1
        return {'unit': unit, 'labels': [self._bucket_label(s, unit) for s in starts],
                'reach': reach, 'engagement': engagement, 'posts': count}

    def _platform_options(self):
        return [{'id': p.id, 'name': p.name, 'color': p.brand_color or '#71639e'}
                for p in self.env['medsos.platform'].search([])]

    def _by_platform(self, posts):
        groups = defaultdict(list)
        for post in posts:
            groups[post['platform_id'][0]].append(post)
        platforms = self.env['medsos.platform'].browse(list(groups))
        result = []
        for platform in platforms:
            totals = self._totals(groups[platform.id])
            result.append(dict(totals, id=platform.id, name=platform.name,
                               color=platform.brand_color or '#71639e'))
        return sorted(result, key=lambda r: r['engagement'], reverse=True)

    def _best_time(self, posts):
        """Average engagement per post for each weekday (0 = Monday) and hour, in the user's
        time zone. Cells: [hour, weekday, avg engagement, posts, engagement rate]."""
        cells = defaultdict(list)
        for post in posts:
            local = self._local(post['published_date'])
            cells[(local.weekday(), local.hour)].append(post)
        data, best = [], None
        for (weekday, hour), items in cells.items():
            avg = round(sum(p['engagement'] for p in items) / len(items), 1)
            rate = self._totals(items)['engagement_rate']
            data.append([hour, weekday, avg, len(items), rate])
            if best is None or avg > best[2]:
                best = [hour, weekday, avg, len(items), rate]
        return {'cells': data, 'max': max((c[2] for c in data), default=0), 'best': best,
                'posts': len(posts)}

    def _by_category(self, posts):
        content_ids = {p['content_id'][0] for p in posts if p['content_id']}
        category_of = {c.id: c.category_id.id
                       for c in self.env['medsos.content'].browse(list(content_ids))}
        groups = defaultdict(list)
        for post in posts:
            key = category_of.get(post['content_id'][0]) if post['content_id'] else False
            groups[key or False].append(post)
        categories = self.env['medsos.content.category'].browse([k for k in groups if k])
        names = {c.id: c.name for c in categories}
        result = []
        for key, items in groups.items():
            totals = self._totals(items)
            result.append(dict(totals, id=key or False,
                               name=names.get(key) or self.env._('No category')))
        return sorted(result, key=lambda r: r['engagement'], reverse=True)[:8]

    def _sentiment(self, post_domain):
        posts = self.env['medsos.post'].search(post_domain)
        counts = dict.fromkeys(('positive', 'neutral', 'negative'), 0)
        if posts:
            groups = self.env['medsos.post.comment']._read_group(
                [('post_id', 'in', posts.ids), ('sentiment', '!=', False)],
                ['sentiment'], ['__count'])
            for sentiment, count in groups:
                counts[sentiment] = count
        return counts

    def _top_posts(self, post_domain):
        posts = self.env['medsos.post'].search(post_domain, order='engagement desc, reach desc',
                                               limit=TOP_POST_LIMIT)
        return [{
            'id': p.id,
            'name': p.display_name,
            'caption': (p.caption or '').strip()[:90],
            'account': p.account_id.name,
            'platform': p.platform_id.name,
            'color': p.platform_id.brand_color or '#71639e',
            'icon': p.platform_id.icon_class or 'fa-share-alt',
            'date': fields.Datetime.to_string(self._local(p.published_date).replace(tzinfo=None))[:16]
            if p.published_date else '',
            'reach': p.reach,
            'engagement': p.engagement,
            'engagement_rate': p.engagement_rate,
            'url': p.external_url or '',
        } for p in posts]

    def _queue(self, platform_id, account_id):
        Post = self.env['medsos.post']
        domain = []
        if platform_id:
            domain.append(('platform_id', '=', platform_id))
        if account_id:
            domain.append(('account_id', '=', account_id))
        upcoming = Post.search(domain + [('state', '=', 'scheduled')], order='scheduled_date',
                               limit=QUEUE_LIMIT)
        return {
            'scheduled': Post.search_count(domain + [('state', '=', 'scheduled')]),
            'publishing': Post.search_count(domain + [('state', '=', 'publishing')]),
            'failed': Post.search_count(domain + [('state', '=', 'failed')]),
            'draft': Post.search_count(domain + [('state', '=', 'draft')]),
            'upcoming': [{
                'id': p.id,
                'name': p.display_name,
                'account': p.account_id.name,
                'color': p.platform_id.brand_color or '#71639e',
                'icon': p.platform_id.icon_class or 'fa-share-alt',
                'date': fields.Datetime.to_string(
                    self._local(p.scheduled_date).replace(tzinfo=None))[:16] if p.scheduled_date else '',
            } for p in upcoming],
        }
