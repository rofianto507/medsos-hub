# Medsos — Project Context

> Ringkasan project untuk melanjutkan pengembangan (manusia maupun AI agent).
> Terakhir diperbarui: **2026-11-16** — versi modul **19.0.1.1.0** (generator konten berbasis AI/LLM; connector Facebook, Instagram, Threads, X, TikTok, LinkedIn, YouTube dengan OAuth "Connect Account"; YouTube belum di-commit).

---

## 1. Identitas

| Properti | Nilai |
|---|---|
| Nama teknis | `medsos` |
| Nama tampilan | Medsos Hub (tagline: Social Media Content Hub) |
| Odoo | **19.0** (Community/Enterprise) |
| Author / Maintainer | Sel Studio — https://selstudio.id — support@selstudio.id |
| Lisensi | **OPL-1** (berbayar, `price: 129.0`, `currency: USD` — harga rilis pertama; rencana naik ke 149 setelah ulasan dan platform lolos review) |
| Kategori | Marketing/Social Marketing |
| Dependensi | `base`, `web`, `mail` (+ python `requests`) |
| Target | Dipublish di **Odoo Apps Store** |
| Bahasa | Kode & UI **English**, terjemahan Indonesia di `medsos/i18n/id.po` |

**Tujuan:** 1 konten sumber → di-generate menjadi beberapa postingan siap upload sesuai
karakter tiap platform (FB, IG, Threads, X, TikTok) → dijadwalkan → dipublish otomatis via API
resmi → insight (view, reach, impression, like, komentar, share, save/bookmark) diambil
berkala → dihitung engagement & engagement rate untuk mengukur efektivitas konten.

---

## 2. Lokasi, Repo & Environment

| Item | Nilai |
|---|---|
| Folder repo | `C:\odoo_custom_addons\repo_medsos\` (git, branch **`19.0`**, remote `origin` = https://github.com/rofianto507/medsos, **private**; commit dilakukan user sendiri dengan akun `rofianto507`, tanpa trailer Co-Authored-By) |
| Folder modul | `C:\odoo_custom_addons\repo_medsos\medsos\` |
| Odoo server | `C:\Program Files\Odoo 19.0.20251203\server\` (service Windows `odoo-server-19.0`) |
| Python Odoo | `C:\Program Files\Odoo 19.0.20251203\python\python.exe` |
| Config | `C:\Program Files\Odoo 19.0.20251203\server\odoo.conf` — `addons_path` **sudah ditambah** `C:\odoo_custom_addons\repo_medsos` |
| DB tes lokal | **`medsos`** (dibuat khusus modul ini, bahasa `id_ID` sudah di-load) |
| Pola repo serupa | `C:\odoo_custom_addons\repo_omni` (modul `omni_referral_base`, sudah di GitHub branch 19.0) |
| Referensi lama | `...\server\odoo\addons\content_generator` — prototipe lama Sel Studio (generator konten + **Gemini AI** via `google.generativeai`, `ir.config_parameter content_generator.gemini_api_key`). Bisa dijadikan acuan untuk fitur AI caption (roadmap). |

### Perintah penting (jalankan dari `C:\Program Files\Odoo 19.0.20251203\server`)

```bash
PY="/c/Program Files/Odoo 19.0.20251203/python/python.exe"
AP="c:/program files/odoo 19.0.20251203/server/odoo/addons,C:/odoo_custom_addons/repo_omni,c:/program files/odoo 19.0.20251203/server/odoo/saas_moduls,C:/odoo_custom_addons/repo_medsos"

# Upgrade modul (proses terpisah, tanpa HTTP — service tetap jalan)
"$PY" odoo-bin -c odoo.conf --addons-path="$AP" -d medsos -u medsos --stop-after-init --no-http

# Jalankan unit test (Git Bash: WAJIB MSYS_NO_PATHCONV=1 agar "/medsos" tidak diubah jadi path)
MSYS_NO_PATHCONV=1 "$PY" odoo-bin -c odoo.conf --addons-path="$AP" -d medsos -u medsos \
  --test-tags=/medsos --stop-after-init --no-http --log-level=test --logfile=<scratchpad>/test.log

# Export template terjemahan (lalu update i18n/id.po)
"$PY" odoo-bin --addons-path="$AP" i18n export -c odoo.conf -d medsos medsos

