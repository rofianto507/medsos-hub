===============================================
Medsos Hub - Social Media Content Hub
===============================================

Write once, generate posts for every platform, schedule, publish and measure -
all inside Odoo 19.

Medsos Hub turns **one source content** into several ready-to-publish captions per
platform with an AI of your choice, schedules them, publishes them through the
official APIs of **Facebook, Instagram, Threads, X, TikTok, LinkedIn and YouTube**,
and then collects the results (reach, engagement, comments) in a dashboard.

.. contents:: Contents
   :local:
   :depth: 2


Overview
========

* **Content generator** - one source content (title, hook, body, media, hashtags, link,
  call to action) becomes several different captions for each platform. Every platform has its
  own editable AI prompt that knows its style and limits (characters, hashtags, links).
  Works with Claude, Gemini or OpenAI using **your own API key**.
* **Scheduling and calendar** - schedule posts, spread them with an interval between
  accounts, see everything on a publishing calendar. A scheduled action publishes on time.
* **Direct publishing** - text, images, carousels, reels / short videos and stories through the
  official APIs. Every API call is logged on the post.
* **Analytics** - impressions, reach, views, likes, comments, shares, saves and clicks are
  collected periodically. *Engagement* and *engagement rate* are computed per post, account,
  content and category, with pivot and graph reports.
* **Dashboard** - KPI cards with the change against the previous period, trend, best time
  to post, top platforms, categories and posts, comment sentiment and the publishing queue.
* **Public response** - read the comments and replies of your posts (Facebook, Instagram,
  Threads and YouTube) and let the AI label their sentiment and summarize the response (not for
  YouTube, see *Limitations*).
* **One-click "Connect Account"** (OAuth) for all seven platforms. Access tokens are
  refreshed automatically where the platform allows it.
* English interface with a complete Indonesian translation.

Supported content per platform
------------------------------

====================  ==========================================================================
Platform              Publishing (see *Limitations* for details)
====================  ==========================================================================
Facebook Pages        Text, link, one or several photos, video
Instagram Business    Image (PNG/WebP are converted to JPEG), carousel, reel, story
Threads               Text, image, video, carousel
X (Twitter)           Text, images (video is not supported yet)
TikTok                Video, photo post (Direct Post with the required creator options)
LinkedIn              Text, one video or images, on a personal profile
YouTube               Video / Short (vertical or square, up to 3 minutes)
====================  ==========================================================================


Requirements
============

* Odoo **19.0**, Community or Enterprise. The module depends only on ``base``, ``web`` and
  ``mail``; the Social Marketing app of Odoo Enterprise is **not** needed.
* Python library ``requests`` (included in standard Odoo installations).
* Your Odoo server must be reachable through a **public HTTPS URL**. The platforms redirect
  users back to Odoo after login, and Instagram, Threads and TikTok download the media from that
  URL.
* A **developer app on each platform** you want to use (Meta for Developers, X Developer
  Portal, TikTok for Developers, LinkedIn Developers, Google Cloud Console), with the
  publishing permissions approved by the platform. Platforms review apps before the public can
  use them, see *Platform setup*.
* An **API key of an AI provider** (Anthropic, Google Gemini or OpenAI) to generate captions.


Installation
============

#. Copy the ``medsos`` folder to your Odoo addons path.
#. Restart the Odoo server and activate the developer mode.
#. Go to *Apps*, click *Update Apps List*, search for **Medsos Hub** and click *Install*.

The module installs the seven platforms, their default limits and AI prompts, the scheduled
actions and the access groups. No demo data is loaded.


Configuration
=============

Access rights
-------------

Two groups are available (privilege *Medsos* in the access rights of a user):

* **User** - source contents, generated content, posts, calendar, analytics and comments.
* **Manager** - everything above plus platforms (developer app credentials), AI prompts,
  accounts and access tokens. App secrets and tokens are visible to managers only.

Records follow the multi-company rules of Odoo.

AI provider
-----------

Open *Settings > Medsos* (section *AI*).

#. Choose the provider (Anthropic, Google Gemini or OpenAI) and paste your API key.
#. Click **Test Connection** to check the key, then **Load Models** to pick the model.
#. Optionally set the default caption language, tone and number of variants per platform.

The content you generate from (title, summary, body, call to action, link, category and
hashtags) is sent to the provider you configured, using your own key. Nothing is sent to the
module author.

Public URL for media
--------------------

Instagram, Threads and TikTok download media from a public URL. By default the module uses
the ``web.base.url`` system parameter. If your Odoo is published under another public address,
set the system parameter ``medsos.public_base_url`` (*Settings > Technical > System Parameters*).
Media of the post are served with an access token, they are not public otherwise.

Scheduled actions
-----------------

Three scheduled actions are created (*Settings > Technical > Scheduled Actions*):

* **Medsos: Publish Scheduled Posts** - every 5 minutes. It publishes due posts and resumes
  asynchronous publications (Instagram and Threads containers, TikTok and video processing).
