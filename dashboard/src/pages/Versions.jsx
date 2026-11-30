import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, familyPath } from "../api";
import { usePortal } from "../portal/PortalLayout";
import { Badge, Card, ErrorBox, fmt, Kpi, Loading } from "../portal/ui";
import useLoad from "../useLoad";

const PAGE = 25;

// Versions: families of versions (an AIS standard with its revisions, amendments and corrigenda; the S.O. 1365(E)
// master-table notifications; CMVR-TAP; WTO notifications with their addenda). Pick one to see its timeline.
export default function Versions() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") || "";
  const [text, setText] = useState(q);
  const [scopeOnly, setScopeOnly] = useState(false);
  const [page, setPage] = useState(0);
  const { version } = usePortal();
  const { data, error, loading } = useLoad(() => api.families(q), [q, version]);
  useEffect(() => setPage(0), [q, scopeOnly]);

  const rows = useMemo(() => (data?.families || []).filter((f) => !scopeOnly || f.in_scope), [data, scopeOnly]);
  const pages = Math.max(1, Math.ceil(rows.length / PAGE));
  const shown = rows.slice(page * PAGE, page * PAGE + PAGE);
  const all = data?.families || [];
  const totalVersions = all.reduce((n, f) => n + (Number(f.versions) || 0), 0);
  const latest = all.map((f) => f.latest).filter(Boolean).sort().at(-1);

  return (
    <section className="view">
      <div className="pagehead">
        <div><h1>Versions</h1>
          <p>Families of versions: an AIS standard with its revisions, amendments and corrigenda, the S.O. 1365(E) master-table
            notifications, CMVR-TAP and WTO notifications with their addenda. Open one to see its timeline.</p></div>
      </div>
      {loading && !data ? <Loading /> : error ? <ErrorBox error={error} /> : (
        <>
          <div className="kpis">
            <Kpi label="Version Families" value={all.length} small={q ? `Matching “${q}”` : "Standards and notifications with versions"} corner="⇄" />
            <Kpi label="In Scope" value={all.filter((f) => f.in_scope).length} small="For the in-scope vehicle categories" corner="✓" tone="green" />
            <Kpi label="Versions in Total" value={totalVersions} small="Revisions, amendments, corrigenda, addenda" corner="R" tone="amber" />
            <Kpi label="Updated Most Recently" value={latest ? fmt(latest) : "—"}
              small="Latest version date across families" corner="⏱" tone="purple" />
          </div>
          <Card>
            <form className="vr-tools" onSubmit={(e) => { e.preventDefault(); setParams(text ? { q: text } : {}); }}>
              <input className="input" value={text} onChange={(e) => setText(e.target.value)} placeholder="Find a family: AIS-038, SO-1365, TAP, G/TBT…" />
              <button className="btn primary">Find</button>
              {q && <button type="button" className="btn secondary" onClick={() => { setText(""); setParams({}); }}>Clear</button>}
              <label className="vr-toggle"><input type="checkbox" checked={scopeOnly} onChange={(e) => setScopeOnly(e.target.checked)} /> In scope only</label>
            </form>
          </Card>
          <Card title="Version Families" sub={`${rows.length} famil${rows.length === 1 ? "y" : "ies"} · click one to open its timeline`}>
            {!rows.length ? <div className="empty">No family matches.</div> : (
              <>
                <div className="tablewrap"><table>
                  <thead><tr><th>Family</th><th>Current version</th><th>Title</th><th>Versions</th><th>Latest</th></tr></thead>
                  <tbody>{shown.map((f) => (
                    <tr key={f.family_key}>
                      <td><Link className="vr-family mono" to={familyPath(f.family_key)}>{f.family_key}</Link>
                        {f.in_scope && <> <Badge v="In scope" tone="blue" /></>}</td>
                      <td className="mono">{f.current || "—"}</td>
                      <td className="wrap vr-title">{f.title || "—"}</td>
                      <td><span className="vr-count">{f.versions}</span></td>
                      <td style={{ whiteSpace: "nowrap" }}>{fmt(f.latest)}</td>
                    </tr>))}
                  </tbody>
                </table></div>
                {pages > 1 && (
                  <div className="vr-pager">
                    <span className="sub">{page * PAGE + 1}–{Math.min(rows.length, (page + 1) * PAGE)} of {rows.length}</span>
                    <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                      <button className="btn secondary" disabled={page === 0} onClick={() => setPage(page - 1)}>← Prev</button>
                      <span className="sub">Page {page + 1} / {pages}</span>
                      <button className="btn secondary" disabled={page >= pages - 1} onClick={() => setPage(page + 1)}>Next →</button>
                    </div>
                  </div>)}
              </>)}
          </Card>
        </>
      )}
    </section>
  );
}
