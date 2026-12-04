import { useEffect, useState } from "react";
import { portal } from "../../api";
import useLoad from "../../useLoad";
import { usePortal } from "../PortalLayout";
import { ago, Badge, Card, ErrorBox, fmtTime, Kpi, Loading, until } from "../ui";
import Icon from "../Icon";
import Select from "../Select";
import ScheduleModal from "../ScheduleModal";

export default function Admin() {
  const [tick, setTick] = useState(0);
  const { version, toast } = usePortal();
  const { data, error, loading } = useLoad(() => portal.admin(), [tick, version]);
  const [s, setS] = useState(null);
  const [src, setSrc] = useState("ALL");
  const [plan, setPlan] = useState(false);
  useEffect(() => { if (data) setS(data.settings); }, [data]);
  useEffect(() => {
    if (!data?.sync?.running) return undefined;
    const t = setTimeout(() => setTick((x) => x + 1), 5000);
    return () => clearTimeout(t);
  }, [data]);
  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  const k = data.kpis;
  const save = async () => { await portal.saveSettings(s); toast("Configuration saved"); setTick((t) => t + 1); };
  const sync = async () => {
    const r = await portal.sync(src);
    toast(r.started ? (src === "ALL" ? "Sync started: all sources" : `Sync started: ${src}`) : `A sync is already running (${r.running})`);
    setTick((t) => t + 1);
  };
  const autoOn = s?.auto_sync !== "false";
  const sch = data.scheduler;
  const schLabel = !sch.auto_sync ? "Paused" : sch.alive ? "Running" : "Not running";
  return (
    <section className="view">
      <ScheduleModal open={plan} onClose={() => setPlan(false)} sources={data.sources} options={data.schedule_options} scheduler={data.scheduler}
        onSaved={() => setTick((t) => t + 1)} toast={toast} />
      <div className="pagehead">
        <div><h1>Admin</h1><p>Sources and ingestion jobs.</p></div>
        <div className="actions">
          <button className="btn secondary" onClick={() => setPlan(true)}>⏱ Scraping schedule</button>
          <Select className="select" value={src} onChange={(e) => setSrc(e.target.value)}>{data.syncable.map((c) => <option key={c} value={c}>{c === "ALL" ? "ALL sources" : c}</option>)}</Select>
          <button className="btn primary" disabled={!!data.sync.running} onClick={sync}>{!data.sync.running ? (src === "ALL" ? "Sync All Sources" : "Run Source Sync")
            : data.sync.step === "pipeline" ? "Processing new files…"
            : data.sync.running === "ALL" ? `Syncing ${data.sync.step || "…"} (${data.sync.done + 1}/${data.sync.total})…` : `Syncing ${data.sync.running}…`}</button>
        </div>
      </div>
      <div className="kpis">
        <Kpi label="Connected Sources" value={`${k.connected}/${k.sources}`} small={`Collected automatically, last run ok or partial${k.reference ? ` · ${k.reference} reference site${k.reference > 1 ? "s" : ""}` : ""}`} corner="⇄" />
        <Kpi label="Job Success" value={k.success_pct != null ? `${k.success_pct}%` : "—"} small={`Last 30 days · ${k.partial_runs} partial`} corner="✓" tone="green" />
        <Kpi label="Data Warnings" value={k.warnings} small="Open OCR / schema / identity flags" corner="!" tone="amber" />
        <Kpi label="Auto-sync" value={schLabel} tone={sch.alive && sch.auto_sync ? "green" : "red"} corner="⏱"
          small={`heartbeat ${sch.heartbeat ? ago(sch.heartbeat) : "never"} · last sync ${k.last_sync_min != null ? (k.last_sync_min < 120 ? `${k.last_sync_min} min` : `${Math.round(k.last_sync_min / 60)} h`) + " ago" : "—"}`} />
      </div>
      <div>{/* was className="grid2": two columns while Monitoring Configuration was shown */}
        <Card title="Regulatory Sources" sub="Public sources only · polite crawling (1–2 s, backoff)">
          <div className="stack">
            {data.sources.filter((x) => !x.reference_reason).map((x) => (
              <div key={x.code} className={`sourceitem src2 ${x.last_status || "none"}`}>
                <div className="itemmain">
                  <span className="src-ico" aria-hidden="true"><Icon name={x.crawler ? "layers" : "file"} size={17} /></span>
                  <div style={{ minWidth: 0 }}><strong className="src-name">{x.name}</strong>
                    <div className="src-meta">
                      <span className="src-chip mono">{x.code}</span>
                      <span className="src-chip">⏱ {x.crawler ? x.schedule_label : "one-time import"}</span>
                      <span className="src-chip">📄 {Number(x.sightings || 0).toLocaleString()} files</span>
                      <span className="src-when" title={x.last_run_at ? fmtTime(x.last_run_at) : ""}>last run <b>{x.last_run_at ? ago(x.last_run_at) : "never"}</b></span>
                      {x.next_due && <span className="src-when" title={fmtTime(x.next_due)}>next <b>{until(x.next_due)}</b></span>}
                    </div></div></div>
                <span style={{ display: "flex", gap: 5, flex: "none" }}>{x.overdue && <Badge v="overdue" tone="red" />}<Badge v={x.last_status || "not run"} tone={x.last_status ? undefined : "blue"} /></span>
              </div>
            ))}
          </div>
          {data.sources.some((x) => x.reference_reason) && (
            <>
              <div className="ref-head">Reference sites <span>· registered, not collected automatically</span></div>
              <div className="stack">
                {data.sources.filter((x) => x.reference_reason).map((x) => (
                  <div key={x.code} className="sourceitem ref">
                    <div className="itemmain"><span className="dot" style={{ background: "#cbd5e1" }} />
                      <div><strong style={{ fontSize: 12 }}>{x.name}</strong>
                        <small>{x.code} · {x.reference_reason}{x.sightings ? ` · ${x.sightings} files seen` : ""}</small></div></div>
                    <Badge v="Reference only" tone="blue" />
                  </div>
                ))}
              </div>
            </>
          )}
          {data.sync.last && (
            <p className="note" style={{ marginTop: 10 }}>
              Last manual sync: {data.sync.last.source === "ALL" ? "all sources" : data.sync.last.source}{" "}
              {data.sync.last.error ? `failed — ${data.sync.last.error}` : `finished ${fmtTime(data.sync.last.finished)}`}
              {data.sync.last.errors && Object.keys(data.sync.last.errors).length > 0 &&
                <span style={{ color: "var(--red)" }}> · failed: {Object.entries(data.sync.last.errors).map(([c, e]) => `${c} (${e})`).join("; ")}</span>}
            </p>
          )}
        </Card>
        {/* Monitoring Configuration: hidden for now (uncomment to bring it back)
        <Card title="Monitoring Configuration" sub="Saved and used by the portal">
          {s && (
            <>
              <div className="formrow">
                <label className="formlabel">Default owner<input className="input" value={s.default_owner || ""} onChange={(e) => setS({ ...s, default_owner: e.target.value })} /></label>
                <label className="formlabel">Review SLA (days)<input className="input" type="number" min="1" value={s.review_sla_days || ""} onChange={(e) => setS({ ...s, review_sla_days: e.target.value })} /></label>
              </div>
              <div className="stack" style={{ marginTop: 6 }}>
                <div className="alertitem">
                  <div className="itemmain"><div><strong style={{ fontSize: 12 }}>High-impact threshold (rule-based until AI review)</strong>
                    <small>{data.impact_rule}</small></div></div>
                  <span className="pill purple">rules</span>
                </div>
                <div className="alertitem">
                  <div className="itemmain"><div><strong style={{ fontSize: 12 }}>Automatic source sync</strong>
                    <small>Scheduled crawls run only while this is on{sch.alive ? "" : " and the scheduler is running (python -m regtrack.cli schedule)"}</small></div></div>
                  <label className="switch"><input type="checkbox" checked={autoOn} onChange={() => setS({ ...s, auto_sync: autoOn ? "false" : "true" })} /><span className="slider" /></label>
                </div>
              </div>
              <div className="actions" style={{ marginTop: 12 }}><button className="btn primary" onClick={save}>Save Configuration</button></div>
            </>
          )}
        </Card>
        END Monitoring Configuration */}
      </div>
      <Card title="Recent Ingestion Jobs" sub="Crawl + pipeline runs">
        <div className="tablewrap"><table>
          <thead><tr><th>Job</th><th>Source</th><th>Started</th><th>Duration</th><th>Files seen</th><th>New files</th><th>Status</th></tr></thead>
          <tbody>{data.runs.map((r) => (
            <tr key={r.id}><td className="mono">#{r.id}</td><td>{r.code}</td>
              <td>{fmtTime(r.started_at)}</td>
              <td>{r.finished_at ? `${Math.max(1, Math.round((new Date(r.finished_at) - new Date(r.started_at)) / 60000))} min` : "running"}</td>
              <td>{r.documents ?? "—"}</td><td>{r.changes ?? "—"}</td><td><Badge v={r.status} /></td></tr>))}
            {!data.runs.length && <tr><td colSpan={7} className="empty">No jobs yet.</td></tr>}
          </tbody>
        </table></div>
      </Card>
    </section>
  );
}
