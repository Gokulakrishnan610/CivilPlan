// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import { useEffect } from "react";
import { Home } from "./components/Home";
import { Workspace } from "./components/Workspace";
import { ENGINE_URL } from "./lib/api";
import { useStore } from "./lib/store";

export function App() {
  const { engineOnline, building, busy, toasts, boot, dismiss } = useStore();

  useEffect(() => {
    void boot();
  }, [boot]);

  // While offline, keep checking: the desktop shell may still be starting the engine.
  useEffect(() => {
    if (engineOnline !== false) return;
    const t = setInterval(() => void boot(), 2000);
    return () => clearInterval(t);
  }, [engineOnline, boot]);

  return (
    <>
      {engineOnline === false ? <Offline /> : building ? <Workspace /> : <Home />}
      {busy && (
        <div className="busy" role="status">
          <span className="spinner" /> {busy}
        </div>
      )}
      <div className="toasts" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast ${t.kind}`}>
            <span>{t.text}</span>
            {t.action && (
              <button className="toast-action" onClick={() => { t.action!.run(); dismiss(t.id); }}>
                {t.action.label}
              </button>
            )}
            <button aria-label="Dismiss" onClick={() => dismiss(t.id)}>
              ×
            </button>
          </div>
        ))}
      </div>
    </>
  );
}

function Offline() {
  return (
    <div className="offline">
      <div className="label">CivilPlan · engine</div>
      <h2>Waiting for the local engine…</h2>
      <p className="muted">
        The desktop app starts it automatically. In development, start it in a terminal and this screen will
        continue on its own:
      </p>
      <pre>cd engine && uv run civilplan-engine</pre>
      <p className="faint mono" style={{ fontSize: 12 }}>
        Looking for {ENGINE_URL}
      </p>
    </div>
  );
}
