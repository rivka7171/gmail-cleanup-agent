import { useEffect, useState, type ReactNode } from "react";
import { api, ApiError } from "../api";
import type { Action, Criteria } from "../types";
import { EMPTY_FORM, fromCriteria, toCriteria, type AgeUnit, type FormState } from "../util";
import { Field, TagInput } from "./common";
import Icon, { type IconName } from "./Icon";

const CATEGORIES: [string, string][] = [
  ["promotions", "קידומי מכירות"], ["social", "חברתי"], ["updates", "עדכונים"], ["forums", "פורומים"],
];
const ACTIONS: { id: Action; label: string; icon: IconName }[] = [
  { id: "trash", label: "העבר לאשפה", icon: "trash" },
  { id: "archive", label: "ארכיון", icon: "archive" },
  { id: "label", label: "הוסף תווית", icon: "tag" },
];

interface QueryInfo { query: string; tags: string[]; errors: string[]; warnings: string[] }

function Section({ icon, title, count, open, children }: {
  icon: IconName; title: string; count?: number; open?: boolean; children: ReactNode;
}) {
  return (
    <details className="section" open={open}>
      <summary>
        <span className="ico"><Icon name={icon} size={15} /></span>
        {title}
        {!!count && <span className="badge-count">{count}</span>}
        <Icon name="chevron" size={16} className="chev" />
      </summary>
      <div className="section-body">{children}</div>
    </details>
  );
}

