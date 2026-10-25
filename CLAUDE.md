# Instruksi untuk AI Agent

Baca **[context.md](context.md)** terlebih dahulu sebelum mengerjakan apa pun di repo ini.
File itu berisi ringkasan lengkap project modul Odoo 19 `medsos`: struktur, model, alur,
connector API, aturan Odoo Apps Store, perintah install/test, dan roadmap.

Aturan singkat:
- Odoo **19** (lihat bagian "Konvensi Odoo 19" di context.md).
- Kode & label UI dalam **bahasa Inggris**; terjemahan Indonesia di `medsos/i18n/id.po`.
- DB tes lokal: **`medsos`** (jangan pakai DB lain tanpa izin user).
- Setelah menambah/mengubah teks UI, export ulang `.pot` dan perbarui `id.po`.
- Perbarui `context.md` setiap ada perubahan struktur/fitur yang signifikan.
