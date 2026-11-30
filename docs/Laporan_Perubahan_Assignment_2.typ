#set document(title: "Laporan Perubahan Assignment 2", author: "Group 22")
#set page(paper: "a4", margin: (x: 17mm, top: 15mm, bottom: 18mm), footer: context align(right)[#text(size: 8pt, fill: luma(100))[Group 22 | Assignment 2 | #counter(page).display("1")]])
#set text(font: "Arial", size: 9.4pt, fill: rgb("202B36"), lang: "id")
#set par(leading: 0.58em, spacing: 0.65em, justify: true)
#show heading.where(level: 1): set text(size: 16pt, weight: "bold", fill: rgb("17324D"))
#show heading.where(level: 2): set text(size: 11pt, weight: "bold", fill: rgb("246B91"))
#show heading.where(level: 1): set block(above: 0pt, below: 7pt)
#show heading.where(level: 2): set block(above: 7pt, below: 3pt)
#set list(spacing: 2pt, indent: 13pt)
#set table(stroke: 0.4pt + rgb("D5DEE5"), inset: 4pt, align: top)

#text(size: 23pt, weight: "bold", fill: rgb("17324D"))[Laporan Perubahan Assignment 2]
#linebreak()
#v(3pt)
#text(size: 13pt, weight: "bold", fill: rgb("246B91"))[Key Management dan Persetujuan Pembukaan Rekening]
#linebreak()
#v(2pt)
#text(size: 9pt, fill: rgb("536575"))[Ruang Digital Banking | Group 22 | 17 November 2026]
#linebreak()
#v(8pt)

= 1. Tujuan laporan

Laporan ini menjelaskan penambahan dan pergantian kode untuk Assignment 2 pada aplikasi Ruang Digital Banking. Perubahan menggunakan konteks pembukaan rekening baru: setiap pendaftar baru menunggu pemeriksaan admin bank sebelum menjadi nasabah aktif. Paket kunci aplikasi dikirim melalui email secara manual. Akun lama tetap diperlakukan sebagai akun aktif dan mekanisme enkripsi dokumen milik nasabah tetap dipertahankan.

Hasil akhirnya terdiri dari tiga bagian utama: status aplikasi pendaftaran, halaman admin untuk pemeriksaan dan keputusan, serta pengelolaan kunci sementara untuk membuka salinan dokumen pada masa review.

= 2. Ringkasan perubahan file

#table(
  columns: (34%, 66%),
  [*File*], [*Perubahan dan tujuan*],
  [`BE/App.py`], [Mengubah registrasi menjadi aplikasi pending, menambahkan autentikasi berbasis role, endpoint status dan paket kunci, endpoint admin, pembukaan dokumen review, serta keputusan approve/reject.],
  [`BE/DB.py`], [Menambahkan role pengguna, kunci reviewer, aplikasi rekening, salinan dokumen review sementara, dan audit log melalui schema serta migrasi idempotent.],
  [`BE/key_management.py`], [Modul baru untuk DEK AES-256-GCM, RSA-OAEP-SHA256, paket kunci berformat JSON, dan private key admin yang dienkripsi saat disimpan.],
  [`BE/provision_admin.py`], [Script baru untuk membuat akun admin dan pasangan kunci RSA reviewer secara terkontrol.],
  [`FE/templates/index.html`], [Menambahkan tampilan status aplikasi, instruksi mengunduh paket, dan tautan draft email ke bank.],
  [`FE/templates/admin.html`], [Halaman baru admin untuk melihat antrean aplikasi, mengimpor paket, membuka dokumen review, dan mengambil keputusan.],
  [`FE/static/js/app.js`], [Mengatur tampilan pending/rejected/approved, menyembunyikan nomor rekening sebelum approval, dan mengarahkan admin ke halaman admin.],
  [`FE/static/js/admin.js`], [JavaScript baru untuk antrean aplikasi, detail pemohon, impor paket, tampilan dokumen, approve, dan reject.],
  [`FE/static/css/admin.css`], [Gaya visual halaman admin dan status proses review.],
  [`.env.example`], [Menambahkan konfigurasi BANK_REVIEW_KEY_ENCRYPTION_KEY, identitas admin, dan email review bank.],
  [`README.md`, `docs/CRYPTO_DESIGN.md`, `docs/DATA_CLASSIFICATION.md`, `report/main.typ`], [Memperbarui dokumentasi alur, klasifikasi data, key management, batasan prototipe, dan cara menjalankan aplikasi.],
)

= 3. Perubahan backend

== 3.1 Registrasi dan status aplikasi

