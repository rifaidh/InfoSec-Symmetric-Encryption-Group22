#set document(title: "Pedoman Assignment 2 | Account Application Review", author: "Group 22")
#set page(paper: "a4", margin: (x: 17mm, top: 15mm, bottom: 18mm), footer: context align(right)[#text(size: 8pt, fill: luma(100))[Group 22 | Assignment 2 | #counter(page).display("1")]])
#set text(font: "Arial", size: 9pt, fill: rgb("202B36"), lang: "id")
#set par(leading: 0.55em, spacing: 0.55em, justify: true)
#show heading.where(level: 1): set text(size: 16pt, weight: "bold", fill: rgb("17324D"))
#show heading.where(level: 2): set text(size: 11pt, weight: "bold", fill: rgb("246B91"))
#show heading.where(level: 1): set block(above: 0pt, below: 7pt)
#show heading.where(level: 2): set block(above: 7pt, below: 3pt)
#set list(spacing: 2pt, indent: 13pt)
#set table(stroke: 0.4pt + rgb("D5DEE5"), inset: 4pt, align: top)
#let c(s) = text(size: 7.5pt)[#s]

#text(size: 24pt, weight: "bold", fill: rgb("17324D"))[Pedoman Assignment 2\ Key Management]
#linebreak()
#v(4pt)
#text(size: 11pt, fill: rgb("536575"))[Aplikasi rekening menunggu review admin | Alur, perubahan repo, pembagian kerja, dan prompt]
#linebreak()
#v(7pt)

= Tujuan dan konteks yang disepakati
Proyek utama adalah web mobile banking Ruang berbasis Flask dan SQLite. Saat ini calon nasabah mengisi formulir tiga langkah, mengunggah KTP, dokumen pendukung, dan video selfie, lalu langsung memperoleh nomor rekening. Backend sudah mengenkripsi profil dan file menggunakan Hooks/ciphers, dan endpoint dokumen membatasi akses ke pemilik sesi. Belum ada admin, status aplikasi rekening, atau proses keputusan bank.

Tugas Assignment 2 diubah konteksnya menjadi proses pembukaan rekening: setiap pendaftaran baru menunggu admin bank memeriksa dokumen lalu approve/reject. Ini menggantikan usulan lama admin meminta akses ke nasabah yang rekeningnya sudah aktif. Rekening lama harus tetap berfungsi.

== Rancangan key management singkat
Backend tetap menyimpan salinan dokumen nasabah memakai enkripsi existing agar nasabah yang disetujui tetap dapat mengambil dokumennya sendiri. Untuk admin dibuat salinan review sementara: satu DEK acak 256-bit per aplikasi mengenkripsi salinan berkas dengan AES-256-GCM. Nonce unik per berkas; AAD mengikat ID aplikasi, nasabah, jenis dokumen, dan versi.

DEK dibungkus memakai public key RSA admin (OAEP-SHA256). Database hanya menyimpan wrapped DEK. Nasabah mengunduh paket yang berisi wrapped DEK dan ID aman lalu mengirimnya manual kepada admin lewat email. Admin mengimpor paket di halaman admin; backend memvalidasi pasangan aplikasi/key ID/fingerprint, membuka DEK dalam memori, lalu mengirim dokumen hasil dekripsi ke admin terotorisasi. Setelah keputusan, salinan review dan wrapped DEK dihapus. Private key admin terenkripsi dengan secret server terpisah. Karena backend dapat membuka private key, prototype bukan E2EE.

#pagebreak()
= 1. Alur lengkap
#table(columns: (28mm, 104mm, 43mm),
 [*Tahap*], [*Tindakan*], [*Status/hasil*],
 [Provision admin], [Tim membuat akun admin dan RSA key pair lewat proses tepercaya. Public key dan key ID aktif disimpan; private key disimpan terenkripsi.], [Admin siap; tidak ada self-register admin.],
 [Daftar], [Pemohon mengisi form lama dan upload tiga dokumen. Backend menyimpan data customer seperti sekarang, membuat aplikasi pending, mengenkripsi salinan review dengan DEK baru, dan membungkus DEK ke RSA public key admin.], [pending_key_delivery; nomor rekening belum ditampilkan.],
 [Kirim paket], [Pemohon unduh key-package JSON dan mengirimkannya manual ke admin lewat kanal luar. Paket hanya berisi wrapped DEK dan metadata minimum.], [Admin belum bisa membaca dokumen.],
 [Import/review], [Admin login ke halaman admin, import paket, backend cocokkan application ID, key ID, fingerprint. Sesudah cocok, admin membuka dokumen review satu per satu.], [pending_review; setiap akses diaudit.],
 [Keputusan], [Admin approve atau reject; reject wajib alasan yang dapat dibaca pemohon.], [approved: akun aktif; rejected: akses akun tetap tertutup.],
 [Cleanup], [Hapus temporary review files dan wrapped DEK. Pertahankan original encrypted docs untuk approved customer.], [Keputusan tersimpan; akses review ditutup.]
)

