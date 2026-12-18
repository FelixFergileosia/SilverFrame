# SilverFrame

Daemon MCP lokal yang membantu agen AI (Claude, Codex, Grok) membuat video explainer. Ia mengerjakan bagian mekanis: perkiraan timing, rekaman narasi, still, cek layout, dan render MP4. Isi dan gaya film (naskah `beats.json` dan adegan `scene.html`) diputuskan agen dan skill-nya, bukan service ini.

Setiap orang menjalankan daemon-nya sendiri di laptop masing-masing. Daemon hanya mendengarkan `127.0.0.1`, jadi tidak dipasang di server bersama.

## Yang dikerjakan

| Tool | Sifat | Hasil |
|------|-------|-------|
| `draft_timing` | sinkron | `timing.js` perkiraan (2,6 kata/dtk), supaya adegan bisa dibangun sebelum ada suara |
| `narrate` | job | `timing.js`, `narration.wav`, `narration.srt` dari panjang klip asli |
| `check_layout` | job | tabrakan, zona subtitle, kotak terpotong tepi frame, teks terpotong, `pageerror` |
| `stills` | job | PNG per waktu + lembar kontak 2×3 |
| `render` | job | MP4 H.264/AAC, salinan `.srt`, dua frame dari file |
| `job_status` | sinkron | state, progres, error terakhir, hasil |
| `jobs` | sinkron | daftar job (tanpa hasil) + ukuran cache |
| `cancel` | sinkron | hentikan job dan proses anaknya |
| `failure_report` | sinkron | percobaan TTS per kelas error, plus petunjuk per kelas |
| `doctor` | sinkron | cek edge-tts, ffmpeg, Chromium, font, folder data |

Aplikasi desktop Windows di [`desktop/`](desktop/README.md) adalah panel kendali untuk manusia: pindah penyedia narasi, API key ElevenLabs, status daemon, koneksi agen, dan job yang sedang berjalan.

## Prasyarat

- Python 3.11+
- ffmpeg dan ffprobe di PATH (atau set path-nya di config)
- Koneksi internet ke `speech.platform.bing.com` untuk narasi
- Windows, macOS, atau Linux

## Instalasi

