{
    'name': 'Medsos - Social Media Content Hub',
    'version': '19.0.1.0.0',
    'summary': 'Generate, schedule, publish and analyze social media content '
               '(Facebook, Instagram, Threads, X, TikTok)',
    'description': """
Medsos - Social Media Content Hub
=================================
* Master data: platforms, business accounts, categories, tags, hashtags and
  caption templates.
* Content generator: turn one source content into several ready-to-upload
  posts tailored for each platform / account.
* Scheduling & automatic publishing (cron) to Facebook Pages, Instagram
  Business, Threads, X (Twitter) and TikTok through their official APIs.
* Analytics: impressions, reach, views, likes, comments, shares, saves /
  bookmarks, engagement and engagement rate per post, account and content.
""",
    'category': 'Marketing/Social Marketing',
    'author': 'Sel Studio',
    'website': 'https://selstudio.id',
    'maintainer': 'Sel Studio',
    'support': 'support@selstudio.id',
    'depends': ['base', 'web', 'mail'],
    'external_dependencies': {'python': ['requests']},
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/sequence.xml',
        'data/config_parameter.xml',
        'data/platform_data.xml',
        'data/template_data.xml',
        'data/ir_cron.xml',
        'wizard/generate_wizard_views.xml',
        'views/platform_views.xml',
        'views/account_views.xml',
        'views/master_views.xml',
        'views/template_views.xml',
        'views/content_views.xml',
        'views/post_views.xml',
        'views/insight_views.xml',
        'views/menu.xml',
    ],
    'images': ['static/description/banner.png'],
    'icon': 'static/description/icon.png',
    'license': 'OPL-1',
    'price': 99.0,
    'currency': 'USD',
    'installable': True,
    'application': True,
    'auto_install': False,
}
