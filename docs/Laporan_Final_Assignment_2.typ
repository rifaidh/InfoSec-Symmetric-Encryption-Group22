#set document(title: "Laporan Final Assignment 2 - Key Management", author: "Kelompok 22")
#set page(paper: "a4", margin: (left: 24mm, right: 24mm, top: 20mm, bottom: 20mm), numbering: "1")
#set text(font: "Arial", size: 10pt, fill: black, lang: "id")
#set par(justify: true, leading: 0.67em, spacing: 0.72em)
#show heading.where(level: 1): set text(size: 13pt, weight: "bold", fill: black)
#show heading.where(level: 2): set text(size: 11pt, weight: "bold", fill: black)
#set table(stroke: 0.4pt + black, inset: 5pt, align: top)
#set list(indent: 15pt, spacing: 3pt)

#align(center)[
  #text(size: 17pt, weight: "bold")[LAPORAN FINAL ASSIGNMENT 2]
  #linebreak()
  #text(size: 13pt, weight: "bold")[Key Management pada Aplikasi Pembukaan Rekening]
  #linebreak()
  #v(8pt)
  Kelompok 22 - Ruang Digital Banking
  #linebreak()
  1 Desember 2026
]

#v(14pt)
*Catatan penulisan.* Laporan ini menjelaskan keadaan kode Assignment 2 pada saat laporan disusun. Contoh identitas yang digunakan pada penjelasan adalah data dummy. Assignment 1 tetap menjadi dasar enkripsi data nasabah, tetapi pembahasan utama di sini adalah pengelolaan kunci untuk pemeriksaan admin.

= 1. Pendahuluan

Ruang adalah prototipe aplikasi pembukaan rekening berbasis Flask dan SQLite. Calon nasabah memasukkan identitas dan mengunggah KTP, dokumen pendukung, serta video selfie. Pada Assignment 1, profil dan dokumen nasabah disimpan melalui fungsi enkripsi yang sudah ada. Pada Assignment 2, pendaftaran baru harus diperiksa oleh admin sebelum rekening dapat digunakan.

Masalah yang perlu diselesaikan adalah cara memberi admin akses sementara ke dokumen pendaftar tanpa mengirim kunci simetris dalam bentuk terbuka. Dalam implementasi ini admin lebih dulu meminta akses, kemudian pendaftar menyetujui permintaan tersebut. Persetujuan menghasilkan kunci khusus untuk salinan dokumen pemeriksaan. Kunci itu dibungkus memakai public key admin dan dikirim sebagai paket teks JSON melalui WhatsApp. Admin mengimpor paket yang cocok sebelum membaca dokumen.

Tujuan pengerjaan adalah membuat alur permintaan akses dan keputusan rekening, membagikan kunci secara terkendali, menjaga agar pendaftar yang belum disetujui tidak mendapat akses rekening, dan mempertahankan data terenkripsi milik nasabah yang sudah ada.

= 2. Istilah dasar

- *Enkripsi simetris* menggunakan satu kunci untuk mengenkripsi dan mendekripsi data. Di sini kunci tersebut disebut DEK, singkatan dari data encryption key.
- *AES-256-GCM* adalah metode yang dipakai untuk mengenkripsi salinan dokumen pemeriksaan. GCM juga memeriksa apakah isi dokumen berubah.
- *Public key* boleh dipakai untuk membungkus DEK bagi admin. *Private key* pasangannya diperlukan untuk membuka kembali DEK dan disimpan terenkripsi oleh sistem.
- *RSA-OAEP-SHA256* adalah metode untuk membungkus DEK dengan public key admin. Paket yang dikirim tidak berisi DEK yang bisa langsung dipakai membaca dokumen.
- *Paket kunci* adalah teks JSON berisi ID aplikasi, ID kunci admin, nama algoritma, DEK yang sudah dibungkus, dan fingerprint. Nama pemohon diletakkan pada pengantar pesan WhatsApp agar admin mudah memilih aplikasi; nama itu tidak ditambahkan ke struktur JSON.

= 3. Gambaran sistem

Ada dua jenis salinan dokumen. Salinan pertama adalah dokumen nasabah yang sudah dilindungi oleh `BE/Hooks.py` dan `BE/ciphers.py`; setelah rekening disetujui, hanya pemilik yang masuk ke akun dapat mengunduhnya. Salinan kedua dibuat khusus untuk admin setelah pendaftar memberi persetujuan. Salinan kedua memakai DEK baru yang acak, disimpan sementara, dan dihapus setelah admin mengambil keputusan.

