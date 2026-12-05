import { useEffect, useState } from "react";
import { api, ApiError, uploadFile } from "../api";
import type { Action, Email, FinalResult, McpServer, ModelInfo, Preview, Settings, UsageStep } from "../types";
import { fmtSize } from "../util";
import { CostTable } from "./RunProgress";
import { DropZone, Field, Modal } from "./common";
import Icon from "./Icon";

const ACTION_TEXT: Record<Action, string> = {
  trash: "יועברו ל-Trash (ניתן לשחזר במשך 30 יום)",
  archive: "יועברו לארכיון",
  label: "יסומנו בתווית",
};

// ───────────────────────── confirmation (HITL) ─────────────────────────

export function ConfirmModal({ preview, emails, selected, onCancel, onConfirm, busy, error }: {
  preview: Preview; emails: Email[]; selected: Set<string>; busy: boolean; error: string;
  onCancel: () => void; onConfirm: (confirmCount: number) => void;
}) {
  const [typed, setTyped] = useState("");
  const chosen = emails.filter((e) => selected.has(e.id));
  const n = chosen.length;
  const size = chosen.reduce((a, e) => a + e.size_bytes, 0);
  const strong = n > preview.strong_confirm_over || preview.force_strong_confirm;
  const high = chosen.filter((e) => e.risk === "high").length;
  const bySender = new Map<string, number>();
  chosen.forEach((e) => bySender.set(e.sender, (bySender.get(e.sender) ?? 0) + 1));
  const top = [...bySender.entries()].sort((a, b) => b[1] - a[1]).slice(0, 5);
  const ok = !strong || typed.trim() === String(n);

  return (
    <Modal title="אישור לפני ביצוע" onClose={onCancel}>
      <div className="confirm-stat">
        <strong>{n.toLocaleString("he-IL")}</strong>
        <span>מיילים ({fmtSize(size)}) {ACTION_TEXT[preview.action]}{preview.action === "label" ? ` "${preview.label_name}"` : ""}</span>
      </div>
      <ul className="plain">
        {top.map(([s, c]) => <li key={s}><span dir="ltr">{s}</span> · {c}</li>)}
        {bySender.size > top.length && <li className="muted">ועוד {bySender.size - top.length} שולחים…</li>}
      </ul>
      {high > 0 && <div className="msg warn"><Icon name="alert" size={16} />{high} מהמיילים שנבחרו מסומנים בסיכון גבוה (כספי / משפטי / אישי). בדקי אותם שוב.</div>}
      {strong && (
        <Field label={`אישור מוגבר: הקלידי את מספר המיילים (${n}) כדי להפעיל את הכפתור`}>
          <input inputMode="numeric" value={typed} onChange={(e) => setTyped(e.target.value)} autoFocus dir="ltr" />
        </Field>
      )}
      {error && <div className="msg error"><Icon name="alert" size={16} />{error}</div>}
      <footer>
        <button className="btn ghost" onClick={onCancel} autoFocus={!strong}>בטלי</button>
        <button className={`btn ${preview.action === "trash" ? "danger" : "primary"}`} disabled={!ok || busy} onClick={() => onConfirm(n)}>
          {busy ? "מבצע…" : "אשרי וביצעי"}
        </button>
      </footer>
    </Modal>
  );
}

// ───────────────────────── result ─────────────────────────

const STATUS_TITLE: Record<FinalResult["status"], string> = {
  done: "הושלם", partial: "הושלם חלקית", refused: "הבקשה לא בוצעה", cancelled: "בוטל",
  no_matches: "לא נמצאו מיילים", error: "שגיאה",
};

