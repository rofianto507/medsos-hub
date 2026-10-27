# Medsos — Project Context

> Ringkasan project untuk melanjutkan pengembangan (manusia maupun AI agent).
> Terakhir diperbarui: **2026-10-25** — versi modul **19.0.1.0.0** (versi awal / fondasi).

---

## 1. Identitas

| Properti | Nilai |
|---|---|
| Nama teknis | `medsos` |
| Nama tampilan | Medsos - Social Media Content Hub |
| Odoo | **19.0** (Community/Enterprise) |
| Author / Maintainer | Sel Studio — https://selstudio.id — support@selstudio.id |
| Lisensi | **OPL-1** (berbayar, `price: 99.0`, `currency: USD` — harga sementara) |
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
    ├── __init__.py                ← import services, models, wizard
    ├── services/                  ← lapisan API (tanpa ORM model)
    │   ├── __init__.py            ← registry CONNECTORS + get_connector(account)
    │   ├── base.py                ← BaseConnector, MedsosApiError, MedsosPublishPending
    │   ├── meta.py                ← FacebookConnector, InstagramConnector, ThreadsConnector
    │   ├── x.py                   ← XConnector (API v2)
    │   └── tiktok.py              ← TikTokConnector (Content Posting API v2)
    ├── models/
    │   ├── medsos_platform.py     ← medsos.platform
    │   ├── medsos_master.py       ← medsos.content.category, medsos.tag, medsos.hashtag
    │   ├── medsos_account.py      ← medsos.account
    │   ├── medsos_template.py     ← medsos.content.template (+ logika render caption)
    │   ├── medsos_content.py      ← medsos.content, medsos.media
    │   ├── medsos_post.py         ← medsos.post, medsos.post.log (+ POST_TYPES, cron)
    │   └── medsos_insight.py      ← medsos.post.insight
    ├── wizard/
    │   ├── generate_wizard.py     ← medsos.generate.wizard (+ .line)
    │   └── generate_wizard_views.xml
    ├── views/                     ← platform, account, master, template, content, post, insight, menu
    ├── data/                      ← sequence, config_parameter, platform_data, template_data, ir_cron
    ├── security/                  ← security.xml (privilege + 2 grup + rule multi-company), ir.model.access.csv
    ├── i18n/                      ← medsos.pot, id.po
    ├── tests/test_generator.py    ← 5 unit test (post_install)
    └── static/description/        ← icon.png (256²), banner.png (560×280), index.html
```

---

## 4. Model & Data

| Model | Fungsi | Field kunci |
|---|---|---|
| `medsos.platform` | Master platform (5 record default, `noupdate`) | `code` (facebook/instagram/threads/x/tiktok, unik), `provider`, `api_base_url`, `api_version`, `app_id`/`app_secret` (grup manager), batas: `max_caption_length`, `max_hashtags`, `max_media_count`, `max_video_duration`, `support_*` |
| `medsos.account` | Akun bisnis per platform (mail.thread) | `platform_id`, `external_id` (Page ID / IG Business ID / Threads ID / X ID / TikTok open_id), `access_token`/`refresh_token` (grup manager), `token_expiry`, `token_status` (compute), `state` (draft/connected/error/disabled), `followers_count`, statistik agregat |
| `medsos.content.category` | Kategori konten (menu Configuration › Categories) | `name` unik |
| `medsos.tag` | Label konten | `name` unik |
| `medsos.hashtag` | Pustaka hashtag (disimpan tanpa `#`) | `platform_ids` (kosong = semua platform) |
| `medsos.content.template` | Template caption per platform | `caption_template` dengan placeholder `{title} {summary} {body} {cta} {link} {hashtags} {account} {username} {category} {date}`, `is_default`, `post_type`, `max_length`, `max_hashtags`, `summary_max_length`, `include_link`, `tone` (untuk AI nanti) |
| `medsos.content` | Konten sumber (mail.thread), sequence `CNT/YYYY/00001` | `summary`, `body` (Html), `media_ids`, `hashtag_ids`, `target_account_ids`, `state` (draft/ready/done/cancel), total analitik (stored compute) |
| `medsos.media` | Media konten | `media_type` image/video, `file` (attachment) atau `external_url`; `_get_public_url()` → URL `/web/content/<id>?access_token=…` |
| `medsos.post` | Postingan per akun (mail.thread) | `caption`, `post_type` (feed/carousel/reel/story/video/text), `media_ids`, `scheduled_date`, `state` (draft/scheduled/publishing/published/failed/cancelled), `external_id`, `external_url`, `external_container_id`, metrik terakhir (stored compute dari insight) |
| `medsos.post.log` | Log setiap panggilan API | `action`, `status`, `message`, `response` (JSON) |
| `medsos.post.insight` | Snapshot metrik per waktu | impressions, reach, views, likes, comments, shares, saves, clicks, followers_count → `engagement`, `engagement_rate` |