# Odoo shell (gunakan redirect file, JANGAN pipe dari PowerShell → BOM error)
"$PY" odoo-bin shell -c odoo.conf --addons-path="$AP" -d medsos --no-http < script.py
```

Catatan: `odoo.conf` memiliki `logfile`, jadi output log tidak muncul di console — pakai `--logfile`.
Setelah mengubah Python/manifest **atau `addons_path` di `odoo.conf`**, service Odoo perlu di-restart agar UI web memuat kode baru.
Gejala lupa restart: `KeyError: 'medsos.content'` / 404 di RPC, dan log `module medsos: not installable, skipped` + `Missing model medsos.*`
(proses service lama masih memakai `addons_path` lama). Registry DB baru dimuat saat request pertama setelah restart.

---

## 3. Struktur Folder (sesuai aturan Odoo Apps Store)

```
repo_medsos/                       ← root repo (branch 19.0) — modul langsung di root
├── CLAUDE.md                      ← instruksi singkat AI agent → baca context.md
├── context.md                     ← dokumen ini
├── README.md
├── .gitignore
└── medsos/
    ├── __manifest__.py            ← license, price, currency, images, support
    ├── doc/index.rst              ← dokumentasi Apps Store (instalasi, konfigurasi, setup platform, batasan)
    ├── __init__.py                ← import services, models, wizard
    ├── services/                  ← lapisan API (tanpa ORM model)
    │   ├── __init__.py            ← registry CONNECTORS + get_connector(account)
    │   ├── base.py                ← BaseConnector, MedsosApiError, MedsosPublishPending
    │   ├── llm.py                 ← LLMClient (Anthropic/Gemini/OpenAI via REST): complete(), list_models(), retry 5xx; MODEL_CHOICES, get_llm(env), parse_variants()
    │   ├── prompts.py             ← prompt bawaan per platform (PLATFORM_PROMPTS) + TONES, VARIANT_COUNTS
    │   ├── meta.py                ← FacebookConnector, InstagramConnector, ThreadsConnector
    │   ├── linkedin.py            ← LinkedInOAuth + LinkedInConnector (Posts API, profil pribadi)
    │   ├── youtube.py             ← YouTubeOAuth + YouTubeConnector (Data API v3: upload Shorts, statistik, komentar)
    │   ├── x.py                   ← XConnector (API v2)
    │   └── tiktok.py              ← TikTokConnector (Content Posting API v2)
    ├── models/
    │   ├── medsos_platform.py     ← medsos.platform
    │   ├── medsos_master.py       ← medsos.content.category, medsos.hashtag (model Tag sudah dihapus)
    │   ├── medsos_account.py      ← medsos.account
    │   ├── medsos_content.py      ← medsos.content, medsos.media (thumbnail `avatar_128`, `action_open_file`)
    │   ├── res_config_settings.py ← Settings › Medsos: penyedia/model/API key AI, Test Connection, Load Models, default wizard
    │   ├── medsos_post.py         ← medsos.post (= publikasi per akun), medsos.post.log (+ POST_TYPES, cron)
    │   ├── medsos_generated.py    ← medsos.generated (konten generate per platform)
    │   ├── medsos_insight.py      ← medsos.post.insight
    │   └── medsos_dashboard.py    ← medsos.dashboard (AbstractModel): get_dashboard_data() untuk dasbor KPI
    ├── wizard/
    │   ├── generate_wizard.py     ← medsos.generate.wizard (+ .line): pilih PLATFORM → konten generate
    │   ├── generate_wizard_views.xml
    │   ├── publish_wizard.py      ← medsos.publish.wizard: pilih AKUN (platform sama) → jadwal / publish → medsos.post
    │   └── publish_wizard_views.xml
    ├── views/                     ← platform, account, master, content, generated, post, insight, settings, menu
    ├── data/                      ← sequence, config_parameter, platform_data, ir_cron
    ├── security/                  ← security.xml (privilege + 2 grup + rule multi-company), ir.model.access.csv
    ├── i18n/                      ← medsos.pot, id.po
    ├── tests/test_generator.py    ← 9 unit test (post_install, LLM di-mock): generator, wizard publish, engagement
    ├── tests/test_linkedin.py     ← 16 unit test LinkedIn (API di-mock): escape teks, OAuth, publish teks/gambar/video, token, cron
    ├── tests/test_post_flow.py    ← 21 test alur post (publish/pending/gagal/ulang), cron publish & insight, snapshot insight, komentar (connector dipalsukan)
    ├── tests/test_dashboard.py    ← 13 test dashboard: KPI, rate, periode, delta, tren, jam terbaik, kategori, sentimen, hak akses
    ├── tests/test_threads_tiktok.py ← 26 test konektor Threads & TikTok (API di-mock): container/carousel/pending, token, insight, cek sebelum publish
    ├── tests/test_video_checks.py ← 7 unit test validasi video (video_info + rotasi HP, batas Short YouTube, durasi per platform)
    ├── tests/test_youtube.py      ← 14 unit test YouTube (API di-mock): OAuth, refresh token, upload Shorts, kuota, insight, komentar
    ├── tests/test_features.py     ← 31 unit test: LLMClient (retry 5xx, list_models, model), top-up varian, Settings AI, hapus generate, thumbnail media, link FB, PKCE X
    └── static/
        ├── description/           ← icon.png (256²), banner.png (560×280), index.html
        ├── lib/                   ← echarts/echarts.min.js (5.6.1, Apache-2.0), flatpickr/ (4.6.13, MIT) — dimuat on-demand
        │                            oleh dasbor (`loadJS`/`loadCSS`), TIDAK masuk bundle backend
        └── src/
            ├── dashboard/         ← dasbor KPI (client action `medsos_dashboard`): dashboard.js/.xml/.scss (layout ala
            │                        dashboard omni_referral_base)
            ├── js/media_file_field.js   ← widget `medsos_media_file` (extends BinaryField): ambil 1 frame video di browser → `avatar_128`, isi `duration`
            └── scss/generate_wizard.scss ← kartu preview wizard (2 kolom, caption scroll)  — keduanya di bundle `web.assets_backend`
```

---

## 4. Model & Data

| Model | Fungsi | Field kunci |
|---|---|---|
| `medsos.platform` | Master platform (7 record default, `noupdate`) | `code` (facebook/instagram/threads/x/tiktok/linkedin/youtube, unik), `provider`, `api_base_url`, `api_version`, `app_id`/`app_secret` (grup manager), batas: `max_caption_length`, `max_hashtags`, `max_media_count`, `max_video_duration`, `support_*`, `ai_prompt` (kosong = prompt bawaan `services/prompts.py`) |
| `medsos.account` | Akun bisnis per platform (mail.thread) | `platform_id`, `external_id` (Page ID / IG Business ID / Threads ID / X ID / TikTok open_id), `access_token`/`refresh_token` (grup manager), `token_expiry`, `token_status` (compute), `state` (draft/connected/error/disabled), `followers_count`, statistik agregat |
| `medsos.content.category` | Kategori konten (menu Configuration › Categories) | `name` unik |
| `medsos.hashtag` | Pustaka hashtag (disimpan tanpa `#`); dikirim ke AI sebagai "preferred hashtags" | `platform_ids` (kosong = semua platform) |
| `medsos.content` | Konten sumber (mail.thread), sequence `CNT/YYYY/00001`. Pengelompokan hanya lewat **Kategori** (field Tag sudah dihapus) | `summary`, `body` (Html), `media_ids`, `hashtag_ids`, `generated_ids`, `state` (draft/ready/done/cancel), total analitik (stored compute) |
| `medsos.media` | Media konten. Klik baris di tab Media → dialog detail (gambar besar, tombol *Open File*); picker file dibatasi `image/*,video/*` (hanya filter UI, belum validasi server) | `media_type` image/video, `file` (attachment) atau `external_url`, `avatar_128` (thumbnail, stored+attachment, `readonly=False`: gambar dihitung dari `file`, **video diisi browser** lewat widget `medsos_media_file`), `duration`; `_get_public_url()` → URL `/web/content/<id>?access_token=…` |
| `medsos.generated` | **Konten generate**: 1 record per konten sumber × platform (mail.thread). Caption/media/tipe sudah final & bisa diedit; belum terikat akun. Bisa dihapus (ikon hapus di tab *Hasil Generate*), **kecuali** punya post `scheduled/publishing/published` (`@api.ondelete`) | `content_id`, `platform_id`, `variant_no`, `ai_model`, `post_type`, `caption`, `link_url`, `media_ids`, `notes` (warning generator), `post_ids`, `state` (compute: draft/scheduled/partial/published/failed dari post anaknya) |
| `medsos.post` | **Publikasi** per akun (mail.thread): salinan caption dari konten generate + jadwal/status/ID platform/insight. `generated_id` → hanya boleh akun dengan platform yang sama (constraint `_check_account_platform`) | `caption`, `post_type` (feed/carousel/reel/story/video/text), `media_ids`, `scheduled_date`, `state` (draft/scheduled/publishing/published/failed/cancelled), `external_id`, `external_url`, `external_container_id`, metrik terakhir (stored compute dari insight) |
| `medsos.post.log` | Log setiap panggilan API | `action`, `status`, `message`, `response` (JSON) |
| `medsos.post.insight` | Snapshot metrik per waktu | impressions, reach, views, likes, comments, shares, saves, clicks, followers_count → `engagement`, `engagement_rate` |