export function ResultCard({ final, runId, steps, onNew }: {
  final: FinalResult; runId: string | null; steps: UsageStep[]; onNew: () => void;
}) {
  const [undoMsg, setUndoMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const r = final.result;
  const canUndo = !!r && r.succeeded > 0 && !undoMsg;

  const undo = async () => {
    setBusy(true);
    try {
      const res = await api<{ restored: number; failed: number }>(`/api/runs/${runId}/undo`, { method: "POST" });
      setUndoMsg(`${res.restored} מיילים שוחזרו${res.failed ? `, ${res.failed} נכשלו` : ""}.`);
    } catch (e) { setUndoMsg(e instanceof ApiError ? e.message : "השחזור נכשל"); }
    finally { setBusy(false); }
  };

  const bad = final.status === "error" || final.status === "refused";
  const neutral = final.status === "cancelled" || final.status === "no_matches";
  const ico = bad ? "alert" : neutral ? "inbox" : "check";
  return (
    <div className={`panel result ${bad ? "bad" : neutral ? "neutral" : ""}`}>
      <span className="big-ico"><Icon name={ico} size={30} strokeWidth={2.2} /></span>
      <h2>{STATUS_TITLE[final.status]}</h2>
      <p className="lead">{final.summary}</p>
      {r && (
        <div className="cards">
          <div className="stat good"><span className="ico"><Icon name="check" /></span><div><span>בוצעו</span><strong>{r.succeeded}</strong></div></div>
          <div className={`stat ${r.failed_count ? "bad" : ""}`}><span className="ico"><Icon name="alert" /></span><div><span>נכשלו</span><strong>{r.failed_count}</strong></div></div>
          {r.action === "trash" && <div className="stat"><span className="ico"><Icon name="size" /></span><div><span>נפח ששוחרר</span><strong>{fmtSize(r.freed_bytes)}</strong></div></div>}
        </div>
      )}
      {r && r.failed_count > 0 && (
        <details open className="left">
          <summary>{r.failed_count} כשלונות</summary>
          <ul className="plain">{r.failed.slice(0, 10).map((f) => <li key={f.id}><code>{f.id}</code> {f.error}</li>)}</ul>
        </details>
      )}
      {r && r.protected_added.length > 0 && <div className="msg info"><Icon name="shield" size={16} />נוספו לרשימת ההגנה: {r.protected_added.join(", ")}</div>}
      {undoMsg && <div className="msg ok" style={{ marginTop: ".6rem", justifyContent: "center" }}>{undoMsg}</div>}
      <div className="actions">
        {canUndo && <button className="btn" disabled={busy} onClick={undo}><Icon name="undo" size={16} />בטלי פעולה</button>}
        {runId && r && <a className="btn" href={`/api/runs/${runId}/report.csv`} download><Icon name="download" size={16} />ייצוא דוח (CSV)</a>}
        <button className="btn primary" onClick={onNew}>ניקוי חדש</button>
      </div>
      <div className="left">
        <h3>עלות ושימוש</h3>
        <CostTable steps={steps} />
        {final.elapsed_s !== undefined && <div className="hint" style={{ marginTop: ".4rem" }}>זמן כולל: {final.elapsed_s}s</div>}
      </div>
    </div>
  );
}

// ───────────────────────── settings ─────────────────────────

export function SettingsModal({ settings, server, onClose, onSaved }: {
  settings: Settings; server: McpServer | null; onClose: () => void; onSaved: () => void;
}) {
  const [orKey, setOrKey] = useState("");
  const [lsKey, setLsKey] = useState("");
  const [lsProject, setLsProject] = useState(settings.langsmith_project);
  const [model, setModel] = useState(settings.model);
  const [equiv, setEquiv] = useState(settings.equivalent_model);
  const [minAge, setMinAge] = useState(String(settings.min_age_days));
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [filter, setFilter] = useState("");
  const [protectedText, setProtectedText] = useState("");
  const [msg, setMsg] = useState("");

  useEffect(() => {
    api<{ models: ModelInfo[] }>("/api/models").then((r) => setModels(r.models)).catch(() => setMsg("לא הצלחתי לטעון את רשימת המודלים מ-OpenRouter."));
    api<{ senders: string[] }>("/api/protected").then((r) => setProtectedText(r.senders.join("\n"))).catch(() => {});
  }, []);

  const shown = models.filter((m) => !filter || m.id.toLowerCase().includes(filter.toLowerCase()));
  const price = (m: ModelInfo) => m.free ? "חינמי" : `$${(m.prompt_price * 1e6).toFixed(2)} / $${(m.completion_price * 1e6).toFixed(2)} למיליון`;

  const save = async () => {
    try {
      await api("/api/settings", { method: "PUT", json: {
        openrouter_api_key: orKey, langsmith_api_key: lsKey, langsmith_project: lsProject,
        model, equivalent_model: equiv, min_age_days: Math.max(1, parseInt(minAge) || 30) } });
      await api("/api/protected", { method: "PUT", json: { senders: protectedText.split(/[\n,;]/).map((s) => s.trim()).filter(Boolean) } });
      setOrKey(""); setLsKey(""); setMsg("נשמר ✓"); onSaved();
    } catch (e) { setMsg(e instanceof ApiError ? e.message : "השמירה נכשלה"); }
  };
  const upload = async (path: string, f: File, then?: (r: { senders?: string[] }) => void) => {
    try { const r = await uploadFile<{ senders?: string[] }>(path, f); then?.(r); setMsg(`${f.name} נטען ✓`); onSaved(); }
    catch (e) { setMsg(e instanceof ApiError ? e.message : "הטעינה נכשלה"); }
  };

  return (
    <Modal title="הגדרות" onClose={onClose} wide>
      <section>
        <h3><Icon name="plug" size={16} />חיבור ל-Gmail</h3>
        <DropZone accept=".json" onFile={(f) => upload("/api/credentials", f)}>
          <strong>גררי לכאן את credentials.json</strong> או לחצי לבחירה
          <div className="hint">{server?.has_credentials ? "קיים קובץ credentials.json. אפשר להחליף." : "עדיין לא הועלה. ראי README איך מקבלים אותו מ-Google Cloud Console."}</div>
        </DropZone>
      </section>

      <section>
        <h3><Icon name="sparkle" size={16} />מודל ומפתחות</h3>
        <Field label={`מפתח OpenRouter ${settings.openrouter_api_key_set ? "(שמור - השאירי ריק כדי לא לשנות)" : ""}`}>
          <input type="password" autoComplete="off" dir="ltr" value={orKey} onChange={(e) => setOrKey(e.target.value)} placeholder="sk-or-…" />
        </Field>
        <Field label="מודל">
          <input type="search" placeholder="חיפוש מודל…" value={filter} onChange={(e) => setFilter(e.target.value)} />
          <select value={model} onChange={(e) => setModel(e.target.value)} size={6} dir="ltr">
            {!shown.some((m) => m.id === model) && <option value={model}>{model}</option>}
            {shown.map((m) => <option key={m.id} value={m.id}>{m.free ? "🆓 " : "💲 "}{m.id} · {price(m)}</option>)}
          </select>
        </Field>
        <Field label="מודל שווה-ערך לחישוב עלות תיאורטית של מודלים חינמיים">
          <select value={equiv} onChange={(e) => setEquiv(e.target.value)} dir="ltr">
            {!models.some((m) => m.id === equiv) && <option value={equiv}>{equiv}</option>}
            {models.filter((m) => !m.free).slice(0, 300).map((m) => <option key={m.id} value={m.id}>{m.id}</option>)}
          </select>
        </Field>
      </section>

      <section>
        <h3><Icon name="search" size={16} />LangSmith (אופציונלי)</h3>
        <Field label={`מפתח LangSmith ${settings.langsmith_api_key_set ? "(שמור)" : ""}`}>
          <input type="password" autoComplete="off" dir="ltr" value={lsKey} onChange={(e) => setLsKey(e.target.value)} placeholder="lsv2_…" />
        </Field>
        <Field label="שם פרויקט"><input dir="ltr" value={lsProject} onChange={(e) => setLsProject(e.target.value)} /></Field>
        {settings.langsmith_url && <a href={settings.langsmith_url} target="_blank" rel="noreferrer">פתחי את הפרויקט ב-LangSmith <Icon name="external" size={13} /></a>}
      </section>

      <section>
        <h3><Icon name="shield" size={16} />בטיחות</h3>
        <Field label="גיל מינימלי של מיילים שיכולים להיכלל (ימים)" hint="רצפה קבועה: אי אפשר לבטל, רק לשנות (מינימום 1).">
          <input type="number" min="1" value={minAge} onChange={(e) => setMinAge(e.target.value)} />
        </Field>
        <Field label="רשימת הגנה: שולחים שלעולם לא ייכללו (אחד בכל שורה)">
          <textarea rows={5} dir="ltr" value={protectedText} onChange={(e) => setProtectedText(e.target.value)} />
        </Field>
        <DropZone accept=".json,.csv,.txt" onFile={(f) => upload("/api/protected/import", f, (r) => r.senders && setProtectedText(r.senders.join("\n")))}>
          גררי לכאן קובץ JSON / CSV של שולחים להגנה
        </DropZone>
        <div className="actions">
          <a className="btn small" href="/api/protected/export" download><Icon name="download" size={14} />ייצוא רשימת הגנה</a>
          <a className="btn small" href="/api/profiles/export" download><Icon name="download" size={14} />ייצוא פרופילים</a>
        </div>
        <DropZone accept=".json" onFile={(f) => upload("/api/profiles/import", f)}>ייבוא פרופילים (JSON)</DropZone>
      </section>

      {msg && <div className="msg info">{msg}</div>}
      <footer>
        <button className="btn ghost" onClick={onClose}>סגירה</button>
        <button className="btn primary" onClick={save}>שמירה</button>
      </footer>
    </Modal>
  );
}

// ───────────────────────── help ─────────────────────────

export function HelpModal({ onClose }: { onClose: () => void }) {
  return (
    <Modal title="מדריך קצר" onClose={onClose}>
      <ol className="steps">
        <li><strong>התחברות:</strong> בהגדרות העלי <code>credentials.json</code>, ובפאנל ה-MCP לחצי "התחברי ל-Gmail".</li>
        <li><strong>קריטריונים:</strong> מלאי את הטופס (שולח, גיל, גודל, קטגוריה…) ו/או כתבי משפט חופשי. שאילתת Gmail מוצגת בזמן אמת.</li>
        <li><strong>תצוגה מקדימה:</strong> רואים את המיילים התואמים, למה נתפסו, ורמת סיכון. הורידי סימון משורות, או "הגני על שולח".</li>
        <li><strong>אישור:</strong> בלי אישור שלך לא משתנה כלום. מעל 100 מיילים (או סיכון גבוה) צריך להקליד את המספר.</li>
        <li><strong>ביצוע ושחזור:</strong> מיילים עוברים ל-Trash בלבד (30 יום לשחזור) וניתן ללחוץ "בטלי פעולה".</li>
      </ol>
      <h3>הגנות קבועות</h3>
      <p>מיילים עם כוכב, מסומנים "חשוב", נשלחים או טיוטות, שולחים ברשימת ההגנה, ומיילים צעירים מהרצפה (ברירת מחדל 30 יום) לא נכללים לעולם.</p>
      <h3>שאלות לדוגמה</h3>
      <ul className="plain">
        <li>"מחק ניוזלטרים ישנים משנה"</li>
        <li>"העבר לארכיון מיילים גדולים מ-10MB"</li>
        <li>"נקה מיילים קידומיים שלא נקראו מלפני חצי שנה"</li>
      </ul>
      <p className="hint">הסוכן עוסק רק בניקוי וארגון Gmail. בקשות אחרות יידחו.</p>
    </Modal>
  );
}
