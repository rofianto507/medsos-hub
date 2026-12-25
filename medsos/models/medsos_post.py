import json
import logging
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import format_datetime

from ..services.base import MedsosApiError, MedsosPublishPending
from ..services.llm import get_llm, parse_comment_analysis
from ..services.prompts import comment_analysis_prompts
from .medsos_content import JPEG_CONVERTIBLE
from .medsos_youtube_sums import NO_DERIVED_METRIC_PLATFORMS  # noqa: F401 (also imported from here)

_logger = logging.getLogger(__name__)

POST_TYPES = [
    ('feed', 'Feed Post'),
    ('carousel', 'Carousel'),
    ('reel', 'Reel / Short Video'),
    ('story', 'Story'),
    ('video', 'Video'),
    ('text', 'Text / Thread'),
]

# Platforms whose connector can read the comments of a post.
COMMENT_PLATFORMS = ('facebook', 'instagram', 'threads', 'youtube')
# Comments sent to the AI in one analysis (the newest ones).
ANALYZE_COMMENT_LIMIT = 120

# Platforms where several media in one post are not called a "carousel" in their own app.
MULTI_IMAGE_PLATFORMS = ('facebook', 'x', 'linkedin')

# Platforms whose connector cannot read statistics (no insight fetch, no error every day).
NO_INSIGHT_PLATFORMS = ('linkedin',)
# YouTube API Services Developer Policies (III.E.4.h): no metric or other data may be derived from the
# API data, and it is not merged with data of other sources, unless Google approved it after an audit.
# For these platforms: no engagement (rate), no comment sentiment or AI summary, and their numbers
# stay out of the combined totals of the dashboard and analytics.


def post_type_label(env, platform_code, post_type):
    """Name of the post type as the platform calls it (the stored value stays `carousel`)."""
    if post_type == 'carousel' and platform_code in MULTI_IMAGE_PLATFORMS:
        return env._('Multi-image Post')
    labels = dict(env['medsos.post']._fields['post_type']._description_selection(env))
    return labels.get(post_type, post_type or '')

TIKTOK_PRIVACY = [
    ('PUBLIC_TO_EVERYONE', 'Everyone'),
    ('MUTUAL_FOLLOW_FRIENDS', 'Friends'),
    ('FOLLOWER_OF_CREATOR', 'Followers'),
    ('SELF_ONLY', 'Only me'),
]

# A YouTube Short lasts at most 3 minutes (the platform setting "Max Video Duration" overrides it).
YOUTUBE_SHORT_SECONDS = 180

# Frame rates TikTok accepts (it answers "frame_rate_check_failed" otherwise).
TIKTOK_MIN_FPS = 23
TIKTOK_MAX_FPS = 60

INSIGHT_FIELDS = ('impressions', 'reach', 'views', 'likes', 'comments', 'shares', 'saves',
                  'clicks', 'engagement', 'engagement_rate')


