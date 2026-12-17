import React, { useState } from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import Launcher from "./Launcher";
import "./styles.css";

function Desktop() {
  // null while the launcher shows; otherwise whether pressing Run started a new daemon process.
  const [run, setRun] = useState<{ spawned: boolean } | null>(null);
  return run
    ? <App spawned={run.spawned} onLauncher={() => setRun(null)} />
    : <Launcher onStart={(spawned) => setRun({ spawned })} />;
}

ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
  <React.StrictMode>
    <Desktop />
  </React.StrictMode>,
);
