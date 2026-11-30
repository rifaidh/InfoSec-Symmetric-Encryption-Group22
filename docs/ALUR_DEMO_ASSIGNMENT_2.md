# Alur Demo Assignment 2 - Pembukaan Rekening dan Berbagi Kunci

Dokumen ini mengikuti aplikasi setelah pengiriman paket kunci dialihkan ke WhatsApp.
Gunakan data pemohon dan dokumen dummy untuk demo.

## Persiapan

1. Jalankan aplikasi dengan dependensi pada requirements.txt serta tiga rahasia
   MASTER_KEY, LOOKUP_KEY, dan BANK_REVIEW_KEY_ENCRYPTION_KEY yang berbeda.
   Secret terakhir harus 64 karakter heksadesimal.
2. Jika belum ada admin, isi ADMIN_EMAIL dan ADMIN_PASSWORD, lalu jalankan
   python BE/provision_admin.py sekali. Jangan jalankan lagi untuk database
   yang sudah memiliki admin; jangan ganti secret database yang lama.
3. Nomor WhatsApp admin bawaan adalah 085718899160. Jika perlu mengganti,
   isi BANK_REVIEW_WHATSAPP dengan nomor internasional tanpa tanda plus.
4. Jalankan python BE/App.py dan buka alamat lokal aplikasi di dua sesi
   browser berbeda: satu untuk admin dan satu untuk pendaftar.

## Urutan demo

| Tahap | Tindakan | Hasil |
|---|---|---|
| 1 | Pendaftar mengisi formulir dan mengunggah tiga dokumen dummy. | Status menunggu permintaan; nomor rekening belum ditampilkan. |
| 2 | Admin login, memilih aplikasi, lalu menekan Minta akses. | Permintaan tercatat, dokumen belum dapat dibuka. |
| 3 | Pendaftar memuat ulang status dan menekan Setujui dan buat paket kunci. | Browser membuat DEK dan salinan review terenkripsi; DEK dibungkus public key admin. |
| 4 | Pendaftar menekan Kirim ke WhatsApp admin, memeriksa tujuan dan menekan Kirim di WhatsApp. | Pesan memuat nama, ID aplikasi, dan paket JSON yang berisi wrapped DEK. |
| 5 | Admin mencocokkan nama dan ID dengan aplikasi yang dipilih, menyalin hanya teks JSON, lalu menempelkannya ke Teks paket kunci. | Impor valid memindahkan aplikasi ke pending_review. |
| 6 | Admin membuka dokumen review lalu menyetujui atau menolak aplikasi. | Keputusan tercatat dan akses review ditutup. |
| 7 | Pendaftar memuat ulang halaman status. | Jika disetujui, nomor rekening terlihat; jika ditolak, alasan ditampilkan. |

Jika admin memperoleh pesan dari banyak pendaftar, pilih aplikasi menggunakan
ID dan nama pada pengantar pesan. Saat mengimpor, salin objek JSON saja.
Server memeriksa lagi kecocokan ID aplikasi, key ID, fingerprint, dan wrapped
DEK, sehingga salah pilih paket ditolak.

Menekan tombol di aplikasi hanya membuka WhatsApp. Pengirim tetap harus
menekan Kirim. Dokumen asli dan DEK dalam bentuk terbuka tidak dimasukkan
ke dalam pesan.
