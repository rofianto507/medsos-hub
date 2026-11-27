from odoo import api, fields, models

from .medsos_post import NO_DERIVED_METRIC_PLATFORMS


class MedsosPostInsight(models.Model):
    """Snapshot of a post's metrics at a given time.

    Neither is computed for the platforms in ``NO_DERIVED_METRIC_PLATFORMS`` (YouTube).

    Engagement = likes + comments + shares + saves
    Engagement rate = engagement / reach (fallback: impressions, views) * 100.
    The follower count is no fallback: with a platform that has not reported reach yet it gave
    rates above 100%. Without reach the rate stays 0 (= not available).
    """
    _name = 'medsos.post.insight'
    _inherit = ['medsos.company.guard']
    _company_source = 'post_id'
    _description = 'Post Insight Snapshot'
    _order = 'date desc, id desc'

    post_id = fields.Many2one('medsos.post', required=True, ondelete='cascade', index=True)
    account_id = fields.Many2one(related='post_id.account_id', store=True)
    platform_id = fields.Many2one(related='post_id.platform_id', store=True)
    content_id = fields.Many2one(related='post_id.content_id', store=True)
    category_id = fields.Many2one(related='post_id.content_id.category_id', store=True)
    company_id = fields.Many2one(related='post_id.company_id', store=True)
    date = fields.Datetime(default=fields.Datetime.now, required=True, index=True)

    impressions = fields.Integer()
    reach = fields.Integer()
    views = fields.Integer()
    likes = fields.Integer()
    comments = fields.Integer()
    shares = fields.Integer()
    saves = fields.Integer('Saves / Bookmarks')
    clicks = fields.Integer()
    followers_count = fields.Integer('Followers at Snapshot')

    engagement = fields.Integer(compute='_compute_engagement', store=True)
    engagement_rate = fields.Float('Engagement Rate (%)', digits=(16, 2),
                                   compute='_compute_engagement', store=True, aggregator='avg')
    raw_data = fields.Text('Raw Response')

    @api.depends('likes', 'comments', 'shares', 'saves', 'reach', 'impressions', 'views')
    def _compute_engagement(self):
        for rec in self:
            if rec.post_id.platform_code in NO_DERIVED_METRIC_PLATFORMS:
                rec.engagement, rec.engagement_rate = 0, 0.0
                continue
            rec.engagement = rec.likes + rec.comments + rec.shares + rec.saves
            base = rec.reach or rec.impressions or rec.views
            rec.engagement_rate = (rec.engagement / base * 100.0) if base else 0.0