**Rumus:** `engagement = likes + comments + shares + saves`;
`engagement_rate = engagement / (reach || impressions || views || followers) × 100`.
Metrik di `medsos.post` = snapshot insight **terbaru**; konten & akun mengagregasi postingan `published`.

**System parameter:** `medsos.public_base_url` (URL publik HTTPS untuk media; kosong = `web.base.url`),
`medsos.insight_days` (default 30 — insight hanya diambil untuk postingan N hari terakhir).
**Pengaturan AI** (Settings › Medsos, `res.config.settings`, disimpan di `ir.config_parameter`):
`medsos.llm_provider` (anthropic/gemini/openai), `medsos.llm_model_<provider>` (id model, atau `custom`),
`medsos.llm_model_custom` (nama model bebas), `medsos.llm_models_<provider>` (cache JSON daftar model hasil tombol **Load Models**),
`medsos.llm_api_key`, `medsos.llm_creativity` (`precise`/`balanced`/`creative` → temperature 0.3/0.7/0.9; **disembunyikan dari UI**, default `creative`, ubah lewat system parameter).
Bawaan wizard Generate: `medsos.default_language` (id res.lang), `medsos.default_tone`, `medsos.default_count`.
Parameter lama `medsos.llm_model` dan `medsos.llm_temperature` masih dibaca sebagai fallback oleh `get_llm()`.
UI Settings: kotak status (siap / belum diatur), link ambil API key per penyedia, tombol **Test Connection** (kirim request kecil dengan nilai form, tanpa perlu simpan) dan **Load Models**
(simpan form → `list_models()` ke API penyedia, disaring hanya model teks → dropdown model memakai daftar itu → halaman reload). Model tersimpan yang tak ada di daftar tampil sebagai "Other" (lihat `default_get`).
Daftar model bawaan di kode (`MODEL_CHOICES`) cepat usang — Gemini 2.5 (Flash/Flash-Lite/Pro) sudah **tidak tersedia untuk akun baru**; default sekarang `gemini-3.5-flash-lite`. Nama model Gemini 3.x belum diuji satu per satu.

**Cron:** publish terjadwal (5 menit), ambil insight (6 jam), refresh token (harian, token < 7 hari kedaluwarsa).

**Security:** privilege "Medsos" (Odoo 19 `res.groups.privilege`) → `group_medsos_user`
(konten, post, analitik) & `group_medsos_manager` (platform & prompt AI, akun, token; admin otomatis).
Rule multi-company di account, content, post, insight.

---

## 5. Alur Utama

1. **Manager** isi App ID/Secret di Platform → buat Akun → tempel access token → **Test Connection**
   (`fetch_profile` → state `connected`, isi username/followers/avatar).
2. **User** buat Konten sumber (judul, ringkasan/hook, isi, media, hashtag, link, CTA).
3. Klik **Generate Content** di konten sumber → wizard (dialog extra-large) memilih **platform** (bukan akun; awalnya kosong, tidak ada yang terpilih),
   **bahasa caption** (`language_id`; kosong = ikut bahasa konten sumber), **jumlah varian per platform**
   (1–10), nada (`tone`) dan instruksi tambahan — bahasa/nada/jumlah terisi dari bawaan di Settings →
   **Generate Preview**: untuk tiap platform dipanggil LLM (`_build_prompts`: system = prompt platform + aturan batas karakter/hashtag/link &
   format JSON; user = data konten), jawaban di-parse `parse_variants()`. Bila LLM mengembalikan **kurang** dari jumlah diminta,
   kekurangannya diminta lagi (maks 2 kali, caption yang sudah ada disertakan agar tidak diulang); bila tetap kurang, tiap kartu diberi warning.
   Preview berupa **kartu (kanban) 2 kolom**: platform berwarna, nomor varian, tipe post, saklar *Include*, caption penuh, thumbnail media,
   hitungan karakter (merah jika melebihi batas), warning. Klik kartu → form edit (caption, tipe, media) → **Create Generated Content**
   → satu record `medsos.generated` per baris (`variant_no`, `ai_model`).
   Media: dipilih per platform oleh kode (`_select_media`, bukan LLM) — buang tipe yang tak didukung, TikTok+video → 1 video, platform tanpa carousel → media pertama,
   dipotong `max_media_count`; `post_type` otomatis (>1 media = carousel). Semua varian satu platform memakai media yang sama; LLM tidak diberi tahu isi media.
