# IoT Webcam Auto-Capture & Google Drive Uploader

Aplikasi Python untuk tugas mata kuliah IoT yang mengambil gambar dari webcam secara otomatis setiap 5 menit (atau sesuai interval konfigurasi) dan mengunggahnya ke folder tertentu di Google Drive.

## Fitur Utama

- **Pengambilan Gambar Stabil di Windows**: Menggunakan OpenCV dengan backend `cv2.CAP_DSHOW` serta membuang beberapa frame awal (*warm-up*) agar gambar tidak gelap atau blur.
- **Penyimpanan Lokal Terstruktur**: Gambar disimpan di folder `captures/` dengan format timestamp, misalnya `capture_2026-12-18_14-30-00.jpg`.
- **Unggah ke Google Drive API v3**: Menggunakan OAuth 2.0 (Desktop App) dengan scope minimal `drive.file`. Login cukup sekali, lalu token disimpan ke `token.json` dan di-refresh otomatis saat kedaluwarsa.
- **Penjadwalan Bebas Drift**: Siklus pertama berjalan langsung saat aplikasi mulai, lalu siklus berikutnya dihitung dari waktu mulai (*monotonic clock*) agar jadwal tidak bergeser.
- **Tahan Error & Antrean Retry**: Jika webcam gagal diakses atau internet terputus saat unggah, aplikasi melakukan retry hingga 3x dengan jeda, mencatat error ke log, dan tidak crash. File yang gagal diunggah tetap tersimpan lokal dan dicoba ulang pada siklus berikutnya.
- **Logging Lengkap**: Tercatat di console dan file `app.log`.
- **Berhenti Rapi (`Ctrl+C`)**: Menutup koneksi webcam dan log dengan aman.

## Struktur Proyek

```text
webcam/
├── main.py              # Entry point, CLI parser, dan scheduler utama
├── camera.py            # Logika koneksi webcam dan capture gambar
├── drive_uploader.py    # Autentikasi OAuth 2.0 dan unggah ke Google Drive
├── config.py            # Loader dan validator konfigurasi dari .env
├── requirements.txt     # Daftar library Python beserta versinya
├── .env.example         # Template konfigurasi environment
├── .gitignore           # Daftar file/folder yang diabaikan Git
└── README.md            # Panduan setup, penggunaan, dan troubleshooting
```

---

## 1. Persiapan Awal (Setup dari Nol)

Pastikan sudah berada di direktori proyek (`c:\kampus\IOT\webcam`), lalu buat virtual environment dan pasang seluruh dependensi:

```powershell
# 1. Buat virtual environment (jika belum ada)
python -m venv venv

# 2. Aktifkan virtual environment di PowerShell
.\venv\Scripts\Activate.ps1

# 3. Install dependensi
pip install -r requirements.txt
```

> **Catatan PowerShell**: Jika muncul error *running scripts is disabled on this system* saat menjalankan `Activate.ps1`, Anda bisa menjalankan perintah menggunakan Python di dalam venv secara langsung (`.\venv\Scripts\python.exe main.py`) atau izinkan eksekusi skrip untuk user saat ini dengan:
> `Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser`

Salin file `.env.example` menjadi `.env`:

```powershell
Copy-Item .env.example .env
```

---

## 2. Setup Google Cloud Console & `credentials.json`

Agar program dapat mengunggah file ke Google Drive Anda, ikuti langkah berikut:

