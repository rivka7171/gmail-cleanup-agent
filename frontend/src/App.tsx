import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";
import CriteriaForm from "./components/CriteriaForm";
import { ConfirmModal, HelpModal, ResultCard, SettingsModal } from "./components/Dialogs";
import Icon, { Logo } from "./components/Icon";
import McpPanel from "./components/McpPanel";
import PreviewTable from "./components/PreviewTable";
import RunProgress from "./components/RunProgress";
import type { Email, FinalResult, McpServer, NodeInfo, Preview, Settings, UsageStep } from "./types";
import { EMPTY_FORM, fmtCost, sumUsage, toCriteria, type FormState } from "./util";

type Phase = "idle" | "running" | "approval" | "executing" | "done";

export default function App() {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [server, setServer] = useState<McpServer | null>(null);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [userText, setUserText] = useState("");

  const [phase, setPhase] = useState<Phase>("idle");
  const [runId, setRunId] = useState<string | null>(null);
  const [nodes, setNodes] = useState<NodeInfo[]>([]);
  const [steps, setSteps] = useState<UsageStep[]>([]);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [emails, setEmails] = useState<Email[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [protect, setProtect] = useState<Set<string>>(new Set());
  const [final, setFinal] = useState<FinalResult | null>(null);
  const [error, setError] = useState("");

  const [showSettings, setShowSettings] = useState(false);
  const [showHelp, setShowHelp] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [confirmBusy, setConfirmBusy] = useState(false);
  const [confirmError, setConfirmError] = useState("");
  const [loadingMore, setLoadingMore] = useState(false);
  const es = useRef<EventSource | null>(null);

  const loadSettings = useCallback(
    () => api<Settings>("/api/settings").then(setSettings).catch((e) => setError(e.message)), []);
  const loadServer = useCallback(
    () => api<{ servers: McpServer[] }>("/api/mcp").then((r) => setServer(r.servers[0])).catch((e) => setError(e.message)), []);
  useEffect(() => { loadSettings(); loadServer(); return () => es.current?.close(); }, [loadSettings, loadServer]);

  const upsertNode = (n: Partial<NodeInfo> & { node: string }) =>
    setNodes((prev) => {
      const i = prev.findIndex((x) => x.node === n.node);
      if (i === -1) return [...prev, { label: n.node, status: "running", ...n } as NodeInfo];
      const copy = [...prev];
      copy[i] = { ...copy[i], ...n };
      return copy;
    });

  const listen = (id: string) => {
    es.current?.close();
    const source = new EventSource(`/api/runs/${id}/events`);
    es.current = source;
    const on = (type: string, fn: (ev: any) => void) =>  // eslint-disable-line @typescript-eslint/no-explicit-any
      source.addEventListener(type, (m) => fn(JSON.parse((m as MessageEvent).data)));

    on("node_start", (e) => upsertNode({ node: e.node, label: e.label, status: "running" }));
    on("node_end", (e) => {
      upsertNode({ node: e.node, label: e.label, status: "done", duration_s: e.duration_s });
    });
    on("node_error", (e) => upsertNode({ node: e.node, status: "error" }));
    on("awaiting_approval", (e) => {
      const p: Preview = e.preview;
      setSteps(e.usage.steps);
      setPreview(p);
      setEmails(p.emails);
      setSelected(new Set(p.emails.map((x) => x.id)));
      setProtect(new Set());
      setPhase("approval");
    });
    on("done", (e) => {
      setSteps(e.usage.steps);
      setFinal(e);
      setPhase("done");
      source.close();
      loadServer();
    });
    on("run_error", (e) => {
      setFinal({ status: "error", summary: e.message });
      setPhase("done");
      source.close();
    });
    source.onerror = () => {
      if (source.readyState === EventSource.CLOSED) return;
      // browser auto-reconnects (Last-Event-ID); only report if the server is really gone
      api("/api/health").catch(() => {
        setFinal({ status: "error", summary: "החיבור לשרת המקומי נותק. ודאי שהאפליקציה עדיין רצה." });
        setPhase("done");
        source.close();
      });
    };
  };

  const startRun = async () => {
    setError(""); setFinal(null); setPreview(null); setEmails([]); setNodes([]); setSteps([]); setShowConfirm(false);
    setPhase("running");
    try {
      const r = await api<{ run_id: string }>("/api/runs", {
        method: "POST", json: { criteria: toCriteria(form), user_text: userText, model: settings?.model } });
      setRunId(r.run_id);
      listen(r.run_id);
    } catch (e) {
      setPhase("idle");
      setError(e instanceof ApiError ? e.message : "לא ניתן להתחיל את הריצה");
    }
  };

  const decide = async (approved: boolean, confirmCount?: number) => {
    const body = { approved, selected_ids: [...selected], protect_senders: [...protect], confirm_count: confirmCount };
    try {
      await api(`/api/runs/${runId}/resume`, { method: "POST", json: body });
      setShowConfirm(false);
      setPhase("executing");
    } catch (e) {
      const msg = e instanceof ApiError ? e.message : "האישור נכשל";
      if (showConfirm) setConfirmError(msg); else setError(msg);
    }
  };

  const confirm = async (n: number) => {
    setConfirmBusy(true); setConfirmError("");
    await decide(true, n);
    setConfirmBusy(false);
  };

  const loadMore = async () => {
    setLoadingMore(true);
    try {
      const r = await api<{ emails: Email[]; has_more: boolean }>(`/api/runs/${runId}/more`, { method: "POST" });
      setEmails((prev) => [...prev, ...r.emails]);
      setSelected((prev) => new Set([...prev, ...r.emails.filter((e) => !protect.has(e.sender)).map((e) => e.id)]));
      setPreview((p) => (p ? { ...p, has_more: r.has_more, shown: p.shown + r.emails.length } : p));
    } catch (e) { setError(e instanceof ApiError ? e.message : "הטעינה נכשלה"); }
    finally { setLoadingMore(false); }
  };

  const protectSender = (sender: string) => {
    setProtect((p) => new Set(p).add(sender));
    setSelected((s) => { const n = new Set(s); emails.forEach((e) => e.sender === sender && n.delete(e.id)); return n; });
  };

  const reset = () => { es.current?.close(); setPhase("idle"); setFinal(null); setPreview(null); setEmails([]); setNodes([]); setSteps([]); setError(""); };
  const totals = sumUsage(steps);
  const busy = phase === "running" || phase === "executing";

  // which of the 4 steps is current: 0 criteria, 1 preview, 2 confirm, 3 result
  const current = phase === "idle" ? 0 : phase === "running" ? 1 : phase === "approval" ? (showConfirm ? 2 : 1) : phase === "executing" ? 2 : 3;
  const STEPS = ["קריטריונים", "תצוגה מקדימה", "אישור וביצוע", "תוצאה"];

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <Logo />
          <div><h1>Gmail Cleanup</h1><small>ניקוי מבוקר ובטוח של תיבת הדואר</small></div>
        </div>
        <div className="grow" />
        {server && (
          <span className={`pill ${server.connected ? "ok" : "warn"}`} title="חיבור ל-Gmail">
            <span className="dot" />
            {server.mock ? "מצב דמו" : server.connected ? (server.email ?? "מחובר") : "Gmail לא מחובר"}
          </span>
        )}
        {steps.length > 0 && (
          <span className="pill" title="טוקנים ועלות בריצה הנוכחית">
            {totals.tokens.toLocaleString("he-IL")} טוקנים · {fmtCost(totals.actual)}
            {totals.actual === 0 && totals.theoretical > 0 ? ` (תיאורטי ${fmtCost(totals.theoretical)})` : ""}
          </span>
        )}
        {settings && <span className="pill" dir="ltr" title="המודל הנבחר">{settings.model}</span>}
        <button className="icon-btn" onClick={() => setShowHelp(true)} aria-label="עזרה" title="עזרה"><Icon name="help" /></button>
        <button className="icon-btn" onClick={() => setShowSettings(true)} aria-label="הגדרות" title="הגדרות"><Icon name="settings" /></button>
      </header>

      {settings && !settings.openrouter_api_key_set && (
        <div className="banner">
          <Icon name="alert" size={16} />
          לא הוגדר מפתח OpenRouter - משפט חופשי וניתוח סיכון באמצעות מודל לא יעבדו. ניקוי לפי טופס יעבוד עם כללי סיכון בסיסיים.
          <button className="link" onClick={() => setShowSettings(true)}>הגדרת מפתח</button>
        </div>
      )}
      {error && <div className="banner error" role="alert"><Icon name="alert" size={16} />{error}<button className="link" onClick={() => setError("")}>סגירה</button></div>}

      <div className="stepper-wrap">
        <ol className="stepper" aria-label="התקדמות">
          {STEPS.map((label, i) => (
            <Fragment key={label}>
              <li className={`step ${i < current ? "done" : i === current ? "active" : ""}`} aria-current={i === current ? "step" : undefined}>
                <span className="num">{i < current ? <Icon name="check" size={14} strokeWidth={3} /> : i + 1}</span>
                <span className="label">{label}</span>
              </li>
              {i < STEPS.length - 1 && <span className={`step-line ${i < current ? "done" : ""}`} />}
            </Fragment>
          ))}
        </ol>
      </div>

      <main className="layout">
        <CriteriaForm form={form} setForm={setForm} userText={userText} setUserText={setUserText}
          minAge={settings?.min_age_days ?? 30} disabled={busy || phase === "approval"} disabledLabel={phase === "approval" ? "ממתין לאישור שלך" : undefined} onPreview={startRun} />

        <section className="center">
          {phase === "idle" && (
            <div className="panel hero">
              <h2>נקי את התיבה, בלי הפתעות</h2>
              <p className="sub">מגדירים מה לנקות, רואים בדיוק אילו מיילים ייתפסו ולמה, ורק אחרי אישור מפורש הם עוברים לאשפה, עם אפשרות שחזור.</p>
              <div className="tiles">
                <div className="tile-card"><div className="ico"><Icon name="shield" /></div><strong>הגנות קבועות</strong>
                  <span>מיילים עם כוכב, חשובים או שנשלחו על ידך לא נכללים לעולם.</span></div>
                <div className="tile-card"><div className="ico"><Icon name="clock" /></div><strong>רצפת גיל: {settings?.min_age_days ?? 30} ימים</strong>
                  <span>מיילים חדשים יותר לא ייתפסו, גם אם הקריטריונים מתאימים.</span></div>
                <div className="tile-card"><div className="ico"><Icon name="undo" /></div><strong>הכול ניתן לשחזור</strong>
                  <span>מחיקה היא העברה לאשפה בלבד. אין מחיקה לצמיתות.</span></div>
              </div>
              <div className="how">
                <div><strong>מגדירים</strong>מלאי את הטופס או כתבי משפט חופשי.</div>
                <div><strong>בודקים</strong>תצוגה מקדימה עם רמת סיכון לכל מייל.</div>
                <div><strong>מאשרים</strong>בוחרים מה לכלול, ומאשרים לפני הביצוע.</div>
              </div>
            </div>
          )}
          {(phase === "running" || phase === "executing") && <RunProgress nodes={nodes} steps={steps} />}
          {phase === "approval" && preview && (
            <PreviewTable preview={preview} emails={emails} selected={selected} setSelected={setSelected}
              protect={protect} onProtect={protectSender} onMore={loadMore} loadingMore={loadingMore}
              onApprove={() => { setConfirmError(""); setShowConfirm(true); }} onCancel={() => decide(false)} />
          )}
          {phase === "done" && final && <ResultCard final={final} runId={runId} steps={steps} onNew={reset} />}
        </section>

        <div className="side">
          <McpPanel server={server} onChange={loadServer} onOpenSettings={() => setShowSettings(true)} />
        </div>
      </main>

      {showConfirm && preview && (
        <ConfirmModal preview={preview} emails={emails} selected={selected} busy={confirmBusy} error={confirmError}
          onCancel={() => setShowConfirm(false)} onConfirm={confirm} />
      )}
      {showSettings && settings && (
        <SettingsModal settings={settings} server={server} onClose={() => setShowSettings(false)}
          onSaved={() => { loadSettings(); loadServer(); }} />
      )}
      {showHelp && <HelpModal onClose={() => setShowHelp(false)} />}
    </div>
  );
}