**Rumus:** `engagement = likes + comments + shares + saves`;
`engagement_rate = engagement / (reach || impressions || views || followers) × 100`.
Metrik di `medsos.post` = snapshot insight **terbaru**; konten & akun mengagregasi postingan `published`.

**System parameter:** `medsos.public_base_url` (URL publik HTTPS untuk media; kosong = `web.base.url`),
`medsos.insight_days` (default 30 — insight hanya diambil untuk postingan N hari terakhir).

**Cron:** publish terjadwal (5 menit), ambil insight (6 jam), refresh token (harian, token < 7 hari kedaluwarsa).

**Security:** privilege "Medsos" (Odoo 19 `res.groups.privilege`) → `group_medsos_user`
(konten, post, analitik) & `group_medsos_manager` (platform, akun, token, template; admin otomatis).
Rule multi-company di account, content, post, insight.

---

## 5. Alur Utama

1. **Manager** isi App ID/Secret di Platform → buat Akun → tempel access token → **Test Connection**
   (`fetch_profile` → state `connected`, isi username/followers/avatar).
2. **User** buat Konten (judul, ringkasan/hook, isi, media, hashtag, link, CTA, akun tujuan).
3. Klik **Generate Posts** → wizard: pilih akun + jadwal mulai + interval + "Schedule Immediately"
   → **Generate Preview** (1 baris per akun, caption hasil `template.render()`, media difilter
   sesuai kemampuan platform, `post_type` otomatis, warning) → edit → **Create Posts**.
4. Post `scheduled` dipublish cron saat `scheduled_date` lewat, atau manual **Publish Now**.
   Validasi `_check_publishable()` (akun connected, limit karakter, media wajib, video, carousel).
5. Publikasi asinkron (container IG/Threads, publish_id TikTok): connector raise
   `MedsosPublishPending` → state `publishing` + `external_container_id` → cron melanjutkan.
6. Cron insight membuat `medsos.post.insight` → metrik post, konten, akun ter-update otomatis.

**Algoritma render caption** (`medsos_template.py`): isi placeholder → rapikan baris kosong →
jika melebihi limit: (1) buang hashtag dari belakang, (2) persingkat body/summary di batas kata
dengan `…`, (3) potong paksa sebagai jalan terakhir. Hashtag dibatasi `max_hashtags` template/platform.

---

## 6. Connector API (`medsos/services/`)

Interface: `fetch_profile()`, `refresh_token()`, `publish(post)` → `{external_id, external_url, raw}`,
`fetch_insights(post)` → dict metrik + `raw`. Token dibaca via `sudo()`.

