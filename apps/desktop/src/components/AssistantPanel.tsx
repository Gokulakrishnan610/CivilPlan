// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { useStore } from "../lib/store";
import type { AssistantPreview, AssistantSettings, Building } from "../lib/types";
import { Icon } from "./Icon";

type Msg =
  | { role: "user"; text: string }
  | { role: "assistant"; text: string; preview?: AssistantPreview; state?: "pending" | "applied" | "dismissed" | "expired" };

const EXAMPLES = [
  "Make the kitchen bigger by 0.5 m",
  "Swap bedroom 2 and the study",
  "Add a pooja room",
  "Kerala look with a garden, golden hour",
  "Show me facade options",
];

/** Plain-language editing: every suggestion is previewed on the plan and applied as one undo step. */
export function AssistantPanel({ b }: { b: Building }) {
  const { level, replace, notify, setCompare, setView } = useStore();
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [cfg, setCfg] = useState<AssistantSettings | null>(null);
  const [showSettings, setShowSettings] = useState(false);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    api.assistantSettings().then(setCfg, () => undefined);
    api.warmAssistant().catch(() => undefined); // loads the local model now, not on the first question
  }, []);
  useEffect(() => {
    void end.current?.scrollIntoView({ block: "end" });
  }, [msgs, busy]);
  // a pending suggestion was made against an older revision: it can't be applied any more
  useEffect(() => {
    setMsgs((m) => m.map((x) => (x.role === "assistant" && x.state === "pending" && x.preview && x.preview.base_revision !== b.revision
      ? { ...x, state: "expired" } : x)));
  }, [b.revision]);

  const ask = async (q: string) => {
    const message = q.trim();
    if (!message || busy) return;
    setText("");
    const history = msgs.slice(-6).map((m) => ({ role: m.role, text: m.text }));
    setMsgs((m) => [...m, { role: "user", text: message }]);
    setBusy(true);
    try {
      const p = await api.ask(b.id, message, history, level);
      const text = [p.reply, ...p.problems.map((x) => `Couldn't: ${x}.`)].filter(Boolean).join(" ");
      setMsgs((m) => [...m, { role: "assistant", text, preview: p, state: p.token ? "pending" : undefined }]);
      if (p.diff && p.diff.changes > 0) {
        setView("plan");
        setCompare({ label: "Suggested change (dashed = walls as they are now)", diff: p.diff });
      }
    } catch (e) {
      setMsgs((m) => [...m, { role: "assistant", text: e instanceof Error ? e.message : String(e) }]);
    } finally {
      setBusy(false);
    }
  };

  const settle = (i: number, state: "applied" | "dismissed" | "expired") =>
    setMsgs((m) => m.map((x, k) => (k === i && x.role === "assistant" ? { ...x, state } : x)));

  const apply = async (i: number, p: AssistantPreview) => {
    if (!p.token) return;
    setBusy(true);
    try {
      const r = await api.applySuggestion(b.id, p.token);
      setCompare(null);
      await replace(r.building);
      settle(i, "applied");
      if (r.jobs.length) notify("Design board started in Blender. Follow it under Renders.", "info");
    } catch (e) {
      settle(i, "expired");
      notify(e instanceof Error ? e.message : String(e), "error");
    } finally {
      setBusy(false);
    }
  };

  const who = cfg
    ? cfg.provider === "rules" ? "Built-in (offline)"
      : cfg.provider === "claude" || (cfg.provider === "auto" && cfg.providers.claude.ready) ? `Claude`
        : cfg.provider === "ollama" || (cfg.provider === "auto" && cfg.providers.ollama.ready) ? `Local · ${cfg.providers.ollama.model ?? "Ollama"}`
          : "Built-in (offline)"
    : "…";

  return (
    <div className="assistant">
      <div className="panel-head">
        <h3>Assistant</h3>
        <button className="btn sm ghost" onClick={() => setShowSettings(!showSettings)} title="Which AI plans the edits">
          {who}
        </button>
      </div>
      {showSettings && cfg && <AssistantSettingsBox cfg={cfg} onChange={setCfg} />}

      <div className="chat">
        {msgs.length === 0 && (
          <div className="chat-empty">
            <p className="faint small">
              Ask for a change in your own words. You'll see it on the plan first, and nothing is saved until you press Apply.
              Every change can be undone.
            </p>
            <div className="chips">
              {EXAMPLES.map((e) => (
                <button key={e} className="chip" onClick={() => void ask(e)}>{e}</button>
              ))}
            </div>
          </div>
        )}
        {msgs.map((m, i) => (
          <div key={i} className={`msg ${m.role}`}>
            <div className="bubble">{m.text}</div>
            {m.role === "assistant" && m.preview && (m.preview.done.length > 0) && (
              <div className="suggestion">
                <ul>{m.preview.done.map((d) => <li key={d}>{d}</li>)}</ul>
                {m.preview.diff && m.preview.diff.cost && Math.abs(m.preview.diff.cost.after - m.preview.diff.cost.before) >= 1 && (
                  <div className="faint small">
                    Estimate {m.preview.diff.cost.after > m.preview.diff.cost.before ? "+" : "−"}₹
                    {Math.abs(Math.round(m.preview.diff.cost.after - m.preview.diff.cost.before)).toLocaleString("en-IN")}
                  </div>
                )}
                {m.state === "pending" && (
                  <div className="row">
                    <button className="btn primary sm" disabled={busy} onClick={() => void apply(i, m.preview!)}>
                      <Icon name="check" size={14} /> Apply
                    </button>
                    <button className="btn sm ghost" onClick={() => { settle(i, "dismissed"); setCompare(null); }}>Dismiss</button>
                  </div>
                )}
                {m.state === "applied" && <div className="faint small">Applied · undo with ⌘Z</div>}
                {m.state === "dismissed" && <div className="faint small">Dismissed</div>}
                {m.state === "expired" && <div className="faint small">The project changed since; ask again.</div>}
              </div>
            )}
            {m.role === "assistant" && m.preview && (
              <div className="via" title={m.preview.notes.join("\n")}>
                {m.preview.provider}
                {m.preview.notes.some((n) => n.startsWith("claude")) && " · Claude wasn't reachable"}
                {m.preview.notes.some((n) => n.startsWith("ollama")) && " · the local model wasn't reachable (is Ollama running?)"}
              </div>
            )}
          </div>
        ))}
        {busy && <div className="msg assistant"><div className="bubble typing">Thinking…</div></div>}
        <div ref={end} />
      </div>

      <form className="chat-input" onSubmit={(e) => { e.preventDefault(); void ask(text); }}>
        <textarea rows={2} value={text} placeholder="e.g. make the master bedroom 0.6 m wider on the west"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void ask(text); } }} />
        <button className="icon-btn" type="submit" aria-label="Send" disabled={!text.trim() || busy}><Icon name="send" /></button>
      </form>
    </div>
  );
}