* **Medsos: Fetch Post Insights** - every 6 hours. By default only posts of the last 30 days
  are updated (system parameter ``medsos.insight_days``).
* **Medsos: Refresh Access Tokens** - daily. Tokens that expire within 7 days are renewed.


Platform setup
==============

For each platform, a *Manager* opens *Medsos > Configuration > Platforms*, fills the
credentials of the developer app, then adds accounts with **Medsos > Accounts > Connect Account**
and clicks *Continue with <platform>*. The wizard lets you choose the page, profile or channel
to add. Click **Test Connection** on the account afterwards.

The redirect (callback) URL to register in every developer app is::

    https://<your-odoo-domain>/medsos/oauth/<platform>/callback

where ``<platform>`` is ``facebook``, ``threads``, ``x``, ``tiktok``, ``linkedin`` or ``youtube``.

Your Odoo also publishes the pages some platforms ask for during app review:
``/medsos/privacy`` (privacy policy), ``/medsos/terms`` (terms of service) and
``/medsos/data-deletion`` (data deletion instructions). Threads additionally uses
``/medsos/threads/uninstall`` and ``/medsos/threads/deletion``.

``/medsos`` is the public home page. The pages show the *Operator Name* and *Contact Email* of
*Settings > Medsos > Public Pages* (empty: name and email of the main company). Set them and read
the pages before you submit an app to a platform: as the operator you are responsible for their
content.

Facebook
--------

Create a Meta app, add the Facebook Login use case and fill the *App ID* and *App Secret*
on the platform. Facebook Pages need the Page permissions to publish and read insights.
When asked which Pages the app may use, select them explicitly and tick every Page you want
to connect.

Instagram
---------

Instagram is connected through the Facebook Page it is linked to, with the same Meta app and the
same login as Facebook. The account must be a *Business* or *Creator* account (free to switch to
in the Instagram settings) linked to a Facebook Page (a new Page is free).

#. In the Meta app, add the use case *Manage messaging & content on Instagram* and keep the
   *API setup with Facebook login*.
#. Make sure the Facebook login of the app asks for ``instagram_basic``,
   ``instagram_content_publish`` and ``instagram_manage_comments`` next to the Page permissions
   (a Facebook Login for Business configuration lists them). Instagram reach and saves need
   ``instagram_manage_insights``, which Meta does not offer in that configuration: likes and
   comments are still read.
#. Request the Instagram permissions through Meta App Review.
#. *Medsos > Accounts > Connect Account > Facebook > Continue with Facebook*: the Instagram
   account linked to each Page appears next to it, ready to be added. No setting is needed.

Until Meta approves the Instagram permissions, only people who have a role in the Meta app are asked
for them. For everybody else only the Pages are listed, with a notice that the Instagram accounts
could not be read.

Meta has closed the Instagram login without a Facebook Page to new apps. The remaining
alternative, the *Unified Login*, needs a Facebook account, a Meta business portfolio and the
Instagram account added to that portfolio, which is harder than linking a Page.

Threads
-------

Use the **Threads App ID and Secret** (not the Meta App ID). Until the app passes review,
only users added as *Threads Testers* can log in.

X (Twitter)
-----------

Create an app with OAuth 2.0 and user authentication in the X Developer Portal and fill the
*Client ID* (and *Client Secret* for confidential clients). The X API is paid per request, so
your X account needs credit.

TikTok
------

Create an app with *Login Kit* and *Content Posting API*, and verify the domain that serves
your media. Until TikTok audits your app, posts can only be published as *Only me* on a
private TikTok account.

LinkedIn
--------

.. note::

   Publishing to LinkedIn (and to X) has not been tested against the live platform yet: it has
   automated tests with a simulated API only. On X, connecting an account has been tested.

Create an app with the products *Sign In with LinkedIn using OpenID Connect* and *Share on
LinkedIn*. Posting goes to the member's personal profile.

YouTube
-------

In Google Cloud Console create an OAuth client of type *Web application*, enable the
**YouTube Data API v3** and fill the client ID and secret. The app asks for one scope,
``youtube.force-ssl``: it is needed to read comments and also covers the upload, the channel and
the statistics, so add only this one on the consent screen. While the consent screen is in *Testing*, add your Google account as a test
user and note that its refresh token lasts 7 days.

**Disconnect** on the account (also for Medsos users, on the accounts of their company), and
archiving or deleting it, disconnect a YouTube channel: the access is revoked at Google and the
tokens, channel counts, video statistics and comments are deleted (the posts stay). On the other
platforms, **Disconnect** and archiving remove the stored tokens. The daily cron
*Medsos: Refresh Access Tokens* also deletes YouTube data that could not be refreshed for 30 days.
These rules come from the YouTube API Services Developer Policies. As the owner of the Google Cloud
project you must also link the YouTube Terms of Service and the Google Privacy Policy from your own
terms and privacy pages.


Usage
=====

#. **Create a source content** (*Content > Source Contents*): title, summary or hook, body,
   hashtags, link, call to action and media (images and videos).