Endpoint `POST /api/register` sekarang membuat user dengan role `customer`, menyimpan aplikasi pada status `pending_key_delivery`, dan tidak mengembalikan nomor rekening. Nomor rekening tetap dicadangkan secara internal karena kolom lama pada tabel `users` bersifat `NOT NULL`, tetapi baru dikirim ke frontend setelah status berubah menjadi `approved`.

File yang mengerjakan bagian ini adalah `BE/App.py`. Konfigurasi `BANK_REVIEW_EMAIL` dan keberadaan admin reviewer juga diperiksa sebelum pendaftaran baru diterima. Dengan demikian, aplikasi tidak membuat pendaftaran yang tidak dapat diproses oleh admin.

== 3.2 Role dan pembatasan akses

Fungsi `require_auth`, `require_role`, dan `require_active_customer` di `BE/App.py` memisahkan tiga jenis akses:

- pengguna yang belum login tidak dapat mengakses endpoint privat;
- role `admin` hanya dapat memakai endpoint review;
- role `customer` yang masih pending atau rejected tidak dapat memakai dashboard dan endpoint dokumen nasabah;
- customer lama tanpa record aplikasi tetap dianggap aktif untuk kompatibilitas migrasi.

Login dan `/api/session` mengembalikan role serta status aplikasi sehingga frontend dapat memilih halaman yang sesuai.

== 3.3 Endpoint key management dan review

#table(
  columns: (39%, 61%),
  [*Endpoint*], [*Fungsi*],
  [`GET /api/me/application`], [Menampilkan status aplikasi, alasan penolakan, email tujuan, dan nomor rekening hanya jika approved.],
  [`GET /api/me/application/key-package`], [Mengunduh JSON paket kunci yang berisi wrapped DEK dan metadata aman.],
  [`GET /api/admin/applications`], [Menampilkan antrean aplikasi pending kepada admin.],
  [`GET /api/admin/applications/<id>`], [Menampilkan detail pemohon dan daftar dokumen review.],
  [`POST .../key-package/import`], [Membaca paket dari email, memeriksa application ID, key ID, fingerprint, dan wrapped DEK.],
  [`GET .../documents/<kind>`], [Membuka satu salinan dokumen sementara setelah paket valid diimpor.],
  [`POST .../decision`], [Menyetujui atau menolak aplikasi; penolakan wajib memiliki alasan.],
)

== 3.4 Keputusan dan pembersihan data sementara

Pada saat approve, status aplikasi menjadi `approved` dan nomor rekening dapat ditampilkan. Pada saat reject, status menjadi `rejected` dan alasan disimpan untuk pemohon. Kedua keputusan menghapus record salinan dokumen review, mengosongkan wrapped DEK, dan menghapus file sementara dari storage. File asli yang dilindungi oleh `Hooks.py` tidak diubah.

= 4. Mekanisme kriptografi

Modul `BE/key_management.py` memisahkan kunci untuk proses review dari enkripsi customer yang sudah ada.

1. Sistem membuat DEK acak 256-bit untuk setiap aplikasi.
2. Setiap KTP, dokumen pendukung, dan video selfie dibuatkan salinan sementara yang dienkripsi dengan AES-256-GCM, nonce baru, dan AAD yang mengikat application ID, user ID, jenis dokumen, serta versi format.
3. DEK dibungkus dengan public key RSA admin menggunakan RSA-OAEP-SHA256.
4. Applicant hanya mengunduh paket JSON yang berisi wrapped DEK, key ID, application ID, algoritma, dan fingerprint. DEK plaintext tidak dikirim.
5. Private key admin disimpan dalam bentuk AES-GCM terenkripsi dengan `BANK_REVIEW_KEY_ENCRYPTION_KEY`, yang harus berbeda dari `MASTER_KEY` dan `LOOKUP_KEY`.
6. Backend admin membuka private key, unwrap DEK, mendekripsi dokumen di memori, lalu mengirim hasil review hanya ke admin yang berwenang.

Paket kunci dikirim melalui email manual. Tombol frontend hanya membuat draft email dan menyediakan unduhan attachment; aplikasi tidak mengirim email otomatis melalui SMTP.

= 5. Alur lengkap pengguna dan admin

#enum(
  [Pendaftar mengisi form dan mengunggah KTP, dokumen pendukung, serta video selfie.],
  [Server menyimpan file customer dalam bentuk terenkripsi dan membuat salinan review sementara.],
  [Pendaftar melihat status `Menunggu paket email`, mengunduh `key-package.json`, lalu melampirkannya ke email bank.],
  [Admin login ke `/admin`, memilih aplikasi, dan mengimpor paket yang diterima.],
  [Server memvalidasi kecocokan paket. Jika valid, status berubah menjadi `pending_review`.],
  [Admin membuka dokumen yang diperlukan, kemudian memilih approve atau reject.],
  [Server membersihkan salinan review dan wrapped DEK. Akun approved masuk dashboard; akun rejected tetap tidak aktif.],
)

