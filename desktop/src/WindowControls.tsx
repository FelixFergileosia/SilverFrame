import { useEffect, useState } from "react";
import { CloseIcon, MaximizeIcon, MinimizeIcon, RestoreIcon } from "./icons";

/** Minimize, maximize/restore, and close-to-tray for the frameless window. Only rendered inside Tauri. */
export default function WindowControls() {
  const [maximized, setMaximized] = useState(false);
  useEffect(() => {
    let stop: (() => void) | undefined;
    let disposed = false;
    (async () => {
      const { getCurrentWindow } = await import("@tauri-apps/api/window");
      const win = getCurrentWindow();
      setMaximized(await win.isMaximized());
      const unlisten = await win.onResized(async () => setMaximized(await win.isMaximized()));
      if (disposed) unlisten();
      else stop = unlisten;
    })();
    return () => {
      disposed = true;
      stop?.();
    };
  }, []);
  async function act(what: "min" | "max" | "close") {
    const { getCurrentWindow } = await import("@tauri-apps/api/window");
    const win = getCurrentWindow();
    if (what === "min") await win.minimize();
    if (what === "max") await win.toggleMaximize();
    if (what === "close") await win.hide();
  }
  return (
    <div className="winctl">
      <button onClick={() => act("min")} aria-label="Minimize" title="Minimize"><MinimizeIcon /></button>
      <button onClick={() => act("max")} aria-label={maximized ? "Restore" : "Maximize"} title={maximized ? "Restore" : "Maximize"}>
        {maximized ? <RestoreIcon /> : <MaximizeIcon />}
      </button>
      <button className="close" onClick={() => act("close")} aria-label="Close to tray" title="Close to tray (quit from the tray icon)">
        <CloseIcon />
      </button>
    </div>
  );
}