4. Di **Konten Generate** klik **Schedule / Publish** → wizard memilih akun (hanya akun `connected` dengan platform
   yang sama; akun yang sudah punya post aktif tidak diusulkan) + mode *Schedule* (tanggal + jeda antar akun) atau
   *Publish Now* → dibuat 1 `medsos.post` per akun.
   Post `scheduled` dipublish cron saat `scheduled_date` lewat, atau manual **Publish Now**.
   Validasi `_check_publishable()` (akun connected, limit karakter, media wajib, video, carousel).
5. Publikasi asinkron (container IG/Threads, publish_id TikTok): connector raise
   `MedsosPublishPending` → state `publishing` + `external_container_id` → cron melanjutkan.
6. Cron insight membuat `medsos.post.insight` → metrik post, konten, akun ter-update otomatis.

**Generator AI** (`wizard/generate_wizard.py`, `services/llm.py`, `services/prompts.py`): tidak memakai template.
Prompt tiap platform ada di `medsos.platform.ai_prompt` (tombol *Load Default Prompt*; kosong = bawaan). Batas
karakter/hashtag dikirim ke LLM, tetapi hasil **tidak dipotong otomatis** — jika melebihi batas hanya diberi warning
(publish tetap diblok oleh `_check_publishable`). Error API/key kosong → `UserError` dengan pesan jelas. Link dikirim
ke LLM dan diset di `link_url` hanya untuk platform `support_link`.
`LLMClient._request` mencoba ulang otomatis untuk HTTP 500/502/503/504 (jeda 2, 5, 10 detik); 429 (kuota) dan error key tidak diulang.
Pernah teruji live ke **Gemini**: error 503 "high demand" (sementara, sisi Google) dan 404 "model no longer available to new users" (nama model usang).
Endpoint Anthropic/OpenAI belum diuji live.

## 6. Connector API (`medsos/services/`)

Interface: `fetch_profile()`, `refresh_token()`, `publish(post)` → `{external_id, external_url, raw}`,
`fetch_insights(post)` → dict metrik + `raw`. Token dibaca via `sudo()`.

| Platform | Endpoint & catatan |
|---|---|
| Facebook | Graph `v23.0`. Text/link `/{page}/feed`, 1 foto `/{page}/photos`, multi foto (upload `published=false` → `attached_media`), video `graph-video…/{page}/videos`. Insight: reactions/comments/shares + `/insights` (`post_impressions`, `post_impressions_unique`, `post_clicks`) dengan fallback. Token: Page token; refresh = `fb_exchange_token`. |
| Instagram | Graph `v23.0`. Container `/{ig}/media` (image_url / REELS video_url / STORIES / CAROUSEL children) → cek `status_code` → `/{ig}/media_publish`. Insight: `reach,saved,shares,views,total_interactions` (fallback). `impressions` IG sudah diganti `views`. Gambar harus JPEG & URL publik. |
| Threads | `graph.threads.com/v1.0`. Container `/{user}/threads` (TEXT/IMAGE/VIDEO/CAROUSEL) → `/threads_publish`. Carousel: tunggu tiap item `FINISHED` dulu, kalau tidak Threads menjawab "Invalid parameter". Insight: `views,likes,replies,reposts,quotes,shares`. Refresh: `refresh_access_token?grant_type=th_refresh_token`. |
| X | `api.x.com/2`, OAuth2 user token ("Continue with X", PKCE). Upload gambar `POST /2/media/upload` (multipart) → `POST /2/tweets`. **Video belum didukung** (perlu chunked upload). Insight: `public_metrics` (+`non_public_metrics` bila tersedia). Refresh: `/2/oauth2/token`. |
| LinkedIn | `api.linkedin.com` (`/rest/posts`, `/rest/images`, `/rest/videos`, `/v2/userinfo`), OAuth 2.0 tanpa PKCE, profil pribadi. Tanpa insight/komentar. Detail di bagian OAuth. |
| YouTube | `www.googleapis.com/youtube/v3` + upload resumable `/upload/youtube/v3/videos` (POST `uploadType=resumable` → header `Location` → PUT file). OAuth Google (`access_type=offline`, `prompt=consent`). Insight: `videos?part=statistics` (views/likes/comments). Komentar: `commentThreads` + `comments?parentId`. Detail di bagian OAuth. |
| TikTok | `open.tiktokapis.com/v2`. `creator_info/query` (privacy) → `post/publish/video/init` atau `content/init` (PHOTO) dengan `PULL_FROM_URL` → `status/fetch`. Insight: `video/query` (view, like, comment, share). Domain URL media wajib diverifikasi; app belum audit hanya bisa `SELF_ONLY`. |

### Connect Facebook / Instagram (wizard `medsos.connect.wizard`, `FacebookOAuth` di `meta.py`)

- Login → long-lived user token → `pages()`:
  1. `me/accounts` (field Page + `instagram_business_account{...}`; bila field IG ditolak → ulang tanpa field IG).
  2. **Page milik Business Portfolio** (umumnya Page yang ditautkan ke Instagram) **tidak muncul di
     `me/accounts` tanpa izin `business_management`** (terbukti 2026-11-06, business_management
     `declined`). Solusi tanpa izin baru: `debug_token` (app token `app_id|secret`) → `granular_scopes[].target_ids`
     = ID Page yang dicentang di dialog → `GET /{page_id}?fields=...` dengan user token (token Page tetap keluar).
  3. Saat Page dipanggil langsung, **jangan minta field `tasks`** (hanya ada di `me/accounts`, membuat request gagal).
- ⚠️ `target_ids` hanya diisi bila user memilih **"Hanya setujui Halaman saat ini"** dan mencentang Page.
  Pilihan "Setujui semua Halaman saat ini dan di masa mendatang" → tanpa `target_ids` → Page bisnis tidak
  ditemukan. Solusi permanen: izin `business_management` (perlu App Review terpisah). Petunjuk di teks
  bantuan wizard belum ditambahkan.
