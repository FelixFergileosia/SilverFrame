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
        <input aria-label="Search voices" value={search} onChange={(e) => setSearch(e.target.value)}
               placeholder="Search by name, accent, or style…" />
        <button className="btn">Search</button>
      </form>
      <StateView loading={voices.loading} error={voices.error} onRetry={voices.reload}
                 loadingText="Loading voices from the ElevenLabs account..." empty={!list.length}
                 emptyTitle={query ? "No matching voices" : "This account has no voices yet"}
                 emptyText={query ? "Try another word, such as american, calm, or narration." : "Add voices from the Voice Library at elevenlabs.io, then search again."}>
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
                        aria-label={(playing ? "Stop" : "Play") + " sample of " + voice.name}>
                  <Icon name="play" />{playing ? "Stop" : voice.preview_url ? "Listen" : "Listen (uses quota)"}
                </button>
                <button className={chosen ? "btn quiet" : "btn primary"} disabled={chosen || props.locked}
                        onClick={() => props.onPick(voice)}>{chosen ? "Selected" : "Select"}</button>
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
               loadingText="Loading Microsoft voices..." empty={!all.length}
               emptyTitle="The voice list is empty" emptyText="Microsoft returned no voices. Check the internet connection, then try again.">
      <div className="form">
        <div className="grid-2">
          <label className="field">
            <span>Language and region</span>
            <select className="input" value={locale} onChange={(e) => setLocale(e.target.value)} disabled={props.locked}>
              {locales.map((code) => <option key={code} value={code}>{code}</option>)}
            </select>
          </label>
          <label className="field">
            <span>Voice</span>
            <select className="input" value={selected ? props.voice : ""}
                    onChange={(e) => props.onPick(e.target.value)} disabled={props.locked}>
              {!selected && <option value="">Choose a {locale} voice</option>}
              {shown.map((v) => <option key={v.voice_id} value={v.voice_id}>{v.voice_id.split("-").slice(2).join("-")} ({v.gender})</option>)}
            </select>
          </label>
        </div>
        <div className="row">
          <button className="btn" onClick={listen} disabled={player.loading || !selected}><Icon name="play" />{player.playing === props.voice ? "Stop" : "Play sample"}</button>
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
          {player.error ? <Notice tone="error">{player.error}</Notice> : <span role="status">Loading voice sample…</span>}
        </div>
      )}
      <Card title="Microsoft voices" note="Stays available as a supported fallback.">
        <EdgeVoices voice={props.microsoft} locked={props.locked.has("default_voice")} onPick={props.onMicrosoft} player={player} />
      </Card>
      <Card title="ElevenLabs voice library" note="Find voices by name, accent, or style."
            tools={props.elevenId && <span className="badge ok">Selected · {props.elevenName || props.elevenId}</span>}>
        {props.hasKey ? (
          <ElevenVoices selected={props.elevenId} player={player} onPick={props.onEleven}
                        locked={props.locked.has("elevenlabs_voice") || props.locked.has("elevenlabs_voice_name")} />
        ) : <p>Save an API key on the Provider tab to load the voice list.</p>}
      </Card>
    </div>
  );
}
