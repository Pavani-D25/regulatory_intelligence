import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { portal } from "../../api";
import useLoad from "../../useLoad";
import { usePortal } from "../PortalLayout";
import { Badge, Card, ErrorBox, fmt, Kpi, Loading, MetricRows, MultiSelect, OfficialId, SegmentPicker } from "../ui";
import Select from "../Select";

const PAGE = 50;
const DRAFT_CLASSES = ["NOTIFICATION_DRAFT", "AIS_DRAFT"];
const isDraft = (r) => DRAFT_CLASSES.includes(r.doc_class) || r.doc_status === "draft";
const isoDaysAgo = (n) => new Date(Date.now() - n * 864e5).toISOString().slice(0, 10);
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const IMPACT_RANK = { High: 0, Medium: 1, Low: 2 };
const STATUS_RANK = { "Action Required": 0, "Under Review": 1, "Impact Analysis": 2, Tracked: 3 };
const COLS = [
  ["canonical_id", "ID"], ["name", "Regulation"], ["region", "Category"], ["authority", "Authority"],
  ["domain", "Domain"], ["effective", "Effective"], ["impact", "Impact"], ["kpi_score", "KPI score"], ["status", "Status"],
];

function csv(rows, cc) {
  const head = ["ID", "Regulation", "Category", "Authority", "Domain", "Effective", "Impact", "KPI score", "KPI band", "Status", "Document status"];
  const esc = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const body = rows.map((r) => [r.canonical_id, r.name, r.region, r.authority, r.domain, r.effective, r.impact, r.kpi_score, r.kpi_band, r.status, r.doc_status].map(esc).join(","));
  const blob = new Blob(["﻿" + [head.join(","), ...body].join("\n")], { type: "text/csv;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `regulations_${(cc || "").toLowerCase()}_${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
}

function sortValue(r, key) {
  if (key === "impact") return IMPACT_RANK[r.impact] ?? 9;
  if (key === "status") return STATUS_RANK[r.status] ?? 9;
  if (key === "kpi_score") return -(r.kpi_score ?? 0);  // highest first
  return (r[key] ?? "").toString().toLowerCase();
}

export default function Regulations() {
  const [sp, setSp] = useSearchParams();
  const f = {
    q: sp.get("q") || "", category: sp.get("category") || "", impact: sp.get("impact") || "", status: sp.get("status") || "",
    show: sp.get("show") || "",  // a tile's set: new (last 90 days), drafts, changed (change detected in 30 days)
    month: sp.get("month") || "", segment: sp.get("segment") || "", domain: sp.get("domain") || "", history: sp.get("history") === "1", reference: sp.get("reference") === "1",
  };
  const set = (k, v) => { const n = new URLSearchParams(sp); if (v) n.set(k, v); else n.delete(k); setSp(n, { replace: true }); };
  const { openReg, meta, version, country, countryName } = usePortal();
  const { data, error, loading } = useLoad(
    () => portal.regulations({ q: f.q, category: f.category, impact: f.impact, status: f.status, history: f.history, reference: f.reference, segment: f.segment, domain: f.domain }),
    [f.q, f.category, f.impact, f.status, f.history, f.reference, f.segment, f.domain, version]);
  const domains = [...(meta?.domains || [])].sort((a, b) => a.label.localeCompare(b.label))
    .map((d) => ({ value: d.code, label: d.label, group: "Domains" }));
  const [sort, setSort] = useState({ key: "effective", dir: -1 });
  const [page, setPage] = useState(0);
  const cats = [["", "All categories"], ...(meta?.categories || []).map((c) => [c.code, c.label])];
  // the years the listed regulations were published in, newest first; the chosen year and month
  const years = [...new Set((data?.rows || []).map((r) => (r.doc_date || "").slice(0, 4)).filter(Boolean))].sort().reverse();
  // ?month= is a year (2026), a month (2026-03) or a month range in one year (2026-03:2026-08)
  const [fFromYm, fToYm] = f.month.includes(":") ? f.month.split(":") : [f.month, ""];
  const fYear = f.month.slice(0, 4), fFrom = fFromYm.slice(5, 7), fTo = fToYm.slice(5, 7);
  const monthOf = (i) => String(i + 1).padStart(2, "0");
  const setMonths = (from, to) => set("month", !from ? fYear : !to || to === from ? `${fYear}-${from}` : `${fYear}-${from}:${fYear}-${to}`);
  // every filter but a tile's set: what the tiles count
  const base = useMemo(() => (data?.rows || []).filter((x) => {
    const d = x.doc_date || "";
    if (!f.month) return true;
    if (fToYm) return d.slice(0, 7) >= fFromYm && d.slice(0, 7) <= fToYm;  // a month range
    return d.startsWith(f.month);
  }), [data, f.month]);
  // the table: a clicked tile's set within them, sorted
  const rows = useMemo(() => {
    const since90 = isoDaysAgo(90), since30 = isoDaysAgo(30);
    const r = base.filter((x) => (
      f.show === "new" ? x.doc_date && x.doc_date >= since90
        : f.show === "drafts" ? isDraft(x)
          : f.show === "changed" ? x.last_event_at && x.last_event_at.slice(0, 10) >= since30
            : true));
    return [...r].sort((a, b) => {
      const va = sortValue(a, sort.key), vb = sortValue(b, sort.key);
      return (va < vb ? -1 : va > vb ? 1 : 0) * sort.dir;
    });
  }, [base, f.show, sort]);
  useEffect(() => setPage(0), [data, f.month, f.show, sort]);
  const pages = Math.max(1, Math.ceil(rows.length / PAGE));
  const shown = rows.slice(page * PAGE, page * PAGE + PAGE);
  const pending = (data?.rows || []).filter((r) => r.ai_pending).length;
  const byStatus = ["Action Required", "Under Review", "Impact Analysis", "Tracked"].map((s) => ({ name: s, n: rows.filter((r) => r.status === s).length }));
  // the tiles count the regulations listed below, after every filter (search, category, domain, impact, status,
  // segment, year / month); the superseded / reference counts beside the checkboxes stay the server's
  const k = useMemo(() => {
    if (!data) return null;
    const since = isoDaysAgo(90);
    return {
      ...data.kpis,
      records: base.length,
      new_quarter: base.filter((r) => r.doc_date && r.doc_date >= since).length,
      drafts: base.filter(isDraft).length,
      high: base.filter((r) => r.impact === "High").length,
    };
  }, [data, base]);
  // a tile click switches the table to that tile's set (clicking it again, or Library Records: all); one tile at a time
  const tile = (show, impact) => {
    const n = new URLSearchParams(sp);
    n.delete("show"); n.delete("impact");
    if (show) n.set("show", show);
    if (impact) n.set("impact", impact);
    setSp(n, { replace: true });
  };
  const showSet = (v) => tile(f.show === v ? "" : v, "");
  const showAll = () => tile("", "");
  const SHOW_LABEL = { new: "published in the last 90 days", drafts: "drafts", changed: "with a change detected in the last 30 days" };
  const head = (key, label) => (
    <th key={key} className="sort" onClick={() => setSort((s) => ({ key, dir: s.key === key ? -s.dir : key === "effective" ? -1 : 1 }))}>
      {label}{sort.key === key ? (sort.dir === 1 ? " ▲" : " ▼") : ""}
    </th>
  );
  if (loading && !data) return <Loading />;
  return (
    <section className="view">
      <div className="pagehead">
        <div><h1>Regulation Library</h1><p>Search, filter and review {countryName} vehicle regulations, standards and notifications for {(meta?.categories || []).map((c) => c.code).join(", ")}.</p></div>
        <div className="actions"><button className="btn secondary" disabled={!rows.length} onClick={() => csv(rows, country)}>Export CSV ({rows.length})</button></div>
      </div>
      <div className="kpis">
        <Kpi label="Library Records" value={k?.records} small={`In force and drafts${f.history ? " + superseded" : ""}${f.reference ? " + reference" : ""}`} corner="L"
          onClick={showAll} active={!f.show && f.impact !== "High"} hint="Show all regulations" />
        <Kpi label="New This Quarter" value={k?.new_quarter} small="Published in the last 90 days" corner="+" tone="green"
          onClick={() => showSet("new")} active={f.show === "new"} />
        <Kpi label="Drafts Open" value={k?.drafts} small="Draft rules and draft AIS" corner="D" tone="amber"
          onClick={() => showSet("drafts")} active={f.show === "drafts"} />
        <Kpi label="High Impact" value={k?.high} small="Rule-based until AI review" corner="!" tone="red"
          onClick={() => tile("", f.impact === "High" ? "" : "High")} active={f.impact === "High" && !f.show} />
      </div>
      <Card>
        <div className="filterbar">
          <input className="input" placeholder="Search by ID, title, authority or topic" defaultValue={f.q} key={f.q}
            onKeyDown={(e) => { if (e.key === "Enter") set("q", e.target.value.trim()); }} onBlur={(e) => set("q", e.target.value.trim())} />
          <Select className="select" value={f.category} onChange={(e) => set("category", e.target.value)}>
            {cats.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>
          <div className="fb-domain" title="Show regulations on these domains (topics)">
            <MultiSelect options={domains} value={f.domain ? f.domain.split(",") : []} onChange={(v) => set("domain", v.join(","))}
              allLabel="All domains" noun="domains" label="Domain" searchHint="Search a domain, e.g. emission, braking" />
          </div>
          <Select className="select" value={f.impact} onChange={(e) => set("impact", e.target.value)}>
            <option value="">All impact</option><option>High</option><option>Medium</option><option>Low</option></Select>
          <Select className="select" value={f.status} onChange={(e) => set("status", e.target.value)}>
            <option value="">All status</option><option>Action Required</option><option>Under Review</option><option>Impact Analysis</option><option>Tracked</option></Select>
          <button className="btn secondary" onClick={() => setSp({}, { replace: true })}>Clear</button>
        </div>
        <div style={{ display: "flex", gap: 12, alignItems: "center", marginTop: 10, flexWrap: "wrap" }}>
          <span className="sub" style={{ margin: 0 }}>Vehicle segment</span>
          <SegmentPicker tree={meta?.segments} value={f.segment} onChange={(v) => set("segment", v)} />
          {/* published year / month: the same filter a dashboard trend bar opens (?month=YYYY or YYYY-MM) */}
          <span className="sub" style={{ margin: "0 0 0 8px" }}>Published</span>
          <Select className="select" aria-label="Year published" value={fYear} onChange={(e) => set("month", e.target.value)}>
            <option value="">All years</option>
            {years.map((y) => <option key={y} value={y}>{y}</option>)}
          </Select>
          <Select className="select" aria-label="From month" value={fFrom} disabled={!fYear}
            title={fYear ? "A month, or the first month of a range" : "Choose a year first"}
            onChange={(e) => setMonths(e.target.value, fTo && e.target.value && fTo > e.target.value ? fTo : "")}>
            <option value="">{fYear ? "All months" : "Month"}</option>
            {MONTHS.map((m, i) => <option key={m} value={monthOf(i)}>{m}</option>)}
          </Select>
          <span className="sub" style={{ margin: 0 }}>to</span>
          <Select className="select" aria-label="To month" value={fTo} disabled={!fFrom}
            title={fFrom ? "The last month of the range (optional)" : "Choose a first month"}
            onChange={(e) => setMonths(fFrom, e.target.value)}>
            <option value="">{fFrom ? "Same month" : "Month"}</option>
            {MONTHS.map((m, i) => (monthOf(i) > fFrom ? <option key={m} value={monthOf(i)}>{m}</option> : null))}
          </Select>
        </div>
        <div style={{ display: "flex", gap: 16, alignItems: "center", marginTop: 10, flexWrap: "wrap" }}>
          <label className="sub" style={{ display: "flex", gap: 6, alignItems: "center", margin: 0 }}>
            <input type="checkbox" checked={f.history} onChange={(e) => set("history", e.target.checked ? "1" : "")} /> Show superseded documents ({k?.superseded ?? 0})</label>
          <label className="sub" style={{ display: "flex", gap: 6, alignItems: "center", margin: 0 }} title="Reports, AIS-007 form tables, lists and unclassified documents">
            <input type="checkbox" checked={f.reference} onChange={(e) => set("reference", e.target.checked ? "1" : "")} /> Show reference documents ({k?.reference ?? 0})</label>
        </div>
      </Card>
      {pending > 0 && <div className="banner">✦ <span>Every regulation has a detailed summary generated from its document text. The AI review adds a written summary and impact review for <b>{pending}</b> of {data.rows.length} regulations once LM Studio is connected; until then impact is rule-based.</span></div>}
      {f.show && (
        <div className="shownote">Showing <b>{rows.length}</b> regulations {SHOW_LABEL[f.show] || ""}.
          <button type="button" className="btn ghost" onClick={() => set("show", "")}>Show all</button></div>
      )}
      <Card title="Regulation Register" sub={`${rows.length} matching records · click a column to sort · click a row for detail`}>
        <ErrorBox error={error} />
        <div className="tablewrap"><table>
          <thead><tr>{COLS.map(([key, label]) => head(key, label))}</tr></thead>
          <tbody>{shown.map((r) => (
            <tr key={r.canonical_id} className="click" onClick={() => openReg(r.canonical_id)}>
              <td><span className="rg-id"><OfficialId id={r.canonical_id} /></span></td>
              <td className="wrap"><span className="clamp2" title={r.name}>{r.name}</span>
                {r.subtitle && <span className="sub" style={{ display: "block", margin: "2px 0 0" }}>{r.subtitle}</span>}
                {r.doc_status === "superseded" && <Badge v="Superseded" tone="blue" />}</td>
              <td>{r.region ? <span className="rg-cats">{String(r.region).split(/,\s*/).map((c) => <span key={c} className="rg-cat">{c}</span>)}</span> : "—"}</td><td>{r.authority}</td><td className="wrap" style={{ minWidth: 120 }}>{r.domain}</td><td>{fmt(r.effective)}</td>
              <td><span className={`rg-impact ${String(r.impact || "").toLowerCase()}`}><i />{r.impact || "—"}</span></td>
              <td style={{ whiteSpace: "nowrap" }} title="Impact KPI score (0-100): weighted criteria, open the row for the breakdown">{r.kpi_score == null ? "—" : (
                <span className="rg-kpi"><span className="rg-kpibar"><i style={{ width: `${Math.max(4, Math.min(100, r.kpi_score))}%` }}
                  className={r.kpi_score >= 70 ? "hi" : r.kpi_score >= 40 ? "mid" : "lo"} /></span><b>{r.kpi_score}</b></span>)}</td>
              <td><Badge v={r.status} /></td>
            </tr>))}
            {!rows.length && <tr><td colSpan={9} className="empty">No regulations match these filters.</td></tr>}
          </tbody>
        </table></div>
        {pages > 1 && (
          <div className="pager">
            <span>{page * PAGE + 1}–{Math.min(rows.length, page * PAGE + PAGE)} of {rows.length}</span>
            <button className="btn secondary" disabled={page === 0} onClick={() => setPage(page - 1)}>← Prev</button>
            <span>Page {page + 1} / {pages}</span>
            <button className="btn secondary" disabled={page >= pages - 1} onClick={() => setPage(page + 1)}>Next →</button>
          </div>
        )}
      </Card>
      <div className="grid2">
        <Card title="Library Composition" sub="Documents by issuing authority · click to filter">
          <MetricRows rows={data?.composition || []} onClick={(r) => set("q", r.name === "Unknown" ? "" : r.name)} />
        </Card>
        <Card title="Review Status" sub="Matching records by status · click to filter">
          <MetricRows rows={byStatus} onClick={(r) => set("status", r.name)} />
          <p className="note" style={{ marginTop: 14 }}>Status follows the rules shown in Admin until your team sets it in the detail drawer; a team decision always wins.</p>
        </Card>
      </div>
    </section>
  );
}
