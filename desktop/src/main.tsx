import React, { useState } from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import Launcher from "./Launcher";
import "./styles.css";

function Desktop() {
  const [started, setStarted] = useState(false);
  return started ? <App /> : <Launcher onStart={() => setStarted(true)} />;
}

ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
  <React.StrictMode>
    <Desktop />
  </React.StrictMode>,
);
