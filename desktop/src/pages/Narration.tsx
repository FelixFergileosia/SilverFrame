import { useEffect, useMemo, useRef, useState } from "react";
import { api, inTauri, type Account, type EdgeVoice, type ElevenVoice, type Model, type Provider, type Settings } from "../api";
import type { Daemon } from "../App";
import { Card, Notice, number, StateView, useLoad, View } from "../ui";

type Values = Record<string, string | number | string[]>;
const RATES = ["-20%", "-10%", "-5%", "+0%", "+5%", "+10%", "+20%"];
const KEY_PAGE = "https://elevenlabs.io/app/settings/api-keys";
const LEAD = "Penyedia suara yang dipakai saat agen memanggil narrate. Agen tetap bisa memilih penyedia lain per panggilan.";

function sampleText(locale: string) {
  return locale.toLowerCase().startsWith("id")
    ? "Begini suara narasi video penjelasan yang akan dibuat agen."
    : "This is how the narration of your explainer video will sound.";
}

async function openExternal(url: string) {
  if (inTauri) {
    const { openUrl } = await import("@tauri-apps/plugin-opener");
    await openUrl(url);
  } else {
    window.open(url, "_blank", "noopener");
  }
}

/** One shared player so only one sample plays at a time. */
function usePlayer() {
  const audio = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState<string | null>(null);
  function play(id: string, url: string) {
    if (!audio.current) {
      audio.current = new Audio();
      audio.current.onended = () => setPlaying(null);
    }
    if (playing === id) {
      audio.current.pause();
      setPlaying(null);
      return;
    }
    audio.current.src = url;
    audio.current.play().then(() => setPlaying(id)).catch(() => setPlaying(null));
  }
  useEffect(() => () => audio.current?.pause(), []);
  return { playing, play };
}

