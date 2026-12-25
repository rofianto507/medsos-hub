{
    'name': 'Medsos Hub',
    'version': '19.0.1.2.8',
    'summary': 'Generate, schedule, publish and analyze social media content '
               '(Facebook, Instagram, Threads, X, TikTok, LinkedIn, YouTube)',
    'description': """
Medsos Hub - Social Media Content Hub
===============================================
* Master data: platforms, business accounts, categories, hashtags and
  AI prompts.
* One-click "Connect account" (OAuth) for Facebook / Instagram, Threads, X,
  TikTok, LinkedIn and YouTube; tokens are refreshed automatically.
* AI content generator (Claude, Gemini or OpenAI with your own API key): turn
  one source content into several different, ready-to-publish captions per
  platform (LLM prompts tuned for each platform), then schedule / publish them
  to the accounts of that platform.
* Scheduling & automatic publishing (cron) to Facebook Pages, Instagram
  Business, Threads, X (Twitter), TikTok, LinkedIn and YouTube (Shorts and
  videos) through their official APIs, with media checks before publishing.
* KPI dashboard: reach, engagement and engagement rate with the change
  against the previous period, trend, best time to post, top platforms,
  categories and posts, comment sentiment and the publishing queue.
* Analytics: impressions, reach, views, likes, comments, shares, saves /
  bookmarks, engagement and engagement rate per post, account and content.
* Comments inbox (Facebook, Instagram, Threads, YouTube) with AI sentiment
  (no sentiment for YouTube: its API policies require a separate approval).
* English UI with a complete Indonesian translation.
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
        'security/rules.xml',
        'data/sequence.xml',
        'data/config_parameter.xml',
        'data/platform_data.xml',
        'data/ir_cron.xml',
        'wizard/generate_wizard_views.xml',
        'wizard/publish_wizard_views.xml',
        'wizard/image_wizard_views.xml',
        'wizard/connect_wizard_views.xml',
        'views/platform_views.xml',
        'views/account_views.xml',
        'views/master_views.xml',
        'views/brand_views.xml',
        'views/content_views.xml',
        'views/generated_views.xml',
        'views/post_views.xml',
        'views/insight_views.xml',
        'views/comment_views.xml',
        'views/res_config_settings_views.xml',
        'views/dashboard_views.xml',
        'views/subscription_views.xml',
        'views/menu.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'medsos/static/src/js/media_file_field.js',
            'medsos/static/src/js/media_x2many.js',
            'medsos/static/src/js/media_x2many.xml',
            'medsos/static/src/js/choice_buttons.js',
            'medsos/static/src/js/choice_buttons.xml',
            'medsos/static/src/js/platform_picker.js',
            'medsos/static/src/js/platform_picker.xml',
            'medsos/static/src/js/variant_cards.js',
            'medsos/static/src/js/variant_cards.xml',
            'medsos/static/src/js/media_video_player.js',
            'medsos/static/src/js/media_video_player.xml',
            'medsos/static/src/js/slow_actions.js',
            'medsos/static/src/scss/generate_wizard.scss',
            'medsos/static/src/calendar/post_calendar_filters.js',
            'medsos/static/src/calendar/post_calendar_filters.xml',
            'medsos/static/src/calendar/post_calendar_filters.scss',
            'medsos/static/src/calendar/post_calendar.js',
            'medsos/static/src/calendar/post_calendar.xml',
            'medsos/static/src/calendar/post_calendar.scss',
            'medsos/static/src/scss/media_gallery.scss',
            'medsos/static/src/scss/image_wizard.scss',
            # ECharts / flatpickr (static/lib) are loaded on demand by the dashboard and the panel.
            'medsos/static/src/analytics/analytics_panel.js',
            'medsos/static/src/analytics/analytics_panel.xml',
            'medsos/static/src/analytics/comments_panel.js',
            'medsos/static/src/analytics/comments_panel.xml',
            'medsos/static/src/analytics/account_panel.js',
            'medsos/static/src/analytics/account_panel.xml',
            'medsos/static/src/analytics/analytics_panel.scss',
            'medsos/static/src/analytics/account_panel.scss',
            'medsos/static/src/publish/publish_panel.js',
            'medsos/static/src/publish/publish_panel.xml',
            'medsos/static/src/publish/publish_panel.scss',
            'medsos/static/src/dashboard/dashboard.js',
            'medsos/static/src/dashboard/dashboard.xml',
            'medsos/static/src/dashboard/dashboard.scss',
        ],
    },
    'images': [
        'static/description/banner.png',
        'static/description/main_screenshot.png',
        'static/description/generator_screenshot.png',
        'static/description/calendar_screenshot.png',
        'static/description/comments_screenshot.png',
        'static/description/accounts_screenshot.png',
        'static/description/connect_screenshot.png',
    ],
    'license': 'OPL-1',
    'price': 129.0,
    'currency': 'USD',
    'installable': True,
    'application': True,
    'auto_install': False,
}
