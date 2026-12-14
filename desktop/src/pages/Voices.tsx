import { useEffect, useMemo, useRef, useState } from "react";
import { api, type EdgeVoice, type ElevenVoice } from "../api";
import { Card, Notice, StateView, useLoad } from "../ui";
import { Icon } from "../icons";

function sampleText(locale: string) {
  return locale.toLowerCase().startsWith("id")
    ? "Begini suara narasi video penjelasan yang akan dibuat agen."
    : "This is how the narration of your explainer video will sound.";
}

function usePlayer() {
  const audio = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => () => {
    audio.current?.pause();
    audio.current = null;
  }, []);

  async function toggle(id: string, getUrl: () => Promise<string>) {
    audio.current?.pause();
    setPlaying(null);
    setError("");
    if (id === playing) return;
    const player = new Audio();
    audio.current = player;
    player.onended = () => {
      if (audio.current === player) setPlaying(null);
    };
    setLoading(true);
    try {
      const url = await getUrl();
      if (audio.current !== player) return;
      player.src = url;
      await player.play();
      setPlaying(id);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }
  return { playing, loading, error, toggle };
}

type Player = ReturnType<typeof usePlayer>;

function ElevenVoices(props: { selected: string; onPick: (voice: ElevenVoice) => void; locked: boolean; player: Player }) {
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const voices = useLoad(() => api.get<{ voices: ElevenVoice[] }>(
    "/api/providers/elevenlabs/voices" + (query ? "?search=" + encodeURIComponent(query) : "")), [query]);
  const { player } = props;

  function listen(voice: ElevenVoice) {
    return player.toggle(voice.voice_id, async () => {
      if (voice.preview_url) return voice.preview_url;
      const made = await api.post<{ url: string }>("/api/providers/elevenlabs/preview", { voice: voice.voice_id });
      return made.url;
    });
  }

  const list = voices.data?.voices ?? [];
  return (
    <>
      <form className="row search" onSubmit={(event) => { event.preventDefault(); setQuery(search.trim()); }}>
        <Icon name="search" />
        <input aria-label="Cari suara" value={search} onChange={(e) => setSearch(e.target.value)}
               placeholder="Cari nama, aksen, atau gaya…" />
        <button className="btn">Cari</button>
      </form>
      <StateView loading={voices.loading} error={voices.error} onRetry={voices.reload}
                 loadingText="Memuat suara dari akun ElevenLabs..." empty={!list.length}
                 emptyTitle={query ? "Tidak ada suara yang cocok" : "Akun ini belum punya suara"}
                 emptyText={query ? "Coba kata lain, misalnya american, calm, atau narration." : "Tambahkan suara di Voice Library elevenlabs.io, lalu cari lagi."}>
        <div className="list">
          {list.map((voice) => {
            const chosen = voice.voice_id === props.selected;
            const playing = player.playing === voice.voice_id;
            return (
              <div className="row voice" key={voice.voice_id} aria-current={chosen}>
                <span className="avatar">{voice.name[0]}</span>
                <div className="grow">
                  <strong>{voice.name}</strong> <span className="help">{voice.category}</span>
                  <p className="help">{Object.values(voice.labels ?? {}).filter(Boolean).join(" · ")}</p>
                </div>
                <button className="btn" onClick={() => listen(voice)} disabled={player.loading}
                        aria-label={(playing ? "Hentikan" : "Dengar") + " contoh " + voice.name}>
                  <Icon name="play" />{playing ? "Hentikan" : voice.preview_url ? "Dengar" : "Dengar (pakai kuota)"}
                </button>
                <button className={chosen ? "btn quiet" : "btn primary"} disabled={chosen || props.locked}
                        onClick={() => props.onPick(voice)}>{chosen ? "Dipilih" : "Pilih"}</button>
              </div>
            );
          })}
        </div>
      </StateView>
    </>
  );
}

function EdgeVoices(props: { voice: string; locked: boolean; onPick: (voice: string) => void; player: Player }) {
  const voices = useLoad(() => api.get<{ voices: EdgeVoice[] }>("/api/providers/edge/voices"));
  const [locale, setLocale] = useState(props.voice.split("-").slice(0, 2).join("-"));
  useEffect(() => setLocale(props.voice.split("-").slice(0, 2).join("-")), [props.voice]);
  const { player } = props;
  const all = voices.data?.voices ?? [];
  const locales = useMemo(() => Array.from(new Set(all.map((v) => v.locale))).sort(), [all]);
  const shown = all.filter((v) => v.locale === locale);
  const selected = shown.some((v) => v.voice_id === props.voice);

  function listen() {
    return player.toggle(props.voice, async () => {
      const made = await api.post<{ url: string }>("/api/providers/edge/preview", { voice: props.voice, text: sampleText(locale) });
      return made.url;
    });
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
            <select className="input" value={selected ? props.voice : ""}
                    onChange={(e) => props.onPick(e.target.value)} disabled={props.locked}>
              {!selected && <option value="">Pilih suara {locale}</option>}
              {shown.map((v) => <option key={v.voice_id} value={v.voice_id}>{v.voice_id.split("-").slice(2).join("-")} ({v.gender})</option>)}
            </select>
          </label>
        </div>
        <div className="row">
          <button className="btn" onClick={listen} disabled={player.loading || !selected}><Icon name="play" />{player.playing === props.voice ? "Hentikan" : "Dengar contoh"}</button>
          <span className="mono help truncate">{props.voice}</span>
        </div>
      </div>
    </StateView>
  );
}

export default function Voices(props: {
  microsoft: string;
  elevenId: string;
  elevenName: string;
  hasKey: boolean;
  locked: Set<string>;
  onMicrosoft: (voice: string) => void;
  onEleven: (voice: ElevenVoice) => void;
}) {
  const player = usePlayer();
  return (
    <div className="stack">
      {(player.error || player.loading) && (
        <div className="preview-status">
          {player.error ? <Notice tone="error">{player.error}</Notice> : <span role="status">Memuat contoh suara…</span>}
        </div>
      )}
      <Card title="Suara Microsoft" note="Tetap tersedia untuk fallback yang didukung.">
        <EdgeVoices voice={props.microsoft} locked={props.locked.has("default_voice")} onPick={props.onMicrosoft} player={player} />
      </Card>
      <Card title="Perpustakaan suara ElevenLabs" note="Temukan suara berdasarkan nama, aksen, atau gaya."
            tools={props.elevenId && <span className="badge ok">Dipilih · {props.elevenName || props.elevenId}</span>}>
        {props.hasKey ? (
          <ElevenVoices selected={props.elevenId} player={player} onPick={props.onEleven}
                        locked={props.locked.has("elevenlabs_voice") || props.locked.has("elevenlabs_voice_name")} />
        ) : <p>Simpan API key di tab Penyedia untuk memuat daftar suara.</p>}
      </Card>
    </div>
  );
}