Sistem mempunyai dua peran: `customer` untuk pendaftar atau nasabah dan `admin` untuk petugas pemeriksa. Akun admin dibuat oleh skrip provisioning, bukan melalui formulir pendaftaran umum. Nomor rekening boleh dicadangkan di basis data ketika pendaftar mendaftar, tetapi baru ditampilkan setelah status aplikasi menjadi `approved`.

= 4. Alur kerja dari awal sampai akhir

1. Tim menyiapkan akun admin dan pasangan kunci RSA menggunakan `BE/provision_admin.py`. Public key tercatat sebagai kunci reviewer aktif. Private key disimpan dalam keadaan terenkripsi.
2. Pendaftar mengisi formulir, mengunggah tiga dokumen, dan menyetujui pemrosesan data. Sistem menyimpan salinan milik nasabah dalam keadaan terenkripsi. Pendaftar menerima ID aplikasi dan status menunggu permintaan admin; nomor rekening belum ditampilkan.
3. Admin masuk ke halaman `/admin`, memilih aplikasi, lalu menekan *Minta akses*. Saat ini admin belum bisa membaca dokumen.
4. Pendaftar membuka ulang halaman status dan menekan *Setujui dan buat paket kunci*. Browser pendaftar membuat DEK acak 256-bit, mengambil dokumennya melalui sesi yang sah, lalu membuat salinan pemeriksaan memakai AES-256-GCM. Untuk setiap dokumen dipakai nonce baru. Browser membungkus DEK memakai public key RSA admin. Backend menyimpan salinan pemeriksaan terenkripsi dan DEK yang sudah dibungkus.
5. Pendaftar menekan *Kirim ke WhatsApp admin*. Aplikasi menyiapkan pesan ke nomor `085718899160` dengan nama pemohon, ID aplikasi, dan paket kunci JSON. Pendaftar memeriksa penerima lalu menekan *Kirim* di WhatsApp. Membuka tautan WhatsApp saja belum berarti pesan sudah terkirim.
6. Admin memilih aplikasi sesuai nama dan ID pada pesan, menyalin hanya objek JSON, lalu menempelkannya pada kolom impor di halaman admin. Server mencocokkan ID aplikasi, ID kunci reviewer, fingerprint, dan isi DEK terbungkus. Bila cocok, status berubah menjadi `pending_review`.
7. Admin membuka dokumen pemeriksaan, lalu memilih *Setujui rekening* atau *Tolak aplikasi*. Penolakan memerlukan alasan. Keputusan dicatat, akses review ditutup, dan DEK terbungkus serta catatan salinan pemeriksaan dihapus. File review sementara juga diupayakan untuk dihapus dari penyimpanan.
8. Jika disetujui, pendaftar menjadi nasabah aktif dan dapat melihat nomor rekening serta dokumen miliknya. Jika ditolak, halaman status menampilkan alasan tetapi akses rekening tetap ditutup.

= 5. Status aplikasi

#table(
  columns: (28%, 47%, 25%),
  [*Status*], [*Arti*], [*Aksi berikutnya*],
  [`pending_request`], [Tampilan awal: admin belum meminta akses. Data basis data masih memakai status pending delivery tanpa waktu permintaan.], [Admin meminta akses.],
  [`pending_key_delivery`], [Admin sudah meminta akses; pendaftar dapat menyetujui dan menyiapkan paket.], [Kirim paket dan impor.],
  [`pending_review`], [Paket valid telah diimpor; admin boleh meninjau dokumen.], [Setujui atau tolak.],
  [`approved`], [Rekening aktif dan nomor rekening terlihat.], [Selesai.],
  [`rejected`], [Rekening tidak aktif; alasan dapat dilihat pendaftar.], [Selesai.],
)

= 6. Cara kerja kriptografi dan paket kunci