#. Click **Generate Content**. Choose the platforms, the caption language, the tone, the
   number of variants and optional extra instructions, then click **Generate Preview**.
#. Review the preview. Click a caption card to edit it, use **Rewrite** to ask for another
   version, switch off the captions you do not need, then click **Create Generated Content**.
#. Open the generated content and click **Schedule / Publish**. Choose the accounts of that
   platform and either *Schedule* (date and interval between accounts) or *Publish Now*.
   One post is created per account.
#. Follow the posts in **Posts**, on the **Publishing Calendar** and in the **Dashboard**.
   The post form shows the status, the API log, the insights and the comments.
#. Open **Fetch Insights** on a published post to refresh its numbers at once, and
   **Analyze Comments** to label the sentiment and summarize the response.

Before a post is accepted, the module checks the account, the caption length and the media
(for example video duration and orientation for YouTube Shorts, frame rate
and duration for TikTok).


Analytics and dashboard
=======================

* *Analytics > Post Performance* - pivot and graph of reach, engagement and engagement
  rate by platform, account, content, category and month.
* *Analytics > Insight History* - every snapshot of the metrics of a post.
* *Analytics > Public Response* - all fetched comments with their sentiment.
* *Dashboard* - period filters (7 days, 30 days, 90 days, 1 year or a custom range),
  platform and account filters. The values are the latest metrics of the posts published in
  the period; the engagement rate is ``engagement / reach``.

``engagement = likes + comments + shares + saves``.


Limitations
===========

Please read this before buying. The platforms decide what their APIs allow.

* **App review** - Meta (Facebook, Instagram, Threads), TikTok and others require you to submit
  your developer app for review before people outside your team can log in or before posts are
  public. This takes time and is your responsibility as the app owner.
* **X** - video upload is not supported yet. The X API is billed per request.
* **TikTok** - an app that is not audited can only publish to private accounts. A post
  published as *Only me* has no public ID, so no insights are available for it.
* **LinkedIn** - posts go to a personal profile; Company Pages need LinkedIn's Community
  Management API, which is not supported. Insights and comments are not available.
* **YouTube** - videos only. By default Google allows 100 uploads per day. A Short must be vertical
  or square and at most 3 minutes. The YouTube API policies forbid derived metrics and combining its
  data without a separate approval after an audit, so for YouTube there is no engagement rate, no
  comment sentiment or AI summary, and its numbers are not part of the dashboard and analytics totals.
  Views, likes, comment counts and the comments themselves are shown on each post.
* **Instagram** - Business or Creator accounts only, linked to a Facebook Page (Meta offers no
  Instagram login without a Page to new apps). Images are sent as JPEG: PNG, WebP and GIF are converted for you, and the file must be reachable at a public URL.
  Instagram gives no insights for carousels and allows 100 API posts per 24 hours.
* **Tokens** - Facebook Page tokens do not expire, but other platforms expire (LinkedIn after
  60 days without refresh, TikTok and YouTube access tokens are short-lived and renewed
  automatically). The account card warns you before a token that cannot be renewed expires.
* **Comments** are read for Facebook, Instagram, Threads and YouTube.
* Captions are not cut automatically. If an AI caption is longer than the platform limit you
  are warned and the post is blocked until you shorten it.
* API behaviour and metric names change from time to time. The API version of each platform
  can be changed on the platform record without changing the code.


Data and privacy
================

The module sends the content you choose to publish, and requests profile and post statistics, to
the platforms you connect, using your own credentials. When you generate captions, the source
content is sent to the AI provider you configured with your own key. No data is sent to Sel
Studio or to any other third party and no usage statistics are collected.

Access tokens are stored in your Odoo database and are readable by managers only. The module
offers a privacy policy, terms of service and a data deletion page that you can give to the
platforms.


Troubleshooting
===============

**The login page of the platform says the app is not available.**
   The app is still in development mode. Add the user as a tester or complete the app review.

**"Redirect URI mismatch".**
   The callback URL registered in the developer app must be exactly
   ``https://<your-domain>/medsos/oauth/<platform>/callback`` and ``web.base.url`` must be
   the same public HTTPS address.

**Instagram, Threads or TikTok cannot download the media.**
   Check that the server is reachable from the internet over HTTPS and, if needed, set
   ``medsos.public_base_url``.

**The AI says "not configured".**
   Open *Settings > Medsos*, paste the API key and click *Test Connection*.

**A post is stuck in "Publishing".**
   The platform is still processing the media. The scheduled action resumes it every 5 minutes.
   The *API Log* tab of the post shows every step.

**A post failed.**
   Read the message on the post and in the *API Log* tab. Common causes are an expired token
   (connect the account again), a caption over the limit, or media the platform rejects.

**Insights or comments are empty.**
   Not every platform provides them, see *Limitations*. Click *Fetch Insights* on a published
   post and check the *API Log* tab.


Support
=======

Sel Studio - https://selstudio.id - support@selstudio.id

The author supports buyers of the module with installation help, bug reports and questions about
the configuration. Preparing and passing the app review of each platform remains the
responsibility of the app owner.
