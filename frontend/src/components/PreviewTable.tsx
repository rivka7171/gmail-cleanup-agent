import { Fragment, useMemo, useState } from "react";
import type { Email, Preview, Risk } from "../types";
import { fmtDate, fmtSize, RISK_ORDER } from "../util";
import { RiskBadge } from "./common";
import Icon from "./Icon";

type SortKey = "date" | "size" | "sender" | "risk";

function Avatar({ name }: { name: string }) {
  let h = 0;
  for (const ch of name) h = (h * 31 + ch.charCodeAt(0)) % 360;
  return <span className="avatar" style={{ background: `hsl(${h} 52% 46%)` }} aria-hidden>{(name[0] || "?").toUpperCase()}</span>;
}

export default function PreviewTable({ preview, emails, selected, setSelected, protect, onProtect, onMore, loadingMore, onApprove, onCancel }: {
  preview: Preview;
  emails: Email[];
  selected: Set<string>;
  setSelected: (s: Set<string>) => void;
  protect: Set<string>;
  onProtect: (sender: string) => void;
  onMore: () => void;
  loadingMore: boolean;
  onApprove: () => void;
  onCancel: () => void;
}) {
  const [view, setView] = useState<"rows" | "groups">("groups");
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: "size", dir: -1 });
  const [riskFilter, setRiskFilter] = useState<"all" | "medium" | "high">("all");
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState<Set<string>>(new Set());

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase();
    const minRisk = riskFilter === "all" ? 0 : RISK_ORDER[riskFilter as Risk];
    const list = emails.filter((e) =>
      RISK_ORDER[e.risk] >= minRisk &&
      (!q || e.subject.toLowerCase().includes(q) || e.sender.includes(q) || (e.sender_name ?? "").toLowerCase().includes(q)));
    const cmp = (a: Email, b: Email) => {
      switch (sort.key) {
        case "size": return a.size_bytes - b.size_bytes;
        case "date": return new Date(a.date).getTime() - new Date(b.date).getTime();
        case "risk": return RISK_ORDER[a.risk] - RISK_ORDER[b.risk];
        default: return a.sender.localeCompare(b.sender);
      }
    };
    return [...list].sort((a, b) => cmp(a, b) * sort.dir);
  }, [emails, sort, riskFilter, search]);

  const groups = useMemo(() => {
    const m = new Map<string, { sender: string; name: string; items: Email[]; size: number; risk: Risk }>();
    for (const e of visible) {
      const g = m.get(e.sender) ?? { sender: e.sender, name: e.sender_name, items: [], size: 0, risk: "low" as Risk };
      g.items.push(e); g.size += e.size_bytes;
      if (RISK_ORDER[e.risk] > RISK_ORDER[g.risk]) g.risk = e.risk;
      m.set(e.sender, g);
    }
    return [...m.values()].sort((a, b) => b.items.length - a.items.length);
  }, [visible]);

  const toggle = (ids: string[], on: boolean) => {
    const s = new Set(selected);
    ids.forEach((id) => (on ? s.add(id) : s.delete(id)));
    setSelected(s);
  };
  const header = (key: SortKey, label: string) => (
    <th>
      <button className="th-btn" onClick={() => setSort({ key, dir: sort.key === key ? (-sort.dir as 1 | -1) : -1 })}>
        {label}{sort.key === key ? (sort.dir === -1 ? " ↓" : " ↑") : ""}
      </button>
    </th>
  );

  const selectedEmails = emails.filter((e) => selected.has(e.id));
  const selectedSize = selectedEmails.reduce((a, e) => a + e.size_bytes, 0);
  const senders = new Set(emails.map((e) => e.sender)).size;
  const allVisibleSelected = visible.length > 0 && visible.every((e) => selected.has(e.id));
  const ev = preview.evaluation;

  return (
    <div className="panel">
      <div className="panel-title">
        <span className="tile"><Icon name="inbox" /></span>
        <div><h2>תצוגה מקדימה</h2><div className="hint">בדקי מה ייתפס, הורידי סימון ממה שרוצים לשמור</div></div>
      </div>

      <div className="cards">
        <div className="stat"><span className="ico"><Icon name="mail" /></span><div><span>סה״כ התאמות</span><strong>{preview.total_estimate.toLocaleString("he-IL")}</strong></div></div>
        <div className="stat"><span className="ico"><Icon name="check" /></span><div><span>נבחרו</span><strong>{selected.size.toLocaleString("he-IL")}<small className="muted"> / {emails.length}</small></strong></div></div>
        <div className="stat"><span className="ico"><Icon name="size" /></span><div><span>נפח נבחר</span><strong>{fmtSize(selectedSize)}</strong></div></div>
        <div className="stat"><span className="ico"><Icon name="user" /></span><div><span>שולחים</span><strong>{senders}</strong></div></div>
        <div className={`stat ${ev.passed ? "good" : "bad"}`}><span className="ico"><Icon name={ev.passed ? "shield" : "alert"} /></span>
          <div><span>הערכת בטיחות</span><strong>{ev.score != null ? `${ev.score}/5` : "—"}</strong></div></div>
      </div>

      <div className="stack">
        {preview.criteria_tags.length > 0 && (
          <div className="tags" aria-label="קריטריונים">
            {preview.criteria_tags.map((t) => <span className="chip static" key={t}>{t}</span>)}
          </div>
        )}
        {ev.reason && <div className={`msg ${ev.passed ? "info" : "warn"}`}><Icon name={ev.passed ? "shield" : "alert"} size={16} />{ev.reason}</div>}
        {preview.warnings.map((w) => <div className="msg warn" key={w}><Icon name="alert" size={16} />{w}</div>)}
        {preview.total_estimate > emails.length && !preview.has_more && (
          <div className="msg info"><Icon name="inbox" size={16} />מוצגים {emails.length} מתוך כ-{preview.total_estimate} - ההערכה של Gmail אינה מדויקת.</div>
        )}
      </div>

      <div className="toolbar">
        <div className="seg" role="tablist">
          <button role="tab" aria-selected={view === "groups"} className={view === "groups" ? "on" : ""} onClick={() => setView("groups")}>לפי שולח</button>
          <button role="tab" aria-selected={view === "rows"} className={view === "rows" ? "on" : ""} onClick={() => setView("rows")}>לפי שורות</button>
        </div>
        <div className="search">
          <Icon name="search" size={15} />
          <input type="search" placeholder="חיפוש בנושא או בשולח" value={search} onChange={(e) => setSearch(e.target.value)} />
        </div>
        <select value={riskFilter} onChange={(e) => setRiskFilter(e.target.value as typeof riskFilter)} aria-label="סינון לפי סיכון">
          <option value="all">כל רמות הסיכון</option><option value="medium">סיכון בינוני ומעלה</option><option value="high">סיכון גבוה בלבד</option>
        </select>
        <label className="check"><input type="checkbox" checked={allVisibleSelected}
          onChange={(e) => toggle(visible.map((x) => x.id), e.target.checked)} />בחרי הכול</label>
        <button className="btn small" onClick={() => setSelected(new Set(emails.filter((e) => e.risk === "low").map((e) => e.id)))}>
          <Icon name="shield" size={14} />רק סיכון נמוך
        </button>
      </div>

      <div className="table-wrap">
        {view === "groups" ? (
          <table className="data">
            <thead><tr><th style={{ width: "2.2rem" }}></th><th>שולח</th><th>נבחרו</th><th>נפח</th><th>סיכון</th><th></th></tr></thead>
            <tbody>
              {groups.map((g) => {
                const ids = g.items.map((e) => e.id);
                const n = ids.filter((id) => selected.has(id)).length;
                const isOpen = open.has(g.sender);
                return (
                  <Fragment key={g.sender}>
                    <tr className={protect.has(g.sender) ? "protected" : ""}>
                      <td><input type="checkbox" aria-label={`בחרי את כל המיילים של ${g.sender}`}
                        checked={n === ids.length} ref={(el) => { if (el) el.indeterminate = n > 0 && n < ids.length; }}
                        onChange={(e) => toggle(ids, e.target.checked)} /></td>
                      <td>
                        <button className="link sender-cell" onClick={() => { const o = new Set(open); isOpen ? o.delete(g.sender) : o.add(g.sender); setOpen(o); }}>
                          <Avatar name={g.name || g.sender} />
                          <span><strong style={{ color: "var(--text)" }}>{g.name !== g.sender ? g.name : g.sender.split("@")[0]}</strong>
                            <span dir="ltr" className="muted" style={{ display: "block", fontWeight: 400, fontSize: ".76rem" }}>{g.sender}</span></span>
                          <Icon name="chevron" size={14} style={{ transform: isOpen ? "rotate(90deg)" : "rotate(180deg)", transition: ".15s" }} />
                        </button>
                      </td>
                      <td className="num">{n} / {ids.length}</td>
                      <td className="num">{fmtSize(g.size)}</td>
                      <td><RiskBadge risk={g.risk} /></td>
                      <td><button className="btn small" onClick={() => onProtect(g.sender)} disabled={protect.has(g.sender)}>
                        <Icon name="shield" size={13} />{protect.has(g.sender) ? "מוגן" : "הגני על שולח זה"}</button></td>
                    </tr>
                    {isOpen && g.items.map((e) => <EmailRow key={e.id} e={e} selected={selected} toggle={toggle} compact />)}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        ) : (
          <table className="data">
            <thead><tr><th style={{ width: "2.2rem" }}></th>{header("sender", "שולח")}<th>נושא</th>{header("date", "תאריך")}{header("size", "גודל")}<th>למה נתפס</th>{header("risk", "סיכון")}<th></th></tr></thead>
            <tbody>
              {visible.map((e) => <EmailRow key={e.id} e={e} selected={selected} toggle={toggle}
                onProtect={onProtect} protected={protect.has(e.sender)} />)}
            </tbody>
          </table>
        )}
        {visible.length === 0 && <div className="empty">אין מיילים שמתאימים לסינון.</div>}
      </div>

      {preview.has_more && (
        <div style={{ textAlign: "center", marginTop: ".8rem" }}>
          <button className="btn" disabled={loadingMore} onClick={onMore}>{loadingMore ? "טוען…" : "טעני עוד מיילים"}</button>
        </div>
      )}

      <div className="actionbar">
        <div>
          נבחרו <strong>{selected.size}</strong> מתוך {emails.length} · {fmtSize(selectedSize)}
          {protect.size > 0 && <span className="muted"> · {protect.size} שולחים יתווספו לרשימת ההגנה</span>}
        </div>
        <div className="actions">
          <button className="btn ghost" onClick={onCancel}>בטלי</button>
          <button className="btn primary" disabled={selected.size === 0} onClick={onApprove}>
            המשיכי לאישור ({selected.size})<Icon name="chevron" size={16} style={{ transform: "rotate(180deg)" }} />
          </button>
        </div>
      </div>
    </div>
  );
}

function EmailRow({ e, selected, toggle, compact, onProtect, protected: prot }: {
  e: Email; selected: Set<string>; toggle: (ids: string[], on: boolean) => void; compact?: boolean;
  onProtect?: (s: string) => void; protected?: boolean;
}) {
  const why = <td className="why">{e.why.map((w) => <span className="chip static small" key={w}>{w}</span>)}</td>;
  return (
    <tr className={`${compact ? "sub" : ""} ${prot ? "protected" : ""} ${selected.has(e.id) ? "selected-row" : ""}`}>
      <td><input type="checkbox" checked={selected.has(e.id)} onChange={(ev) => toggle([e.id], ev.target.checked)} aria-label={`בחרי: ${e.subject}`} /></td>
      {!compact && <td dir="ltr" className="sender" title={e.sender}>{e.sender_name || e.sender}</td>}
      <td className="subject" title={e.subject} dir="auto">{e.subject}</td>
      <td className="num">{fmtDate(e.date)}</td>
      <td className="num">{fmtSize(e.size_bytes)}</td>
      {why}
      <td><RiskBadge risk={e.risk} reason={e.risk_reason} /></td>
      {!compact && <td>{onProtect && <button className="btn small ghost" onClick={() => onProtect(e.sender)} disabled={prot} title="הגני על שולח זה"><Icon name="shield" size={14} /></button>}</td>}
    </tr>
  );
}