- Page yang tertaut IG ikut membuat baris akun **Instagram** (account_type `business`, `parent_external_id` = Page ID,
  token = Page token). Butuh izin `instagram_basic`, `instagram_content_publish`, `instagram_manage_insights`,
  `instagram_manage_comments`; aplikasi Meta "Medsos Hub" **belum punya use case Instagram** (izin IG tidak bisa
  dipilih di Graph API Explorer) → tambah use case + App Review IG setelah review Facebook selesai.
- **Saklar `medsos.instagram_connect`** (System Parameter, bawaan mati): saat mati, wizard Facebook tampil
  seperti versi yang direview Meta (teks lama, tanpa kolom Platform, field Instagram tidak diminta, tanpa
  baris Instagram). Nyalakan (`True`) setelah izin Instagram disetujui Meta. DB lokal `medsos`: sudah `True`.
- Instagram: komentar via `{media}/comments` (+replies), gambar wajib JPEG (validasi di `_check_publishable`).
- **LinkedIn** (dibuat 2026-11-16, **belum diuji ke API asli**, hanya mock): tombol "Continue with LinkedIn"
  (`LinkedInOAuth` + `LinkedInConnector` di `services/linkedin.py`). Scope `openid profile w_member_social`
  (produk app "Sign In with LinkedIn using OpenID Connect" + "Share on LinkedIn", self-serve): posting ke **profil
  pribadi** (author `urn:li:person:<sub>`, `sub` = userinfo `/v2/userinfo`). **Company Page** butuh
  `w_organization_social` = Community Management API (harus disetujui LinkedIn; tier Development 500 panggilan/hari) →
  belum didukung. Posts API `POST /rest/posts` (header `Linkedin-Version` = field `api_version` platform, default
  `202610`, versi lama dipensiunkan berkala; `X-Restli-Protocol-Version: 2.0.0`); ID post dari header `x-restli-id`.
  Gambar: Images API `initializeUpload` → PUT biner (pakai Authorization) → poll status `AVAILABLE`; satu gambar =
  `content.media`, 2–20 = `content.multiImage`. Video: Videos API `initializeUpload` → PUT tiap bagian (4 MB, **tanpa**
  Authorization, kumpulkan ETag) → `finalizeUpload` → poll; masih `PROCESSING` → `MedsosPublishPending` dengan
  `external_container_id` = URN video (cron lanjut tanpa upload ulang). Satu post = satu video **atau** gambar,
  tidak boleh campur. Teks `commentary` memakai "little text format": karakter `| { } @ [ ] ( ) < > # \ * _ ~` **wajib
  di-escape** `\` (kalau tidak teks terpotong di kurung pertama) — `escape_commentary`; `#kata` dibiarkan agar jadi
  hashtag. Token akses **60 hari, tanpa refresh token** (hanya mitra LinkedIn): kartu akun memberi peringatan 7 hari
  sebelumnya, cron `_cron_refresh_tokens` melewati akun `MANUAL_RENEWAL_PLATFORMS` dan baru menandai `error` saat
  token benar-benar habis; hubungkan ulang lewat Connect Account. **Tanpa insight & komentar** (`NO_INSIGHT_PLATFORMS`
  di `medsos_post.py`; scope statistik terbatas). Batas 3000 karakter / 3-5 hashtag adalah pengetahuan umum, belum
  ada di dokumentasi resmi yang dibaca. Callback: `https://erp.selstudio.id/medsos/oauth/linkedin/callback`.
- **YouTube** (dibuat 2026-11-16, **belum diuji ke API asli**, hanya mock): tombol "Continue with YouTube"
  (`YouTubeOAuth` + `YouTubeConnector` di `services/youtube.py`). OAuth client Google Cloud tipe "Web application",
  YouTube Data API v3 aktif, scope `youtube.upload` + `youtube.readonly` + `youtube.force-ssl` (komentar: `commentThreads.list` menolak `youtube.readonly` dengan `insufficientPermissions`; record platform `noupdate`, jadi di DB yang sudah ada isi field Scopes harus diubah manual). Token akses **1 jam**, di-refresh otomatis
  dengan refresh token (tidak berubah); `prompt=consent` agar Google selalu memberi refresh token. Selama layar
  persetujuan berstatus **Testing**, refresh token hanya **7 hari** (error `invalid_grant` → pesan "connect again").
  Upload = **Short** (vertikal/persegi, maks 3 menit): judul = baris pertama caption (maks 100), `#Shorts` ditambah ke
  deskripsi bila `post_type != 'video'`; `youtube_privacy` per post (default public; project API yang belum
  diverifikasi Google bisa dipaksa private). **Kuota**: `videos.insert` 1.600 unit dari 10.000/hari (~6 video/hari);
  error `quotaExceeded` dijelaskan. Hanya video (tanpa gambar/teks); satu video per post (`_media_plan`). Insight &
  komentar didukung (`COMMENT_PLATFORMS`). Callback: `https://erp.selstudio.id/medsos/oauth/youtube/callback`.
  Halaman Privacy memuat pernyataan Google API Services User Data Policy (Limited Use). Helper bersama `_send`,
  `_json`, `_binary(_with_type)` kini ada di `BaseConnector` (dipakai LinkedIn & YouTube).
- **Catatan menulis test:** DB tes `medsos` berisi data asli, sedangkan cron memproses semua post → test cron harus
  menyisihkan post asli dulu (`setUp` di `test_post_flow.py`). `assertRaises` Odoo membatalkan (savepoint) apa yang ditulis
  panggilan itu, termasuk log → uji log dengan `try/except`. Patch `env.cr.commit` dan `env.cr.rollback` untuk cron.
  Cron insight/komentar kini menulis ulang log error **setelah** `rollback` (sebelumnya log error ikut terhapus).
- **Validasi video sebelum publish** (`MedsosPost._video_errors`, dipanggil di `_check_publishable` selain TikTok yang
  punya `_tiktok_errors` sendiri): durasi > `max_video_duration` platform ditolak; YouTube Short (`post_type != 'video'`)
  juga harus ≤ 180 dtk dan tidak horizontal (pesan menyarankan jenis post "Video"). Ukuran/durasi dibaca dari file
  upload oleh `services/video.py` — **rotasi matriks `tkhd` diterapkan** (video HP sering tersimpan landscape tapi
  diputar vertikal). Video tanpa file upload (hanya URL) tidak dicek. Post yang sudah mulai (container id) dilewati.