### A. Membuat Project & Mengaktifkan Google Drive API
1. Buka [Google Cloud Console](https://console.cloud.google.com/).
2. Klik dropdown project di pojok kiri atas -> **New Project**.
3. Isi nama project (misalnya `IoT-Webcam-Capture`) lalu klik **Create**.
4. Pastikan project baru tersebut sudah terpilih.
5. Buka menu **APIs & Services** -> **Library**.
6. Cari **Google Drive API**, klik hasilnya, lalu tekan **Enable**.

### B. Mengatur OAuth Consent Screen & Test User
1. Buka menu **APIs & Services** -> **OAuth consent screen** (atau **Google Auth Platform** -> **Overview** / **Branding** & **Audience**).
2. Pilih tipe **External** (jika menggunakan akun Gmail pribadi `@gmail.com`), lalu klik **Create**.
3. Isi data wajib:
   - **App name**: misalnya `IoT Webcam Uploader`
   - **User support email**: pilih email Google Anda
   - **Developer contact information**: isi email Google Anda
4. Klik **Save and Continue**.
5. Pada bagian **Scopes**, klik **Add or Remove Scopes**, cari dan centang:
   - `https://www.googleapis.com/auth/drive.file`
   Klik **Update**, lalu **Save and Continue**.
6. Pada bagian **Test users** (atau **Audience** -> **Test users**), klik **+ Add Users**, masukkan alamat email Google yang akan dipakai untuk login saat mengunggah gambar, lalu klik **Save**.

### C. Membuat OAuth Client ID (Desktop App)
1. Buka menu **APIs & Services** -> **Credentials** (atau **Google Auth Platform** -> **Clients**).
2. Klik **+ Create Credentials** -> **OAuth client ID**.
3. Pada **Application type**, pilih **Desktop app**.
4. Beri nama client (misalnya `Webcam Desktop Client`) dan klik **Create**.
5. Pada pop-up yang muncul, klik **Download JSON**.
6. Ubah nama file hasil unduhan menjadi `credentials.json` dan letakkan di root folder proyek (`c:\kampus\IOT\webcam\credentials.json`).

---

## 3. Mengambil `DRIVE_FOLDER_ID` dari Google Drive

1. Buka [Google Drive](https://drive.google.com/) menggunakan akun yang sama dengan *Test User* tadi.
2. Buat folder baru (misalnya `IoT_Webcam_Captures`) dan buka folder tersebut.
3. Perhatikan URL di address bar browser, contohnya:
   ```text
   https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOpQrStUvWxYz123456
   ```
4. Bagian setelah `/folders/` adalah Folder ID Anda (pada contoh di atas: `1AbCdEfGhIjKlMnOpQrStUvWxYz123456`).
5. Buka file `.env` lalu isi `DRIVE_FOLDER_ID` dengan ID tersebut.

---

## 4. Konfigurasi File `.env`

| Variabel | Default | Keterangan |
| --- | --- | --- |
| `DRIVE_FOLDER_ID` | *(kosong)* | ID folder Google Drive tujuan unggah |
| `INTERVAL_SECONDS` | `300` | Interval capture dalam detik (`300` = 5 menit) |
| `CAMERA_INDEX` | `0` | Index webcam (`0` = webcam bawaan laptop) |
| `JPEG_QUALITY` | `90` | Kualitas gambar JPEG (`1` - `100`) |
| `DELETE_LOCAL_AFTER_UPLOAD` | `false` | Jika `true`, file lokal dihapus setelah berhasil diunggah |

---

## 5. Cara Menjalankan Program

Pastikan virtual environment aktif (`.\venv\Scripts\Activate.ps1`), lalu jalankan salah satu mode berikut:

1. **Mode pengujian sekali jalan (1x capture & upload):**
   ```powershell
   python main.py --once
   ```
   > Saat pertama kali unggah berhasil terhubung ke Google, browser akan terbuka otomatis untuk login akun Google. Setelah menyetujui akses, `token.json` akan dibuat dan pemakaian berikutnya tidak perlu login ulang.

2. **Mode pengujian cepat dengan interval custom (misalnya setiap 15 detik):**
   ```powershell
   python main.py --interval 15
   ```

3. **Mode normal (setiap 5 menit / sesuai `.env`):**
   ```powershell
   python main.py
   ```

Tekan **`Ctrl+C`** di terminal kapan saja untuk menghentikan program dengan rapi.

---

## 6. Troubleshooting Umum

### 1. Webcam gagal dibuka / dipakai aplikasi lain
- **Gejala**: Muncul log `Gagal membuka webcam pada index 0`.
- **Solusi**:
  - Tutup aplikasi lain yang sedang mengakses kamera (Zoom, Microsoft Teams, Google Meet di browser, aplikasi Camera Windows, OBS, dll.).
  - Jika memakai kamera eksternal USB, coba ubah `CAMERA_INDEX=1` di file `.env`.

### 2. Izin kamera Windows diblokir
- **Gejala**: Webcam tidak terdeteksi atau frame selalu gagal dibaca di Windows 10/11.
- **Solusi**:
  - Buka **Windows Settings** -> **Privacy** (Windows 10) / **Privacy & security** (Windows 11) -> **Camera**.
  - Pastikan **Camera access for this device** dan **Allow apps to access your camera** dalam keadaan **On**.
  - Gulir ke bawah ke bagian **Allow desktop apps to access your camera** dan pastikan statusnya **On**.

### 3. Error OAuth: *"Google hasn't verified this app"* atau *"Access blocked: app has not completed verification"*
- **Gejala**: Saat login pertama kali di browser, muncul peringatan verifikasi atau akses ditolak (`Error 403: access_denied`).
- **Solusi**:
  - Pastikan email Google Anda sudah didaftarkan di **Test users** pada halaman **OAuth consent screen** / **Audience** di Google Cloud Console, dan status publishing masih **Testing**.
  - Jika muncul layar *"Google hasn't verified this app"* (karena aplikasi belum dipublikasikan ke publik), klik **Advanced** (Lanjutan) -> **Go to [Nama Aplikasi] (unsafe)** -> klik **Continue** untuk memberikan izin kepada aplikasi Anda sendiri.

### 4. Error token kedaluwarsa permanen atau `invalid_grant`
- **Gejala**: Refresh token ditolak oleh Google (misalnya setelah token dicabut atau password diubah).
- **Solusi**: Hapus file `token.json` di folder proyek, lalu jalankan ulang `python main.py --once` untuk melakukan login OAuth ulang.

---

## 7. Program Pengunduh Otomatis dari Google Drive (`download_main.py`)

Selain mengunggah gambar webcam, proyek ini menyediakan `download_main.py` dan `drive_downloader.py` untuk mengunduh foto secara berkala dari folder Google Drive (`DRIVE_FOLDER_ID`) ke folder lokal `downloads/`.

### Fitur Utama Downloader
- Menggunakan `credentials.json` dan `token.json` yang sudah ada (scope `drive.file`).
- Mendukung *pagination* (`nextPageToken`) saat mengambil daftar file gambar (`mimeType contains 'image/'` dan bukan *trashed*).
- Menulis ke file sementara `.part` terlebih dahulu sebelum *rename* agar tidak ada file korup/setengah jadi.
- Mencatat file yang sudah diunduh di `downloaded.json` agar tidak terjadi unduhan ganda (file akan diunduh ulang otomatis jika salinan lokalnya dihapus manual).
- Penjadwalan bebas *drift*, retry maksimal 3x saat gagal, logging ke console dan `download.log`, serta berhenti rapi saat `Ctrl+C`.

### Konfigurasi Tambahan di `.env`
| Variabel | Default | Keterangan |
| --- | --- | --- |
| `DOWNLOAD_DIR` | `downloads` | Folder lokal tujuan penyimpanan hasil unduhan |
| `DOWNLOAD_INTERVAL_SECONDS` | `300` | Interval pengecekan & unduh otomatis dalam detik |

### Cara Menjalankan Downloader
Pastikan virtual environment aktif (`.\venv\Scripts\Activate.ps1`), lalu jalankan salah satu perintah berikut:

1. **Uji sekali jalan (sekali cek & unduh lalu berhenti):**
   ```powershell
   python download_main.py --once
   ```

2. **Uji cepat dengan interval khusus (misalnya setiap 15 detik):**
   ```powershell
   python download_main.py --interval 15
   ```

3. **Override Folder ID secara langsung melalui CLI:**
   ```powershell
   python download_main.py --once --folder-id <ID_FOLDER_DRIVE>
   ```

4. **Mode normal (otomatis setiap 5 menit / sesuai `DOWNLOAD_INTERVAL_SECONDS`):**
   ```powershell
   python download_main.py
   ```
   Tekan **`Ctrl+C`** kapan saja untuk menghentikan program dengan rapi.