class MedsosPost(models.Model):
    _name = 'medsos.post'
    _description = 'Social Media Post'
    _inherit = ['medsos.company.guard', 'medsos.youtube.sums', 'mail.thread', 'mail.activity.mixin']
    _company_source = 'account_id'
    _youtube_summed_fields = ('impressions', 'reach', 'views', 'likes', 'comments', 'shares', 'saves',
                              'clicks', 'engagement', 'engagement_rate')
    # Not 'scheduled_date desc': empty values sort first there, which buries scheduled posts.
    _order = 'sort_date desc, id desc'
    _check_company_auto = True

    name = fields.Char(compute='_compute_name', store=True, readonly=False)
    content_id = fields.Many2one('medsos.content', string='Source Content', index=True,
                                 ondelete='set null', tracking=True, check_company=True)
    generated_id = fields.Many2one('medsos.generated', string='Generated Content', index=True,
                                   ondelete='set null', tracking=True, check_company=True)
    account_id = fields.Many2one('medsos.account', required=True, ondelete='restrict',
                                 index=True, tracking=True)
    platform_id = fields.Many2one(related='account_id.platform_id', store=True)
    platform_code = fields.Selection(related='account_id.platform_code', store=True)
    company_id = fields.Many2one(related='account_id.company_id', store=True)
    user_id = fields.Many2one('res.users', string='Responsible',
                              default=lambda self: self.env.user)
    color = fields.Integer(related='account_id.color')

    post_type = fields.Selection(POST_TYPES, default='feed', required=True)
    post_type_label = fields.Char(compute='_compute_post_type_label')
    caption = fields.Text()
    link_url = fields.Char('Link')
    media_ids = fields.Many2many('medsos.media', string='Media')
    char_count = fields.Integer('Characters', compute='_compute_char_count')
    char_limit = fields.Integer(related='platform_id.max_caption_length')
    is_over_limit = fields.Boolean(compute='_compute_char_count')
    variant_no = fields.Integer(related='generated_id.variant_no', string='Variant')
    cover_media_id = fields.Many2one('medsos.media', compute='_compute_cover_media_id',
                                     help='First media with a thumbnail, shown on the kanban card.')
    platform_icon_class = fields.Char(related='platform_id.icon_class')
    platform_brand_color = fields.Char(related='platform_id.brand_color')
    platform_has_icon = fields.Boolean(compute='_compute_platform_has_icon')
    caption_preview = fields.Char('Caption', compute='_compute_caption_preview')
    display_date = fields.Datetime('Date', compute='_compute_display_date',
                                   inverse='_inverse_display_date', store=True,
                                   help='Published date once published, otherwise the scheduled date.')
    sort_date = fields.Datetime(compute='_compute_sort_date', store=True, index=True)

    state = fields.Selection([
        ('draft', 'Draft'),
        ('scheduled', 'Scheduled'),
        ('publishing', 'Publishing'),
        ('published', 'Published'),
        ('failed', 'Failed'),
        ('cancelled', 'Cancelled'),
    ], default='draft', required=True, tracking=True, copy=False, index=True)
    scheduled_date = fields.Datetime(tracking=True, copy=False)
    published_date = fields.Datetime(readonly=True, copy=False)
    external_id = fields.Char('Platform Post ID', readonly=True, copy=False)
    external_url = fields.Char('Post URL', readonly=True, copy=False)
    external_container_id = fields.Char(
        'Container / Publish ID', readonly=True, copy=False,
        help='Intermediate ID for asynchronous publishing (Instagram/Threads container, '
             'TikTok publish_id).')
    error_message = fields.Text(readonly=True, copy=False)
    retry_count = fields.Integer(readonly=True, copy=False)

    # ── YouTube ──
    youtube_privacy = fields.Selection([
        ('public', 'Public'),
        ('unlisted', 'Unlisted'),
        ('private', 'Private'),
    ], 'Visibility', default='public', copy=False,
        help='Who can watch the video on YouTube. YouTube can still keep a video private, depending '
             'on the channel settings.')

    # ── TikTok Direct Post settings (chosen by the user, nothing preselected) ──
    tiktok_privacy_level = fields.Selection(
        TIKTOK_PRIVACY, 'Who Can View', copy=False,
        help='Required by TikTok: choose it yourself for every post.')
    tiktok_allow_comment = fields.Boolean('Allow Comments', copy=False)
    tiktok_allow_duet = fields.Boolean('Allow Duet', copy=False)
    tiktok_allow_stitch = fields.Boolean('Allow Stitch', copy=False)
    tiktok_disclose_content = fields.Boolean(
        'Disclose Post Content', copy=False,
        help='Turn on if this post promotes yourself, a third party, or both.')
    tiktok_brand_organic = fields.Boolean(
        'Your Brand', copy=False, help='You are promoting yourself or your own business. '
                           'The post is labeled "Promotional content".')
    tiktok_brand_content = fields.Boolean(
        'Branded Content', copy=False, help='You are promoting another brand or a third party. '
                                'The post is labeled "Paid partnership".')
    # What the creator may post, read from TikTok (creator_info) before posting.
    tiktok_creator_nickname = fields.Char('TikTok Creator', readonly=True, copy=False)
    tiktok_privacy_options = fields.Char(readonly=True, copy=False)
    tiktok_comment_disabled = fields.Boolean(readonly=True, copy=False)
    tiktok_duet_disabled = fields.Boolean(readonly=True, copy=False)
    tiktok_stitch_disabled = fields.Boolean(readonly=True, copy=False)
    tiktok_max_duration = fields.Integer('Max. Video Duration (s)', readonly=True, copy=False)
    tiktok_info_date = fields.Datetime('TikTok Info Read On', readonly=True, copy=False)
    tiktok_privacy_hint = fields.Char('Allowed Viewers', compute='_compute_tiktok_hints')
    tiktok_is_video = fields.Boolean(compute='_compute_tiktok_hints')

    log_ids = fields.One2many('medsos.post.log', 'post_id', string='Logs')
    insight_ids = fields.One2many('medsos.post.insight', 'post_id', string='Insight History')
    last_insight_date = fields.Datetime(compute='_compute_latest_insight', store=True)

    # ── Public response (comments read from the platform) ────────────
    comment_ids = fields.One2many('medsos.post.comment', 'post_id', string='Public Comments')
    fetched_comment_count = fields.Integer('Fetched Comments', compute='_compute_comment_stats')
    positive_count = fields.Integer('Positive', compute='_compute_comment_stats')
    neutral_count = fields.Integer('Neutral', compute='_compute_comment_stats')
    negative_count = fields.Integer('Negative', compute='_compute_comment_stats')
    comments_fetched_date = fields.Datetime('Comments Fetched On', readonly=True, copy=False)
    comments_analyzed_date = fields.Datetime('Comments Analyzed On', readonly=True, copy=False)
    response_summary = fields.Text('Public Response Summary', readonly=True, copy=False,
                                   help='Written by the AI from the comments of the post.')
    supports_comments = fields.Boolean(compute='_compute_supports_comments')
    allows_derived_metrics = fields.Boolean(compute='_compute_allows_derived_metrics')

    # ── Latest metrics (copied from the newest insight snapshot) ─────
    impressions = fields.Integer(compute='_compute_latest_insight', store=True)
    reach = fields.Integer(compute='_compute_latest_insight', store=True)
    views = fields.Integer(compute='_compute_latest_insight', store=True)
    likes = fields.Integer(compute='_compute_latest_insight', store=True)
    comments = fields.Integer(compute='_compute_latest_insight', store=True)
    shares = fields.Integer(compute='_compute_latest_insight', store=True)
    saves = fields.Integer('Saves / Bookmarks', compute='_compute_latest_insight', store=True)
    clicks = fields.Integer(compute='_compute_latest_insight', store=True)
    engagement = fields.Integer(compute='_compute_latest_insight', store=True)
    engagement_rate = fields.Float('Engagement Rate (%)', digits=(16, 2),
                                   compute='_compute_latest_insight', store=True,
                                   aggregator='avg')

    @api.depends('comment_ids.sentiment')
    def _compute_comment_stats(self):
        for rec in self:
            comments = rec.comment_ids
            rec.fetched_comment_count = len(comments)
            rec.positive_count = len(comments.filtered(lambda c: c.sentiment == 'positive'))
            rec.neutral_count = len(comments.filtered(lambda c: c.sentiment == 'neutral'))
            rec.negative_count = len(comments.filtered(lambda c: c.sentiment == 'negative'))

    @api.depends('tiktok_privacy_options', 'media_ids.media_type')
    def _compute_tiktok_hints(self):
        labels = dict(self._fields['tiktok_privacy_level']._description_selection(self.env))
        for rec in self:
            options = [o for o in (rec.tiktok_privacy_options or '').split(',') if o]
            rec.tiktok_privacy_hint = ', '.join(labels.get(o, o) for o in options)
            rec.tiktok_is_video = any(m.media_type == 'video' for m in rec.media_ids)

    @api.onchange('tiktok_disclose_content')
    def _onchange_tiktok_disclose_content(self):
        if not self.tiktok_disclose_content:
            self.tiktok_brand_organic = self.tiktok_brand_content = False

    def action_tiktok_refresh_info(self):
        """Read from TikTok what the creator may post (nickname, viewers, interactions)."""
        for rec in self.filtered(lambda p: p.platform_code == 'tiktok'):
            rec._tiktok_refresh_info()
        return True

    def _tiktok_refresh_info(self):
        self.ensure_one()
        try:
            info = self.account_id._get_connector().creator_info()
        except MedsosApiError as e:
            raise UserError(self.env._('TikTok: %s', e)) from e
        self.write({
            'tiktok_creator_nickname': info['nickname'],
            'tiktok_privacy_options': ','.join(info['privacy_options']),
            'tiktok_comment_disabled': info['comment_disabled'],
            'tiktok_duet_disabled': info['duet_disabled'],
            'tiktok_stitch_disabled': info['stitch_disabled'],
            'tiktok_max_duration': info['max_duration'],
            'tiktok_info_date': fields.Datetime.now(),
        })
        return info

    def _tiktok_errors(self):
        """Direct Post rules checked right before scheduling or posting."""
        self.ensure_one()
        errors = []
        self._tiktok_refresh_info()
        options = (self.tiktok_privacy_options or '').split(',')
        if not self.tiktok_privacy_level:
            errors.append(self.env._('Choose who can view the post on TikTok.'))
        elif self.tiktok_privacy_level not in options:
            errors.append(self.env._('TikTok does not allow "%(level)s" for this account. Allowed: %(allowed)s.',
                                     level=dict(self._fields['tiktok_privacy_level']._description_selection(
                                         self.env))[self.tiktok_privacy_level],
                                     allowed=self.tiktok_privacy_hint))
        if self.tiktok_disclose_content and not (self.tiktok_brand_organic or self.tiktok_brand_content):
            errors.append(self.env._('You turned on "Disclose Post Content": select "Your Brand", '
                                     '"Branded Content" or both.'))
        if self.tiktok_brand_content and self.tiktok_privacy_level == 'SELF_ONLY':
            errors.append(self.env._('Branded content cannot be private ("Only me") on TikTok.'))
        videos = self.media_ids.filtered(lambda m: m.media_type == 'video')
        if len(videos) > 1 or (videos and len(self.media_ids) > 1):
            errors.append(self.env._('A TikTok post has either one video or photos only.'))
        for video in videos:
            info = video._video_info() or {}
            duration = round(info.get('duration') or 0) or video.duration
            if info.get('fps') and not TIKTOK_MIN_FPS <= info['fps'] <= TIKTOK_MAX_FPS:
                errors.append(self.env._(
                    'TikTok accepts videos of %(min)s to %(max)s frames per second, "%(name)s" has '
                    '%(fps)s. Export the video again at 30 FPS (for example with CapCut).',
                    min=TIKTOK_MIN_FPS, max=TIKTOK_MAX_FPS, name=video.name, fps=round(info['fps'], 1)))
            if self.tiktok_max_duration and duration and duration > self.tiktok_max_duration:
                errors.append(self.env._('TikTok accepts videos up to %(max)s seconds for this account, '
                                         '"%(name)s" is %(duration)s seconds.', max=self.tiktok_max_duration,
                                         name=video.name, duration=duration))
        return errors

    def _video_errors(self, source=None):
        """Videos the platform would refuse or not treat as intended, found before uploading (an upload
        can cost a lot of time, and on YouTube a part of the daily quota). TikTok has its own checks."""
        source = source or self
        source.ensure_one()
        platform = source.platform_id
        errors = []
        if platform.code == 'tiktok':
            return errors
        for video in source.media_ids.filtered(lambda m: m.media_type == 'video'):
            info = video._video_info() or {}
            duration = round(info.get('duration') or 0) or video.duration
            if platform.code == 'youtube':
                if source.post_type == 'video':  # a regular video: no limit worth checking here
                    continue
                limit = platform.max_video_duration or YOUTUBE_SHORT_SECONDS
                if duration and duration > limit:
                    errors.append(self.env._(
                        '"%(name)s" is %(duration)s seconds: a YouTube Short lasts at most %(max)s seconds. '
                        'Change the post type to "Video" to upload it as a regular video.',
                        name=video.name, duration=duration, max=limit))
                if info.get('width') and info.get('height') and info['width'] > info['height']:
                    errors.append(self.env._(
                        '"%(name)s" is horizontal (%(width)s x %(height)s): a YouTube Short must be vertical '
                        'or square. Change the post type to "Video" to upload it as a regular video.',
                        name=video.name, width=info['width'], height=info['height']))
            elif platform.max_video_duration and duration and duration > platform.max_video_duration:
                errors.append(self.env._(
                    '"%(name)s" is %(duration)s seconds: %(platform)s accepts videos up to %(max)s seconds.',
                    name=video.name, duration=duration, platform=platform.name, max=platform.max_video_duration))
        return errors

    @api.depends('platform_code')
    def _compute_supports_comments(self):
        for rec in self:
            rec.supports_comments = rec.platform_code in COMMENT_PLATFORMS

    @api.constrains('generated_id', 'account_id')
    def _check_account_platform(self):
        for rec in self.filtered('generated_id'):
            if rec.account_id.platform_id != rec.generated_id.platform_id:
                raise ValidationError(self.env._(
                    'Account "%(account)s" is not a %(platform)s account.',
                    account=rec.account_id.name, platform=rec.generated_id.platform_id.name))

    @api.depends('post_type', 'platform_code')
    def _compute_post_type_label(self):
        for rec in self:
            rec.post_type_label = post_type_label(self.env, rec.platform_code, rec.post_type)

    @api.depends('content_id.name', 'account_id.name')
    def _compute_name(self):
        for rec in self:
            if rec.content_id or rec.account_id:
                rec.name = ' - '.join(filter(None, [rec.content_id.name, rec.account_id.name]))

    @api.depends('caption', 'char_limit')
    def _compute_char_count(self):
        for rec in self:
            rec.char_count = len(rec.caption or '')
            rec.is_over_limit = bool(rec.char_limit and rec.char_count > rec.char_limit)

    @api.depends('insight_ids', 'insight_ids.date', *[f'insight_ids.{f}' for f in INSIGHT_FIELDS])
    def _compute_latest_insight(self):
        for rec in self:
            latest = rec.insight_ids.sorted(lambda i: (i.date, i.id), reverse=True)[:1]
            rec.last_insight_date = latest.date if latest else False
            for fname in INSIGHT_FIELDS:
                rec[fname] = latest[fname] if latest else 0

    @api.depends('media_ids.avatar_128', 'media_ids.sequence')
    def _compute_cover_media_id(self):
        for rec in self:
            rec.cover_media_id = rec.media_ids.sorted(lambda m: (m.sequence, m.id)).filtered(
                'avatar_128')[:1]

    @api.depends('platform_id.icon')
    def _compute_platform_has_icon(self):
        for rec in self:
            rec.platform_has_icon = bool(rec.platform_id.icon)

    @api.depends('caption')
    def _compute_caption_preview(self):
        for rec in self:
            text = ' '.join((rec.caption or '').split())
            rec.caption_preview = text[:140] + ('…' if len(text) > 140 else '')

    @api.depends('published_date', 'scheduled_date')
    def _compute_display_date(self):
        for rec in self:
            rec.display_date = rec.published_date or rec.scheduled_date

    def _inverse_display_date(self):
        """Moving a post on the calendar reschedules it."""
        for rec in self:
            if rec.state in ('publishing', 'published'):
                raise UserError(self.env._('A published post cannot be moved to another date.'))
            if rec.state == 'scheduled' and (
                    not rec.display_date or rec.display_date < fields.Datetime.now()):
                raise UserError(self.env._('Choose a time in the future for a scheduled post.'))
            rec.scheduled_date = rec.display_date

    @api.depends('published_date', 'scheduled_date')
    def _compute_sort_date(self):
        for rec in self:
            rec.sort_date = rec.published_date or rec.scheduled_date or rec.create_date

    @api.depends('platform_code')
    def _compute_allows_derived_metrics(self):
        for rec in self:
            rec.allows_derived_metrics = rec.platform_code not in NO_DERIVED_METRIC_PLATFORMS

    @api.model
    def _apply_derived_metric_rules(self):
        """Run on upgrade: remove what was derived before the rule existed."""
        posts = self.sudo().with_context(active_test=False).search(
            [('platform_code', 'in', NO_DERIVED_METRIC_PLATFORMS)])
        posts.comment_ids.filtered('sentiment').write({'sentiment': False})
        posts.filtered(lambda p: p.response_summary or p.comments_analyzed_date).write(
            {'response_summary': False, 'comments_analyzed_date': False})
        insights = posts.insight_ids
        # impressions used to be a copy of the views
        insights.filtered('impressions').write({'impressions': 0})
        if insights:
            for name in ('engagement', 'engagement_rate'):
                self.env.add_to_compute(insights._fields[name], insights)

    # ── Validation ────────────────────────────────────────────────────
    def _content_errors(self, source):
        """Rules of the platform on the caption and media of ``source``: a post, or the generated
        content it will be made from (the publish wizard shows them before the posts exist)."""
        source.ensure_one()
        platform = source.platform_id
        errors = []
        if not source.caption and not source.media_ids:
            errors.append(self.env._('Caption or media is required.'))
        if source.is_over_limit:
            errors.append(self.env._('Caption is %(count)s characters, the limit is %(limit)s.',
                                     count=source.char_count, limit=source.char_limit))
        videos = source.media_ids.filtered(lambda m: m.media_type == 'video')
        if not source.media_ids and not platform.support_text_only:
            errors.append(self.env._('%s requires at least one media.', platform.name))
        if videos and not platform.support_video:
            errors.append(self.env._('%s does not support video.', platform.name))
        if len(source.media_ids) > 1 and not platform.support_carousel:
            errors.append(self.env._('%s supports only one media per post.', platform.name))
        if platform.max_media_count and len(source.media_ids) > platform.max_media_count:
            errors.append(self.env._('%(platform)s allows at most %(count)s media.',
                                     platform=platform.name, count=platform.max_media_count))
        if platform.code == 'instagram':
            # Instagram accepts JPEG only: PNG, WebP, GIF... are converted when the post is sent
            for media in source.media_ids.filtered(lambda m: m.media_type == 'image' and m.file):
                mimetype = media._get_attachment().mimetype
                if mimetype and mimetype not in JPEG_CONVERTIBLE:
                    errors.append(self.env._(
                        'Instagram accepts JPEG images (PNG, WebP and GIF are converted for you), '
                        '"%(name)s" is %(type)s.', name=media.name, type=mimetype))
        if platform.code == 'linkedin' and videos and (len(videos) > 1 or len(source.media_ids) > 1):
            errors.append(self.env._('LinkedIn posts either one video or images, not both.'))
        if source.post_type == 'carousel' and len(source.media_ids) < 2:
            errors.append(self.env._('A carousel needs at least 2 media.'))
        if source.post_type in ('reel', 'video') and not videos:
            errors.append(self.env._('Post type "%s" needs a video.', source.post_type))
        return errors

    def _check_publishable(self):
        for rec in self:
            platform = rec.platform_id
            errors = []
            if rec.account_id.state != 'connected':
                errors.append(self.env._('Account "%s" is not connected.', rec.account_id.name))
            errors += self._content_errors(rec)
            videos = rec.media_ids.filtered(lambda m: m.media_type == 'video')
            # A publication already started on TikTok is only being followed up.
            if platform.code == 'tiktok' and not errors and not rec.external_container_id:
                errors += rec._tiktok_errors()
            if videos and not errors and not rec.external_container_id:
                errors += rec._video_errors()
            if errors:
                raise UserError('%s:\n- %s' % (rec.display_name, '\n- '.join(errors)))

    def _check_plan(self):
        """Not part of ``_check_publishable``: what is already scheduled is still published."""
        for company in self.company_id:
            self.env['medsos.subscription']._of(company)._check_running()

    # ── Analytics panel ───────────────────────────────────────────────
    def get_analytics_data(self):
        """Data of the Insights tab (widget ``medsos_analytics_panel``)."""
        self.ensure_one()
        data = self._analytics_data(self.engagement_rate)
        data['history'] = [{
            'id': insight.id,
            'date': format_datetime(self.env, insight.date, dt_format='short'),
            'label': '\n'.join(format_datetime(self.env, insight.date, dt_format=f) for f in ('d MMM', 'HH:mm')),
            'visibility': insight[data['visibility_field']],
            **{name: insight[name] for name in INSIGHT_FIELDS},
        } for insight in self.insight_ids.sorted(lambda i: (i.date, i.id), reverse=True)]
        return data

    def get_comments_data(self):
        """Data of the Comments tab (widget ``medsos_comments_panel``), newest comment first."""
        self.ensure_one()

        def label(date):
            return format_datetime(self.env, date, dt_format='short') if date else False

        derived = self.allows_derived_metrics
        comments = self.comment_ids.sorted(
            lambda c: (c.created_time or c.create_date, c.id), reverse=True)
        return {
            'derived': derived,
            'summary': derived and self.response_summary,
            'analyzed': derived and label(self.comments_analyzed_date),
            'fetched': label(self.comments_fetched_date),
            'pending': len(comments.filtered(lambda c: c.message and not c.sentiment)) if derived else 0,
            'comments': [{
                'id': comment.id,
                'parent_id': comment.parent_id.id,
                'author': comment.author_name,
                'message': comment.message,
                'date': label(comment.created_time),
                'likes': comment.like_count,
                # the link comes from the platform: only web addresses are opened
                'url': (comment.permalink_url or '').startswith('https://') and comment.permalink_url,
                'sentiment': derived and comment.sentiment,
            } for comment in comments],
        }

    def _analytics_data(self, rate):
        """KPIs, growth per post and totals of the posts, for ``medsos_analytics_panel``.

        Totals only make sense for posts whose platform allows derived metrics; a single YouTube
        post is fine because its totals are the reported numbers themselves.
        """
        posts = self.sorted(lambda p: (p.published_date or p.create_date, p.id))
        # not every platform reports views: use the first audience metric that has numbers
        visibility = next((f for f in ('views', 'impressions', 'reach') if any(posts.mapped(f))), 'views')

        def chart_date(value):
            return fields.Datetime.to_string(fields.Datetime.context_timestamp(self, value))

        def point(date, record=None):
            return {'date': chart_date(date), **{
                name: record[field] if record else 0
                for name, field in (('visibility', visibility), ('engagement', 'engagement'))}}

        accounts = [post.account_id for post in posts]
        result = []
        for post in posts:
            published = post.published_date or post.create_date
            published_label = format_datetime(self.env, published, dt_format='short')
            name = post.account_id.display_name
            result.append({
                'id': post.id,
                'account': name,
                # the same account can have published this content twice
                'label': f'{name} ({published_label})' if accounts.count(post.account_id) > 1 else name,
                'published': published_label,
                'visibility': post[visibility],
                'likes': post.likes,
                'comments': post.comments,
                'engagement': post.engagement,
                'rate': post.engagement_rate,
                'trend': [point(published)] + [
                    point(insight.date, insight)
                    for insight in post.insight_ids.sorted(lambda i: (i.date, i.id))
                    if insight.date >= published],
            })
        updates = [date for date in posts.mapped('last_insight_date') if date]
        return {
            'derived': all(posts.mapped('allows_derived_metrics')),
            'has_saves': not all(code in ('facebook', 'threads') for code in posts.mapped('platform_code')),
            'visibility_field': visibility,
            'totals': {name: sum(posts.mapped(name)) for name in (
                'views', 'impressions', 'reach', 'likes', 'comments', 'shares', 'saves', 'clicks', 'engagement')},
            'rate': rate,
            'last_update': format_datetime(self.env, max(updates), dt_format='short') if updates else False,
            'posts': result,
            'history': False,
        }

    # ── Actions ───────────────────────────────────────────────────────
    def action_schedule(self):
        for rec in self:
            if not rec.scheduled_date:
                raise UserError(self.env._('Set the scheduled date of "%s" first.', rec.display_name))
            if rec.state not in ('draft', 'failed'):
                raise UserError(self.env._('Only draft or failed posts can be scheduled.'))
        self._check_plan()
        self._check_publishable()
        self.write({'state': 'scheduled', 'error_message': False})

    def action_publish_now(self):
        for rec in self:
            if rec.state not in ('draft', 'scheduled', 'failed', 'publishing'):
                raise UserError(self.env._('Post "%s" cannot be published in its current state.',
                                           rec.display_name))
        self._check_plan()
        self._check_publishable()
        for rec in self:
            rec._publish()
        # Return a notification instead of raising, so the failed state + log are kept.
        if len(self) == 1:
            if self.state == 'failed':
                message, notif_type = self.env._('Publishing failed: %s', self.error_message), 'danger'
            elif self.state == 'published':
                message, notif_type = self.env._('Post published.'), 'success'
            else:
                message, notif_type = self.env._('The platform is still processing the media. '
                                                 'Publishing will continue automatically.'), 'info'
        else:
            failed = self.filtered(lambda p: p.state == 'failed')
            message = self.env._('%(ok)s post(s) processed, %(failed)s failed.',
                                 ok=len(self) - len(failed), failed=len(failed))
            notif_type = 'warning' if failed else 'success'
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': self.env._('Publish'),
                'message': message,
                'type': notif_type,
                'sticky': notif_type == 'danger',
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    def action_cancel(self):
        if self.filtered(lambda p: p.state == 'published'):
            raise UserError(self.env._('Published posts cannot be cancelled.'))
        self.write({'state': 'cancelled'})

    def action_reset_draft(self):
        if self.filtered(lambda p: p.state == 'published'):
            raise UserError(self.env._('Published posts cannot be reset to draft.'))
        self.write({'state': 'draft', 'error_message': False, 'external_container_id': False})

    def action_fetch_insights(self):
        posts = self.filtered(lambda p: p.state == 'published' and p.external_id)
        unsupported = posts.filtered(lambda p: p.platform_code in NO_INSIGHT_PLATFORMS)
        posts -= unsupported
        if not posts:
            if unsupported:
                raise UserError(self.env._(
                    '%s gives no statistics to this kind of access yet, so there are no insights '
                    'to fetch.', unsupported[0].platform_id.name))
            if self.filtered(lambda p: p.state == 'published'):
                raise UserError(self.env._(
                    'The platform gave no public ID for this post (for example a private "Only me" '
                    'TikTok post), so its insights are not available.'))
            raise UserError(self.env._('Only published posts have insights.'))
        errors, new_comments, reads_comments = [], 0, False
        for post in posts:
            try:
                post._fetch_insights()
            except MedsosApiError as e:
                errors.append(f'{post.display_name}: {e}')
            if post.supports_comments:
                reads_comments = True
                try:
                    new_comments += post._fetch_comments()
                except MedsosApiError as e:
                    errors.append(self.env._('%(post)s (comments): %(error)s',
                                             post=post.display_name, error=e))
        if reads_comments:
            done = self.env._('Insights and comments updated. New comments: %s.', new_comments)
        else:
            done = self.env._('Insights updated.')
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': self.env._('Insights'),
                'message': '\n'.join(errors) if errors else done,
                'type': 'warning' if errors else 'success',
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    def action_analyze_comments(self):
        """Let the AI label the sentiment of the comments and summarize the public response."""
        self.ensure_one()
        if not self.allows_derived_metrics:
            raise UserError(self.env._(
                'The policies of %s do not allow analyzing its comments without a separate approval.',
                self.platform_id.name))
        comments = self.comment_ids.filtered('message').sorted(
            lambda c: (c.created_time or c.create_date, c.id))
        if not comments:
            raise UserError(self.env._('There are no comments to analyze. Click "Fetch Insights" first.'))
        comments = comments[-ANALYZE_COMMENT_LIMIT:]
        self.env['medsos.subscription']._check_ai(self.company_id)
        try:
            llm = get_llm(self.env)
            numbered = list(enumerate(comments, 1))
            system, user = comment_analysis_prompts(
                self.caption, [(n, c.message, c.is_reply) for n, c in numbered])
            summary, labels = parse_comment_analysis(llm.complete(system, user, max_tokens=6000))
        except MedsosApiError as e:
            raise UserError(str(e)) from e
        for number, comment in numbered:
            if number in labels:
                comment.write({'sentiment': labels[number]})
        self.env['medsos.ai.usage']._record(self.company_id, 'comments', self.platform_id, llm.model)
        self.write({'response_summary': summary or False,
                    'comments_analyzed_date': fields.Datetime.now()})
        return self._notify(self.env._('Comments'), self.env._(
            '%s comment(s) analyzed.', len(labels)))

    def _notify(self, title, message, notif_type='success'):
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': title,
                'message': message,
                'type': notif_type,
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    def action_open_external(self):
        self.ensure_one()
        if not self.external_url:
            raise UserError(self.env._('This post has no public URL yet.'))
        url = self.external_url
        if url.startswith('/') and self.platform_code == 'facebook':
            # posts published before the fix kept Facebook's relative reel link
            url = 'https://www.facebook.com' + url
        return {'type': 'ir.actions.act_url', 'url': url, 'target': 'new'}

    # ── Core logic ────────────────────────────────────────────────────
    def _log(self, action, status, message, response=None):
        self.ensure_one()
        self.env['medsos.post.log'].sudo().create({
            'post_id': self.id,
            'action': action,
            'status': status,
            'message': message,
            'response': json.dumps(response, indent=2, default=str) if response else False,
        })

    def _publish(self):
        self.ensure_one()
        connector = self.account_id._get_connector()
        if self.media_ids._ensure_access_tokens(jpeg=self.platform_code == 'instagram'):
            self.env.cr.commit()  # the platform fetches the media from another connection
        try:
            result = connector.publish(self)
        except MedsosPublishPending as pending:
            self.write({
                'state': 'publishing',
                'external_container_id': pending.container_id or self.external_container_id,
            })
            self._log('publish', 'info', str(pending))
            return False
        except (MedsosApiError, UserError) as e:
            self.write({
                'state': 'failed',
                'error_message': str(e),
                'retry_count': self.retry_count + 1,
            })
            self._log('publish', 'error', str(e))
            return False
        self.write({
            'state': 'published',
            'published_date': fields.Datetime.now(),
            'external_id': result.get('external_id'),
            'external_url': result.get('external_url'),
            'error_message': False,
        })
        self._log('publish', 'success', self.env._('Published.'), result.get('raw'))
        self.message_post(body=self.env._('Published to %s.', self.account_id.name))
        return True

    def _fetch_insights(self):
        self.ensure_one()
        connector = self.account_id._get_connector()
        try:
            metrics = connector.fetch_insights(self)
        except MedsosApiError as e:
            self._log('insight', 'error', str(e))
            raise
        raw = metrics.pop('raw', None)
        vals = {k: int(v or 0) for k, v in metrics.items()
                if k in self.env['medsos.post.insight']._fields}
        vals.update({
            'post_id': self.id,
            'followers_count': self.account_id.followers_count,
            'raw_data': json.dumps(raw, indent=2, default=str) if raw else False,
        })
        # Nothing changed since the last snapshot: only refresh its date (no duplicate rows).
        latest = self.insight_ids.sorted(lambda i: (i.date, i.id), reverse=True)[:1]
        metric_names = [k for k in vals if k in INSIGHT_FIELDS]
        if latest and all(latest[k] == vals[k] for k in metric_names):
            latest.write({'date': fields.Datetime.now(), 'followers_count': vals['followers_count'],
                          'raw_data': vals['raw_data']})
            return latest
        return self.env['medsos.post.insight'].create(vals)

    def _fetch_comments(self):
        """Store the comments of the post (new ones are added, known ones are refreshed).
        Returns the number of new comments."""
        self.ensure_one()
        connector = self.account_id._get_connector()
        try:
            items = connector.fetch_comments(self)
        except MedsosApiError as e:
            self._log('comment', 'error', str(e))
            raise
        Comment = self.env['medsos.post.comment']
        known = {c.external_id: c for c in self.comment_ids}
        created = 0
        for item in items:
            vals = {key: item[key] for key in ('message', 'author_name', 'created_time',
                                                'like_count', 'reply_count', 'permalink_url')}
            comment = known.get(item['external_id'])
            if comment:
                changed = {k: v for k, v in vals.items() if comment[k] != v}
                if changed:
                    comment.write(changed)
            else:
                known[item['external_id']] = Comment.create(
                    dict(vals, post_id=self.id, external_id=item['external_id']))
                created += 1
        for item in items:  # link the replies to their comment
            parent = known.get(item.get('parent_external_id'))
            comment = known[item['external_id']]
            if parent and comment.parent_id != parent:
                comment.parent_id = parent
        self.comments_fetched_date = fields.Datetime.now()
        return created

    # ── Cron ──────────────────────────────────────────────────────────
    @api.model
    def _cron_publish_scheduled(self, batch_size=50):
        """Publish due scheduled posts and resume asynchronous publications."""
        now = fields.Datetime.now()
        posts = self.search([
            '|',
            '&', ('state', '=', 'scheduled'), ('scheduled_date', '<=', now),
            ('state', '=', 'publishing'),
        ], limit=batch_size, order='scheduled_date asc, id asc')
        for post in posts:
            try:
                post._check_publishable()
                post._publish()
            except UserError as e:
                post.write({'state': 'failed', 'error_message': str(e)})
                post._log('publish', 'error', str(e))
            except Exception as e:  # noqa: BLE001 - keep the cron alive
                self.env.cr.rollback()
                _logger.exception('Medsos: unexpected error while publishing %s', post.id)
                post.write({'state': 'failed', 'error_message': str(e)})
            self.env.cr.commit()

    @api.model
    def _cron_fetch_insights(self, batch_size=200):
        icp = self.env['ir.config_parameter'].sudo()
        days = int(icp.get_param('medsos.insight_days', 30))
        since = fields.Datetime.now() - timedelta(days=days)
        posts = self.search([
            ('state', '=', 'published'),
            ('external_id', '!=', False),
            ('platform_code', 'not in', NO_INSIGHT_PLATFORMS),
            ('published_date', '>=', since),
        ], limit=batch_size, order='last_insight_date asc, id asc')
        for post in posts:
            try:
                post._fetch_insights()
            except Exception as e:  # noqa: BLE001
                self.env.cr.rollback()  # this also drops the error log written by the failed fetch
                _logger.warning('Medsos: insight fetch failed for post %s: %s', post.id, e)
                post._log('insight', 'error', str(e))
            self.env.cr.commit()
            if post.supports_comments:
                try:
                    post._fetch_comments()
                except Exception as e:  # noqa: BLE001
                    self.env.cr.rollback()
                    _logger.warning('Medsos: comment fetch failed for post %s: %s', post.id, e)
                    post._log('comment', 'error', str(e))
                self.env.cr.commit()


class MedsosPostLog(models.Model):
    _name = 'medsos.post.log'
    _description = 'Post API Log'
    _order = 'date desc, id desc'

    post_id = fields.Many2one('medsos.post', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='post_id.company_id', store=True)
    date = fields.Datetime(default=fields.Datetime.now, required=True)
    action = fields.Selection([
        ('publish', 'Publish'),
        ('insight', 'Insight'),
        ('comment', 'Comment'),
        ('other', 'Other'),
    ], required=True, default='other')
    status = fields.Selection([
        ('success', 'Success'),
        ('info', 'Info'),
        ('error', 'Error'),
    ], required=True, default='info')
    message = fields.Text()
    response = fields.Text('Raw Response')