= 6. Perubahan frontend

Frontend customer pada `FE/static/js/app.js` memulihkan sesi melalui `/api/session`. Jika role admin, browser diarahkan ke `/admin`. Jika customer belum approved, dashboard disembunyikan dan panel status aplikasi ditampilkan. Panel tersebut memberikan informasi status, alasan penolakan jika ada, tombol unduh paket, dan tombol penyusunan email.

Halaman `FE/templates/admin.html` dibuat terpisah dari dashboard customer. `FE/static/js/admin.js` memuat antrean, detail pemohon, tombol impor paket, tombol membuka dokumen, dan tombol keputusan. Admin tidak menerima private key melalui browser; browser hanya meminta endpoint backend yang sudah diberi pembatasan role.

= 7. Setup dan file konfigurasi

Sebelum menjalankan aplikasi baru, admin reviewer perlu dibuat satu kali:

```text
python BE/provision_admin.py
python BE/App.py
```

Variabel penting dalam `.env.example` adalah `MASTER_KEY`, `LOOKUP_KEY`, `BANK_REVIEW_KEY_ENCRYPTION_KEY`, `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `ADMIN_NAME`, `BANK_REVIEW_EMAIL`, `DB_PATH`, dan `STORAGE_DIR`. Tiga kunci utama harus berbeda. `BANK_REVIEW_KEY_ENCRYPTION_KEY` harus berupa 64 karakter heksadesimal.

= 8. Verifikasi yang dilakukan

Pemeriksaan sintaks Python berhasil untuk `BE/App.py`, `BE/DB.py`, `BE/key_management.py`, dan `BE/provision_admin.py`. Pemeriksaan sintaks JavaScript berhasil untuk `FE/static/js/app.js` dan `FE/static/js/admin.js`. Dua PDF dokumentasi juga berhasil dikompilasi.

Test suite otomatis belum dijalankan. Test lama masih mengharapkan perilaku pendaftaran sebelumnya, yaitu akun langsung aktif dan nomor rekening langsung dikembalikan, sehingga perlu diperbarui agar mengikuti status aplikasi baru sebelum dipakai sebagai regression test Assignment 2.

#pagebreak()

= 9. Kesimpulan

Perubahan yang dikerjakan menambahkan alur key management yang dapat ditunjukkan saat demo: pendaftaran baru menunggu admin, paket kunci simetris dikirim melalui email dalam keadaan terbungkus RSA, admin mengimpor paket dan memeriksa dokumen, lalu sistem membersihkan material review setelah keputusan. Enkripsi customer lama tetap digunakan sehingga perubahan tidak mengganti desain utama proyek.

= 10. Lokasi kode inti untuk demonstrasi

#table(
  columns: (38%, 62%),
  [*Lokasi*], [*Bagian yang dapat ditunjukkan saat presentasi*],
  [`BE/App.py` - registrasi], [Pembuatan user customer, aplikasi pending, salinan review, dan wrapped DEK.],
  [`BE/App.py` - admin endpoints], [Validasi paket email, pembukaan dokumen, audit, approve, dan reject.],
  [`BE/key_management.py`], [AES-GCM, RSA-OAEP, fingerprint paket, dan private key terenkripsi.],
  [`BE/DB.py`], [Tabel `account_applications`, `admin_keys`, `application_review_documents`, dan `application_audit`.],
  [`FE/static/js/app.js`], [Perubahan tampilan berdasarkan status pending, approved, dan rejected.],
  [`FE/static/js/admin.js`], [Interaksi halaman admin untuk impor paket dan keputusan.],
)

= 11. Checklist demo

#enum(
  [Jalankan provisioning admin dengan environment variable yang berbeda untuk tiga kunci.],
  [Daftarkan user baru dan pastikan nomor rekening belum ditampilkan.],
  [Unduh paket JSON dan buat draft email melalui tombol halaman applicant.],
  [Login sebagai admin, impor paket, lalu buka salah satu dokumen review.],
  [Tunjukkan bahwa approve membuka dashboard dan nomor rekening.],
  [Ulangi dengan reject dan tunjukkan alasan penolakan serta pembersihan dokumen review.],
  [Login dengan akun lama untuk memastikan alur customer lama tetap berjalan.],
)
