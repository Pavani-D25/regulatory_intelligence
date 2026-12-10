import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { Outlet, useLocation, useNavigate } from "react-router-dom";
import { api, auth, docPath, familyPath, fileUrl, portal, regSummaryPdfUrl, setApiCountry, setApiVariant, setApiYear } from "../api";
import "./portal.css";
import { Digest } from "./RegSummary";
import ScheduleModal from "./ScheduleModal";
import Icon, { NAV_ICON } from "./Icon";
import Logo from "./Logo";
import { ago, Badge, DownloadChoice, fmt, fmtTime, originalOptions, YearFilter, yearLabel } from "./ui";
import Select from "./Select";

export const COUNTRIES = [["IN", "India"], ["TH", "Thailand"], ["MY", "Malaysia"]];

// views of the approved design, in its order; "Tools" are the earlier RegTrack pages kept reachable
const NAV = [
  ["/", "▦", "Dashboard"], ["/regulations", "≡", "Regulations"],
  // ["/changes", "↻", "Change Monitor"],
  // ["/compliance", "✓", "Compliance Matrix"], ["/requirements", "▥", "Requirements Register"], ["/impact", "⌁", "Impact View"],
  ["/ai", "✦", "Ask Regulatory AI"],
  ["/chat-history", "◷", "Chat History"],
  ["/reports", "▤", "Reports"],
  // ["/alerts", "◉", "Alerts"], ["/team", "◍", "Teams"],
  ["/admin", "⚙", "Admin"],
  ["/users", "☺", "Users", "admin"],  // the 4th item: only this role sees the entry
];
const VARIANTS = [["", "All powertrains"], ["ev", "EV"], ["hybrid", "Hybrid"], ["ice", "ICE"]];
const TOOLS = [
  // ["/vehicle", "◎", "Vehicle Check"],
  ["/versions", "⇄", "Versions"],
];
// pages left out of the menu above for now: still reachable by their address, so they keep their titles
const HIDDEN = [
  ["/compliance", "", "Compliance Matrix"], ["/requirements", "", "Requirements Register"], ["/impact", "", "Impact View"],
  ["/alerts", "", "Alerts"], ["/team", "", "Teams"], ["/vehicle", "", "Vehicle Check"],
  ["/ocr-demo", "", "OCR Demo"],  // a test page: open it by typing /ocr-demo
];
const TITLES = Object.fromEntries([...NAV, ...TOOLS, ...HIDDEN, ["/search", "", "Search"], ["/doc", "", "Document"]].map(([p, , t]) => [p, t]));
const REL_LABEL = {
  amends: "Amends", supersedes: "Supersedes", finalises: "Finalises draft", extends_date: "Extends dates in",
  substitutes_row: "Substitutes rows in", inserts_row: "Inserts rows in", omits_row: "Omits rows in", corrects: "Corrects",
  references: "References", rescinds: "Rescinds", implements: "Implements",
};
const REL_IN = {
  amends: "Amended by", supersedes: "Superseded by", finalises: "Finalised by", extends_date: "Dates extended by",
  substitutes_row: "Changed by", inserts_row: "Changed by", omits_row: "Changed by", corrects: "Corrected by",
  references: "Referenced by", rescinds: "Rescinded by", implements: "Implemented by",
};

const Ctx = createContext(null);
export const usePortal = () => useContext(Ctx);

const store = {  // per-viewer convenience only (bell "seen" time); the page works without it
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* private window */ } },
};

// a section of the regulation panel: heading with its icon; the anchor the quick links jump to
const SECTION = [
  [/^detailed summary/i, "file", "summary-more"], [/^summary/i, "file", "summary"], [/impact/i, "impact", "impact"],
  [/obligation/i, "requirements", "obligations"], [/related|document/i, "regulations", "documents"],
  [/version/i, "versions", "versions"], [/watch/i, "team", "watch"], [/review|follow|status/i, "compliance", "review"],
  [/change/i, "changes", "change"],
];
function DrawerSection({ title, children, empty }) {
  const t = String(title);
  const [, icon, anchor] = SECTION.find(([rx]) => rx.test(t)) || [null, "file", null];
  return (
    <div className="dsec" id={anchor ? `dsec-${anchor}` : undefined}>
      <h3 className="dsec-title"><span className="dsec-ico"><Icon name={icon} size={15} /></span>{title}</h3>
      {children || <p className="note">{empty}</p>}
    </div>
  );
}

