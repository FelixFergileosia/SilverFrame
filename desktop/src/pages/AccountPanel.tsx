import { useState } from "react";
import { api, inTauri, type Account, type Provider } from "../api";
import { Card, Notice, number, useLoad } from "../ui";
import { Icon } from "../icons";

const KEY_PAGE = "https://elevenlabs.io/app/settings/api-keys";

async function openExternal(url: string) {
  if (inTauri) {
    const { openUrl } = await import("@tauri-apps/plugin-opener");
    await openUrl(url);
  } else {
    window.open(url, "_blank", "noopener");
  }
}

export default function AccountPanel(props: { provider: Provider; onChange: () => Promise<void> }) {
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
      await props.onChange();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    setError(null);
    try {
      await api.del("/api/providers/elevenlabs/key");
      await props.onChange();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const stored = props.provider.key_set && !replacing;
  return (
    <Card title="Akun ElevenLabs" note="Kredensial dan pemakaian karakter"
          tools={stored && !fromEnv && <>
            <button className="btn" onClick={() => { setError(null); setReplacing(true); }} disabled={busy}>Ganti</button>
            <button className="btn quiet danger" onClick={remove} disabled={busy}>Hapus</button>
          </>}>
      <div className="stack">
        {stored ? (
          <div className="row key">
            <Icon name="lock" />
            <div className="grow">
              <code>{props.provider.key_hint || "••••"}</code>
              <p className="help">{fromEnv ? "Dari variabel lingkungan ELEVENLABS_API_KEY." : "Windows Credential Manager"}</p>
            </div>
            <span className="badge ok">Key tersedia</span>
          </div>
        ) : (
          <div className="form">
            <label className="field">
              <span>API key ElevenLabs</span>
              <input className="input mono" type="password" autoComplete="off" value={value} disabled={busy}
                     onChange={(e) => setValue(e.target.value)} placeholder="sk_..." />
            </label>
            <div className="row wrap">
              <button className="btn primary" onClick={save} disabled={busy || value.trim().length < 20}>
                {busy ? "Memeriksa key..." : "Periksa dan simpan"}
              </button>
              {replacing && <button className="btn" disabled={busy} onClick={() => {
                setReplacing(false);
                setValue("");
                setError(null);
              }}>Batal</button>}
              <button className="link" onClick={() => openExternal(KEY_PAGE)}>Buat key di elevenlabs.io</button>
            </div>
            <p className="help">Key diperiksa ke ElevenLabs dan langsung disimpan di Windows Credential Manager.</p>
          </div>
        )}
        {error && <Notice tone="error">{error}</Notice>}
        {stored && <AccountLine />}
      </div>
    </Card>
  );
}

function AccountLine() {
  const account = useLoad(() => api.get<Account>("/api/providers/elevenlabs/account"));
  if (account.loading) return <p className="help">Memuat info akun…</p>;
  if (account.error || !account.data) return (
    <Notice tone="warn">
      Info akun tidak tersedia. {account.error?.message} <button className="link" onClick={account.reload}>Coba lagi</button>
    </Notice>
  );
  const a = account.data;
  const share = a.character_limit && a.character_count != null ? a.character_count / a.character_limit : null;
  return (
    <div className="form">
      <div className="row">
        <strong>{a.tier ?? "Paket"}</strong>
        {a.status && <span className="badge">{a.status}</span>}
        <span className="grow" />
        <button className="link" onClick={account.reload}><Icon name="refresh" /> Muat ulang</button>
      </div>
      <div className="help">
        <strong className="amount">{a.character_count == null ? "—" : number.format(a.character_count)}</strong>
        {" / "}{a.character_limit == null ? "—" : number.format(a.character_limit)} karakter
      </div>
      {share !== null && <progress className={share > 0.85 ? "high" : ""} aria-label="Pemakaian kuota" value={share} max={1} />}
      <div className="row help">
        <span className="grow">{share !== null && (share * 100).toFixed(1) + "% digunakan"}</span>
        {a.next_reset && "Reset " + new Date(a.next_reset).toLocaleDateString("id-ID", { day: "numeric", month: "short" })}
      </div>
    </div>
  );
}
