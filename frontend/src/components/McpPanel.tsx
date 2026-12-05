import { useState } from "react";
import { api, ApiError } from "../api";
import type { McpServer } from "../types";
import Icon from "./Icon";

export default function McpPanel({ server, onChange, onOpenSettings }: {
  server: McpServer | null; onChange: () => void; onOpenSettings: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  const act = async (path: string) => {
    setBusy(true); setErr("");
    try { await api(path, { method: "POST" }); onChange(); }
    catch (e) { setErr(e instanceof ApiError ? e.message : "הפעולה נכשלה"); }
    finally { setBusy(false); }
  };

  return (
    <aside className="panel" aria-label="MCP">
      <div className="panel-title">
        <span className="tile"><Icon name="plug" /></span>
        <div><h2>MCP פעילים</h2><div className="hint">הכלים שהסוכן משתמש בהם</div></div>
      </div>

      {!server && <div className="stack"><div className="skeleton" /><div className="skeleton" /></div>}
      {server && (
        <>
          <div className="server">
            <div className="server-head">
              <span className={`dot ${server.running ? "on" : "off"}`} aria-hidden />
              <strong dir="ltr">{server.name}</strong>
              <span className="badge">{server.transport}</span>
              {server.mock && <span className="badge warn">דמו</span>}
            </div>
            <div className="hint">{server.description}</div>
            <div>
              <div className="kv"><span>שרת</span><span>{server.running ? "פועל" : "לא פועל"}</span></div>
              <div className="kv"><span>Gmail</span><span>{server.connected ? "מחובר" : "לא מחובר"}</span></div>
              {server.email && <div className="kv"><span>חשבון</span><span dir="ltr">{server.email}</span></div>}
            </div>
            {server.error && <div className="msg error"><Icon name="alert" size={16} />{server.error}</div>}
          </div>

          {!server.mock && !server.connected && (
            <div className="auth">
              <div className="hint">
                {server.has_credentials
                  ? "credentials.json קיים. לחצי כדי להתחבר - ייפתח דפדפן לאישור מול Google."
                  : "כדי להתחבר נדרש credentials.json (OAuth של Google)."}
              </div>
              {!server.has_credentials
                ? <button className="btn" onClick={onOpenSettings}><Icon name="upload" size={16} />העלי credentials.json</button>
                : <button className="btn primary" disabled={busy} onClick={() => act("/api/mcp/connect")}>
                    {busy ? "ממתין לאישור בדפדפן…" : "התחברי ל-Gmail"}
                  </button>}
            </div>
          )}
          {!server.mock && server.connected && (
            <button className="btn ghost small" disabled={busy} onClick={() => act("/api/mcp/disconnect")}>התנתקי מהחשבון</button>
          )}
          {err && <div className="msg error"><Icon name="alert" size={16} />{err}</div>}

          <details style={{ marginTop: ".6rem" }}>
            <summary style={{ cursor: "pointer", fontWeight: 700, fontSize: ".85rem" }}>כלים שהשרת חושף ({server.tools.length})</summary>
            <ul className="tools">
              {server.tools.map((t) => (
                <li key={t.name}><code dir="ltr">{t.name}</code><div className="hint">{t.description}</div></li>
              ))}
            </ul>
          </details>
        </>
      )}
    </aside>
  );
}
