# SilverFrame Desktop

SilverFrame adalah panel kendali Windows untuk daemon `explainer-media`. Agen seperti Claude, Codex, dan Grok memakai daemon lewat MCP untuk membuat video. SilverFrame menampilkan pengaturan dan aktivitas daemon.

Tombol **Run SilverFrame** di launcher sekaligus menyalakan daemon (`explainer-media serve`) bila port 3196 belum menjawab; kalau daemon sudah hidup, tidak ada proses baru. Lokasi `explainer-media.exe` diatur di tab **Settings** launcher (kosong = cari di PATH).

UI berbahasa Inggris.

| Halaman | Isi |
|---------|-----|
| Overview | Daemon hidup atau mati, versi, folder data, worker render, hasil `doctor` |
| Narration | Penyedia suara Microsoft (edge-tts) atau ElevenLabs, API key dan kuota akun, pilihan dan contoh suara, model, kecepatan, pola privasi |
| Agents | Apakah Claude Code, Codex, dan Grok sudah mendaftarkan MCP ini, dan snippet untuk mendaftarkannya. Hanya membaca, tidak mengubah konfigurasi agen |
| Activity | Job yang dijalankan agen, progresnya, error terakhir, dan tombol Batalkan |

Jendela frameless dengan tombol minimize, maximize/restore, dan tutup. Tutup menyembunyikan jendela ke tray, supaya notifikasi job gagal tetap muncul; keluar lewat menu **Quit** di ikon tray.

## Cara kerja

```
Aplikasi (Tauri 2 + React)  --HTTP + token-->  daemon :3196  /api/*   (pengaturan, penyedia, job, agen)
                                                              /mcp     (dipakai agen, tidak disentuh aplikasi)
```

- Token API dibaca dari `%LOCALAPPDATA%\explainer-media\api-token`, yang ditulis daemon saat start.
- API key ElevenLabs dikirim sekali ke daemon, diperiksa ke ElevenLabs, lalu disimpan di Windows Credential Manager. Aplikasi tidak menyimpannya.
- Pengaturan yang diubah di aplikasi ditulis daemon ke `settings.json` di folder data dan langsung berlaku untuk panggilan `narrate` berikutnya.

## Pengembangan

Prasyarat Windows: Node 20+, Rust (rustup), Visual Studio Build Tools dengan workload C++, WebView2 (sudah ada di Windows 11).

```sh
npm install
npm run tauri dev       # aplikasi dengan hot reload
npm run dev             # UI saja di browser (http://localhost:1420); proxy Vite menambahkan token daemon
npm run release         # installer NSIS bertanda tangan + latest.json di src-tauri/target/release/bundle/nsis/
```

Ikon aplikasi masih ikon bawaan Tauri (placeholder). Ganti file di `src-tauri/icons/` dengan `npx tauri icon <gambar.png>` setelah ada logo.

## Rilis Windows

1. Samakan versi desktop di `package.json`, `src-tauri/Cargo.toml`, dan `src-tauri/tauri.conf.json`.
2. Jalankan `npm run release` dari PowerShell. Skrip `scripts/release.mjs` mem-build installer, menandatanganinya dengan kunci updater, lalu menulis `latest.json` di folder `bundle/nsis/`.
3. Buat GitHub Release stabil (bukan prerelease) dengan tag `desktop-v<versi>`, lalu unggah `SilverFrame_<versi>_x64-setup.exe` dan `latest.json`.

Launcher memeriksa tag `desktop-v*` dan nama installer untuk menentukan apakah versi baru tersedia. Kalau rilis itu juga punya `latest.json`, launcher menampilkan tombol **Update to v…**. Tombol ini mengunduh installer dari `releases/download/<tag>/latest.json`, memverifikasi signature terhadap `pubkey` di `tauri.conf.json`, menjalankan installer NSIS mode passive, lalu membuka versi baru. Rilis tanpa `latest.json` hanya mendapat tombol **Download installer**. Endpoint sengaja dibentuk dari tag desktop, bukan `releases/latest`, karena repo ini juga merilis daemon.

### Kunci updater

- Private key: `%USERPROFILE%\.tauri\silverframe-updater.key` (tanpa password, di luar repo). Bisa diganti dengan env `TAURI_SIGNING_PRIVATE_KEY` (path atau isi kunci).
- Public key ada di `plugins.updater.pubkey` di `tauri.conf.json`. `requireSignedVersion` aktif, jadi signature mengikat nomor versi dan `latest.json` tidak bisa dipakai untuk downgrade.
- Simpan cadangan private key di tempat aman. Kalau hilang, aplikasi yang sudah terpasang tidak akan menerima update berikutnya. Pengguna harus memasang ulang secara manual dari installer yang memuat public key baru.
- Versi 0.1.1 ke bawah belum punya updater, jadi pindah ke 0.1.2 harus lewat **Download installer** sekali.
