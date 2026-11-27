<p align="center">
  <img src="medsos/static/description/icon.png" alt="Medsos Hub logo" width="120"/>
</p>

<h1 align="center">Medsos Hub</h1>

<p align="center">
  <b>Social Media Content Hub for Odoo 19</b><br/>
  Write once. Generate posts for every platform. Schedule, publish and measure.
</p>

<p align="center">
  <img src="medsos/static/description/banner.png" alt="Medsos Hub banner" width="100%"/>
</p>

<p align="center">
  <img alt="Odoo 19.0" src="https://img.shields.io/badge/Odoo-19.0-714B67"/>
  <img alt="Version" src="https://img.shields.io/badge/version-19.0.1.1.0-5b36d6"/>
  <img alt="License OPL-1" src="https://img.shields.io/badge/license-OPL--1-blue"/>
  <img alt="Platforms" src="https://img.shields.io/badge/platforms-7-orange"/>
</p>

Medsos Hub turns **one source content** into several ready-to-publish captions per platform with an
AI of your choice, schedules them, publishes them through the **official APIs** of Facebook,
Instagram, Threads, X, TikTok, LinkedIn and YouTube, and brings the results (reach, engagement,
comments) back into one dashboard — all inside Odoo.

| Module | Version | License | Depends on |
|---|---|---|---|
| [`medsos`](medsos/) | 19.0.1.1.0 | OPL-1 | `base`, `web`, `mail` (Community or Enterprise) |

---

## Supported platforms