== Status aplikasi
#table(columns: (42mm, 100mm, 33mm),
 [*Status*], [*Arti*], [*Transisi*],
 [pending_key_delivery], [Pendaftaran tersimpan; paket siap diunduh pemohon; admin belum dapat membuka file.], [pending_review],
 [pending_review], [Paket valid diimpor; admin dapat review.], [approved / rejected],
 [approved], [Akun aktif dan nomor rekening terlihat oleh nasabah.], [Selesai],
 [rejected], [Akun tidak aktif; pemohon hanya melihat status dan alasan.], [Selesai]
)

== Batas perubahan
Nomor rekening saat ini wajib di database. Untuk menghindari rebuild tabel, boleh dibuat internal saat pendaftaran tetapi tidak boleh dikirim atau ditampilkan sampai approve. User lama dianggap aktif. Tidak ada transaksi/saldo baru. Kebijakan retensi data KYC aplikasi yang ditolak harus ditetapkan sebelum memakai data asli.

#pagebreak()
= 2. Perubahan repo yang direncanakan
#table(columns: (42mm, 133mm),
 [*Path*], [*Perubahan setelah konfirmasi*],
 [BE/DB.py], [Migrasi idempotent role, account_applications, admin_keys, application_review_documents, application_audit. Existing users tetap aktif.],
 [BE/App.py], [Register menciptakan pending application; login/status gate; admin queue/import/view/decision; tolak /api/me dan dokumen normal saat pending/rejected; jaga endpoint pemilik untuk active users.],
 [BE/key_management.py baru], [Helper AES-GCM review copy, RSA-OAEP wrap/unwrap, package version/fingerprint, private-key-at-rest, cleanup. Jangan ubah Hooks/ciphers untuk file customer yang sudah ada.],
 [BE/provision_admin.py baru], [Provision satu admin reviewer dan key pair lewat setup tepercaya.],
 [FE/templates/admin.html baru], [Halaman admin terpisah: daftar aplikasi, import paket, lihat berkas, approve/reject dan alasan.],
 [FE/templates/index.html dan FE/static/js/app.js], [Tampilan applicant pending/rejected dan unduh paket; login route berdasar role/status; dashboard existing setelah approved.],
 [FE/static/js/admin.js baru dan app.css], [Aksi halaman admin, loading/error, konfirmasi keputusan dan status aksesibel.],
 [.env.example], [Dokumentasikan secret enkripsi private key terpisah dari MASTER_KEY; tanpa nilai secret asli.],
 [README.md, docs/CRYPTO_DESIGN.md, report/main.typ], [Perbaiki klaim enkripsi stale; jelaskan flow approval, package, temporary review copy, keterbatasan trust server dan retensi.]
)

== Endpoint usulan
#table(columns: (100mm, 75mm),
 [*Route*], [*Fungsi*],
 [POST /api/register], [Buat aplikasi pending; balas application ID/status, tanpa account number.],
 [POST /api/login dan GET /api/me/application], [Login dan cek role/status; pemohon pending/rejected hanya lihat status.],
 [GET /api/me/application/key-package], [Unduh wrapped-key package milik pemohon.],
 [GET /api/admin/applications dan GET /<id>], [Admin melihat queue dan ringkasan pemohon.],
 [POST /api/admin/applications/<id>/key-package/import], [Admin import package dari applicant.],
 [GET /api/admin/applications/<id>/documents/<kind>], [Admin buka satu dokumen sesudah import valid.],
 [POST /api/admin/applications/<id>/decision], [Approve/reject; alasan wajib jika reject.],
 [GET /api/me dan GET /api/me/documents/<kind>], [Tetap owner-only, khusus akun approved/active.]
)

#pagebreak()
= 3. Pembagian kerja empat anggota
#table(columns: (25mm, 37mm, 78mm, 35mm),
 [*Anggota*], [*Fokus*], [*Rincian tugas*], [*Output*],
 [1], [Kripto & key management], [Buat helper DEK per aplikasi, AES-GCM temporary review copies, AAD/nonce, RSA-OAEP-SHA256 wrap/unwrap, JSON package, enkripsi private key, hapus review copy saat keputusan.], [DEK tidak tersimpan plaintext; salah package/tamper gagal.],
 [2], [Backend, DB & akses], [Migrasi existing tanpa mematikan akun lama; provisioning admin; registration pending; status gate; route admin dan decision; audit dan rollback file/DB.], [Role/state diperiksa server; akun lama tetap berfungsi.],
 [3], [Frontend], [Panel applicant status dan download package; halaman admin queue, import, document preview/download, approve/reject; navigasi sesuai role/state.], [Demo dua sesi; nomor tidak tampil sebelum approved.],
 [4], [Integrasi & dokumentasi], [Sepakati kontrak API/schema, acceptance matrix, data dummy, setup README, update laporan, manual verification, susun demo dan review keseluruhan.], [Alur bisa diulang dan batasan tercatat.]
)

