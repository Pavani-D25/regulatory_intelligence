import { Link } from "react-router-dom";
import { docPath } from "../api";

const CLASS_LABEL = {
  NOTIFICATION_FINAL: "Notification", NOTIFICATION_DRAFT: "Draft notification", NOTIFICATION_ORDER: "Order (S.O.)",
  NOTIFICATION_EXTENSION: "Date extension", NOTIFICATION_EXEMPTION: "Exemption", NOTIFICATION_CORRIGENDUM: "Corrigendum",
  AIS_STANDARD: "AIS standard", AIS_AMENDMENT: "AIS amendment", AIS_CORRIGENDUM: "AIS corrigendum", AIS_DRAFT: "AIS draft",
  AIS_FORM_TABLE: "AIS form table", AIS_INTERPRETATION: "AIS interpretation", TAP_DOCUMENT: "CMVR-TAP",
  CIRCULAR_OM: "Circular / OM", GUIDELINE_POLICY: "Guideline", FORM_TEMPLATE: "Form", OFF_TOPIC: "Off-topic",
  WTO_TBT_NOTIFICATION: "WTO TBT notification",
};
export const classLabel = (c) => CLASS_LABEL[c] || (c || "").replaceAll("_", " ").toLowerCase().replace(/^\w/, (x) => x.toUpperCase());

export function fmtDate(d) {
  if (!d) return "—";
  const dt = new Date(d);
  if (Number.isNaN(dt.getTime())) return d;
  return dt.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
}

// tones of the older pages -> the portal's pill colours
const TONES = { gray: "gray", blue: "blue", green: "green", amber: "amber", red: "red", violet: "purple" };
export function Badge({ tone = "gray", children, title }) {
  return <span title={title} className={`pill ${TONES[tone] || "gray"}`}>{children}</span>;
}

export function AiPending({ what = "AI fields pending" }) {
  return (
    <Badge tone="violet" title="Filled by rules only; the Qwen pass runs when LM Studio is connected">
      ✦ {what}
    </Badge>
  );
}

export function Chips({ items, scope = false }) {
  if (!items || !items.length) return <span className="text-zinc-400">—</span>;
  const inScope = new Set(["L1", "L2", "M1", "N1", "ALL"]);
  return (
    <span className="inline-flex flex-wrap gap-1">
      {items.map((c) => (
        <Badge key={c} tone={scope && inScope.has(c) ? "blue" : "gray"}>{c}</Badge>
      ))}
    </span>
  );
}

export function DocLink({ id, children }) {
  if (!id) return <span className="text-zinc-400">—</span>;
  return <Link to={docPath(id)} className="font-mono text-[13px]">{children || id}</Link>;
}

export function StatusBadges({ d }) {
  return (
    <span className="inline-flex flex-wrap gap-1">
      {d.status === "draft" && <Badge tone="amber">draft</Badge>}
      {d.status === "superseded" && <Badge>superseded</Badge>}
      {d.is_current && <Badge tone="green">current</Badge>}
      {d.in_scope && <Badge tone="blue">in scope</Badge>}
    </span>
  );
}

export function Card({ title, actions, children, className = "" }) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && (
        <div className="cardhead"><div>{title && <h2>{title}</h2>}</div>{actions}</div>
      )}
      {children}
    </section>
  );
}

export function Loading() {
  return (
    <div aria-label="Loading">
      <div className="skeleton" style={{ height: 44, width: "40%", marginBottom: 16 }} />
      <div className="skeleton" style={{ height: 260 }} />
    </div>
  );
}

export function ErrorBox({ error }) {
  if (!error) return null;
  return <div className="errorbox">Could not load this page: {String(error.message || error)}. Please try again.</div>;
}

export function Empty({ children }) {
  return <div className="empty">{children}</div>;
}

export function Table({ head, children }) {
  return (
    <div className="tablewrap">
      <table>
        <thead><tr>{head.map((h) => <th key={h}>{h}</th>)}</tr></thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

export const Td = ({ children, className = "" }) => <td className={className}>{children}</td>;

export function Button({ as = "button", className = "", variant = "primary", ...props }) {
  const Tag = as;
  return <Tag className={`btn ${variant === "primary" ? "primary" : "secondary"} ${className}`} {...props} />;
}
