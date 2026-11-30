import { Link, useParams } from "react-router-dom";
import { api, docPath, fileUrl } from "../api";
import { AiPending, classLabel, fmtDate } from "../components/ui";
import { usePortal } from "../portal/PortalLayout";
import { Badge, Card, ErrorBox, Kpi, Loading } from "../portal/ui";
import useLoad from "../useLoad";

const isAmend = (v) => ["AIS_AMENDMENT", "AIS_CORRIGENDUM"].includes(v.doc_class);

// Group an AIS family: each base standard / revision with the amendments and corrigenda made to it.
function groupVersions(versions) {
  const bases = versions.filter((v) => !isAmend(v));
  const groups = bases.map((b) => ({ base: b, children: [] }));
  const orphans = [];
  versions.filter(isAmend).forEach((a) => {
    const g = groups.find((x) => (x.base.revision || 0) === (a.revision || 0) && (x.base.part || null) === (a.part || null))
      || groups.find((x) => (x.base.revision || 0) === (a.revision || 0));
    (g ? g.children : orphans).push(a);
  });
  return { groups, orphans };
}

const stateOf = (v) => (v.is_current ? "current" : v.status === "superseded" ? "old" : v.status === "draft" ? "draft" : "live");

// one version on the timeline: its marker, ID, type and date, status, title and the original file
function Node({ v, small = false }) {
  const best = v.files?.find((f) => f.is_best_copy) || v.files?.[0];
  return (
    <li className={`tl-node ${stateOf(v)}${small ? " small" : ""}`}>
      <span className="tl-dot" aria-hidden="true" />
      <div className="tl-card">
        <div className="tl-top">
          <Link to={docPath(v.canonical_id)} className="tl-id mono">{v.canonical_id}</Link>
          {v.is_current && <Badge v="Current" tone="green" />}
          {v.status === "superseded" && <Badge v="Superseded" tone="gray" />}
          {v.status === "draft" && <Badge v="Draft" tone="amber" />}
          {best && <a className="tl-file" href={fileUrl(best.sha256)} target="_blank" rel="noreferrer">Original ↗</a>}
        </div>
        <div className="tl-meta">{classLabel(v.doc_class)} · {fmtDate(v.doc_date)}{v.version_seq ? ` · version ${v.version_seq}` : ""}</div>
        {!small && (v.official_title || v.subject) && <div className="tl-title">{v.official_title || v.subject}</div>}
        {!small && v.ai_pending && !v.subject && <div style={{ marginTop: 4 }}><AiPending /></div>}
      </div>
    </li>
  );
}

export default function FamilyTimeline() {
  const key = decodeURIComponent(useParams()["*"] || "");
  const { version } = usePortal();
  const { data, error, loading } = useLoad(() => api.family(key), [key, version]);
  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  const ais = data.versions.some(isAmend) || data.versions.some((v) => v.doc_class === "AIS_STANDARD");
  const { groups, orphans } = groupVersions(data.versions);
  const dates = data.versions.map((v) => v.doc_date).filter(Boolean).sort();

  return (
    <section className="view">
      <div className="pagehead">
        <div>
          <Link to="/versions" className="tl-back">← All version families</Link>
          <h1 className="mono" style={{ fontSize: 26 }}>{data.family_key}</h1>
          <p>Every version of this standard or notification, oldest first. Open one to see its detail.</p>
        </div>
      </div>
      <div className="kpis">
        <Kpi label="Versions" value={data.versions.length} small="Revisions, amendments, corrigenda, addenda" corner="⇄" />
        <Kpi label="Current Version" value={<span className="mono" style={{ fontSize: 18 }}>{data.current || "—"}</span>} small="The one in force now" corner="✓" tone="green" />
        <Kpi label="First Published" value={dates.length ? fmtDate(dates[0]) : "—"} small="Oldest version in the family" corner="⏱" tone="amber" />
        <Kpi label="Latest Version" value={dates.length ? fmtDate(dates.at(-1)) : "—"} small="Most recent date" corner="R" tone="purple" />
      </div>
      <Card title="Timeline" sub="Oldest first · green = current, blue = in force, amber = draft, grey = superseded">
        <ol className="tl">
          {ais ? (
            <>
              {groups.map(({ base, children }) => (
                <li key={base.id} className="tl-group">
                  <ol className="tl-inner"><Node v={base} /></ol>
                  {children.length > 0 && <ol className="tl-children">{children.map((c) => <Node key={c.id} v={c} small />)}</ol>}
                </li>
              ))}
              {orphans.map((c) => <Node key={c.id} v={c} small />)}
            </>
          ) : data.versions.map((v) => <Node key={v.id} v={v} />)}
        </ol>
      </Card>
    </section>
  );
}