| Platform | Publishing | Insights | Comments |
|---|---|---|---|
| ![](https://img.shields.io/badge/-Facebook-1877F2?logo=facebook&logoColor=white) | Text, link, photos, video | Yes | Yes |
| ![](https://img.shields.io/badge/-Instagram-E4405F?logo=instagram&logoColor=white) | Image (PNG and WebP are converted to JPEG), carousel, reel, story | Yes | Yes |
| ![](https://img.shields.io/badge/-Threads-000000?logo=threads&logoColor=white) | Text, image, video, carousel | Yes | Yes |
| ![](https://img.shields.io/badge/-X-000000?logo=x&logoColor=white) | Text, images (video not yet) | Yes | — |
| ![](https://img.shields.io/badge/-TikTok-000000?logo=tiktok&logoColor=white) | Video, photo post (Direct Post) | Yes | — |
| ![](https://img.shields.io/badge/-LinkedIn-0A66C2?logo=linkedin&logoColor=white) | Text, image or video on a personal profile | — | — |
| ![](https://img.shields.io/badge/-YouTube-FF0000?logo=youtube&logoColor=white) | Video / Shorts | Yes | Yes |

The exact limits of each platform are described in
[Limitations](medsos/doc/index.rst) in the documentation.

---

## Features

### AI content generator
- One source content (title, hook, body, media, hashtags, link, call to action) becomes several
  captions per platform. Every platform has its own **editable prompt** tuned to its style and limits.
- Works with **Claude, Gemini or OpenAI** using your own API key. *Test Connection* and
  *Load Models* in the settings.
- Review the preview as cards, edit a caption, **Rewrite** a single one or switch off the ones you do
  not want, with a live character counter.

### Scheduling and publishing
- Publishing **calendar**, interval between accounts, *Publish Now* or schedule.
- Scheduled actions publish on time and resume asynchronous publications (Instagram and Threads
  containers, TikTok and video processing).
- Checks before publishing: account, caption length, media type, video
  duration and orientation for YouTube Shorts, frame rate and duration for TikTok.
- Every API call is logged on the post.

### One-click *Connect Account*
- OAuth login for all seven platforms. Access tokens are refreshed automatically where the
  platform allows it, and the account card warns you before a token that cannot be renewed expires.

### Analytics and dashboard
- Impressions, reach, views, likes, comments, shares, saves and clicks are collected periodically.
- **Engagement** and **engagement rate** per post, account, content and category, with pivot and
  graph reports.
- KPI dashboard with the change against the previous period, trend, **best time to post**, top
  platforms, categories and posts, comment sentiment and the publishing queue.

### Public response
- Read the comments and replies of your posts and let the AI label their **sentiment** and
  summarize the public response.

### Security
- Two access groups (**User** and **Manager**). App secrets and tokens are visible to managers only.
  Multi-company record rules are included.
- English interface with a complete Indonesian translation.

---

## Screenshots

<p align="center">
  <b>KPI dashboard</b><br/>
  <img src="medsos/static/description/main_screenshot.png" alt="KPI dashboard" width="85%"/>
</p>

<p align="center">
  <b>AI content generator</b><br/>
  <img src="medsos/static/description/generator_screenshot.png" alt="AI content generator" width="85%"/>
</p>

<p align="center">
  <b>Publishing calendar</b><br/>
  <img src="medsos/static/description/calendar_screenshot.png" alt="Publishing calendar" width="85%"/>
</p>

<p align="center">
  <b>Public response and sentiment</b><br/>
  <img src="medsos/static/description/comments_screenshot.png" alt="Public response and sentiment" width="70%"/>
</p>

<p align="center">
  <b>Connected accounts</b><br/>
  <img src="medsos/static/description/accounts_screenshot.png" alt="Connected accounts" width="85%"/>
</p>

<p align="center">
  <b>One-click Connect Account</b><br/>
  <img src="medsos/static/description/connect_screenshot.png" alt="Connect Account" width="85%"/>
</p>

> The screenshots show demo data of a fictional coffee shop.

---

## Requirements

- Odoo **19.0**, Community or Enterprise. The Social Marketing app of Odoo Enterprise is **not** needed.
- Python library `requests` (included in standard Odoo installations).
- A **public HTTPS URL** for your Odoo server: platforms redirect users back to it after login, and
  Instagram, Threads and TikTok download media from it.
- A **developer app on each platform** you use (Meta, X, TikTok, LinkedIn, Google Cloud), with the
  publishing permissions approved by the platform. Platforms review apps before the public can use
  them.
- An **API key** of an AI provider (Anthropic, Google Gemini or OpenAI).

## Installation

1. Add this repository folder to the Odoo `addons_path`.
2. Restart Odoo, activate the developer mode, *Apps › Update Apps List*, search **Medsos Hub** and install it.

## Quick start

1. *Settings › Medsos*: choose the AI provider, paste your API key and click *Test Connection*.
2. *Medsos › Configuration › Platforms*: fill in the developer app credentials of each platform you use.
   The callback URL to register in every developer app is
   `https://<your-domain>/medsos/oauth/<platform>/callback`.
3. *Medsos › Accounts › Connect Account*: sign in to the platform and pick the page, profile or channel.
4. *Content › Source Contents*: create a content and click **Generate Content**.
5. Review the captions, then **Schedule / Publish** them to the accounts of each platform.
6. Follow the results in the **Dashboard**, **Posts** and **Analytics**.

Full documentation (configuration, platform setup, limitations, troubleshooting):
[`medsos/doc/index.rst`](medsos/doc/index.rst).

---

## Good to know

- **App review is yours to pass.** Meta (Facebook, Instagram, Threads) and TikTok require your developer
  app to be reviewed before people outside your team can log in or before posts are public.
- Instagram needs a Business or Creator account linked to a Facebook Page: it is connected next to its Page with "Continue with Facebook".
- X video upload is not supported yet, and the X API is billed per request.
- An unaudited TikTok app can only publish to private accounts.
- LinkedIn posts go to a personal profile; there are no insights or comments for LinkedIn.
- By default Google allows 100 YouTube uploads a day.
- YouTube has no engagement rate, comment sentiment or AI summary, and its numbers are not part of
  the dashboard totals: its API policies require a separate approval for that.

## Data and privacy

The module sends the content you choose to publish, and requests profile and post statistics, to the
platforms you connect, using your own credentials. When you generate captions, the source content is
sent to the AI provider you configured with your own API key. No data is sent to Sel Studio or any
other third party, and no usage statistics are collected.

## Tests

The module ships with 130+ automated tests (post flow, scheduled actions, insights, dashboard and the
connectors of every platform, with the platform APIs mocked):

```bash
odoo-bin -d <database> -u medsos --test-tags=/medsos --stop-after-init
```

## License

[Odoo Proprietary License v1.0 (OPL-1)](https://www.odoo.com/documentation/master/legal/licenses.html#odoo-proprietary-license).

## Support

Sel Studio — [support@selstudio.id](mailto:support@selstudio.id) — https://selstudio.id
