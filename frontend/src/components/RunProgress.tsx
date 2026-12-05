import type { NodeInfo, UsageStep } from "../types";
import { fmtCost, sumUsage } from "../util";
import Icon from "./Icon";

const STEP_HE: Record<string, string> = {
  guardrails: "בדיקת תחום", translate: "תרגום משפט", analyze: "ניתוח סיכון", evaluator: "הערכת בטיחות",
};

export function CostTable({ steps }: { steps: UsageStep[] }) {
  if (!steps.length) {
    return <div className="hint">עדיין אין קריאות למודל. ריצה לפי טופס בלבד צורכת קריאות רק בשלבי הניתוח וההערכה.</div>;
  }
  const t = sumUsage(steps);
  const free = t.actual === 0 && t.theoretical > 0;
  return (
    <table className="cost">
      <thead>
        <tr><th>שלב</th><th>מודל</th><th>טוקנים</th><th>עלות בפועל</th><th>עלות תיאורטית</th></tr>
      </thead>
      <tbody>
        {steps.map((s, i) => (
          <tr key={i}>
            <td>{STEP_HE[s.step] ?? s.step}</td>
            <td dir="ltr" className="muted">{s.model.split("/").pop()}</td>
            <td>{s.total_tokens.toLocaleString("he-IL")}</td>
            <td>{fmtCost(s.cost_actual)}</td>
            <td>{fmtCost(s.cost_theoretical)}</td>
          </tr>
        ))}
      </tbody>
      <tfoot>
        <tr>
          <td colSpan={2}>סה״כ</td>
          <td>{t.tokens.toLocaleString("he-IL")}</td>
          <td>{fmtCost(t.actual)}</td>
          <td>{fmtCost(t.theoretical)}</td>
        </tr>
      </tfoot>
      {free && <caption>מודל חינמי: העלות בפועל 0. העלות התיאורטית היא מה שהיה עולה לפי תעריף של מודל בתשלום שווה-ערך.</caption>}
    </table>
  );
}

export default function RunProgress({ nodes, steps }: { nodes: NodeInfo[]; steps: UsageStep[] }) {
  return (
    <div className="panel" aria-live="polite">
      <div className="panel-title">
        <span className="tile"><Icon name="sparkle" /></span>
        <div><h2>הסוכן עובד…</h2><div className="hint">כל שלב בגרף מוצג בזמן אמת</div></div>
      </div>
      <ol className="timeline">
        {nodes.map((n) => (
          <li key={n.node} className={n.status}>
            <span className="mark" aria-hidden>
              {n.status === "done" && <Icon name="check" size={14} strokeWidth={3} />}
              {n.status === "error" && <Icon name="x" size={14} strokeWidth={3} />}
            </span>
            <span className="label">{n.label}</span>
            {n.duration_s !== undefined && <span className="time">{n.duration_s}s</span>}
            {n.status === "running" && <span className="time">בעבודה…</span>}
          </li>
        ))}
      </ol>
      <h3>עלות ושימוש</h3>
      <CostTable steps={steps} />
    </div>
  );
}