function AssistantSettingsBox({ cfg, onChange }: { cfg: AssistantSettings; onChange: (c: AssistantSettings) => void }) {
  const { notify } = useStore();
  const [key, setKey] = useState("");
  const save = async (v: Parameters<typeof api.setAssistant>[0]) => {
    try {
      onChange(await api.setAssistant(v));
    } catch (e) {
      notify(e instanceof Error ? e.message : String(e), "error");
    }
  };
  return (
    <div className="assist-settings">
      <div className="seg" role="radiogroup" aria-label="Planner">
        {(["auto", "claude", "ollama", "rules"] as const).map((p) => (
          <button key={p} role="radio" aria-checked={cfg.provider === p} className={cfg.provider === p ? "on" : ""}
            onClick={() => void save({ provider: p })}>
            {{ auto: "Auto", claude: "Claude", ollama: "Local", rules: "Offline" }[p]}
          </button>
        ))}
      </div>
      <dl className="kv">
        <dt>Claude</dt>
        <dd>
          <select value={cfg.claude_model} onChange={(e) => void save({ claude_model: e.target.value })}>
            {Object.entries(cfg.claude_models).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
          {!cfg.providers.claude.ready && <span className="faint"> · needs an API key</span>}
        </dd>
        <dt>Local</dt>
        <dd>
          {cfg.providers.ollama.ready ? (
            <select value={cfg.providers.ollama.model ?? ""} onChange={(e) => void save({ ollama_model: e.target.value })}>
              {cfg.providers.ollama.models.map((m) => <option key={m} value={m}>{m}</option>)}
            </select>
          ) : "Ollama isn't running"}
        </dd>
      </dl>
      <form className="row" onSubmit={(e) => { e.preventDefault(); void save({ anthropic_api_key: key }); setKey(""); }}>
        <input type="password" placeholder={cfg.key_saved ? "Claude key saved · paste to replace" : "Claude API key (sk-ant-…)"}
          value={key} onChange={(e) => setKey(e.target.value)} autoComplete="off" />
        <button className="btn sm" type="submit" disabled={!key}>Save</button>
        {cfg.key_saved && <button className="btn sm ghost" type="button" onClick={() => void save({ anthropic_api_key: "" })}>Remove</button>}
      </form>
      <p className="faint small">
        Auto uses Claude when a key is saved, else a local model in Ollama, else the built-in offline reader. Claude sees the
        room list (names and sizes) and your request, nothing else; local and offline never leave this computer.
      </p>
    </div>
  );
}
