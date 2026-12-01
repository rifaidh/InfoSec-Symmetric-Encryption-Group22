# Alur Demo Assignment 3 - Digital Signature PDF

Demo ini menunjukkan pembuatan key pair, signing PDF oleh nasabah, verifikasi oleh nasabah dan admin, serta pemeriksaan di PDF reader pihak ketiga. Gunakan akun dan dokumen sintetis, bukan KTP atau data pribadi nyata.

## Persiapan

1. Pastikan dependensi proyek sudah terpasang dan file `.env` lokal memiliki konfigurasi yang diperlukan. Jangan tampilkan atau salin secret saat merekam demo.
2. Pastikan `RUANG_SIGNING_KEY_ENCRYPTION_KEY` berisi secret acak 64 karakter heksadesimal dan berbeda dari secret aplikasi lainnya.
3. Jika database belum memiliki admin, isi konfigurasi admin dan jalankan `python BE/provision_admin.py` satu kali. Jangan jalankan ulang untuk database yang sudah berisi admin.
4. Jalankan aplikasi:

   ```powershell
   python BE/App.py
   ```

5. Buka aplikasi lokal di `http://127.0.0.1:5000`. Siapkan sesi browser terpisah untuk nasabah dan admin.
6. Siapkan PDF dummy yang valid untuk KTP dan dokumen pendukung. Siapkan file dummy sesuai kebutuhan formulir untuk jenis dokumen lainnya.

## Urutan demo

| Tahap | Aktor dan tindakan | Hasil yang ditunjukkan |
|---|---|---|
| 1 | Nasabah mendaftar dengan data sintetis dan mengunggah dokumen, termasuk PDF untuk KTP dan/atau dokumen pendukung. | Aplikasi menampilkan status pendaftaran. Dokumen PDF tersedia pada panel tanda tangan. |
| 2 | Pada langkah keamanan pendaftaran, nasabah membaca dan mencentang persetujuan tanda tangan digital yang terpisah dari persetujuan pemrosesan data. | Form menjelaskan key pair dibuat otomatis, PDF yang didukung langsung ditandatangani, private key disimpan terenkripsi oleh server, dan sertifikat bersifat self-signed. |
| 3 | Nasabah menekan **Kirim aplikasi** setelah mengisi seluruh formulir. | Sistem otomatis membuat RSA key pair. PDF KTP/dokumen pendukung ditandatangani sebelum dienkripsi; non-PDF tidak ditandatangani. Respons menyebut jumlah PDF yang ditandatangani. |
| 4 | Nasabah login, membuka panel tanda tangan, lalu menekan **Verifikasi** pada PDF. | Aplikasi menampilkan `VALID`, identitas signer, dan waktu signing. Tidak perlu menekan tombol generate key atau sign terpisah. |
| 5 | Nasabah menekan **Unduh PDF**, lalu membuka file hasil unduhan dengan Adobe Acrobat Reader atau PDF reader lain yang mendukung signature PDF. | Buka panel **Signatures/Tanda Tangan** dan validasi signature. Periksa keterangan integritas dokumen, bukan hanya cap visual pada halaman. |
| 6 | Setelah salinan review diimpor (lihat alur Assignment 2 di bawah), admin login di `/admin`, memilih pendaftaran, lalu menekan **Verifikasi tanda tangan** pada dokumen PDF. | Admin melihat hasil `VALID` atau alasan `INVALID` di halaman review. |

### Demo alur review Assignment 2 sebelum verifikasi admin

Jika pendaftaran belum memiliki salinan review:

1. Admin meminta akses dokumen.
2. Nasabah menyetujui permintaan dan membuat paket review. Dokumen yang dibagikan sudah berupa PDF bertanda tangan.
3. Nasabah memeriksa nomor penerima WhatsApp dan isi pesan, lalu mengirim paket JSON. Paket ini berisi material kunci yang dibungkus; jangan mengirim file plaintext melalui WhatsApp.
4. Admin menyalin objek JSON saja ke formulir impor paket di `/admin`.
5. Setelah impor berhasil, admin membuka pendaftaran dan menjalankan verifikasi pada PDF review.

Gunakan penerima WhatsApp yang telah dikonfirmasi untuk demo. Tombol di aplikasi hanya membuka pesan; pengirim tetap harus memeriksa penerima dan menekan **Kirim**.

## Memahami hasil Adobe Acrobat Reader

Sertifikat Ruang saat ini self-signed. Karena itu Reader dapat menampilkan **Signature validity is UNKNOWN** atau status trust yang belum diketahui, meskipun ringkasan menyebut dokumen tidak berubah sejak ditandatangani. Jelaskan bahwa:

- pemeriksaan perubahan dokumen berbeda dari kepercayaan terhadap identitas sertifikat;
- Ruang juga melakukan pemeriksaan owner binding dengan public key pemilik di database;
- jangan menambahkan sertifikat sebagai tepercaya hanya untuk menghilangkan peringatan, kecuali fingerprint dan identitasnya sudah dikonfirmasi secara independen.

Signature field pada PDF tidak harus terlihat sebagai tanda tangan visual di halaman. Cari hasilnya di panel **Signatures**.

## Bukti demo yang disarankan

- Status key pair yang tidak menampilkan private key.
- Pesan keberhasilan signing dan hasil verifikasi `VALID` dari nasabah.
- Hasil verifikasi `VALID` dari halaman admin.
- Panel signature Reader yang menunjukkan dokumen tidak berubah, beserta penjelasan status trust `UNKNOWN`.
- Jangan tampilkan secret `.env`, private key, NIK, alamat, atau dokumen pribadi nyata pada screenshot/rekaman.

## Pemeriksaan otomatis opsional

Untuk menunjukkan kasus signature valid, deteksi perubahan, dan owner binding tanpa mengubah dokumen demo:

```powershell
python -m unittest discover -s tests -p "test_pdf_signing.py" -v
```

Untuk menguji bahwa persetujuan khusus diwajibkan dan signing dilakukan saat submit:

```powershell
python -m unittest discover -s tests -p "test_app_e2e.py" -v
```