Dokumen asli untuk nasabah tetap melewati `hooks.protect()` dan `hooks.unprotect()`. Untuk proses review, browser menghasilkan 32 byte acak sebagai DEK dan mengenkripsi setiap salinan dengan AES-GCM. Nilai tambahan AAD menyertakan versi format, ID aplikasi, ID pengguna, dan jenis dokumen. Hal ini membantu mencegah dokumen milik aplikasi atau jenis lain diperlakukan sebagai dokumen yang sama. Isi file tetap disimpan sebagai ciphertext sampai admin yang berwenang membukanya.

DEK dibungkus dengan public key RSA-3072 milik reviewer menggunakan OAEP-SHA256. Hasilnya disimpan dalam basis data sebagai `wrapped_dek`. Paket JSON yang dapat dibagikan berisi `format`, `version`, `application_id`, `key_id`, `algorithm`, `key_encryption`, `wrapped_dek`, dan `fingerprint`. Fingerprint adalah SHA-256 dari wrapped DEK. Paket tidak memuat dokumen asli, password, token login, private key, atau DEK terbuka.

WhatsApp hanya menjadi saluran pengiriman paket di luar aplikasi. Pesan berisi pengantar dengan nama dan ID aplikasi, kemudian objek JSON yang perlu disalin admin. Nomor tujuan menggunakan format tautan internasional `6285718899160`; nilai ini dapat diatur melalui `BANK_REVIEW_WHATSAPP`. Pengantar nama membantu pencarian, sedangkan kecocokan akhir tetap diperiksa oleh server melalui isi paket dan aplikasi yang sedang dibuka admin.

Ketika admin membuka dokumen, backend membuka private key reviewer yang tersimpan terenkripsi, membuka DEK, mendekripsi salinan review di memori, dan memeriksa integritasnya. Oleh sebab itu, proyek ini adalah prototipe pengelolaan kunci; server masih dipercaya memproses private key dan dokumen pemeriksaan.

= 7. Perubahan kode dan basis data

#table(
  columns: (34%, 66%),
  [*Lokasi*], [*Tugas dalam Assignment 2*],
  [`BE/App.py`], [Registrasi pending, sesi dan pembatasan peran, permintaan akses, persetujuan, ekspor dan impor paket, akses dokumen admin, serta keputusan.],
  [`BE/DB.py`], [Tabel admin keys, account applications, review documents, dan application audit; penyesuaian skema untuk data lama.],
  [`BE/key_management.py`], [Pembuatan pasangan kunci reviewer, pembungkusan DEK, enkripsi review, format paket, dan pemeriksaan paket.],
  [`BE/provision_admin.py`], [Pembuatan akun admin dan kunci reviewer melalui proses tepercaya.],
  [`FE/templates/index.html` dan `FE/static/js/app.js`], [Tampilan permintaan akses dan tombol WhatsApp yang mengisi pesan berisi nama pemohon, ID aplikasi, serta paket JSON.],
  [`FE/templates/admin.html` dan `FE/static/js/admin.js`], [Antrean permohonan, kolom tempel JSON, pembukaan dokumen, dan tombol keputusan.],
  [`.env.example` dan `README.md`], [Contoh konfigurasi kunci dan nomor admin serta petunjuk menjalankan alur.],
)

Basis data memakai `users.role` untuk membedakan admin dan customer. `account_applications` menyimpan pemilik, status, waktu permintaan, keputusan, dan wrapped DEK. `admin_keys` menyimpan public key serta private key reviewer yang terenkripsi. `application_review_documents` menunjuk salinan sementara. `application_audit` mencatat tindakan penting tanpa menyimpan DEK terbuka.

= 8. Aturan akses dan pemeriksaan paket

- Endpoint privat mensyaratkan sesi login. Endpoint admin juga memeriksa peran admin dan kunci reviewer aktif.
- Pendaftar yang masih pending atau ditolak tidak dapat membuka dashboard nasabah maupun mengunduh dokumen melalui endpoint nasabah aktif.
- Pendaftar hanya dapat menyiapkan paket setelah ada permintaan akses admin. Paket yang dikirim ke WhatsApp diambil dari endpoint milik akun yang sedang masuk.
- Admin tidak dapat membuka salinan pemeriksaan sebelum paket cocok diimpor. Impor menolak paket salah format, ID aplikasi yang berbeda, kunci reviewer lain, atau wrapped DEK yang tidak sama dengan catatan aplikasi.
- Saat dokumen dibuka, sistem juga memeriksa status, identitas reviewer, hasil dekripsi AES-GCM, dan SHA-256 dokumen asli. Akses dicatat pada audit log.
- Setelah keputusan, status berubah menjadi final dan akses ke endpoint review ditolak. Penghapusan file review dari disk dilakukan setelah perubahan basis data disimpan; kegagalan penghapusan dicatat pada log server untuk ditangani.