function KeyPanel(props: { provider: Provider; onChange: () => void }) {
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [replacing, setReplacing] = useState(false);
  const fromEnv = props.provider.key_source === "environment";

  async function save() {
    setBusy(true);
    setError(null);
    try {
      await api.put("/api/providers/elevenlabs/key", { api_key: value });
      setValue("");
      setReplacing(false);
      props.onChange();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    try {
      await api.del("/api/providers/elevenlabs/key");
      props.onChange();
    } finally {
      setBusy(false);
    }
  }

  if (props.provider.key_set && !replacing) {
    return (
      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div>API key <span className="mono">{props.provider.key_hint}</span></div>
          <div className="help">{fromEnv ? "Dari variabel lingkungan ELEVENLABS_API_KEY." : "Tersimpan di Windows Credential Manager."}</div>
        </div>
        {!fromEnv && (
          <>
            <button className="btn tiny" onClick={() => setReplacing(true)} disabled={busy}>Ganti</button>
            <button className="btn tiny quiet danger" onClick={remove} disabled={busy}>Hapus</button>
          </>
        )}
      </div>
    );
  }

  return (
    <div className="form">
      <label className="field">
        <span>API key ElevenLabs</span>
        <input className="input mono" type="password" autoComplete="off" value={value}
               onChange={(e) => setValue(e.target.value)} placeholder="sk_..." />
      </label>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        <button className="btn primary" onClick={save} disabled={busy || value.trim().length < 20}>
          {busy ? "Memeriksa key..." : "Periksa dan simpan"}
        </button>
        {replacing && <button className="btn quiet" onClick={() => setReplacing(false)}>Batal</button>}
        <button className="btn quiet" onClick={() => openExternal(KEY_PAGE)}>Buat key di elevenlabs.io</button>
      </div>
      <p className="help">Key diperiksa ke ElevenLabs dulu, lalu disimpan di Windows Credential Manager dan tidak ditampilkan lagi.</p>
      {error && <Notice tone="error"><strong>Key ditolak.</strong> {error}</Notice>}
    </div>
  );
}

function AccountLine() {
  const account = useLoad(() => api.get<Account>("/api/providers/elevenlabs/account"));
  if (account.error) return <Notice tone="warn"><strong>Info akun tidak tersedia.</strong> {account.error.message}</Notice>;
  if (account.loading || !account.data) return <p className="help">Memuat info akun...</p>;
  const a = account.data;
  const used = a.character_count ?? 0;
  const limit = a.character_limit ?? 0;
  const share = limit ? used / limit : 0;
  return (
    <div>
      <div style={{ display: "flex", gap: 8, alignItems: "baseline" }}>
        <span>Paket <strong>{a.tier ?? "?"}</strong>{a.status ? `, ${a.status}` : ""}</span>
        <span className="help" style={{ flex: 1 }}>
          {number.format(used)} / {number.format(limit)} karakter
          {a.next_reset ? `, reset ${new Date(a.next_reset).toLocaleDateString("id-ID", { day: "numeric", month: "short" })}` : ""}
        </span>
        <button className="btn tiny quiet" onClick={account.reload}>Muat ulang</button>
      </div>
      <div className={`meter ${share > 0.85 ? "high" : ""}`} aria-hidden="true"><span style={{ width: `${Math.min(100, share * 100)}%` }} /></div>
    </div>
  );
}

function ElevenVoices(props: { selected: string; onPick: (voice: ElevenVoice) => void; locked: boolean }) {
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const voices = useLoad(() => api.get<{ voices: ElevenVoice[] }>(
    `/api/providers/elevenlabs/voices${query ? `?search=${encodeURIComponent(query)}` : ""}`), [query]);
  const player = usePlayer();
  const [sampleError, setSampleError] = useState<string | null>(null);

  async function listen(voice: ElevenVoice) {
    setSampleError(null);
    if (voice.preview_url) return player.play(voice.voice_id, voice.preview_url);
    try {
      const made = await api.post<{ url: string }>("/api/providers/elevenlabs/preview", { voice: voice.voice_id });
      player.play(voice.voice_id, made.url);
    } catch (err) {
      setSampleError((err as Error).message);
    }
  }

  const list = voices.data?.voices ?? [];
  return (
    <>
      <form className="toolbar" style={{ padding: "8px 12px", margin: 0, borderBottom: "1px solid var(--line)" }}
            onSubmit={(e) => { e.preventDefault(); setQuery(search.trim()); }}>
        <label className="sr-only" htmlFor="voice-search">Cari suara</label>
        <input id="voice-search" className="input" value={search} onChange={(e) => setSearch(e.target.value)}
               placeholder="Cari nama, aksen, atau gaya suara" />
        <button className="btn" type="submit">Cari</button>
      </form>
      {sampleError && <div style={{ padding: "8px 12px" }}><Notice tone="error">{sampleError}</Notice></div>}
      <StateView loading={voices.loading} error={voices.error} onRetry={voices.reload}
                 loadingText="Memuat suara dari akun ElevenLabs..." empty={!list.length}
                 emptyTitle={query ? "Tidak ada suara yang cocok" : "Akun ini belum punya suara"}
                 emptyText={query ? "Coba kata lain, misalnya american, calm, atau narration." : "Tambahkan suara di Voice Library elevenlabs.io, lalu cari lagi."}>
        <div className="voice-table">
          <table className="table">
            <thead><tr><th>Suara</th><th>Ciri</th><th className="shrink" /></tr></thead>
            <tbody>
              {list.map((voice) => {
                const labels = Object.values(voice.labels ?? {}).filter(Boolean).join(", ");
                const chosen = voice.voice_id === props.selected;
                return (
                  <tr key={voice.voice_id} aria-current={chosen}>
                    <td className="shrink"><span className="voice-name">{voice.name}</span></td>
                    <td className="truncate help" style={{ maxWidth: 0 }} title={labels}>{[voice.category, labels].filter(Boolean).join(" · ")}</td>
                    <td className="shrink">
                      <div style={{ display: "flex", gap: 6 }}>
                        <button className="btn tiny" onClick={() => listen(voice)}
                                aria-label={`${player.playing === voice.voice_id ? "Hentikan" : "Dengar"} contoh ${voice.name}`}>
                          {player.playing === voice.voice_id ? "Hentikan" : voice.preview_url ? "Dengar" : "Dengar (pakai kuota)"}
                        </button>
                        <button className={`btn tiny ${chosen ? "" : "primary"}`} disabled={chosen || props.locked}
                                onClick={() => props.onPick(voice)}>{chosen ? "Dipakai" : "Pilih"}</button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </StateView>
    </>
  );
}

function EdgeVoices(props: { voice: string; locked: boolean; onPick: (voice: string) => void }) {
  const voices = useLoad(() => api.get<{ voices: EdgeVoice[] }>("/api/providers/edge/voices"));
  const [locale, setLocale] = useState(props.voice.split("-").slice(0, 2).join("-"));
  const player = usePlayer();
  const [sampleError, setSampleError] = useState<string | null>(null);
  const all = voices.data?.voices ?? [];
  const locales = useMemo(() => Array.from(new Set(all.map((v) => v.locale))).sort(), [all]);
  const shown = all.filter((v) => v.locale === locale);

  async function listen() {
    setSampleError(null);
    try {
      const made = await api.post<{ url: string }>("/api/providers/edge/preview", { voice: props.voice, text: sampleText(locale) });
      player.play(props.voice, made.url);
    } catch (err) {
      setSampleError((err as Error).message);
    }
  }

  return (
    <StateView loading={voices.loading} error={voices.error} onRetry={voices.reload}
               loadingText="Memuat daftar suara Microsoft..." empty={!all.length}
               emptyTitle="Daftar suara kosong" emptyText="Microsoft tidak mengembalikan daftar suara. Periksa koneksi internet, lalu coba lagi.">
      <div className="form">
        <div className="grid-2">
          <label className="field">
            <span>Bahasa dan wilayah</span>
            <select className="input" value={locale} onChange={(e) => setLocale(e.target.value)} disabled={props.locked}>
              {locales.map((code) => <option key={code} value={code}>{code}</option>)}
            </select>
          </label>
          <label className="field">
            <span>Suara</span>
            <select className="input" value={shown.some((v) => v.voice_id === props.voice) ? props.voice : ""}
                    onChange={(e) => props.onPick(e.target.value)} disabled={props.locked}>
              {!shown.some((v) => v.voice_id === props.voice) && <option value="">Pilih suara {locale}</option>}
              {shown.map((v) => <option key={v.voice_id} value={v.voice_id}>{v.voice_id.split("-").slice(2).join("-")} ({v.gender})</option>)}
            </select>
          </label>
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <button className="btn tiny" onClick={listen}>{player.playing === props.voice ? "Hentikan" : "Dengar contoh"}</button>
          <span className="mono help truncate">{props.voice}</span>
        </div>
        {sampleError && <Notice tone="error">{sampleError}</Notice>}
      </div>
    </StateView>
  );
}

function Slider(props: { label: string; help: string; value: number; locked: boolean; onChange: (v: number) => void }) {
  const id = `slider-${props.label.replace(/\s+/g, "-").toLowerCase()}`;
  return (
    <>
      <div className="slider">
        <label htmlFor={id}>{props.label}</label>
        <input id={id} type="range" min={0} max={1} step={0.05} value={props.value} disabled={props.locked}
               onChange={(e) => props.onChange(Number(e.target.value))} />
        <output htmlFor={id}>{props.value.toFixed(2)}</output>
      </div>
      <p className="help slider-help">{props.help}</p>
    </>
  );
}

export default function Narration(props: { daemon: Daemon }) {
  const online = props.daemon.state === "online";
  const loaded = useLoad(async () => {
    const [settings, providers, models] = await Promise.all([
      api.get<Settings>("/api/settings"),
      api.get<{ active: string; providers: Provider[] }>("/api/providers"),
      api.get<{ models: Model[] }>("/api/providers/elevenlabs/models"),
    ]);
    return { settings, providers: providers.providers, models: models.models };
  }, [online]);

  const [draft, setDraft] = useState<Values>({});
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [savedAt, setSavedAt] = useState<number | null>(null);
  const [newPattern, setNewPattern] = useState("");

  useEffect(() => {
    if (loaded.data) setDraft({ ...loaded.data.settings.values });
  }, [loaded.data]);

  const values = loaded.data?.settings.values ?? {};
  const locked = new Set(loaded.data?.settings.locked ?? []);
  const dirty = Object.keys(draft).filter((key) => JSON.stringify(draft[key]) !== JSON.stringify(values[key]));
  const set = (key: string, value: Values[string]) => {
    setSavedAt(null);
    setDraft((d) => ({ ...d, [key]: value }));
  };

  async function save() {
    setSaving(true);
    setSaveError(null);
    try {
      const patch = Object.fromEntries(dirty.map((key) => [key, draft[key]]));
      const updated = await api.put<Settings>("/api/settings", patch);
      loaded.setData(loaded.data ? { ...loaded.data, settings: updated } : loaded.data);
      setSavedAt(Date.now());
    } catch (err) {
      setSaveError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  async function refreshProviders() {
    const providers = await api.get<{ active: string; providers: Provider[] }>("/api/providers");
    loaded.setData(loaded.data ? { ...loaded.data, providers: providers.providers } : loaded.data);
  }

  if (!loaded.data || !("tts_provider" in draft)) {
    return (
      <View title="Narasi" lead={LEAD}>
        <StateView loading={loaded.loading || Boolean(loaded.data)} error={loaded.error} onRetry={loaded.reload}
                   loadingText="Memuat pengaturan narasi..." />
      </View>
    );
  }

  const eleven = loaded.data.providers.find((p) => p.id === "elevenlabs")!;
  const provider = String(draft.tts_provider ?? values.tts_provider);
  const elevenReady = Boolean(eleven.key_set && draft.elevenlabs_voice);
  const providerLocked = locked.has("tts_provider");
  const patterns = (draft.block_patterns as string[]) ?? [];

  const actions = (
    <>
      <span className={`msg ${saveError ? "error" : ""}`} aria-live="polite">
        {saveError ?? (dirty.length ? `${dirty.length} perubahan belum disimpan` : savedAt ? "Tersimpan, berlaku untuk narrate berikutnya" : "")}
      </span>
      <button className="btn quiet" onClick={() => { setDraft({ ...values }); setSaveError(null); }} disabled={saving || !dirty.length}>Batalkan</button>
      <button className="btn primary" onClick={save} disabled={saving || !dirty.length}>{saving ? "Menyimpan..." : "Simpan perubahan"}</button>
    </>
  );

  return (
    <View title="Narasi" lead={LEAD} actions={actions}>
      <div className="cols">
        <div className="stack">
          <Card title="Penyedia" flush note={providerLocked ? "diatur variabel lingkungan" : undefined}>
            <div role="radiogroup" aria-label="Penyedia narasi">
              <button className="choice" role="radio" aria-checked={provider === "edge"} disabled={providerLocked}
                      onClick={() => set("tts_provider", "edge")}>
                <span className="radio" />
                <span className="title">Microsoft {provider === "edge" && <span className="state">Dipakai</span>}</span>
                <p>Suara Edge Read Aloud lewat edge-tts. Gratis tanpa akun. Endpoint tidak resmi, jadi klip kadang gagal lalu diulang otomatis.</p>
              </button>
              <button className="choice" role="radio" aria-checked={provider === "elevenlabs"}
                      disabled={providerLocked || !elevenReady} onClick={() => set("tts_provider", "elevenlabs")}>
                <span className="radio" />
                <span className="title">
                  ElevenLabs
                  {provider === "elevenlabs"
                    ? <span className="state">Dipakai</span>
                    : !elevenReady && <span className="state wait">{eleven.key_set ? "Pilih suara dulu" : "Perlu API key"}</span>}
                </span>
                <p>API berbayar dengan akun. Suara lebih natural; setiap karakter narasi dihitung dari kuota paket.</p>
              </button>
            </div>
          </Card>

          <Card title="Microsoft" note="juga cadangan untuk allow_fallback_voice">
            <EdgeVoices voice={String(draft.default_voice)} locked={locked.has("default_voice")} onPick={(v) => set("default_voice", v)} />
          </Card>

          <Card title="Kecepatan bicara" note="kedua penyedia">
            <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
              <label className="sr-only" htmlFor="rate">Kecepatan bicara</label>
              <select id="rate" className="input" style={{ maxWidth: 160 }} value={String(draft.default_rate)}
                      disabled={locked.has("default_rate")} onChange={(e) => set("default_rate", e.target.value)}>
                {RATES.map((r) => <option key={r} value={r}>{r === "+0%" ? "Normal (+0%)" : r}</option>)}
              </select>
              <span className="help">ElevenLabs menerima 70% sampai 120%.</span>
            </div>
          </Card>

          <Card title="Privasi" note="ditolak sebelum dikirim ke penyedia">
            <div className="form">
              <p className="help">Kalimat yang memuat host internal, IP privat, email, token, atau pola di bawah ini tidak dikirim.</p>
              <div>
                {patterns.length === 0 && <p className="help">Belum ada pola tambahan. Aturan bawaan tetap berlaku.</p>}
                {patterns.map((pattern, index) => (
                  <div className="pattern-row" key={`${pattern}-${index}`}>
                    <code>{pattern}</code>
                    <button className="btn tiny quiet danger" disabled={locked.has("block_patterns")}
                            onClick={() => set("block_patterns", patterns.filter((_, i) => i !== index))}>Hapus</button>
                  </div>
                ))}
              </div>
              <form style={{ display: "flex", gap: 8 }}
                    onSubmit={(e) => { e.preventDefault(); if (newPattern.trim()) { set("block_patterns", [...patterns, newPattern.trim()]); setNewPattern(""); } }}>
                <label className="sr-only" htmlFor="new-pattern">Pola baru (regular expression)</label>
                <input id="new-pattern" className="input mono" value={newPattern} onChange={(e) => setNewPattern(e.target.value)}
                       placeholder="(?i)\bnama-proyek-internal\b" disabled={locked.has("block_patterns")} />
                <button className="btn" type="submit" disabled={!newPattern.trim()}>Tambah pola</button>
              </form>
            </div>
          </Card>
        </div>

        <div className="stack">
          <Card title="ElevenLabs: akun">
            <div className="form">
              <KeyPanel provider={eleven} onChange={refreshProviders} />
              {eleven.key_set && <AccountLine />}
            </div>
          </Card>

          {eleven.key_set ? (
            <>
              <Card title="ElevenLabs: suara" flush
                    note={draft.elevenlabs_voice ? `dipakai: ${String(draft.elevenlabs_voice_name || draft.elevenlabs_voice)}` : "belum ada suara terpilih"}>
                <ElevenVoices selected={String(draft.elevenlabs_voice ?? "")} locked={locked.has("elevenlabs_voice")}
                              onPick={(voice) => { setSavedAt(null); setDraft((d) => ({ ...d, elevenlabs_voice: voice.voice_id, elevenlabs_voice_name: voice.name })); }} />
              </Card>
              <Card title="ElevenLabs: model dan gaya">
                <div className="form">
                  <div className="grid-2">
                    <label className="field">
                      <span>Model</span>
                      <select className="input" value={String(draft.elevenlabs_model)} disabled={locked.has("elevenlabs_model")}
                              onChange={(e) => set("elevenlabs_model", e.target.value)}>
                        {loaded.data.models.map((m) => <option key={m.model_id} value={m.model_id}>{m.name}</option>)}
                      </select>
                    </label>
                    <label className="field">
                      <span>Bahasa narasi</span>
                      <select className="input" value={String(draft.elevenlabs_language ?? "")} disabled={locked.has("elevenlabs_language")}
                              onChange={(e) => set("elevenlabs_language", e.target.value)}>
                        <option value="">Otomatis dari teks</option>
                        <option value="en">Inggris (en)</option>
                        <option value="id">Indonesia (id)</option>
                      </select>
                    </label>
                  </div>
                  <p className="help">{loaded.data.models.find((m) => m.model_id === draft.elevenlabs_model)?.note}</p>
                  <Slider label="Stabilitas" value={Number(draft.elevenlabs_stability)} locked={locked.has("elevenlabs_stability")}
                          help="Rendah: lebih ekspresif. Tinggi: lebih datar dan konsisten antar kalimat."
                          onChange={(v) => set("elevenlabs_stability", v)} />
                  <Slider label="Kemiripan" value={Number(draft.elevenlabs_similarity)} locked={locked.has("elevenlabs_similarity")}
                          help="Seberapa dekat hasilnya dengan suara asli." onChange={(v) => set("elevenlabs_similarity", v)} />
                  <Slider label="Gaya" value={Number(draft.elevenlabs_style)} locked={locked.has("elevenlabs_style")}
                          help="Melebih-lebihkan gaya bicara. 0 paling stabil untuk narasi panjang." onChange={(v) => set("elevenlabs_style", v)} />
                </div>
              </Card>
            </>
          ) : (
            <Card title="ElevenLabs: suara dan model">
              <p className="help">Simpan API key dulu. Setelah itu daftar suara akun, model, dan pengaturan gaya muncul di sini.</p>
            </Card>
          )}
        </div>
      </div>
    </View>
  );
}