| Platform | Endpoint & catatan |
|---|---|
| Facebook | Graph `v23.0`. Text/link `/{page}/feed`, 1 foto `/{page}/photos`, multi foto (upload `published=false` → `attached_media`), video `graph-video…/{page}/videos`. Insight: reactions/comments/shares + `/insights` (`post_impressions`, `post_impressions_unique`, `post_clicks`) dengan fallback. Token: Page token; refresh = `fb_exchange_token`. |
| Instagram | Graph `v23.0`. Container `/{ig}/media` (image_url / REELS video_url / STORIES / CAROUSEL children) → cek `status_code` → `/{ig}/media_publish`. Insight: `reach,saved,shares,views,total_interactions` (fallback). `impressions` IG sudah diganti `views`. Gambar harus JPEG & URL publik. |
| Threads | `graph.threads.net/v1.0`. Container `/{user}/threads` (TEXT/IMAGE/VIDEO/CAROUSEL) → `/threads_publish`. Insight: `views,likes,replies,reposts,quotes,shares`. Refresh: `refresh_access_token?grant_type=th_refresh_token`. |
| X | `api.x.com/2`, OAuth2 user token. Upload gambar `POST /2/media/upload` (multipart) → `POST /2/tweets`. **Video belum didukung** (perlu chunked upload). Insight: `public_metrics` (+`non_public_metrics` bila tersedia). Refresh: `/2/oauth2/token`. |
| TikTok | `open.tiktokapis.com/v2`. `creator_info/query` (privacy) → `post/publish/video/init` atau `content/init` (PHOTO) dengan `PULL_FROM_URL` → `status/fetch`. Insight: `video/query` (view, like, comment, share). Domain URL media wajib diverifikasi; app belum audit hanya bisa `SELF_ONLY`. |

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

**Selesai (v19.0.1.0.0):** master data lengkap, generator caption berbasis template, wizard preview,
penjadwalan + kalender, connector 5 platform, cron publish/insight/token, log API, analitik
(pivot/graph), security 2 level + multi-company, i18n Indonesia, aset Apps Store dasar, 5 unit test.
Sudah terinstall & lulus test di DB `medsos`.

**Berikutnya (usulan prioritas):**
1. **OAuth "Connect Account"** — controller `/medsos/oauth/<platform>/start|callback` agar user tidak
   menempel token manual (Meta, X PKCE, TikTok). Untuk Meta: ambil daftar Page + IG Business otomatis.
2. **Uji API live** per platform dengan developer app sandbox; perbaiki mapping metrik.
3. **AI caption generator** (field `tone` sudah ada) — provider configurable (Claude/Gemini/OpenAI)
   lewat `res.config.settings`; acuan modul lama `content_generator`. Wajib disclosure di index.html.
4. Upload video ke X (chunked INIT/APPEND/FINALIZE) & Facebook Reels API.
5. Dashboard OWL (KPI: reach, ER, best time to post, top content per kategori).
6. Komentar/inbox: tarik komentar & balas dari Odoo.
7. Validasi media (ukuran, rasio, durasi, format JPEG IG) sebelum publish.
8. Screenshot Apps Store + `doc/index.rst`, lalu push ke GitHub branch `19.0` & submit.
9. Settings page (`res.config.settings`) untuk `medsos.public_base_url` & `medsos.insight_days`.

---

## 10. Catatan Kerja dengan AI Agent

- Menu root Medsos memakai `sequence="1"` (tampil paling awal, sebelum Discuss = 5).
- Jika mengganti teks UI membuat `msgid` dobel di `.po/.pot`, gabungkan entrinya (polib, `wrapwidth=0`) agar tidak ada duplicate msgid.
- Setiap tambah teks UI → export `.pot` → tambah terjemahan di `id.po` (script generator pernah
  dibuat di scratchpad; cukup edit `id.po` manual untuk perubahan kecil).
- Jangan simpan token/secret di kode atau data XML; hanya di record (field ber-`groups`).
- Exception connector: lempar `MedsosApiError` (gagal) atau `MedsosPublishPending` (lanjut nanti);
  `medsos.post._publish()` yang mengubah state & menulis log — jangan raise `UserError` di sana
  (akan rollback state `failed` & log).
- Cron melakukan `env.cr.commit()` per record agar satu error tidak membatalkan batch.