= 9. Pemeriksaan dan hasil

Pemeriksaan yang telah dilakukan meliputi pemeriksaan sintaks `BE/App.py`, `FE/static/js/app.js`, dan `FE/static/js/admin.js`. Sebanyak 18 tes dalam `python -m unittest discover -s tests` berhasil, termasuk tes enkripsi lama yang diperbarui agar memeriksa status pending sebelum akses nasabah aktif. Pengujian terarah pada API memastikan nomor WhatsApp yang dikonfigurasi dapat dibaca oleh akun pemohon, nama pemohon diambil dari profil terenkripsi miliknya, teks paket JSON dapat diimpor, customer tidak bisa memakai endpoint impor admin, dan paket dengan ID aplikasi salah ditolak. Status impor yang benar menjadi `pending_review`.

Pengujian tersebut menjalankan API secara lokal memakai data dummy. Pengiriman pesan WhatsApp yang sesungguhnya dan urutan klik lengkap di dua browser masih perlu dicoba saat demo. Tes otomatis saat ini belum menjadi pengujian menyeluruh bagi setiap cabang keputusan admin dan proses WhatsApp di perangkat pengguna.

= 10. Batasan dan kesimpulan

WhatsApp membuka chat dan mengisi pesan, tetapi pendaftar tetap harus menekan *Kirim*. Admin masih harus menyalin objek JSON dari pesan. Aplikasi tidak mempunyai bukti otomatis bahwa pesan telah benar-benar diterima admin; proses baru maju setelah impor paket yang valid. Nomor telepon admin dan email login admin adalah dua pengaturan yang berbeda. Paket berisi kunci terbungkus, sehingga penjelasan tugas perlu menyebut bahwa server tetap dapat membuka private key reviewer pada tahap pemeriksaan.

Assignment 2 menghasilkan proses yang dapat didemonstrasikan: admin meminta akses, pendaftar menyetujui dan membuat DEK, paket kunci terbungkus dikirim sebagai teks ke WhatsApp admin, admin mengimpor paket yang cocok, lalu memeriksa dan memutuskan aplikasi. Nomor rekening hanya diperlihatkan setelah persetujuan, dan akses review ditutup setelah keputusan.

= 11. Cara menyiapkan demonstrasi

Siapkan lingkungan Python dengan dependensi pada `requirements.txt`. Sebelum membuat admin, isi `MASTER_KEY`, `LOOKUP_KEY`, dan `BANK_REVIEW_KEY_ENCRYPTION_KEY` memakai nilai acak yang berbeda. Secret terakhir harus berupa 64 karakter heksadesimal. Simpan nilai tersebut untuk database yang sama; menggantinya dapat membuat data lama tidak terbaca. Isi `ADMIN_EMAIL` dan `ADMIN_PASSWORD`, jalankan `python BE/provision_admin.py` satu kali jika admin belum ada, lalu jalankan `python BE/App.py`. File `.env.example` adalah contoh dan tidak otomatis dimuat program.

Buka aplikasi dalam dua sesi browser, misalnya satu sesi biasa untuk admin dan satu sesi privat untuk pendaftar. Gunakan dokumen dummy, jalankan alur pada bagian 4, lalu cocokkan hasilnya dengan tabel status pada bagian 5. Untuk menjalankan tes yang tersedia, gunakan `python -m unittest discover -s tests`. Petunjuk langkah demi langkah terdapat pada `docs/ALUR_DEMO_ASSIGNMENT_2.md`.

= 12. Rujukan internal proyek

- `BE/App.py`, `BE/DB.py`, `BE/key_management.py`, dan `BE/provision_admin.py` untuk implementasi.
- `FE/static/js/app.js` dan `FE/static/js/admin.js` untuk alur pengguna dan admin.
- `README.md`, `docs/ASSIGNMENT2_ALIGNMENT.md`, `docs/ALUR_DEMO_ASSIGNMENT_2.md`, dan `docs/CRYPTO_DESIGN.md` untuk konteks desain dan cara menjalankan proyek.