const QUICK = [["summary", "Summary"], ["impact", "Impact"], ["obligations", "Obligations"], ["documents", "Documents"],
  ["versions", "Versions"], ["review", "Review"]];
function QuickLinks() {
  const jump = (k) => document.getElementById(`dsec-${k}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
  return (
    <nav className="dquick" aria-label="Sections">
      {QUICK.map(([k, label]) => <button key={k} type="button" onClick={() => jump(k)}>{label}</button>)}
    </nav>
  );
}

// who follows this regulation; a team starts or stops watching it here (portal: Teams page lists all watches)
function Watchers({ id, teams, toast }) {
  const [list, setList] = useState(null);
  const [team, setTeam] = useState("");
  const load = useCallback(() => portal.watches(id).then((x) => setList(x.watches)).catch(() => setList([])), [id]);
  useEffect(() => { setList(null); load(); }, [load]);
  const free = (teams || []).filter((t) => !(list || []).some((w) => w.team_id === t.id));
  const add = async () => {
    try { await portal.addWatch({ canonical_id: id, team_id: Number(team) }); toast("Watching"); setTeam(""); load(); }
    catch (e) { toast(e.message); }
  };
  const remove = async (w) => { await portal.deleteWatch(w.id); toast("Watch removed"); load(); };
  return (
    <DrawerSection title="Watched By" empty={list ? null : "Loading…"}>
      {list && (
        <>
          <div className="chips">
            {list.map((w) => <span key={w.id} className="chip">{w.team || w.user}<b onClick={() => remove(w)} title="Stop watching" style={{ cursor: "pointer" }}>×</b></span>)}
            {!list.length && <span className="note">Nobody watches this regulation yet.</span>}
          </div>
          {free.length > 0 && (
            <div className="actions" style={{ marginTop: 8 }}>
              <Select className="select" value={team} onChange={(e) => setTeam(e.target.value)}>
                <option value="">Choose a team…</option>{free.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</Select>
              <button className="btn secondary" disabled={!team} onClick={add}>Watch</button>
            </div>
          )}
        </>
      )}
    </DrawerSection>
  );
}

// impact KPIs (regtrack/kpi.py): eight weighted criteria 0-5; a team score replaces the computed one
const BASIS = { data: ["from data", "#16a34a"], estimate: ["estimate", "#d97706"], team: ["team", "#2563eb"] };

function KpiSection({ d, onChange }) {
  const [busy, setBusy] = useState("");
  if (!d.kpi) return null;
  const set = async (key, value) => {
    setBusy(key);
    try { await onChange(key, value === "" ? null : Number(value)); } finally { setBusy(""); }
  };
  const b = d.kpi_bands || {};
  return (
    <DrawerSection title={`Impact KPIs: ${d.kpi_score} / 100 (${d.kpi_band})`}>
      <p className="note" style={{ fontSize: 11, margin: "0 0 6px" }}>
        Each criterion is scored 0–5 (0 = not applicable) and weighted; High ≥ {b.High}, Medium ≥ {b.Medium}.
        "Estimate" criteria depend on the product: set the team's score where it differs.
      </p>
      <table className="kpi" style={{ width: "100%", fontSize: 12, borderCollapse: "collapse", tableLayout: "fixed" }}>
        <colgroup><col /><col style={{ width: 92 }} /></colgroup>
        <tbody>{d.kpi.map((c) => (
          <tr key={c.key} style={{ borderTop: "1px solid #e5e7eb" }}>
            <td style={{ padding: "5px 6px 5px 0", overflowWrap: "anywhere" }} title={c.what}>
              <b style={{ fontWeight: 600 }}>{c.label}</b> <span style={{ color: "#6b7280" }}>· {c.weight}%</span>
              <div style={{ fontSize: 11, color: "#6b7280" }}>
                <span style={{ color: BASIS[c.basis]?.[1] }}>{BASIS[c.basis]?.[0] || c.basis}</span> · {c.reason} · <b>{c.points}</b> pts</div></td>
            <td style={{ textAlign: "right", verticalAlign: "top", paddingTop: 5 }}>
              <Select className="select" style={{ padding: "2px 4px", width: 86 }} disabled={busy === c.key}
                value={c.basis === "team" ? c.score : ""} onChange={(e) => set(c.key, e.target.value)}
                aria-label={`${c.label} score`}>
                <option value="">auto: {c.basis === "team" ? "reset" : c.score}</option>
                {[0, 1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}</option>)}
              </Select></td>
          </tr>))}
        </tbody>
      </table>
    </DrawerSection>
  );
}

function Drawer({ id, onClose, toast, openReg, teams }) {
  const nav = useNavigate();
  const [d, setD] = useState(null);
  const [full, setFull] = useState(null);
  const [fam, setFam] = useState(null);
  const [err, setErr] = useState(null);
  const [form, setForm] = useState({ status: "", owner: "" });
  useEffect(() => {
    if (!id) return;
    setD(null); setFull(null); setFam(null); setErr(null);
    portal.detail(id).then((x) => {
      setD(x); setForm({ status: x.status, owner: x.owner || "" });
      if (x.family_key) api.family(x.family_key).then(setFam).catch(() => setFam(null));
    }).catch(setErr);
    api.document(id).then(setFull).catch(() => setFull(null));
  }, [id]);
  useEffect(() => {
    const esc = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose]);
  const save = async () => {
    await portal.review(id, { status: form.status, owner: form.owner });
    toast("Review status saved");
    setD({ ...d, status: form.status, owner: form.owner });
  };
  const go = (cid) => { if (cid && cid !== id) openReg(cid); };
  // amendments / revisions first, then the regulations it references that are collected (clickable)
  const rels = [...(full?.relations_out || []).filter((r) => r.type !== "references").map((r) => ({ ...r, dir: "out" })),
    ...(full?.relations_in || []).map((r) => ({ ...r, dir: "in", target: r.source, resolved: true })),
    ...(full?.relations_out || []).filter((r) => r.type === "references" && r.resolved).map((r) => ({ ...r, dir: "out" }))];
  const versions = fam?.versions || [];
  return (
    <>
      <div className={`drawer ${id ? "open" : ""}`}>
        <div className="drawerhead dhero">
          <div className="dhero-main">
            <small className="dhero-kicker">REGULATION DETAIL</small>
            {d && <div className="dhero-chips"><span className="dhero-id mono">{d.canonical_id}</span>
              {d.impact && <Badge v={`${d.impact} impact`} tone={{ High: "red", Medium: "amber", Low: "green" }[d.impact]} />}
              {d.status && <Badge v={d.status} />}
              {d.doc_status === "superseded" && <Badge v="Superseded" tone="gray" />}</div>}
            <h2 className="dhero-title">{d ? d.name : id ? "Loading…" : "—"}</h2>
            {d?.subtitle && <div className="dhero-sub">{d.subtitle}</div>}
            {d && d.in_scope === false && (
              <div style={{ marginTop: 8 }}><Badge v="Out of scope" tone="amber" />{" "}
                <span className="dhero-sub">applies to {(d.all_categories || []).join(", ") || "no category named yet"} - kept for reference</span></div>
            )}</div>
          <button className="close dhero-close" onClick={onClose} aria-label="Close">×</button>
        </div>
        {d && <QuickLinks />}
        <div className="drawerbody">
          {err && <div className="errorbox">{String(err.message || err)}</div>}
          {!d && id && !err && <div className="skeleton" style={{ height: 220 }} />}
          {d && (
            <>
              <div className="detailgrid">
                <div className="detail"><small>ID</small><strong className="mono">{d.canonical_id}</strong></div>
                <div className="detail"><small>Authority</small><strong>{d.authority}</strong></div>
                <div className="detail"><small>Vehicle category</small><strong>{d.region || "—"}</strong></div>
                <div className="detail"><small>Effective</small><strong>{fmt(d.effective)}</strong></div>
                <div className="detail"><small>Impact{d.impact_basis === "rules" ? " (rule-based)" : ""}</small><Badge v={d.impact} /></div>
                <div className="detail"><small>Status</small><Badge v={d.status} />{d.doc_status === "superseded" && <> <Badge v="Superseded" tone="blue" /></>}</div>
              </div>
              <DrawerSection title="Summary">
                <p className="note" style={{ fontSize: 12 }}>{d.summary}</p>
              </DrawerSection>
              {d.digest?.sections?.length > 0 && (
                <DrawerSection title="Detailed Summary"><Digest digest={d.digest} compact /></DrawerSection>)}
              <KpiSection d={d} onChange={async (criterion, score) => {
                try { setD(await portal.setKpi(d.canonical_id, { criterion, score, owner: form.owner || undefined })); toast(score === null ? "KPI back to computed score" : "KPI score saved"); }
                catch (e) { toast(`Could not save: ${e.message}`); }
              }} />
              <DrawerSection title="Detected Change"><p className="note" style={{ fontSize: 12 }}>{d.change}</p></DrawerSection>
              <DrawerSection title="Recommended Follow-up"><p className="note" style={{ fontSize: 12 }}>{d.action}</p></DrawerSection>

              <DrawerSection title={`Obligations${full?.mandates?.length ? ` (${full.mandates.length})` : ""}`}
                empty={full ? "No dated obligations read from this document." : "Loading…"}>
                {full?.mandates?.length > 0 && (
                  <div className="stack">
                    {full.mandates.slice(0, 6).map((m) => (
                      <div key={m.id} className="taskitem">
                        <div className="itemmain"><div><strong style={{ fontSize: 12 }}>{m.mandate_key}</strong>
                          <small>{(m.vehicle_categories || []).join(", ")}{m.is_draft ? " · proposed" : ""}{m.valid_to ? " · replaced" : ""}</small></div></div>
                        <Badge v={fmt(m.implementation_date)} tone={m.is_draft ? "purple" : "amber"} />
                      </div>
                    ))}
                  </div>
                )}
              </DrawerSection>

              <DrawerSection title="Related Documents" empty={full ? "No links to other documents found." : "Loading…"}>
                {rels.length > 0 && (
                  <div className="stack">
                    {rels.slice(0, 20).map((r, i) => (
                      <div key={i} className="taskitem" style={{ cursor: r.resolved ? "pointer" : "default" }} onClick={() => r.resolved && go(r.target)}>
                        <div className="itemmain"><div>
                          <small>{r.dir === "in" ? REL_IN[r.type] || r.type : REL_LABEL[r.type] || r.type}</small>
                          <strong className="mono" style={{ fontSize: 12 }}>{r.target}</strong></div></div>
                        {!r.resolved && <Badge v="not collected" tone="blue" />}
                      </div>
                    ))}
                    {rels.length > 20 && <p className="note">+{rels.length - 20} more on the full record.</p>}
                  </div>
                )}
              </DrawerSection>

              {versions.length > 1 && (
                <DrawerSection title={`Version History (${versions.length})`}>
                  <div className="timeline">
                    {versions.slice(-6).reverse().map((v) => (
                      <div key={v.canonical_id} className="event" style={{ gridTemplateColumns: "90px 18px 1fr", padding: "6px 0" }}>
                        <div className="date">{fmt(v.doc_date)}</div><div className="axis" />
                        <div className="eventbox" style={{ padding: 8 }} onClick={() => go(v.canonical_id)}>
                          <h3 className="mono" style={{ fontSize: 12 }}>{v.canonical_id} {v.is_current && <Badge v="current" tone="green" />}</h3>
                        </div>
                      </div>
                    ))}
                  </div>
                  <button className="btn ghost" style={{ padding: 0 }} onClick={() => { onClose(); nav(familyPath(d.family_key)); }}>Full timeline →</button>
                </DrawerSection>
              )}

              {/* Watched By: hidden for now (only the admin team uses the portal); the Watchers component stays
              <Watchers id={d.canonical_id} teams={teams} toast={toast} /> */}

              <div className="formrow" style={{ marginTop: 8 }}>
                <label className="formlabel">Review status
                  <Select className="select" value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value })}>
                    {["Action Required", "Under Review", "Impact Analysis", "Tracked"].map((s) => <option key={s}>{s}</option>)}
                  </Select></label>
                <label className="formlabel">Owner
                  <input className="input" value={form.owner} placeholder="Team / person" onChange={(e) => setForm({ ...form, owner: e.target.value })} /></label>
              </div>
              <div className="actions" style={{ marginTop: 10 }}>
                <button className="btn secondary" onClick={save}>Save review</button>
                {/* <button className="btn primary" onClick={() => { onClose(); nav("/compliance"); }}>Open Compliance Mapping</button>  Compliance Matrix: hidden for now */}
                <button className="btn secondary" onClick={() => { onClose(); nav(`/ai?q=${encodeURIComponent(`Summarize ${d.canonical_id}`)}`); }}>Ask Regulatory AI</button>
              </div>
              <div className="actions" style={{ marginTop: 10 }}>
                {d.file && <DownloadChoice label="Original" options={originalOptions(d.file, fileUrl)} />}
                <DownloadChoice label="Summary" options={[["PDF", regSummaryPdfUrl(d.canonical_id, true), true], ["Word", regSummaryPdfUrl(d.canonical_id, false, "docx")]]} />
                <button className="btn ghost" onClick={() => { onClose(); nav(docPath(d.canonical_id)); }}>Full record →</button>
              </div>
            </>
          )}
        </div>
      </div>
      <div className={`backdrop ${id ? "show" : ""}`} onClick={onClose} />
    </>
  );
}

function Bell({ version, openReg }) {
  const nav = useNavigate();
  const [items, setItems] = useState([]);
  const [open, setOpen] = useState(false);
  const [seen, setSeen] = useState(() => store.get("ri.bellSeen") || "");
  const box = useRef(null);
  useEffect(() => { portal.alerts().then((a) => setItems(a.notifications)).catch(() => setItems([])); }, [version]);
  useEffect(() => {
    const out = (e) => { if (box.current && !box.current.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", out);
    return () => document.removeEventListener("mousedown", out);
  }, []);
  const unread = items.filter((n) => n.when > seen).length;
  const toggle = () => {
    setOpen(!open);
    if (!open && items[0]) { store.set("ri.bellSeen", items[0].when); setSeen(items[0].when); }
  };
  return (
    <div className="bellwrap" ref={box}>
      <button className="bell" onClick={toggle} aria-label={`${unread} new notifications`}>🔔{unread > 0 && <span className="bellcount">{unread > 99 ? "99+" : unread}</span>}</button>
      {open && (
        <div className="bellmenu">
          <div className="cardhead" style={{ margin: 0, padding: "12px 14px", borderBottom: "1px solid var(--line)" }}>
            <strong style={{ fontSize: 13 }}>Notifications</strong><span className="sub" style={{ margin: 0 }}>from active alert rules</span></div>
          <div style={{ maxHeight: 360, overflow: "auto" }}>
            {items.slice(0, 10).map((n, i) => (
              <button key={i} className="bellitem" onClick={() => { setOpen(false); if (n.canonical_id) openReg(n.canonical_id); }}>
                <strong>{n.title}</strong><span>{n.text}</span><small>{n.when.slice(0, 10)}</small>
              </button>
            ))}
            {!items.length && <div className="empty">No notifications.</div>}
          </div>
          <button className="btn ghost" style={{ width: "100%", borderTop: "1px solid var(--line)", borderRadius: 0 }} onClick={() => { setOpen(false); nav("/alerts"); }}>View all alerts →</button>
        </div>
      )}
    </div>
  );
}

// the signed-in user's initials, with a menu to change the password and sign out
// the portal's languages: English today; the others are listed as coming (no translations yet)
const LANGUAGES = [
  ["en", "English", "English", true],
  ["hi", "हिन्दी", "Hindi", false],
  ["th", "ไทย", "Thai", false],
  ["ms", "Bahasa Melayu", "Malay", false],
];
const ROLE_TEXT = { admin: "Administrator", editor: "Editor", viewer: "Viewer" };

// the profile panel (the avatar in the header): who is signed in, language, password, sign out
function UserMenu({ user, toast }) {
  const [open, setOpen] = useState(false);
  const [pw, setPw] = useState(null);
  const [lang, setLang] = useState(() => store.get("ri.lang") || "en");
  const [theme, setTheme] = useState(() => (document.documentElement.dataset.theme === "dark" ? "dark" : "light"));
  const applyTheme = (t) => {
    if (t === "dark") document.documentElement.dataset.theme = "dark"; else delete document.documentElement.dataset.theme;
    store.set("ri.theme", t);
    setTheme(t);
  };
  const box = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const out = (e) => { if (box.current && !box.current.contains(e.target)) setOpen(false); };
    const esc = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", out);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", out); document.removeEventListener("keydown", esc); };
  }, [open]);
  if (!user) return <div className="avatar">…</div>;
  const initials = (user.name || user.email).split(/\s+/).map((w) => w[0]).join("").slice(0, 2).toUpperCase();
  const signOut = async () => { try { await auth.logout(); } finally { window.location.assign("/login"); } };
  const change = async () => {
    try { await auth.changePassword(pw.current, pw.next); toast("Password changed: sign in again"); setTimeout(signOut, 900); }
    catch (e) { toast(e.message); }
  };
  const pick = (code, available, name) => {
    if (!available) { toast(`${name} is coming soon`); return; }
    store.set("ri.lang", code);
    setLang(code);
    toast(`Language: ${name}`);
  };
  return (
    <div className="pf" ref={box}>
      <button className={`avatar pf-avatar${open ? " on" : ""}`} title={`${user.name} (${user.role})`} aria-haspopup="dialog" aria-expanded={open}
        onClick={() => setOpen(!open)}>{initials}</button>
      {open && (
        <div className="pf-panel" role="dialog" aria-label="Profile">
          <div className="pf-head">
            <div className="pf-big">{initials}</div>
            <div className="pf-who">
              <strong>{user.name}</strong>
              <small>{user.email}</small>
              <span className={`pf-role ${user.role}`}>{ROLE_TEXT[user.role] || user.role}</span>
            </div>
          </div>

          <div className="pf-sec">
            <div className="pf-title"><span aria-hidden="true">🌐</span> Language</div>
            <div className="pf-langs" role="radiogroup" aria-label="Language">
              {LANGUAGES.map(([code, native, name, available]) => (
                <button key={code} type="button" role="radio" aria-checked={lang === code} aria-disabled={!available}
                  className={`pf-lang${lang === code ? " on" : ""}${available ? "" : " off"}`} onClick={() => pick(code, available, name)}>
                  <span className="pf-native">{native}</span>
                  <span className="pf-name">{available ? name : `${name} · coming soon`}</span>
                  {lang === code && <span className="pf-check" aria-hidden="true">✓</span>}
                </button>
              ))}
            </div>
          </div>

          <div className="pf-sec">
            <div className="pf-title"><span aria-hidden="true">🎨</span> Appearance</div>
            <div className="pf-themes" role="radiogroup" aria-label="Appearance">
              {[["light", "Light"], ["dark", "Dark"]].map(([t, label]) => (
                <button key={t} type="button" role="radio" aria-checked={theme === t} className={`pf-theme${theme === t ? " on" : ""}`}
                  onClick={() => applyTheme(t)}><span className={`pf-swatch ${t}`} />{label}</button>))}
            </div>
          </div>

          <div className="pf-sec">
            <div className="pf-title"><span aria-hidden="true">🔒</span> Security</div>
            {pw ? (
              <div className="pf-pw">
                <input className="input" type="password" placeholder="Current password" autoComplete="current-password" value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} />
                <input className="input" type="password" placeholder="New password (10+ characters)" autoComplete="new-password" value={pw.next} onChange={(e) => setPw({ ...pw, next: e.target.value })} />
                <div className="pf-row">
                  <button className="btn secondary" onClick={() => setPw(null)}>Cancel</button>
                  <button className="btn primary" disabled={!pw.current || (pw.next || "").length < 10} onClick={change}>Save password</button>
                </div>
              </div>
            ) : <button className="pf-action" onClick={() => setPw({ current: "", next: "" })}><span>Change password</span><span aria-hidden="true">›</span></button>}
          </div>

          <button className="pf-signout" onClick={signOut}><span aria-hidden="true">⎋</span> Sign out</button>
        </div>
      )}
    </div>
  );
}

// the sidebar's data-collection card: sources, auto-sync, last and next sync; opens the scraping schedule
function SyncCard({ meta, onOpen }) {
  const sch = meta?.scheduler;
  const ok = meta?.sources ?? 0, total = meta?.sources_total ?? 0;
  const healthy = total > 0 && ok === total;
  const state = !sch ? "unknown" : !sch.auto_sync ? "paused" : sch.alive ? "running" : "stopped";
  const stateText = { running: "Auto-sync running", paused: "Auto-sync paused", stopped: "Auto-sync stopped", unknown: "Checking…" }[state];
  const until = (t) => {
    if (!t) return "—";
    const min = Math.round((new Date(t) - Date.now()) / 60000);
    return min <= 1 ? "due now" : min < 60 ? `in ${min} min` : min < 48 * 60 ? `in ${Math.round(min / 60)} h` : `in ${Math.round(min / 1440)} days`;
  };
  return (
    <button type="button" className="synccard" onClick={onOpen} title="Open the scraping schedule">
      <div className="sc-head"><span>Data collection</span><span className="sc-link">⏱ Schedule ›</span></div>
      <div className="sc-sources">
        <div className="sc-row"><strong>{meta ? `${ok}/${total}` : "…"}</strong><span>{meta ? (healthy ? "sources healthy" : "sources connected") : "connecting"}</span></div>
        <div className="sc-bar"><i className={healthy ? "" : "warn"} style={{ width: total ? `${Math.round((100 * ok) / total)}%` : "0%" }} /></div>
      </div>
      <div className={`sc-state ${state}`}><span className="sc-dot" />{stateText}</div>
      <div className="sc-times">
        <div title={meta?.last_sync ? fmtTime(meta.last_sync) : ""}><small>Last sync</small><b>{meta?.last_sync ? ago(meta.last_sync) : "—"}</b></div>
        <div title={meta?.next_sync ? fmtTime(meta.next_sync) : ""}><small>Next sync</small><b>{state === "running" ? until(meta?.next_sync) : "—"}</b></div>
      </div>
    </button>
  );
}

export default function PortalLayout() {
  const nav = useNavigate();
  const [user, setUser] = useState(null);
  useEffect(() => { auth.me().then((m) => setUser(m.user)).catch(() => window.location.assign(`/login?next=${encodeURIComponent(window.location.pathname)}`)); }, []);
  const loc = useLocation();
  const [meta, setMeta] = useState(null);
  const [version, setVersion] = useState(0);
  const [country, setCountryState] = useState(() => store.get("ri.country") || "IN");
  const lastSync = useRef(null);
  const setCountry = useCallback((cc) => {
    store.set("ri.country", cc);
    setApiCountry(cc);
    setCountryState(cc);
    setVersion((v) => v + 1);
  }, []);
  // the publication year every page shows ("" = all years); like the country, sent with every request
  const [year, setYearState] = useState(() => store.get("ri.year") || "");
  const setYear = useCallback((y) => {
    store.set("ri.year", y);
    setApiYear(y);
    setYearState(y);
    setVersion((v) => v + 1);
  }, []);
  // the powertrain variant every page shows ("" = all, ev / hybrid / ice: regulations specific to it)
  const [variant, setVariantState] = useState(() => store.get("ri.variant") || "");
  const setVariant = useCallback((v) => {
    store.set("ri.variant", v);
    setApiVariant(v);
    setVariantState(v);
    setVersion((n) => n + 1);
  }, []);
  const countryName = (COUNTRIES.find(([c]) => c === country) || [null, "India"])[1];
  const [drawer, setDrawer] = useState(null);
  const [toastMsg, setToastMsg] = useState("");
  const [q, setQ] = useState("");
  const searchRef = useRef(null);
  // a notification: its kind from its wording (errors say failed / could not / an HTTP code), shown 3 s
  const toastTimer = useRef(null);
  const toast = useCallback((m) => {
    clearTimeout(toastTimer.current);
    setToastMsg(m);
    toastTimer.current = setTimeout(() => setToastMsg(""), 3000);
  }, []);
  const toastKind = /fail|could not|error|cannot|^\d{3}:/i.test(toastMsg || "") ? "err" : "ok";
  // poll source / scheduler status every minute; when a sync has landed new data, every page reloads ("version")
  useEffect(() => {
    const load = () => portal.meta().then((m) => {
      setMeta(m);
      if (lastSync.current && m.last_sync && m.last_sync !== lastSync.current) {
        setVersion((v) => v + 1);
        toast("New sync finished — data refreshed");
      }
      lastSync.current = m.last_sync;
    }).catch(() => setMeta(null));
    load();
    const t = setInterval(load, 60000);
    return () => clearInterval(t);
  }, [toast, country]);
  useEffect(() => { window.scrollTo(0, 0); }, [loc.pathname]);
  useEffect(() => {  // "/" jumps to the search box
    const key = (e) => {
      if (e.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) { e.preventDefault(); searchRef.current?.focus(); }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  const closeDrawer = useCallback(() => setDrawer(null), []);
  // the scraping schedule, from the sidebar card (admins edit it; other roles see it read-only)
  const [plan, setPlan] = useState(null);
  const openSchedule = useCallback(() => {
    portal.admin().then((a) => setPlan(a)).catch((e) => toast(`Could not load the schedule: ${e.message}`));
  }, [toast]);
  const base = "/" + (loc.pathname.split("/")[1] || "");
  const title = TITLES[base] || "Dashboard";
  const sch = meta?.scheduler;

  return (
    <Ctx.Provider value={{ openReg: setDrawer, toast, meta, version, country, countryName, year, variant, user }}>
      <div className="app portal">
        <aside className="sidebar">
          <div className="brand" title="Regulatory Intelligence">
            <Logo size={40} className="brandlogo" />
            <span className="brand-word"><span className="bw1">Regulatory</span><span className="bw2">Intelligence</span></span>
          </div>
          <div className="brand-scope"><span className="bs-dot" aria-hidden="true" />{countryName} · Automotive</div>
          <nav className="nav">
            {NAV.filter(([, , , role]) => !role || user?.role === role).map(([p, icon, label]) => (
              <button key={p} className={base === p ? "active" : ""} onClick={() => nav(p)} title={label}>
                {NAV_ICON[p] ? <Icon name={NAV_ICON[p]} /> : icon} <span>{label}</span></button>
            ))}
            <div className="navgroup">Tools</div>
            {TOOLS.map(([p, icon, label]) => (
              <button key={p} className={base === p ? "active" : ""} onClick={() => nav(p)} title={label}>
                {NAV_ICON[p] ? <Icon name={NAV_ICON[p]} /> : icon} <span>{label}</span></button>
            ))}
          </nav>
          <div className="sidefoot">
            <SyncCard meta={meta} onOpen={openSchedule} />
          </div>
        </aside>
        <main className="main">
          <header className="topbar">
            <div className="crumb">Regulatory Intelligence / <strong>{title}</strong></div>
            <div className="topactions">
              <div className="search">⌕ <input ref={searchRef} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search regulation, category, topic…  ( / )"
                onKeyDown={(e) => {
                  if (e.key === "Enter" && q.trim()) { nav(`/regulations?q=${encodeURIComponent(q.trim())}`); e.target.blur(); }
                  if (e.key === "Escape" && q) { e.preventDefault(); setQ(""); }
                }} />
                {q && (
                  <button type="button" className="search-clear" aria-label="Clear search" title="Clear (Esc)"
                    onClick={() => { setQ(""); searchRef.current?.focus(); }}>×</button>
                )}
              </div>
              <Bell version={version} openReg={setDrawer} />
              <div className={`fgroup${year || variant ? " active" : ""}`} role="group" aria-label="Filters for every page">
                <span className="fg-item" title="Country"><span className="fg-ico">🌐</span>
                  <Select className="select" value={country} onChange={(e) => setCountry(e.target.value)} aria-label="Country">
                    {COUNTRIES.map(([c, name]) => <option key={c} value={c}>{name}</option>)}
                  </Select></span>
                <span className={`fg-item${year ? " on" : ""}`}><span className="fg-ico">📅</span>
                  <YearFilter value={year} years={meta?.years || []} onChange={setYear} /></span>
                <span className={`fg-item${variant ? " on" : ""}`}><span className="fg-ico">⚡</span>
                  <Select className="select" value={variant} onChange={(e) => setVariant(e.target.value)} aria-label="Powertrain"
                    title="Show regulations specific to this powertrain on every page (general rules for all vehicles are not listed)">
                    {VARIANTS.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
                  </Select></span>
              </div>
              <UserMenu user={user} toast={toast} />
            </div>
          </header>
          <div className="content">
            {(year || variant) && (
              // the header filters are remembered per browser: say plainly that every count below is narrowed by them
              <div className="filternote" role="status">
                <span className="fn-ico" aria-hidden="true">⚑</span>
                <span>Filtered view: showing only regulations
                  {variant && <> specific to <b>{(VARIANTS.find(([v]) => v === variant) || [null, variant])[1]}</b> powertrains (rules for all vehicles are hidden)</>}
                  {variant && year && " and"}
                  {year && <> published in <b>{yearLabel(year)}</b></>}. Counts on every page are for this view.</span>
                <button type="button" className="btn primary fn-clear" onClick={() => { setVariant(""); setYear(""); }}>Show all</button>
              </div>
            )}
            <div key={base} className="pagefade"><Outlet /></div>
          </div>
        </main>
      </div>
      <div className="portal"><Drawer id={drawer} onClose={closeDrawer} toast={toast} openReg={setDrawer} teams={meta?.teams} /></div>
      <div className="portal">
        <ScheduleModal open={!!plan} onClose={() => setPlan(null)} sources={plan?.sources || []} options={plan?.schedule_options} scheduler={plan?.scheduler}
          readOnly={user?.role !== "admin"} toast={toast}
          onSaved={() => { setVersion((v) => v + 1); portal.meta().then(setMeta).catch(() => {}); }} />
      </div>
      <div className={`toast2 ${toastKind}${toastMsg ? " show" : ""}`} role="status" aria-live="polite">
        {toastMsg && <>
          <span className="t2-icon" aria-hidden="true">{toastKind === "err" ? "✕" : "✓"}</span>
          <span className="t2-text">{toastMsg}</span>
          <span className="t2-bar" key={toastMsg + toastTimer.current} />
        </>}
      </div>
    </Ctx.Provider>
  );
}
