import { useEffect, useRef, useState } from "react";
import { version } from "../src-tauri/tauri.conf.json";
import { daemonPath, inTauri, saveDaemonPath, startDaemon } from "./api";
import { Icon } from "./icons";
import { checkDesktopRelease, installDesktopUpdate, REPOSITORY, type Download } from "./releases";
import { useLoad } from "./ui";
import WindowControls from "./WindowControls";
import "./launcher.css";

const STATIC = import.meta.env.BASE_URL + "launcher/";
const tabs = [
  { title: "Home", icon: "home" },
  { title: "Updates", icon: "download" },
  { title: "Settings", icon: "style" },
] as const;

function initialVolume() {
  try {
    const stored = localStorage.getItem("launcher-volume");
    const value = stored === null ? 35 : Number(stored);
    if (Number.isFinite(value)) return Math.max(0, Math.min(100, value));
  } catch {
    // Use the default when browser storage is unavailable.
  }
  return 35;
}

function initialMusic() {
  try {
    return localStorage.getItem("launcher-music") !== "off";
  } catch {
    return true;
  }
}

async function openGitHub(path = "") {
  const url = REPOSITORY + path;
  if (inTauri) {
    const { openUrl } = await import("@tauri-apps/plugin-opener");
    await openUrl(url);
  } else {
    window.open(url, "_blank", "noopener,noreferrer");
  }
}

