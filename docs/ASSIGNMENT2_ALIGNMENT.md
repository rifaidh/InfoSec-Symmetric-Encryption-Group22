# Penyesuaian Assignment 2 - Key Sharing

Skenario pembukaan rekening tetap dipakai. Admin bank adalah pihak yang
meminta akses; applicant adalah pemilik dokumen dan pihak yang menghasilkan
kunci simetris.

1. Applicant mendaftar. Dokumen asli tetap memakai enkripsi customer yang ada.
   Belum ada salinan review atau DEK; nomor rekening masih disembunyikan.
2. Admin memilih aplikasi dan menekan **Minta akses**. Permintaan tercatat di
   `requested_at` dan audit log. Admin belum bisa membuka dokumen.
3. Applicant menyetujui di halaman status. Browser applicant menghasilkan DEK
   acak 256-bit menggunakan Web Crypto, mengambil dokumen miliknya melalui
   sesi terautentikasi, lalu mengenkripsi salinan review dengan AES-256-GCM.
   Tiap file memakai nonce baru dan AAD yang mengikat aplikasi, user, jenis
   dokumen, serta versi format.
4. Browser membungkus DEK menggunakan public key RSA admin dengan
   RSA-OAEP-SHA256. Backend menyimpan DEK terbungkus dan salinan terenkripsi.
5. Setelah persetujuan applicant, tombol WhatsApp mengambil paket JSON berisi
   DEK terbungkus RSA dan membuka pesan dengan paket sebagai teks. Pengguna
   memeriksa penerima dan menekan Kirim. Jika BANK_REVIEW_WHATSAPP dikonfigurasi,
   chat diarahkan ke nomor tersebut; jika belum, pengguna memilih kontak admin.
   Admin menyalin teks JSON dari pesan dan menempelkannya pada halaman impor.
6. Admin mengimpor paket, membuka dokumen, lalu approve/reject. Salinan review
   dan wrapped DEK dihapus setelah keputusan.

Untuk aplikasi yang sudah ada sebelum perubahan ini, migrasi menandai
permintaan sebagai sudah dibuat jika wrapped DEK sebelumnya tersedia. Demo
alur baru harus menggunakan pendaftaran baru. Refresh halaman applicant
sesudah admin meminta akses karena tidak ada notifikasi real-time.

Backend prototipe masih memproses dokumen asli saat pendaftaran dan dapat
membuka private key admin saat review, sehingga ini bukan enkripsi end-to-end.