Dengan [uv](https://docs.astral.sh/uv/) (disarankan), dari folder repo ini atau dari URL Git-nya:

```sh
uv tool install .                      # atau: uv tool install git+<url-repo>
explainer-media doctor                 # ikuti baris "fix:" yang muncul
```

`doctor` menyebut perintah persis untuk memasang Chromium Playwright di environment yang dipakai daemon, misalnya:

```sh
"<python dari tool>" -m playwright install chromium
```

Tanpa uv, gunakan venv biasa:

```sh
python -m venv .venv
.venv/bin/pip install .                # Windows: .venv\Scripts\pip install .
.venv/bin/python -m playwright install chromium
.venv/bin/explainer-media doctor --smoke
```

`doctor --smoke` merender film contoh bawaan dari awal sampai MP4 di folder sementara. Tidak ada teks yang dikirim ke Microsoft.

## Menjalankan

```sh
explainer-media serve
```

MCP ada di `http://127.0.0.1:3196/mcp`, health di `GET /health` (versi, uptime, job aktif per tool, `logical_cpus`, `render_workers`).

Dari checkout repo: `run-explainer-media.ps1` (Windows) atau `run-explainer-media.sh` (macOS/Linux).

`explainer-media start` menyalakan daemon di latar belakang (tanpa jendela, log ke `daemon.log` di folder data) kalau port belum menjawab, lalu keluar. Proses daemon lepas dari pemanggilnya, jadi tetap hidup setelah agen atau terminal ditutup.

Supaya hidup setiap login:

- Windows: `install-login-task.ps1` mendaftarkan scheduled task `ExplainerMedia` (`pythonw -m explainer_media start`).
- macOS: LaunchAgent dengan `ProgramArguments` = `explainer-media serve`.
- Linux: systemd user unit dengan `ExecStart=%h/.local/bin/explainer-media serve`, lalu `systemctl --user enable --now explainer-media`.

## Mendaftarkan ke klien MCP

Daftarkan lewat `connect`: server MCP stdio yang menyalakan daemon kalau belum hidup lalu meneruskan setiap pesan ke `/mcp`. Klien tidak lagi gagal connect hanya karena daemon belum dinyalakan, dan daemon yang restart di tengah sesi cukup membuat satu request diulang (daemon stateless lewat HTTP).

Claude Code:

```sh
claude mcp add --scope user explainer-media -- "C:\path	o\.venv\Scripts\python.exe" -m explainer_media connect
```

Codex (`~/.codex/config.toml`) atau Grok (`~/.grok/config.toml`):

```toml
[mcp_servers.explainer-media]
command = 'C:\path	o\.venv\Scripts\python.exe'
args = ["-m", "explainer_media", "connect"]
enabled = true
startup_timeout_sec = 45
tool_timeout_sec = 60
```

`startup_timeout_sec` memberi waktu daemon menyala (±5 dtk). Halaman Agents di aplikasi desktop menampilkan cuplikan ini dengan path Python yang sedang menjalankan daemon. Pendaftaran lama lewat URL (`http://127.0.0.1:3196/mcp`) tetap jalan, tapi gagal connect kalau daemon belum hidup saat sesi agen dimulai.

## Penyedia narasi

| Penyedia | `tts_provider` | Catatan |
|----------|----------------|---------|
| Microsoft | `edge` (default) | Suara Edge Read Aloud lewat edge-tts. Gratis tanpa akun. Endpoint tidak resmi, jadi klip kadang gagal lalu diulang. |
| ElevenLabs | `elevenlabs` | API berbayar. Perlu API key dan `elevenlabs_voice` (voice_id). Karakter narasi dihitung dari kuota paket. |

Penyedia dipilih di aplikasi desktop (halaman Narasi), di `config.toml`, atau per panggilan dengan argumen `provider` pada `narrate`. Untuk ElevenLabs:

- API key disimpan di keyring OS (Windows Credential Manager, macOS Keychain, Secret Service), bukan di file. `ELEVENLABS_API_KEY` mengalahkan keyring.
- Satu request per kalimat ke `POST /v1/text-to-speech/{voice_id}`, dengan `previous_text`/`next_text` supaya intonasi antar kalimat tetap menyambung (tidak dikirim untuk model v3/v4).
- Key ditolak, kuota habis, atau voice_id salah langsung menggagalkan job dengan petunjuk, tanpa mengulang. Error 429 dan 5xx diulang seperti biasa.
- Klip di-cache per teks + suara + rate + model + pengaturan suara. Klip Microsoft memakai kunci lama, jadi cache lama tetap terpakai.

## Kontrak folder kerja

Setiap film satu folder. Semua tool menerima path absolutnya sebagai `work_dir`.

```
film/
  beats.json      naskah, ditulis agen/manusia
  scene.html      adegan, ditulis agen/manusia
  timing.js       ditulis draft_timing atau narrate
  narration.wav   ditulis narrate
  narration.srt   ditulis narrate
```

`beats.json`:

```json
[
  {"id": "hook", "s": [
    {"sub": "Every request carries a short-lived ticket."},
    {"sub": "Teks subtitle.", "say": "bentuk yang diucapkan (opsional)", "pause_after": 0.4}
  ]}
]
```

- `sub`: teks subtitle, sekaligus teks yang diucapkan kalau tidak ada `say`.
- `say`: bentuk lisan, misalnya `"J W T"` untuk `"JWT"`.
- `pause_after`: jeda setelah kalimat (detik). Default 0,2, atau 0,75 untuk kalimat terakhir beat.
- `flow`, `steps` (beat) dan `step` (kalimat) diteruskan ke `timing.js` apa adanya untuk dibaca adegan.

`timing.js`:

```js
window.TIMING = {"total": 9.9, "beats": [{"id": "hook", "start": 0.6, "end": 6.8,
  "s": [{"start": 0.6, "end": 3.3, "sub": "..."}]}]};
```

`scene.html` wajib:

1. Memuat `timing.js`.
2. Mendefinisikan fungsi global `seek(t)` yang menggambar frame pada detik `t` hanya dari state (tanpa animasi berjalan sendiri).
3. Men-set `window.READY = true` setelah font termuat (`document.fonts.ready`).
4. Didesain untuk viewport 1920×1080. Kotak yang harus terbaca berada di atas y = 930 (zona subtitle).

Font Roboto dan JetBrains Mono tersedia di `http://127.0.0.1:3196/fonts/fonts.css`. Permintaan ke `fonts.googleapis.com` dialihkan ke salinan lokal yang sama, jadi render tidak bergantung internet.

Contoh lengkap yang berfungsi:

```sh
explainer-media example ./film-contoh
```

## Alur kerja

1. `draft_timing`, lalu bangun `scene.html` dengan timing perkiraan.
2. `check_layout` dan `stills` dengan `mode: "gate"`. Perbaiki adegan, ulangi.
3. `narrate`. Hasil `partial` berarti ada klip kosong; panggil lagi dengan argumen yang sama untuk melanjutkan.
4. `check_layout` dan `stills` lagi, karena timing asli berbeda dari perkiraan.
5. `render` ke path `.mp4` absolut. `range: "120-140"` merender ulang hanya chunk yang bersinggungan (butuh render penuh sebelumnya). Kalau hasilnya `range_patched`, render penuh sekali lagi sebelum diserahkan.

Narasi dan gambar berjalan di dua antrean terpisah. Selama `narrate` menunggu Microsoft, `stills`, `check_layout`, dan `render` tetap jalan.

Poll `job_status` sampai state `succeeded`, `partial`, `failed`, atau `cancelled`. State lain: `queued`, `running`, `stalled`. Job yang `running` atau `stalled` saat daemon mati diantrikan lagi saat start dan dilanjutkan dari klip atau chunk yang sudah selesai.

### check_layout

Mengukur kotak lewat `getBoundingClientRect` pada elemen `.callout`, `.card`, `.artifact`, `.head`, `h1`, `.headline`, `.node`, `.badge`, `.steps`, `.step`, `.step-panel`, `#steps`, dan apa pun yang diberi atribut `data-layout`.

Yang dilewati, supaya laporan berisi masalah yang terlihat penonton:

- Elemen dengan opacity efektif (dikalikan sampai ke ancestor) di bawah 0,35, yaitu latar yang di-dim.
- Elemen yang seluruhnya di luar frame (di luar kamera saat zoom). Elemen yang terpotong sebagian tetap dilaporkan.
- Elemen di dalam `[data-layout-ignore]`, untuk tumpukan yang disengaja (badge yang ditempel ke tepi kartu, dsb).

Satu masalah yang muncul di banyak waktu dilaporkan sekali dengan daftar `times`. Rincian per waktu ditulis ke `layout-report.json` di folder kerja. `check_layout` tidak menilai pacing, apakah gambar menjelaskan dirinya, warna/kontras, atau fakta; itu tugas still dan playback.

## Privasi

Teks narasi adalah satu-satunya data yang meninggalkan laptop, ke penyedia yang dipilih (Microsoft atau ElevenLabs). Sebelum mengirim, pemindai menolak kalimat yang memuat:

- hostname internal (`*.lan`, `*.local`, `*.internal`, `*.intranet`, `*.corp`, `*.home.arpa`)
- IP privat (10/8, 172.16/12, 192.168/16) dan URL internal
- token (JWT, `ghp_`, `glpat-`, `sk-`, `hvs.`, `AKIA`, `AIza`, hex ≥ 48 karakter), private key, email
- pola tambahan dari `block_patterns` di config

Penolakan adalah error tool yang menyebut beat, nomor kalimat, aturan, dan potongan teks (token disamarkan). Tulis ulang kalimatnya, beri `say` yang aman, atau kirim `allow_sensitive: true` kalau teks itu memang boleh keluar.

Daemon tidak membaca kredensial. Teks narasi tersimpan hanya di folder data lokal (SQLite job dan cache klip).

## Konfigurasi

Urutan: default → `config.toml` → `settings.json` (ditulis aplikasi desktop) → variabel `EXPLAINER_MEDIA_*`. Nilai dari variabel lingkungan dikunci di aplikasi.

Lokasi `config.toml`: `EXPLAINER_MEDIA_CONFIG`, atau di folder data:

| OS | Folder data default |
|----|---------------------|
| Windows | `%LOCALAPPDATA%\explainer-media` |
| macOS | `~/Library/Application Support/explainer-media` |
| Linux | `$XDG_DATA_HOME/explainer-media` (default `~/.local/share/explainer-media`) |

Contoh `config.toml`:

```toml
voice = "en-US-AndrewMultilingualNeural"
fallback_voice = "en-US-AndrewNeural"
rate = "+0%"
render_workers = 2
cache_limit_bytes = 5368709120
ffmpeg = "C:/tools/ffmpeg/bin/ffmpeg.exe"
ffprobe = "C:/tools/ffmpeg/bin/ffprobe.exe"
block_patterns = ['(?i)\bproject falcon\b', '\bacme-internal\b']
```

Kunci yang salah ketik ditolak saat start dengan namanya.

| Kunci config | Variabel | Default |
|--------------|----------|---------|
| `port` | `EXPLAINER_MEDIA_PORT` | `3196` |
| `host` | `EXPLAINER_MEDIA_HOST` | `127.0.0.1` (selain loopback ditolak) |
| `data_dir` | `EXPLAINER_MEDIA_DATA` | lihat tabel OS |
| `voice` | `EXPLAINER_MEDIA_VOICE` | `en-US-AndrewMultilingualNeural` |
| `fallback_voice` | `EXPLAINER_MEDIA_FALLBACK_VOICE` | `en-US-AndrewNeural` |
| `rate` | `EXPLAINER_MEDIA_RATE` | `+0%` |
| `edge_tts` | `EXPLAINER_MEDIA_EDGE_TTS` | edge-tts dari Python daemon (`python -m edge_tts`) |
| `ffmpeg` / `ffprobe` | `EXPLAINER_MEDIA_FFMPEG` / `EXPLAINER_MEDIA_FFPROBE` | dari PATH |
| `tts_timeout` | `EXPLAINER_MEDIA_TTS_TIMEOUT` | 40 dtk per klip |
| `tts_attempts` | `EXPLAINER_MEDIA_TTS_ATTEMPTS` | 8 per klip |
| `circuit_pause` | `EXPLAINER_MEDIA_CIRCUIT_PAUSE` | 60 dtk setelah 6 gagal beruntun |
| `render_workers` | `EXPLAINER_MEDIA_RENDER_WORKERS` | 2 |
| `jpeg_quality` | `EXPLAINER_MEDIA_JPEG_QUALITY` | 93 |
| `cache_limit_bytes` | `EXPLAINER_MEDIA_CACHE_LIMIT_BYTES` | 5 GiB |
| `tts_provider` | `EXPLAINER_MEDIA_TTS_PROVIDER` | `edge` |
| `elevenlabs_voice` | `EXPLAINER_MEDIA_ELEVENLABS_VOICE` | kosong (pilih di aplikasi) |
| `elevenlabs_model` | `EXPLAINER_MEDIA_ELEVENLABS_MODEL` | `eleven_multilingual_v2` |
| `elevenlabs_language` | – | kosong (otomatis dari teks) |
| `elevenlabs_stability` / `_similarity` / `_style` | – | 0,5 / 0,75 / 0 |
| `block_patterns` | – | `[]` |
| `max_times` | – | 300 waktu per panggilan stills/check_layout |
| `log_retention_days` | – | 30 |

Path edge-tts sengaja tidak dicari dari PATH: di mesin yang punya beberapa venv, PATH bisa menemukan edge-tts lama yang ditolak Microsoft dengan 403.

## Cache dan kunci job

- Kunci job = sha256 dari isi file, parameter, versi tool, dan `work_dir`. Panggilan yang sama mengembalikan job yang sama. Job `partial`, `failed`, atau `cancelled` diantrikan ulang.
- Klip suara dikunci oleh teks + suara + rate, jadi kalimat yang tidak berubah tidak direkam ulang, juga di film lain.
- Frame dan chunk video dikunci oleh isi semua file adegan. Mengedit `scene.html` membuat semua chunk baru; `range` hanya mempercepat iterasi.
- File adegan di-hash saat tool dipanggil. Kalau file diedit sebelum job selesai, job gagal dengan pesan `scene files changed` dan tidak ada yang masuk cache dari file yang berubah. Panggil lagi.
- Cache LRU 5 GiB, ditulis lewat rename atomik. SQLite dan log job ada di folder data; log lebih tua dari 30 hari dihapus saat start.

## Suara

Satu proses edge-tts per klip, timeout 40 dtk, jeda 4 → 10 → 20 dtk, paling banyak 8 percobaan. Klip yang habis percobaannya dibiarkan kosong; job berakhir `partial` dengan `next` dan `hint`. Enam kegagalan beruntun menjeda antrean narasi 60 dtk. Watchdog: 90 dtk tanpa progres untuk `narrate`, 120 dtk untuk gambar. Suara cadangan hanya dipakai kalau `allow_fallback_voice: true`.

Impor log percobaan lama ke `failure_report`:

```sh
explainer-media import-attempts attempts.tsv en-US-AndrewMultilingualNeural
```

## Render

Chromium (Playwright) 1920×1080, JPEG 93, `libx264` preset medium CRF 18, AAC 160k. Tiap worker menjalankan Chromium dan encoder sendiri untuk satu chunk.

`workers` di tool `render` menentukan jumlah worker untuk render itu (1 sampai jumlah CPU logis mesin; `doctor` dan `/health` menyebut angkanya). Tanpa `workers`, dipakai setting `render_workers`. Agen menanyakan angka ini ke pengguna sebelum setiap render. Jumlah worker tidak mengubah hasil, jadi permintaan ulang dengan worker lain mengembalikan job yang sama.

`draft=true` membuat salinan review: layout 1920×1080 dirender ke 960×540, paling banyak 15 fps, encode `veryfast`. Draft tidak memakai `range` dan tidak dicatat sebagai render sebelumnya, jadi tidak tercampur ke render `range` berikutnya. Tulis draft di folder kerja, bukan ke path pengiriman. Chunk 10 dtk berisi video saja; narasi di-mux di akhir. Jumlah frame `int(total × fps)`, dan hasil diverifikasi: satu stream h264, satu aac, durasi dalam 0,05 dtk dari `TIMING.total`.

Patokan di satu laptop (film 292 dtk, 30 fps): render penuh 489 dtk, render ulang dari cache ±6 dtk, `range` dua chunk 32 dtk.

## API untuk aplikasi desktop

Selain `/mcp`, daemon melayani `/api/*` untuk panel kendali: status, doctor, job (lihat dan batalkan), pengaturan, penyedia (key, akun, suara, model, contoh suara), dan status pendaftaran agen. API ini tidak punya rute untuk membuat film. Pengamanannya:

- Header `Host` harus `127.0.0.1:<port>` atau `localhost:<port>`.
- Header `X-Explainer-Token` harus sama dengan isi `api-token` di folder data (dibuat saat daemon pertama kali start).
- CORS hanya untuk origin aplikasi Tauri dan dev server Vite. Contoh suara dilayani lewat URL bertanda tangan HMAC.

## Masalah umum

| Gejala | Sebab dan solusi |
|--------|------------------|
| `narrate` gagal `WSServerHandshakeError` 403 | edge-tts terlalu lama. `explainer-media doctor`, lalu upgrade edge-tts di environment daemon. |
| `NoAudioReceived` berulang | Suara Multilingual sering begini. Panggil `narrate` lagi, atau pakai `allow_fallback_voice: true`. |
| `scene.html did not set window.READY` | Skrip adegan error sebelum READY, atau READY tidak pernah di-set. Pesan job memuat `pageerror` kalau ada. |
| `scene.html must define a global function seek(t)` | `seek` dideklarasikan di dalam modul atau closure; jadikan global. |
| `scene files changed after this job was queued` | Adegan diedit saat job masih antre/jalan. Panggil tool lagi. |
| `narration rejected before sending` | Lihat bagian Privasi. |
| `ElevenLabs refused the key` / `quota_exceeded` | Periksa key dan kuota di halaman Narasi aplikasi desktop, atau pindah ke Microsoft. |
| Font berbeda di hasil | Pastikan adegan memakai `fonts.css` daemon atau Google Fonts (dialihkan ke lokal). |

## Pengembangan

```sh
pip install -e ".[dev]"
python -m pytest tests -q
```

Tes memakai ffmpeg dan Chromium sungguhan, tanpa jaringan dan tanpa TTS.

## Lisensi

Kode: MIT (lihat `LICENSE`). Font Roboto (Apache 2.0) dan JetBrains Mono (SIL OFL 1.1) ada di `explainer_media/fonts/` bersama teks lisensinya.