export default function Launcher({ onStart }: { onStart: (spawned: boolean) => void }) {
  const audio = useRef<HTMLAudioElement>(null);
  const wantsMusic = useRef(initialMusic());
  const [tab, setTab] = useState<typeof tabs[number]["title"]>("Home");
  const [volume, setVolume] = useState(initialVolume);
  const [playing, setPlaying] = useState(false);
  const [failed, setFailed] = useState(false);
  const [linkError, setLinkError] = useState(false);
  const [exePath, setExePath] = useState(daemonPath);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);
  const [installing, setInstalling] = useState<Download | null>(null);
  const [updateError, setUpdateError] = useState<string | null>(null);
  const release = useLoad(() => checkDesktopRelease(version));

  useEffect(() => {
    const track = audio.current!;
    track.volume = initialVolume() / 100;

    function syncPlayback() {
      if (document.hidden || !wantsMusic.current) {
        track.pause();
      } else {
        // A browser preview may require a click before playing audible media.
        void track.play().catch(() => {});
      }
    }

    syncPlayback();
    document.addEventListener("visibilitychange", syncPlayback);
    return () => {
      document.removeEventListener("visibilitychange", syncPlayback);
      track.pause();
    };
  }, []);

  function toggleMusic() {
    const track = audio.current!;
    wantsMusic.current = track.paused;
    try {
      localStorage.setItem("launcher-music", wantsMusic.current ? "on" : "off");
    } catch {
      // The control still works for this session.
    }
    if (wantsMusic.current) void track.play().catch(() => {});
    else track.pause();
  }

  function changeVolume(value: number) {
    setVolume(value);
    audio.current!.volume = value / 100;
    try {
      localStorage.setItem("launcher-volume", String(value));
    } catch {
      // The control still works for this session.
    }
  }

  async function openLink(path?: string) {
    setLinkError(false);
    try {
      await openGitHub(path);
    } catch {
      setLinkError(true);
    }
  }

  function changeExePath(value: string) {
    setExePath(value);
    setStartError(null);
    saveDaemonPath(value.trim());
  }

  // Run starts the daemon too; the panel then only waits for it to answer.
  async function start() {
    setStarting(true);
    setStartError(null);
    let spawned = false;
    try {
      if (inTauri) spawned = await startDaemon(exePath.trim());
    } catch (err) {
      setStartError(String(err));
      setStarting(false);
      return;
    }
    audio.current?.pause();
    onStart(spawned);
  }

  // On success the installer closes the app, so only a failure comes back here.
  async function installUpdate(tag: string) {
    setUpdateError(null);
    setInstalling({ received: 0, total: null });
    try {
      await installDesktopUpdate(tag, setInstalling);
    } catch (err) {
      setUpdateError(String(err));
      setInstalling(null);
    }
  }

  const update = release.data?.updateAvailable ? release.data.latest : null;
  const inApp = inTauri && !!update?.installable;
  const downloaded = installing?.total ? Math.min(100, Math.round((installing.received / installing.total) * 100)) : null;
  const releaseStatus = installing && update
    ? downloaded === 100 ? "Installing v" + update.version + ". SilverFrame restarts when it finishes."
      : "Downloading v" + update.version + "…" + (downloaded === null ? "" : " " + downloaded + "%")
    : release.loading ? "Checking GitHub releases…"
    : release.error ? "Could not check for updates."
    : update ? "v" + update.version + " is available."
    : release.data?.latest ? "The desktop app is up to date."
    : "No Windows x64 installer has been released yet.";
  const releaseActions = (
    <div className="launcher-update">
      {installing && (
        <progress aria-label="Update download" max={installing.total ?? undefined}
                  value={installing.total ? installing.received : undefined} />
      )}
      {update && inApp && !installing && (
        <button type="button" className="launcher-outline launcher-install" onClick={() => installUpdate(update.tag)}>
          <Icon name="download" />Update to v{update.version}
        </button>
      )}
      {updateError && <p className="launcher-update-error" role="alert">The update failed: {updateError}</p>}
      {(!inApp || updateError) && !installing && (
        <button type="button" className="launcher-outline" onClick={() => openLink(update?.download ?? "/releases")}>
          <Icon name={update ? "download" : "external"} />{update ? "Download installer" : "View releases on GitHub"}
        </button>
      )}
    </div>
  );

  function musicControls(id: string) {
    return (
      <div className="launcher-sound">
        <button type="button" className="launcher-sound-toggle" role="switch" aria-checked={playing}
                disabled={failed} onClick={toggleMusic}>
          <Icon name="music" size={17} />
          <span className="grow">Background music</span>
          <span className="launcher-switch" aria-hidden="true" />
        </button>
        <div className="launcher-volume">
          <label className="launcher-volume-icon" htmlFor={id}>
            <Icon name="volume" size={17} /><span>Music volume</span>
          </label>
          <input type="range" id={id} min={0} max={100} value={volume} disabled={failed}
                 onChange={(event) => changeVolume(event.currentTarget.valueAsNumber)} />
          <output htmlFor={id}>{volume}%</output>
        </div>
        {failed && <p role="status">Music is unavailable.</p>}
      </div>
    );
  }

  return (
    <div className="launcher">
      <header className="titlebar" data-tauri-drag-region>
        <span className="brand"><Icon name="voice" /></span>
        <span className="name" data-tauri-drag-region>SilverFrame Launcher</span>
        <div className="grow" data-tauri-drag-region />
        {inTauri && <WindowControls />}
      </header>
      <div className="launcher-body">
        <nav className="launcher-rail" aria-label="Launcher menu">
          {tabs.map(({ title, icon }) => (
            <button key={title} className="launcher-tab" aria-current={tab === title ? "page" : undefined}
                    onClick={() => setTab(title)}>
              <Icon name={icon} size={20} />{title}
            </button>
          ))}
          <button type="button" className="launcher-tab launcher-external" onClick={() => openLink()}>
            <Icon name="github" size={20} /><span className="grow">GitHub</span><Icon name="external" />
          </button>
          <div className="launcher-rail-bottom">{musicControls("launcher-volume")}</div>
        </nav>
        <main className="launcher-stage" aria-labelledby="launcher-title">
          <div className="launcher-art" aria-hidden="true">
            <img src={STATIC + "Bronya_HoR_Sprite.webp"} alt="" />
          </div>
          <div className="launcher-heading">
            <span className="launcher-mark"><Icon name="voice" size={47} /></span>
            <div>
              <h1 id="launcher-title">{tab === "Home" ? "SilverFrame" : tab}</h1>
              <p>{tab === "Home" ? "Control panel for explainer video narration, timing, stills, and rendering."
                : tab === "Updates" ? "Check which desktop version is available."
                : "Set the launcher music and the daemon location."}</p>
            </div>
          </div>
          {tab === "Home" && (
            <div className="launcher-panels">
              <section className="launcher-panel launcher-run">
                <div>
                  <p>Desktop version</p>
                  <strong>v{version}</strong>
                </div>
                <button type="button" className="launcher-start" onClick={start} disabled={starting || !!installing}>
                  <Icon name="play" size={22} />{starting ? "Starting…" : "Run SilverFrame"}
                </button>
              </section>
              <section className="launcher-panel launcher-releases">
                <h2><Icon name="refresh" size={20} />Updates</h2>
                <p role="status">{releaseStatus}</p>
                {releaseActions}
              </section>
            </div>
          )}
          {tab === "Updates" && (
            <section className="launcher-panel launcher-detail">
              <h2>Desktop version v{version}</h2>
              <div className="stack">
                <p role="status">{releaseStatus}</p>
                {releaseActions}
                <button type="button" className="launcher-outline" onClick={release.reload} disabled={release.loading || !!installing}>
                  <Icon name="refresh" />Check again
                </button>
              </div>
            </section>
          )}
          {tab === "Settings" && (
            <div className="launcher-settings">
              <section className="launcher-panel launcher-detail">
                <h2>Burst the Gravity</h2>
                {musicControls("settings-volume")}
              </section>
              {inTauri && (
                <section className="launcher-panel launcher-detail">
                  <h2>Daemon</h2>
                  <label className="launcher-field">
                    <span>explainer-media.exe location</span>
                    <input value={exePath} spellCheck={false} onChange={(event) => changeExePath(event.currentTarget.value)}
                           placeholder="C:\path\to\.venv\Scripts\explainer-media.exe" />
                  </label>
                  <p>Run SilverFrame starts this file when the daemon is not running. Leave it empty to search PATH.</p>
                </section>
              )}
            </div>
          )}
          {startError && (
            <p className="launcher-link-error" role="alert">
              The daemon did not start: {startError}.{" "}
              {tab !== "Settings" && <button type="button" onClick={() => setTab("Settings")}>Open Settings</button>}
            </p>
          )}
          {linkError && <p className="launcher-link-error" role="alert">Could not open the GitHub link.</p>}
        </main>
        <audio ref={audio} src={STATIC + "Burst_the_Gravity_loop_30s.wav"} loop preload="auto"
               onPlaying={() => setPlaying(true)} onPause={() => setPlaying(false)} onError={() => setFailed(true)} />
      </div>
    </div>
  );
}