- **TikTok** (Login Kit): tombol "Continue with TikTok" di wizard yang sama (`TikTokOAuth` di `tiktok.py`).
  Redirect URI wajib HTTPS (localhost tidak bisa) → uji di live `https://erp.selstudio.id/medsos/oauth/tiktok/callback`.
  Access token **24 jam** (bukan 2 jam seperti dugaan awal), di-refresh otomatis oleh `TikTokConnector.token`
  sebelum dipakai; refresh token 365 hari dan berganti tiap refresh (`refresh_token_expiry` di akun, dipakai
  untuk status token). Scope butuh `user.info.profile` (username). Key/secret di-`strip()`.
  Status 2026-11-06: **connect berhasil di live** (akun sandbox "Bus Manis", app "Medsos Hub" mode Sandbox,
  client key `sbaw…`). Portal TikTok: domain `selstudio.id` diverifikasi via DNS TXT di Rumahweb — Production
  dan Sandbox punya kode TXT **masing-masing** (dua record, jangan dihapus); verifikasi domain ini juga
  dipakai Content Posting (pull_by_url). Perubahan Sandbox harus di-**Save** dulu (kalau tidak: error
  `client_key` di halaman authorize). `video.upload` ikut otomatis; jangan tambah `video.manage`.
- **TikTok Direct Post UX (Fase 2)**: tab **TikTok** di form Post (field `tiktok_*` di `medsos.post`):
  "Who Can View" tanpa default (`copy=False`), toggle Comment/Duet/Stitch default mati (Duet/Stitch hanya
  video; readonly bila dimatikan creator), "Disclose Post Content" → Your Brand ("Promotional content") /
  Branded Content ("Paid partnership", tidak boleh SELF_ONLY), kalimat Music Usage Confirmation / Branded
  Content Policy, nama kreator. Info kreator (`creator_info/query`) dibaca lewat tombol "Load TikTok
  Settings" dan **selalu dibaca ulang** di `_check_publishable` (`_tiktok_errors`) sebelum Schedule/Publish;
  connector `_post_info()` mengirim pilihan user (tidak lagi memilih PUBLIC otomatis). Wizard
  **Schedule / Publish** (`publish_wizard.py`) punya bagian TikTok yang sama: info kreator dibaca otomatis
  saat akun dipilih (compute store di `account_ids`, beberapa akun → irisan opsi privasi), pilihan disalin
  ke setiap post (`TIKTOK_CHOICES`). Video dicek sebelum dikirim: FPS 23–60 dan durasi maks. kreator,
  dibaca dari box `moov` MP4 oleh `services/video.py` (`medsos.media._video_info()`, tanpa ffmpeg —
  ffmpeg/ffprobe tidak ada di server live). Rekaman layar sering ~4 FPS → `frame_rate_check_failed`.
  Post "Only me" tidak punya ID video publik → `external_id` kosong, insight tidak tersedia.
  Kode error TikTok diterjemahkan ke pesan jelas (`TIKTOK_ERROR_HINTS`), mis.
  `unaudited_client_can_only_post_to_private_accounts` = akun TikTok harus Private. Halaman
  `/medsos/privacy` dan `/medsos/data-deletion` sudah punya bagian TikTok (teks Facebook tidak diubah,
  demi review Meta). Review TikTok tahap 1 **diajukan 2026-11-07** (Production, status "In review"; jangan
  Recall). Setelah disetujui: ganti Client Key/Secret platform TikTok di live ke milik Production, connect ulang akun.
  **Review TikTok tahap 1 tanpa `video.list`** (keputusan user 2026-11-07): post sandbox selalu "Only me",
  jadi insight tidak bisa didemokan. Scope default platform = `user.info.basic,user.info.profile,
  user.info.stats,video.publish` (dan baris video.list di Privacy Policy dihapus). Tahap 2 (setelah lolos
  audit, post publik): tambah `video.list` di portal, scope platform, Privacy Policy, lalu demo insight.
- **Threads** (2026-11-07): "Continue with Threads" (`ThreadsOAuth` di `meta.py`): `threads.com/oauth/authorize`
  → `POST graph.threads.com/oauth/access_token` (token 1 jam + `user_id`) → `GET /access_token`
  `grant_type=th_exchange_token` (60 hari) → `/me`. Refresh `GET /refresh_access_token` `th_refresh_token`
  (token ≥24 jam, belum kedaluwarsa; cron 7 hari sebelum habis). Pakai **Threads App ID/secret** (App settings >
  Basic), bukan App ID Facebook. Domain resmi sekarang `threads.com` (`.net` masih jalan). Scope
  `threads_basic,threads_content_publish,threads_manage_insights,threads_read_replies`. Balasan dibaca lewat
  `{media}/conversation` (semua tingkat) → tab Public Response (`COMMENT_PLATFORMS` termasuk threads).
  Callback Meta untuk use case Threads: `/medsos/threads/uninstall` dan `/medsos/threads/deletion`
  (signed_request dicek dengan Threads App secret, akun dicocokkan via `external_id` = Threads user ID).
  Halaman privacy & data-deletion punya bagian Threads. Sebelum App Review, hanya **Threads Tester** yang bisa
  login. Disarankan **app Meta terpisah** untuk Threads agar review Facebook "Medsos Hub" tidak terganggu.
  Diuji dengan mock (login, akun, refresh, publish teks, balasan) + callback via HTTP; belum ke API asli.
  **Live (2026-11-07):** di-deploy oleh agent atas permintaan user (backup file lama di
  `/opt/odoo19/backup_medsos_<timestamp>/before_threads.tgz`), upgrade `erp` tanpa error, record platform
  Threads di live diperbarui (endpoint `graph.threads.com`, scope + `threads_read_replies`).
  Uji live: login berhasil setelah (1) App ID diganti ke **Threads App ID** (Meta App ID memberi error
  4476002 "No app ID was sent") dan (2) undangan Threads Tester diterima (error 1349245). Publish carousel
  pertama gagal "Invalid parameter" karena carousel dibuat sebelum item `FINISHED` → diperbaiki di
  `ThreadsConnector._create_container`; `_extract_error` kini ikut menampilkan `error_user_title/msg` Meta.