export default function CriteriaForm({ form, setForm, userText, setUserText, minAge, disabled, disabledLabel, onPreview }: {
  form: FormState; setForm: (f: FormState) => void;
  userText: string; setUserText: (t: string) => void;
  minAge: number; disabled: boolean; disabledLabel?: string; onPreview: () => void;
}) {
  const [info, setInfo] = useState<QueryInfo | null>(null);
  const [profiles, setProfiles] = useState<Record<string, Criteria>>({});
  const [profile, setProfile] = useState("");
  const [msg, setMsg] = useState("");
  const set = <K extends keyof FormState>(k: K, v: FormState[K]) => setForm({ ...form, [k]: v });

  const refreshProfiles = () =>
    api<{ profiles: Record<string, Criteria> }>("/api/profiles").then((r) => setProfiles(r.profiles)).catch(() => {});
  useEffect(() => { refreshProfiles(); }, []);

  // live Gmail query (deterministic, no LLM)
  useEffect(() => {
    const t = setTimeout(() => {
      api<QueryInfo>("/api/query", { method: "POST", json: { criteria: toCriteria(form) } })
        .then(setInfo).catch(() => setInfo(null));
    }, 350);
    return () => clearTimeout(t);
  }, [form]);

  const saveProfile = async () => {
    const name = window.prompt("שם לפרופיל:", profile || "");
    if (!name) return;
    try {
      const r = await api<{ profiles: Record<string, Criteria> }>("/api/profiles", { method: "PUT", json: { name, criteria: toCriteria(form) } });
      setProfiles(r.profiles); setProfile(name); setMsg("הפרופיל נשמר");
    } catch (e) { setMsg(e instanceof ApiError ? e.message : "שמירה נכשלה"); }
  };
  const deleteProfile = async () => {
    if (!profile || !window.confirm(`למחוק את הפרופיל "${profile}"?`)) return;
    const r = await api<{ profiles: Record<string, Criteria> }>(`/api/profiles/${encodeURIComponent(profile)}`, { method: "DELETE" });
    setProfiles(r.profiles); setProfile("");
  };
  const loadProfile = (name: string) => {
    setProfile(name);
    if (name && profiles[name]) setForm(fromCriteria(profiles[name]));
  };

  const hasErrors = !!info?.errors.length;
  const canRun = !disabled && (userText.trim().length > 0 || !hasErrors);
  const toggleCat = (c: string) =>
    set("categories", form.categories.includes(c) ? form.categories.filter((x) => x !== c) : [...form.categories, c]);

  const nWho = form.senders_include.length + form.senders_exclude.length;
  const nWhen = (form.ageValue ? 1 : 0) + (form.larger_mb ? 1 : 0) + (form.smaller_mb ? 1 : 0) + (form.after ? 1 : 0) + (form.before ? 1 : 0);
  const nType = form.categories.length + (form.newsletter_only ? 1 : 0) + (form.read_state !== "any" ? 1 : 0) + (form.attachment !== "any" ? 1 : 0);
  const nAdv = form.subject_words.length + form.body_words.length + form.exclude_words.length + form.labels_include.length + form.labels_exclude.length;

  return (
    <form className="panel form-panel" onSubmit={(e) => { e.preventDefault(); if (canRun) onPreview(); }}>
      <div className="form-head">
        <div className="panel-title">
          <span className="tile"><Icon name="filter" /></span>
          <div><h2>מה לנקות?</h2><div className="hint">הגדירי קריטריונים. שום דבר לא ישתנה לפני אישור שלך.</div></div>
        </div>
      </div>

      <div className="form-body">
        <div className="ai-box">
          <label className="field">
            <span className="field-label"><Icon name="sparkle" size={14} />תארי במשפט (אופציונלי)</span>
            <textarea rows={2} value={userText} dir="auto" maxLength={1000}
              placeholder='למשל: "מחק ניוזלטרים ישנים משנה"' onChange={(e) => setUserText(e.target.value)} />
          </label>
          <div className="hint">המודל ימלא רק שדות שהשארת ריקים. מה שמילאת בטופס תמיד קודם.</div>
        </div>

        <div className="profile-row">
          <select value={profile} onChange={(e) => loadProfile(e.target.value)} aria-label="פרופיל שמור">
            <option value="">פרופיל שמור…</option>
            {Object.keys(profiles).map((n) => <option key={n}>{n}</option>)}
          </select>
          <button type="button" className="btn small" onClick={saveProfile}>שמרי</button>
          <button type="button" className="btn small ghost" disabled={!profile} onClick={deleteProfile}>מחקי</button>
          <button type="button" className="btn small ghost" onClick={() => { setForm(EMPTY_FORM); setUserText(""); setProfile(""); }}>נקי</button>
        </div>
        {msg && <div className="hint">{msg}</div>}

        <Section icon="user" title="מי שלח" count={nWho} open>
          <Field label="שולחים או דומיינים"><TagInput value={form.senders_include} onChange={(v) => set("senders_include", v)} placeholder="medium.com, news@shop.com" /></Field>
          <Field label="להוציא שולחים"><TagInput value={form.senders_exclude} onChange={(v) => set("senders_exclude", v)} placeholder="boss@company.com" /></Field>
        </Section>

        <Section icon="clock" title="גיל וגודל" count={nWhen} open>
          <Field label="ישן מ-" hint={`רצפת בטיחות: מיילים צעירים מ-${minAge} ימים לא ייכללו לעולם (ניתן לשינוי בהגדרות).`}>
            <div className="inline">
              <input type="number" min="1" value={form.ageValue} onChange={(e) => set("ageValue", e.target.value)} />
              <select value={form.ageUnit} onChange={(e) => set("ageUnit", e.target.value as AgeUnit)} style={{ width: "auto" }}>
                <option value="days">ימים</option><option value="months">חודשים</option><option value="years">שנים</option>
              </select>
            </div>
          </Field>
          <div className="row">
            <Field label="גדול מ- (MB)"><input type="number" min="0" step="any" value={form.larger_mb} onChange={(e) => set("larger_mb", e.target.value)} /></Field>
            <Field label="קטן מ- (MB)"><input type="number" min="0" step="any" value={form.smaller_mb} onChange={(e) => set("smaller_mb", e.target.value)} /></Field>
          </div>
          <div className="row">
            <Field label="מתאריך"><input type="date" value={(form.after ?? "").replace(/\//g, "-")} onChange={(e) => set("after", e.target.value || null)} /></Field>
            <Field label="עד תאריך"><input type="date" value={(form.before ?? "").replace(/\//g, "-")} onChange={(e) => set("before", e.target.value || null)} /></Field>
          </div>
        </Section>

        <Section icon="inbox" title="סוג ההודעה" count={nType} open>
          <div className="chips-check" role="group" aria-label="קטגוריות">
            {CATEGORIES.map(([id, label]) => (
              <label key={id} className={`toggle-chip ${form.categories.includes(id) ? "on" : ""}`}>
                <input type="checkbox" checked={form.categories.includes(id)} onChange={() => toggleCat(id)} />{label}
              </label>
            ))}
          </div>
          <label className="check"><input type="checkbox" checked={form.newsletter_only} onChange={(e) => set("newsletter_only", e.target.checked)} />
            ניוזלטרים בלבד <span className="hint">(משוער - לפי קישור הסרה)</span></label>
          <div className="row">
            <Field label="מצב קריאה">
              <select value={form.read_state} onChange={(e) => set("read_state", e.target.value as FormState["read_state"])}>
                <option value="any">הכול</option><option value="read">נקרא</option><option value="unread">לא נקרא</option>
              </select>
            </Field>
            <Field label="קובץ מצורף">
              <select value={form.attachment} onChange={(e) => set("attachment", e.target.value as FormState["attachment"])}>
                <option value="any">הכול</option><option value="yes">יש</option><option value="no">אין</option>
              </select>
            </Field>
          </div>
          {form.attachment === "yes" && (
            <Field label="סוגי קבצים"><TagInput value={form.attachment_types} onChange={(v) => set("attachment_types", v)} placeholder="pdf, zip" /></Field>
          )}
        </Section>

        <Section icon="tag" title="תוכן ותוויות (מתקדם)" count={nAdv}>
          <Field label="נושא מכיל"><TagInput value={form.subject_words} onChange={(v) => set("subject_words", v)} /></Field>
          <Field label="טקסט מכיל"><TagInput value={form.body_words} onChange={(v) => set("body_words", v)} /></Field>
          <Field label="לא מכיל מילים"><TagInput value={form.exclude_words} onChange={(v) => set("exclude_words", v)} /></Field>
          <Field label="רק מתוך תוויות"><TagInput value={form.labels_include} onChange={(v) => set("labels_include", v)} /></Field>
          <Field label="להוציא תוויות"><TagInput value={form.labels_exclude} onChange={(v) => set("labels_exclude", v)} /></Field>
          <Field label="מיקום">
            <select value={form.location} onChange={(e) => set("location", e.target.value as FormState["location"])}>
              <option value="inbox">דואר נכנס בלבד</option><option value="anywhere">כל המיילים</option>
            </select>
          </Field>
        </Section>

        <div>
          <div className="field-label" style={{ marginBottom: ".4rem" }}>מה לעשות עם ההודעות?</div>
          <div className="segmented" role="radiogroup" aria-label="פעולה">
            {ACTIONS.map((a) => (
              <label key={a.id} className={`seg-opt ${form.action === a.id ? "on" : ""} ${a.id === "trash" ? "danger" : ""}`}>
                <input type="radio" name="action" checked={form.action === a.id} onChange={() => set("action", a.id)} />
                <Icon name={a.icon} size={20} />{a.label}
              </label>
            ))}
          </div>
          {form.action === "label" && <div style={{ marginTop: ".5rem" }}><Field label="שם התווית"><input value={form.label_name} onChange={(e) => set("label_name", e.target.value)} /></Field></div>}
          <div className="hint" style={{ marginTop: ".4rem" }}>אשפה = ניתן לשחזר במשך 30 יום. אין מחיקה לצמיתות.</div>
        </div>

        <details className="query-box">
          <summary><Icon name="search" size={14} />שאילתת Gmail שתשלח</summary>
          <code dir="ltr">{info?.query ?? "…"}</code>
          <div className="query-actions">
            <button type="button" className="btn small ghost" style={{ color: "#a5b4fc" }}
              onClick={() => info && navigator.clipboard?.writeText(info.query)}>העתקי</button>
          </div>
        </details>

        {info?.errors.map((e) => <div className="msg error" key={e}><Icon name="alert" size={16} />{e}</div>)}
        {info?.warnings.map((w) => <div className="msg warn" key={w}><Icon name="alert" size={16} />{w}</div>)}
      </div>

      <div className="form-foot">
        <button className="btn primary big" type="submit" disabled={!canRun}>
          <Icon name="search" size={18} />{disabled ? (disabledLabel ?? "ריצה בעיצומה…") : "תצוגה מקדימה"}
        </button>
      </div>
    </form>
  );
}
