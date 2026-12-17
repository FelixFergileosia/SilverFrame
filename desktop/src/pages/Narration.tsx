import { useState } from "react";
import { api, PROVIDER_NAME, type Model, type Provider, type Settings } from "../api";
import type { Daemon } from "../App";
import { Icon } from "../icons";
import { Card, StateView, useLoad } from "../ui";
import AccountPanel from "./AccountPanel";
import Voices from "./Voices";

type Values = Settings["values"];
const RATES = ["-20%", "-10%", "-5%", "+0%", "+5%", "+10%", "+20%"];
const tabs = [
  { name: "Provider", icon: "server" },
  { name: "Voice", icon: "voice" },
  { name: "Model & style", icon: "style" },
  { name: "Privacy", icon: "shield" },
] as const;

const sliders = [
  { key: "elevenlabs_stability", label: "Stability", low: "Expressive", high: "Consistent" },
  { key: "elevenlabs_similarity", label: "Similarity", low: "Low", high: "Close to the original voice" },
  { key: "elevenlabs_style", label: "Style", low: "Neutral", high: "More expressive" },
];

export default function Narration(props: { daemon: Daemon; onSaved: () => void }) {
  const [tab, setTab] = useState<typeof tabs[number]["name"]>("Provider");
  const online = props.daemon.state === "online";
  const loaded = useLoad(async () => {
    const [settings, providers] = await Promise.all([
      api.get<Settings>("/api/settings"),
      api.get<{ providers: Provider[] }>("/api/providers"),
    ]);
    return { settings, providers: providers.providers };
  }, [online]);
  const [changes, setChanges] = useState<Values>({});
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState("");
  const [saved, setSaved] = useState(false);
  const [newPattern, setNewPattern] = useState("");

  if (!loaded.data || loaded.error) {
    return <StateView loading={loaded.loading} error={loaded.error} onRetry={loaded.reload} loadingText="Loading narration settings..." />;
  }

  const { settings, providers } = loaded.data;
  const locked = new Set(settings.locked);
  const values = settings.values;
  const draft = { ...values, ...changes };
  for (const key of locked) draft[key] = values[key];
  const dirty = Object.keys(changes).filter((key) => JSON.stringify(draft[key]) !== JSON.stringify(values[key]));
  const eleven = providers.find((p) => p.id === "elevenlabs")!;
  const elevenReady = Boolean(eleven.key_set && draft.elevenlabs_voice);
  const patterns = (draft.block_patterns as string[]) ?? [];
  const missingVoice = draft.tts_provider === "elevenlabs" && !elevenReady;

  function change(patch: Values) {
    setSaved(false);
    setSaveError("");
    setChanges((current) => ({ ...current, ...patch }));
  }

  async function save() {
    setSaving(true);
    setSaveError("");
    try {
      const patch = Object.fromEntries(dirty.map((key) => [key, draft[key]]));
      const updated = await api.put<Settings>("/api/settings", patch);
      loaded.setData((data) => data && { ...data, settings: updated });
      setChanges({});
      setSaved(true);
      props.onSaved();
    } catch (err) {
      setSaveError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  async function refreshProviders() {
    const result = await api.get<{ providers: Provider[] }>("/api/providers");
    loaded.setData((data) => data && { ...data, providers: result.providers });
  }

  return (
    <div className="narration">
      <div className="row saved-provider">
        <span className="badge ok">Saved · {PROVIDER_NAME[String(values.tts_provider)]}</span>
        <p className="help">Default for the next <code>narrate</code> calls. Agents can pick their own provider.</p>
      </div>
      <div className="seg tabs" role="group" aria-label="Narration settings">
        {tabs.map(({ name, icon }) => (
          <button key={name} aria-pressed={tab === name} onClick={() => setTab(name)}>
            <Icon name={icon} />{name}
          </button>
        ))}
      </div>
      <div className="tab-body" key={tab} inert={saving}>
        {tab === "Provider" && (
          <div className="grid-2">
            <div className="stack providers">
              <Card title="Default provider" note={locked.has("tts_provider") ? "Set by an environment variable" : "Choose the voice provider for narration."}>
                <div role="radiogroup" aria-label="Narration provider" className="list">
                  {["edge", "elevenlabs"].map((id) => (
                    <button key={id} className="row choice" role="radio" aria-checked={draft.tts_provider === id}
                            disabled={locked.has("tts_provider") || (id === "elevenlabs" && !elevenReady)}
                            onClick={() => change({ tts_provider: id })}>
                      <span className="radio" />
                      <span className="grow">
                        <strong>{PROVIDER_NAME[id]}</strong>
                        <span className="help">{id === "edge" ? "Edge Read Aloud · free, no API key" : "Uses character quota"}</span>
                      </span>
                      <span aria-hidden="true" className={id === "edge" ? "microsoft-logo" : "eleven-logo"} />
                    </button>
                  ))}
                </div>
                {!elevenReady && (eleven.key_set
                  ? <button className="link setup" onClick={() => setTab("Voice")}>Choose an ElevenLabs voice first →</button>
                  : <p className="help setup">Save an API key to enable ElevenLabs.</p>)}
              </Card>
              <Card title="Speaking rate" note="Applies to both providers">
                <label className="field">
                  <span>Narration rate</span>
                  <select className="input" value={String(draft.default_rate)} disabled={locked.has("default_rate")}
                          onChange={(e) => change({ default_rate: e.target.value })}>
                    {RATES.map((r) => <option key={r} value={r}>{r === "+0%" ? "Normal (0%)" : r}</option>)}
                  </select>
                </label>
              </Card>
            </div>
            <AccountPanel provider={eleven} onChange={refreshProviders} />
          </div>
        )}
        {tab === "Voice" && (
          <Voices microsoft={String(draft.default_voice)} elevenId={String(draft.elevenlabs_voice ?? "")}
                  elevenName={String(draft.elevenlabs_voice_name ?? "")} hasKey={!!eleven.key_set} locked={locked}
                  onMicrosoft={(voice) => change({ default_voice: voice })}
                  onEleven={(voice) => change({ elevenlabs_voice: voice.voice_id, elevenlabs_voice_name: voice.name })} />
        )}
        {tab === "Model & style" && (eleven.key_set
          ? <ModelSettings draft={draft} locked={locked} change={change} />
          : <Card title="Model and voice character"><button className="link" onClick={() => setTab("Provider")}>Set up an ElevenLabs API key on the Provider tab →</button></Card>)}
        {tab === "Privacy" && (
          <div className="stack">
            <Card title="Built-in privacy rules" note="By default, matching sentences are rejected before they reach the provider.">
              <div className="grid-2 rules">
                {["Internal hosts", "Private IPs", "Email addresses", "Tokens / credentials"].map((rule) => (
                  <div key={rule} className="row"><Icon name="shield" /><span className="grow">{rule}</span><Icon name="check" /></div>
                ))}
              </div>
            </Card>
            <Card title="Extra privacy patterns" note={locked.has("block_patterns") ? "Set by an environment variable" : "Extra regexes that block internal information."}>
              <div className="form">
                {patterns.length === 0 && <p className="help">No extra patterns yet.</p>}
                {patterns.map((pattern, index) => (
                  <div className="row pattern" key={index}>
                    <code className="grow">{pattern}</code>
                    <button className="btn quiet danger" disabled={locked.has("block_patterns")}
                            onClick={() => change({ block_patterns: patterns.filter((_, i) => i !== index) })}>Remove</button>
                  </div>
                ))}
                <form className="row add-pattern" onSubmit={(e) => {
                  e.preventDefault();
                  if (!newPattern.trim()) return;
                  change({ block_patterns: [...patterns, newPattern.trim()] });
                  setNewPattern("");
                }}>
                  <label className="field grow">
                    <span>New regex</span>
                    <input className="input mono" value={newPattern} onChange={(e) => setNewPattern(e.target.value)}
                           placeholder="(?i)\binternal-project-name\b" disabled={locked.has("block_patterns")} />
                  </label>
                  <button className="btn" disabled={!newPattern.trim() || locked.has("block_patterns")}>Add pattern</button>
                </form>
              </div>
            </Card>
          </div>
        )}
      </div>
      <div className="row save-bar">
        <div className="grow" aria-live="polite">
          <strong>{dirty.length ? dirty.length + (dirty.length === 1 ? " unsaved change" : " unsaved changes") : "All changes saved"}</strong>
          {saveError || missingVoice ? <p role="alert">{saveError || "Add an ElevenLabs API key and voice, or choose Microsoft."}</p> : (
            <p className="help">{saved ? "Applies to the next narration." : locked.size ? "Locked controls are set by environment variables." : "Settings apply to the next narration."}</p>
          )}
        </div>
        <button className="btn" onClick={() => { setChanges({}); setSaveError(""); }} disabled={saving || !dirty.length}>Discard</button>
        <button className="btn primary" onClick={save} disabled={saving || !dirty.length || missingVoice}>
          <Icon name="check" />{saving ? "Saving..." : "Save changes"}
        </button>
      </div>
    </div>
  );
}

function ModelSettings({ draft, locked, change }: { draft: Values; locked: Set<string>; change: (patch: Values) => void }) {
  const models = useLoad(() => api.get<{ models: Model[] }>("/api/providers/elevenlabs/models"));
  const choices = models.data?.models ?? [];
  return (
    <Card title="Model and voice character" note="ElevenLabs settings for the next narration.">
      <StateView loading={models.loading} error={models.error} loadingText="Loading models…" onRetry={models.reload}>
        <div className="form">
          <div className="grid-2">
            <label className="field">
              <span>Model</span>
              <select className="input" value={String(draft.elevenlabs_model)} disabled={locked.has("elevenlabs_model")}
                      onChange={(e) => change({ elevenlabs_model: e.target.value })}>
                {!choices.some((m) => m.model_id === draft.elevenlabs_model) &&
                  <option value={String(draft.elevenlabs_model)}>{draft.elevenlabs_model}</option>}
                {choices.map((m) => <option key={m.model_id} value={m.model_id}>{m.name}</option>)}
              </select>
            </label>
            <label className="field">
              <span>Narration language</span>
              <select className="input" value={String(draft.elevenlabs_language ?? "")} disabled={locked.has("elevenlabs_language")}
                      onChange={(e) => change({ elevenlabs_language: e.target.value })}>
                <option value="">Detect from text</option>
                <option value="en">English (en)</option>
                <option value="id">Indonesian (id)</option>
              </select>
            </label>
          </div>
          <p className="help">{choices.find((m) => m.model_id === draft.elevenlabs_model)?.note}</p>
          {sliders.map(({ key, label, low, high }) => (
            <div className="slider" key={key}>
              <label htmlFor={key}>{label}</label>
              <output htmlFor={key}>{Number(draft[key]).toFixed(2)}</output>
              <input id={key} type="range" min={0} max={1} step={0.05} value={Number(draft[key])} disabled={locked.has(key)}
                     onChange={(e) => change({ [key]: Number(e.target.value) })} />
              <span className="help">{low}</span><span className="help">{high}</span>
            </div>
          ))}
        </div>
      </StateView>
    </Card>
  );
}