- Uji OAuth lokal: platform Facebook lokal memakai scope klasik (tanpa `oauth_config_id`), redirect
  `http://localhost:8069/medsos/oauth/facebook/callback` berjalan; App Secret harus diisi di platform lokal.
  Setelah ubah `meta.py`, restart service `odoo-server-19.0`.
- Status 2026-11-07: semua perubahan di atas **sudah di-upload ke live** oleh user (erp.selstudio.id).
  Deploy ke live selalu dilakukan user sendiri: agent cukup memberi daftar file, lalu user upgrade
  `--i18n-overwrite` + `docker restart odoo19`.

⚠️ Semua endpoint & nama metrik ditulis berdasarkan dokumentasi publik dan **belum diuji ke API
live** (belum ada token/app). Wajib diverifikasi saat integrasi nyata — Meta sering mengubah
versi & metrik. Versi API bisa diubah per platform tanpa ubah kode (field `api_version`).

---

## 7. Aturan Odoo Apps Store (checklist)

- Repo git (GitHub: beri akses user `online-odoo` jika private) → daftarkan URL
  `ssh://git@github.com/<user>/<repo>#19.0`. Modul harus berada **langsung di root repo**.
- Manifest: `license` (OPL-1), `price` + `currency` (EUR/USD), `images` (banner), `author`, `support`. **Jangan** isi key `icon` dengan path relatif (`static/description/icon.png` dibaca relatif ke addons-root, bukan modul, sehingga ikon jatuh ke placeholder base); cukup letakkan `static/description/icon.png`, Odoo menemukannya otomatis. Setelah mengganti ikon jalankan `ir.module.module.update_list()` (Apps → Update Apps List).
- `static/description/icon.png` (PNG asli), `index.html` (HTML tersanitasi, **tanpa JS**, gambar hanya png/gif/jpeg).
- Screenshot: tambahkan file `*_screenshot.png` (mis. `main_screenshot.png`) ke `images` — yang pertama berakhiran `_screenshot` jadi gambar besar. **Belum ada — perlu diambil dari UI.**
- Dependensi hanya modul standar Odoo / modul di Apps Store (✓ base, web, mail).
- Larangan: fitur tersembunyi, download/eksekusi kode eksternal, kumpulkan data tanpa persetujuan
  (aliran data sudah dijelaskan di index.html), wajib memberi support ke pembeli.
- Harga harus ≤ harga terendah di web lain. Revenue share 70% author.

---

## 8. Konvensi Odoo 19 yang dipakai

- Constraint SQL: `_xxx = models.Constraint('UNIQUE(...)', 'pesan')` (bukan `_sql_constraints`).
- Grup: `res.groups.privilege` + `privilege_id`; relasi user `user_ids` (grup) / `group_ids` (user).
- View: `<list>` (bukan `<tree>`), atribut `invisible="expr"`/`readonly="expr"` (bukan `attrs`),
  `<chatter/>`, kanban `<t t-name="card">`, `column_invisible` di list.
- Terjemahan di Python: `self.env._('Teks %s', arg)` / kwargs `%(name)s`.
- `_read_group(domain, groupby, aggregates)`; field rata-rata pakai `aggregator='avg'`.
- `ir.cron` tanpa `numbercall`/`doall`.

---

## 9. Status & Roadmap

**Selesai (v19.0.1.1.0):** master data lengkap, generator konten berbasis LLM (multi-provider, prompt per platform, banyak varian), wizard preview, lapisan konten generate → publikasi per akun,
penjadwalan + kalender, connector 7 platform, cron publish/insight/token, log API, analitik
(pivot/graph), security 2 level + multi-company, i18n Indonesia, aset Apps Store dasar, 9 unit test.
Sudah terinstall di DB `medsos`; 137 test lulus terakhir pada 2026-11-16.

**Ditambahkan 2026-10-28..30 (sudah di-commit, belum ada test otomatis):** thumbnail media (gambar + frame video dari browser) & dialog detail media;
hapus model Tag; hapus konten generate; kartu preview generate; top-up varian bila LLM kurang; retry 5xx;
Settings AI baru (status, link key, Test Connection, Load Models, bawaan wizard; kreativitas disembunyikan); model Gemini 3.x.
Terjemahan `.pot`/`id.po` sudah diselaraskan untuk semuanya (diekspor ulang 2026-11-11; msgid yang kosong di `id.po`
hanya nama teknis/merek seperti Facebook, TikTok, `account_id`).

**Ditambahkan 2026-11-09..11:** X "Continue with X" (PKCE) dan login X di live berhasil (publish menunggu kredit X);
link permalink Facebook relatif (`/reel/...`) diberi domain (`_fb_url`, juga di `action_open_external`);
pesan "sudah ada post aktif" di wizard publish diperjelas. Token Facebook bisa dicabut Facebook bila akun yang sama
login ulang dan hanya mencentang sebagian halaman — akun harus dihubungkan ulang dengan semua halaman dicentang.
User reviewer untuk App Review sudah ada di server live.

**Berikutnya (usulan prioritas):**
1. ~~OAuth "Connect Account"~~ — selesai untuk Facebook/Instagram, TikTok, Threads dan X (2026-11-08, PKCE).
   X: `XOAuth` di `services/x.py` (authorize `x.com/i/oauth2/authorize` + S256, token `api.x.com/2/oauth2/token`
   dengan Basic auth bila ada Client Secret), verifier disimpan di `medsos.connect.wizard.oauth_code_verifier`
   (grup manager, dihapus setelah dipakai). Token akses 2 jam, `XConnector.token` refresh otomatis (refresh token
   berganti tiap refresh). API X berbayar per request (kredit prabayar); post berisi URL jauh lebih mahal.
   Diuji dengan mock; belum ke API asli.
