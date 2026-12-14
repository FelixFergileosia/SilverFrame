import { useEffect, useRef, useState } from "react";
import { version } from "../src-tauri/tauri.conf.json";
import { inTauri } from "./api";
import { Icon } from "./icons";
import { checkDesktopRelease, REPOSITORY } from "./releases";
import { useLoad } from "./ui";
import WindowControls from "./WindowControls";
import "./launcher.css";

const STATIC = import.meta.env.BASE_URL + "launcher/";
const tabs = [
  { title: "Beranda", icon: "home" },
  { title: "Pembaruan", icon: "download" },
  { title: "Pengaturan", icon: "style" },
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

export default function Launcher({ onStart }: { onStart: () => void }) {
  const audio = useRef<HTMLAudioElement>(null);
  const wantsMusic = useRef(initialMusic());
  const [tab, setTab] = useState<typeof tabs[number]["title"]>("Beranda");
  const [volume, setVolume] = useState(initialVolume);
  const [playing, setPlaying] = useState(false);
  const [failed, setFailed] = useState(false);
  const [linkError, setLinkError] = useState(false);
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

  function start() {
    audio.current?.pause();
    onStart();
  }

  const update = release.data?.updateAvailable ? release.data.latest : null;
  const releaseStatus = release.loading ? "Memeriksa rilis GitHub…"
    : release.error ? "Gagal memeriksa pembaruan."
    : update ? "v" + update.version + " tersedia."
    : release.data?.latest ? "Versi desktop sudah terbaru."
    : "Belum ada installer Windows x64 yang dirilis.";
  const releaseLink = (
    <button type="button" className="launcher-outline" onClick={() => openLink(update?.download ?? "/releases")}>
      <Icon name={update ? "download" : "external"} />{update ? "Unduh installer" : "Lihat rilis di GitHub"}
    </button>
  );

  function musicControls(id: string) {
    return (
      <div className="launcher-sound">
        <button type="button" className="launcher-sound-toggle" role="switch" aria-checked={playing}
                disabled={failed} onClick={toggleMusic}>
          <Icon name="music" size={17} />
          <span className="grow">Musik Latar</span>
          <span className="launcher-switch" aria-hidden="true" />
        </button>
        <div className="launcher-volume">
          <label className="launcher-volume-icon" htmlFor={id}>
            <Icon name="volume" size={17} /><span>Volume musik</span>
          </label>
          <input type="range" id={id} min={0} max={100} value={volume} disabled={failed}
                 onChange={(event) => changeVolume(event.currentTarget.valueAsNumber)} />
          <output htmlFor={id}>{volume}%</output>
        </div>
        {failed && <p role="status">Musik tidak tersedia.</p>}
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
        <nav className="launcher-rail" aria-label="Menu launcher">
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
              <h1 id="launcher-title">{tab === "Beranda" ? "SilverFrame" : tab}</h1>
              <p>{tab === "Beranda" ? "Panel kendali untuk narasi, timing, still, dan render video explainer."
                : tab === "Pembaruan" ? "Periksa versi desktop yang tersedia." : "Atur musik latar launcher."}</p>
            </div>
          </div>
          {tab === "Beranda" && (
            <div className="launcher-panels">
              <section className="launcher-panel launcher-run">
                <div>
                  <p>Versi desktop</p>
                  <strong>v{version}</strong>
                </div>
                <button type="button" className="launcher-start" onClick={start}>
                  <Icon name="play" size={22} />Jalankan SilverFrame
                </button>
              </section>
              <section className="launcher-panel launcher-releases">
                <h2><Icon name="refresh" size={20} />Pembaruan</h2>
                <p role="status">{releaseStatus}</p>
                {releaseLink}
              </section>
            </div>
          )}
          {tab === "Pembaruan" && (
            <section className="launcher-panel launcher-detail">
              <h2>Versi desktop v{version}</h2>
              <div className="stack">
                <p role="status">{releaseStatus}</p>
                {releaseLink}
                <button type="button" className="launcher-outline" onClick={release.reload} disabled={release.loading}>
                  <Icon name="refresh" />Periksa ulang
                </button>
              </div>
            </section>
          )}
          {tab === "Pengaturan" && (
            <section className="launcher-panel launcher-detail">
              <h2>Burst the Gravity</h2>
              {musicControls("settings-volume")}
            </section>
          )}
          {linkError && <p className="launcher-link-error" role="alert">Tautan GitHub gagal dibuka.</p>}
        </main>
        <audio ref={audio} src={STATIC + "Burst_the_Gravity_loop_30s.wav"} loop preload="auto"
               onPlaying={() => setPlaying(true)} onPause={() => setPlaying(false)} onError={() => setFailed(true)} />
      </div>
    </div>
  );
}
