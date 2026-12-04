import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { portal } from "../../api";
import useLoad from "../../useLoad";
import { usePortal } from "../PortalLayout";
import { ago, Badge, Card, Donut, ErrorBox, fmt, Kpi, Loading, MetricRows, OfficialId, SegmentPicker, segmentLabel } from "../ui";
import Select from "../Select";
import Icon from "../Icon";

const greeting = () => { const h = new Date().getHours(); return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening"; };

export default function Dashboard() {
  const { version, countryName, country } = usePortal();
  // trend chart range: view (month / year) and years; the year choices come from the data (trend_years)
  const [range, setRange] = useState({ view: "month", from: "", to: "" });
  // vehicle segment (2W/4W → PV/CV → type → use), a path like "4W/PV/M1/transport"; "" = every in-scope category
  const [segment, setSegment] = useState("");
  useEffect(() => { setRange({ view: "month", from: "", to: "" }); setSegment(""); }, [country]);
  const { data: s, error, loading } = useLoad(
    () => portal.summary({ trend_view: range.view, trend_from: range.from || undefined, trend_to: range.to || undefined, segment }),
    [version, range.view, range.from, range.to, segment]);
  const { openReg, meta, user } = usePortal();
  const nav = useNavigate();
  if (loading && !s) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  const k = s.kpis;
  const peak = Math.max(1, ...s.trend.map((m) => m.n));
  const deadlines = s.deadlines.length ? s.deadlines : s.recent_deadlines;
  const seg = segment ? `segment=${encodeURIComponent(segment)}` : "";  // carried into the library on click-through
  const lib = (q = "") => nav(`/regulations${[q, seg].filter(Boolean).length ? "?" + [q, seg].filter(Boolean).join("&") : ""}`);
  return (
    <section className="view">
      <div className="pagehead dashhero">
        <div><div className="dh-greet">{greeting()}{user?.name ? `, ${user.name.split(/\s+/)[0]}` : ""} · {new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}</div>
          <h1>Regulatory Overview</h1>
          <p>Live view of {countryName} vehicle regulations from {meta ? `${meta.sources_total} monitored sources` : "the monitored sources"} for {segment ? segmentLabel(segment) : (meta?.categories || []).map((c) => c.code).join(", ")}.</p></div>
        <div className="actions">
          <button className="btn primary" onClick={() => nav("/reports")}>Generate Report</button>
          {/* <button className="btn primary" onClick={() => nav("/changes")}>Review Changes</button>  Change Monitor: hidden */}
        </div>
      </div>
      <Card className="segcard">
        <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
          <span className="seg-ico"><Icon name="vehicle" size={17} /></span>
          <strong style={{ fontSize: 13 }}>Vehicle segment</strong>
          <SegmentPicker tree={meta?.segments} value={segment} onChange={setSegment} />
          {segment && <button className="btn ghost" onClick={() => setSegment("")}>Clear</button>}
          {loading && segment && <span className="sub">updating…</span>}
        </div>
        {segment && <p className="note" style={{ marginTop: 8 }}>Includes rules for all vehicles; a use (private / transport) keeps rules that name no use.</p>}
      </Card>
      <div className="kpis">
        <Kpi label="Regulations Tracked" value={k.tracked} small={`${k.new_this_quarter} published in the last 90 days`} corner="R"
          onClick={() => lib()} hint="Open these regulations in the library" />
        <Kpi label="Changes Detected" value={k.changes_30d} small={`${k.changes_open} not yet reviewed · last 30 days`} corner="Δ" tone="amber"
          onClick={() => lib("show=changed")} hint="Open the regulations changed in the last 30 days" />
        <Kpi label="High Impact Items" value={k.high} small="Technical, with obligations or new revisions" corner="!" tone="red"
          onClick={() => lib("impact=High")} hint="Open the high-impact regulations" />
        <Kpi label="Action Required" value={k.action_required} small="High impact with a date still to come" corner="✓" tone="green"
          onClick={() => lib("status=Action%20Required")} hint="Open the regulations that need action" />
      </div>
      <div className="grid2 wide">
        <Card title="Regulatory Change Trend" sub={s.trend_sub || "New regulations published per month · last 12 months"} right={meta?.last_sync && <Badge v={`synced ${ago(meta.last_sync)}`} tone={meta.scheduler?.alive ? "green" : "amber"} />}>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", marginBottom: 8 }}>
            <Select className="select" aria-label="Trend view" value={range.view}
              onChange={(e) => setRange({ view: e.target.value, from: "", to: "" })}>
              <option value="month">Monthly</option><option value="year">Yearly</option>
            </Select>
            {s.trend_years && (() => {
              const years = [];
              for (let y = s.trend_years.max; y >= s.trend_years.min; y--) years.push(y);
              return (<>
                <Select className="select" aria-label="From year" value={range.from} onChange={(e) => setRange({ ...range, from: e.target.value })}>
                  <option value="">{range.view === "month" ? "From (last 12 months)" : `From ${s.trend_years.min}`}</option>
                  {years.map((y) => <option key={y} value={y}>{y}</option>)}
                </Select>
                <Select className="select" aria-label="To year" value={range.to} onChange={(e) => setRange({ ...range, to: e.target.value })}>
                  <option value="">{`To ${s.trend_years.max}`}</option>
                  {years.map((y) => <option key={y} value={y}>{y}</option>)}
                </Select>
              </>);
            })()}
            {loading && <span className="sub">updating…</span>}
          </div>
          {(() => {
            // bar width and gap follow the bar count, so 12 months or 70 years always fit the card; with many bars
            // only every step-th bar is labelled and counts show on hover (title)
            const count = s.trend.length;
            const step = Math.ceil(count / 14);
            const gap = count > 40 ? 1 : count > 20 ? 3 : 8;
            return (
              <div className="chartbars" style={{ gap, overflow: "hidden" }}>
                {s.trend.map((m, i) => (
                  <button key={m.ym} className="vbar" data-tip={`${m.label} · ${m.n} regulation${m.n === 1 ? "" : "s"} · click to list`}
                    aria-label={`${m.label}: ${m.n}`} onClick={() => lib(`month=${m.ym}`)}
                    style={{ height: `${Math.max(3, (m.n / peak) * 100)}%`, minWidth: 0, animationDelay: `${Math.min(i * 25, 600)}ms`,
                             borderRadius: count > 20 ? "3px 3px 0 0" : undefined }}>
                    {step === 1 && <b>{m.n}</b>}
                    <label style={{ whiteSpace: "nowrap" }}>{i % step === 0 || i === count - 1 ? m.label : ""}</label>
                  </button>
                ))}
              </div>
            );
          })()}
          {s.trend_note && <p className="note" style={{ marginTop: 8 }}>{s.trend_note}</p>}
        </Card>
        <Card title="Severity Distribution" sub="In-scope regulations by impact (rule-based until AI review)">
          <Donut total={s.kpis.tracked} label="regulations" parts={[
            { name: "High", n: s.severity.High, color: "#dc2626" },
            { name: "Medium", n: s.severity.Medium, color: "#f59e0b" },
            { name: "Low", n: s.severity.Low, color: "#22c55e" },
          ]} />
        </Card>
      </div>
      <div className="grid2">
        <Card title="Vehicle Categories" sub="Regulations applying to each category (incl. all-vehicle rules)">
          <MetricRows rows={s.by_category} onClick={(r) => lib(`category=${r.code}`)} />
        </Card>
        <Card title="Top Impact Areas" sub="Most regulated topics">
          <MetricRows rows={s.top_domains} onClick={(r) => lib(`q=${encodeURIComponent(r.name)}`)} />
        </Card>
      </div>
      <div className="grid2 wide">
        <Card title="Latest Regulatory Changes" sub="Click a row to open the regulation detail" right={<button className="btn ghost" onClick={() => lib()}>View all</button>}>
          <div className="tablewrap"><table>
            <thead><tr><th>Regulation</th><th>Category</th><th>Domain</th><th>Effective</th><th>Impact</th><th>Status</th></tr></thead>
            <tbody>{s.latest.map((r) => (
              <tr key={r.canonical_id} className="click" onClick={() => openReg(r.canonical_id)}>
                <td><strong className="truncate" style={{ display: "block" }}>{r.name}</strong><span style={{ color: "var(--muted)" }}><OfficialId id={r.canonical_id} /></span></td>
                <td>{r.region || "—"}</td><td>{r.domain}</td><td>{fmt(r.effective)}</td>
                <td><Badge v={r.impact} /></td><td><Badge v={r.status} /></td>
              </tr>))}</tbody>
          </table></div>
        </Card>
        <Card title={s.deadlines.length ? "Upcoming Deadlines" : "Recent Implementation Dates"}
          sub={s.deadlines.length ? "Obligations still to come (P = proposed in a draft)" : "No future dates in the data yet; latest dates in force"}>
          <div className="stack">
            {deadlines.map((d) => (
              <div key={d.mandate_key} className="taskitem" style={{ cursor: "pointer" }} onClick={() => openReg(d.canonical_id)}>
                <div className="itemmain"><div>
                  <strong style={{ fontSize: 12 }}>{d.mandate_key}</strong>
                  <small>{d.canonical_id} · {(d.vehicle_categories || []).filter((c) => c === "ALL" || (meta?.categories || []).some((x) => x.code === c)).join(", ")}</small>
                </div></div>
                <Badge v={(d.is_draft ? "P · " : "") + fmt(d.implementation_date)} tone={s.deadlines.length ? "amber" : "blue"} />
              </div>
            ))}
            {!deadlines.length && <div className="empty">No implementation dates recorded.</div>}
          </div>
        </Card>
      </div>
    </section>
  );
}