2. **Uji API live** per platform: Facebook, TikTok dan Threads sudah (Threads 2026-11-08: login, publish teks/carousel,
   insight, balasan; App Review Threads disiapkan user); Instagram menunggu App Review Meta; X belum.
3. ~~AI caption generator~~ — selesai (v19.0.1.1.0). Lanjutan: uji ke API live, retry otomatis jika caption melebihi batas, antrian async untuk generate banyak platform.
4. Upload video ke X (chunked INIT/APPEND/FINALIZE) & Facebook Reels API.
5. ~~Dashboard OWL~~ — selesai 2026-11-07 (menu Medsos › Dashboard, item pertama sehingga app terbuka di dasbor).
   Filter: preset 7/30/90 hari/1 tahun, rentang tanggal (flatpickr), platform, akun. Isi: 6 kartu KPI (posts,
   reach, impressions/views, engagement, ER tertimbang = Σengagement/Σreach, followers) + perubahan vs periode
   sebelumnya; tren (hari ≤62 hari, minggu ≤190, bulan), donut per platform (warna `brand_color`), heatmap waktu
   terbaik (hari × jam zona waktu user, rata-rata engagement per post), kategori teratas, donut sentimen komentar,
   5 post teratas, antrian publikasi. Metrik = nilai terakhir post yang `published_date`-nya di periode; semua
   search memakai hak user (rule multi-company berlaku), `_check_access()` wajib grup Medsos User. Maks. 3 tahun.
6. ~~Komentar/inbox~~ — selesai (`medsos.comment`).
7. Validasi media sebelum publish: JPEG IG dan FPS/durasi TikTok sudah; ukuran & rasio per platform belum.
8. Info modul (manifest, index.html, ikon, banner) sudah diperbarui 2026-11-16 untuk 7 platform; 6 screenshot (`*_screenshot.png`, diambil dari DB demo `medsos_demo` berisi data contoh 'Kopi Senja', bukan data asli) sudah dipasang di `images` + index.html. Dokumentasi Apps Store `medsos/doc/index.rst` sudah ada (2026-11-17; tervalidasi docutils tanpa warning). Sisa: push ke GitHub branch `19.0` & submit. DB `medsos_demo` boleh dihapus kapan saja (login admin/admin, hanya data contoh).
9. Settings: bagian AI sudah ada; tambahkan `medsos.public_base_url` & `medsos.insight_days` ke halaman yang sama.
10. ~~Unit test untuk fitur baru~~ — selesai 2026-11-11 (`tests/test_features.py`, total 40 test lulus). Belum ada test untuk connector TikTok/Threads/dashboard/komentar.
11. Validasi server untuk `medsos.media` (hanya gambar/video; saat ini hanya filter picker di UI) dan thumbnail untuk media yang hanya punya `external_url`.
12. Pilihan media per varian / beri LLM info jumlah & tipe media (agar caption cocok untuk carousel); selaraskan ulang `.pot`/`id.po` (lihat daftar di atas).

---

## 10. Catatan Kerja dengan AI Agent

- Tabel `medsos_content_template` (model template lama) serta `medsos_tag` dan tabel relasinya tertinggal sebagai tabel yatim di DB lokal `medsos`; tidak dipakai.
- Jebakan Odoo 19 yang sudah kena (penting untuk perubahan UI/model berikutnya):
  - Field **`readonly` di view tidak ikut dikirim saat simpan** (`_getChanges`) kecuali diberi `force_save="1"`. Berlaku juga untuk kolom di list x2many (mis. thumbnail `avatar_128`).
  - Field stored **computed** ikut dihitung ulang saat *onchange* dan menimpa nilai yang diisi klien → compute `avatar_128` sengaja tidak mengubah nilai video.
  - Kolom stored computed baru **tidak otomatis terisi untuk record lama** saat upgrade (isi manual lewat shell: `env.add_to_compute(...)` + `_recompute_field`).
  - Nilai param `config_parameter` dimuat oleh `default_get` (bukan `get_values`). Tombol `type="object"` di Settings jalan pada record transient (nilai form belum tersimpan kecuali memanggil `set_values()`).
  - List x2many dengan `editable=` tidak membuka dialog saat klik; hapus `editable` agar klik baris membuka form dialog.
  - Ukuran dialog wizard diatur lewat `context={'dialog_size': 'extra-large'}` pada action.
  - Perubahan Python/manifest/aset JS/SCSS butuh `-u medsos` **dan restart service**; perubahan view saja cukup `-u medsos`.
    Mengubah file aset saja (template OWL `.xml`, `.js`, `.scss`) tetap butuh **restart service**: versi bundle
    disimpan di cache proses, jadi refresh browser masih memuat bundle lama (hash `/web/assets/<hash>/` tidak berubah).
- Tes UI di browser belum bisa dilakukan dari sesi agent (tool Chrome butuh sesi baru setelah ekstensi dipasang); verifikasi UI dilakukan user dan lewat shell.
- Terjemahan lama di DB tidak ditimpa oleh `-u` biasa; setelah mengubah `id.po` jalankan sekali `-u medsos --i18n-overwrite`.
- Menu root Medsos memakai `sequence="1"` (tampil paling awal, sebelum Discuss = 5).
- Jika mengganti teks UI membuat `msgid` dobel di `.po/.pot`, gabungkan entrinya (polib, `wrapwidth=0`) agar tidak ada duplicate msgid.
- Setiap tambah teks UI → export `.pot` → tambah terjemahan di `id.po` (script generator pernah
  dibuat di scratchpad; cukup edit `id.po` manual untuk perubahan kecil).
- Jangan simpan token/secret di kode atau data XML; hanya di record (field ber-`groups`).
- Exception connector: lempar `MedsosApiError` (gagal) atau `MedsosPublishPending` (lanjut nanti);
  `medsos.post._publish()` yang mengubah state & menulis log — jangan raise `UserError` di sana
  (akan rollback state `failed` & log).
- Cron melakukan `env.cr.commit()` per record agar satu error tidak membatalkan batch.
