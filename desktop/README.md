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
npm run tauri build     # installer NSIS per pengguna di src-tauri/target/release/bundle/nsis/
```

Ikon aplikasi masih ikon bawaan Tauri (placeholder). Ganti file di `src-tauri/icons/` dengan `npx tauri icon <gambar.png>` setelah ada logo.

## Rilis Windows

Samakan versi desktop di `package.json`, `src-tauri/Cargo.toml`, dan `src-tauri/tauri.conf.json`. Jalankan `npm run tauri build`, lalu unggah `SilverFrame_<versi>_x64-setup.exe` ke GitHub Release stabil dengan tag `desktop-v<versi>`. Launcher memeriksa nama tag dan nama installer ini untuk menentukan apakah versi baru tersedia.