== Urutan pengerjaan
1. Freeze state, schema, API response, package fields, key ID, dan AAD.
2. Backup database dummy; implement schema/provisioning tanpa menyentuh data lama.
3. Buat dan sepakati crypto helper, lalu alur registration pending.
4. Implement status/package endpoint dan admin import/review/decision APIs.
5. Buat applicant status screen dan admin page dengan kontrak API stabil.
6. Integrasi; periksa approval, rejection, key tamper, role bypass, status gating, dan regresi akun lama.
7. Perbarui README/laporan hanya sesuai fitur yang benar-benar jadi.

== Syarat selesai
- Registration baru pending dan tidak mengembalikan nomor rekening.
- Sebelum import paket admin tidak bisa membaca dokumen.
- User publik tidak dapat mendaftarkan role admin.
- Pending/rejected tidak dapat memakai endpoint akun aktif.
- Setelah approve nomor rekening tampil dan dokumen customer lama tetap dapat diunduh.
- Setelah reject alasan/status tampil tetapi akun tetap tidak aktif.
- Paket salah, IDOR, data tamper, dan akses sesudah keputusan ditolak.
- File review sementara dan wrapped DEK dihapus setelah keputusan.
- Akun yang sudah ada sebelum migrasi tetap aktif.

#pagebreak()
= 4. Prompt kerja tim
Gunakan file relevan saja, dummy data, patch kecil, dan minta anggota membaca diff sendiri. Prompt membantu memulai pekerjaan; hasil kripto dan otorisasi tetap harus diperiksa manusia.

== Prompt umum
#block(fill: rgb("EAF2F7"), inset: 8pt, radius: 3pt)[
Baca repo Flask/SQLite ini sebelum coding, terutama BE/App.py, BE/DB.py, BE/Hooks.py, BE/ciphers.py, dan PRD. Implementasikan hanya Assignment 2 yang sudah disepakati: pendaftaran rekening baru pending sampai admin review; applicant kirim paket DEK terenkripsi RSA-OAEP lewat kanal luar; admin import di halaman terpisah lalu approve/reject. Pertahankan enkripsi customer existing dan akun lama. Jangan menambah transaksi atau mengubah skema account_number secara destruktif. Sebelum mengubah file, sebutkan rencana patch dan kontrak endpoint. Setelah selesai, jelaskan file berubah, migrasi/rollback, asumsi, dan langkah verifikasi; jangan mengklaim cek yang belum dilakukan.
]

== Prompt per anggota
*Anggota 1:* Buat helper terpisah untuk temporary review copies: random DEK 32 byte per aplikasi, AES-256-GCM, nonce baru per file, AAD application/customer/kind/version, RSA-OAEP-SHA256 ke public key reviewer. Key package versioned hanya berisi wrapped DEK dan identifier aman. Private key dienkripsi dengan secret lingkungan terpisah. Jangan ubah Hooks/ciphers yang melayani berkas customer lama. Pastikan salah key/tamper/AAD gagal tertutup.

*Anggota 2:* Tambahkan migrasi SQLite idempotent dan server-side RBAC/state gate. User publik selalu customer. Aplikasi baru pending, account number tidak dikirim, admin harus import key package sebelum membuka dokumen, admin dapat approve/reject dan reject wajib alasan. Pending/rejected hanya boleh cek status. Pertahankan existing customer aktif dan endpoint file owner-only.

*Anggota 3:* Buat layar status applicant dan download key package serta halaman admin terpisah: queue, import, review dokumen, approve/reject. Render role/status dari server. Jangan simpan DEK/private key/token di localStorage. Tampilkan error bila status tidak mengizinkan akses.

*Anggota 4:* Tinjau kontrak schema/API, buat acceptance/manual verification matrix, siapkan dua akun dummy (existing dan new), perbaiki README/laporan agar sama dengan kode, pastikan urutan demo approval dan rejection dapat diulang.

== Prompt review keamanan
#block(fill: rgb("EAF2F7"), inset: 8pt, radius: 3pt)[
Review diff sesuai PRD. Telusuri session -> role -> application status -> database query -> path file -> crypto operation. Cari admin self-registration, IDOR, akses sebelum import, akses pending/rejected, account number bocor, private key/DEK/plaintext di DB/log/browser, RSA padding salah, GCM nonce reuse, AAD tidak mengikat aplikasi/dokumen, package tidak tervalidasi, migrasi merusak akun lama, serta file sementara yang tertinggal setelah keputusan. Laporkan temuan dengan file/line, skenario, dampak, dan perbaikan minimum.
]

== Konfirmasi sebelum implementasi
Periksa PRD dan Repo Modification Plan. Pastikan konteksnya pembukaan rekening baru menunggu admin, package DEK dikirim applicant secara manual lalu diimpor admin, hanya satu admin reviewer untuk prototype, existing accounts tetap aktif, dan dokumen lama tidak di-re-encrypt. Implementasi aplikasi dimulai setelah rencana ini dikonfirmasi.
