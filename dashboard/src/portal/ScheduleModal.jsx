import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { portal } from "../api";
import Select from "./Select";

const DAYS = { mon: "Monday", tue: "Tuesday", wed: "Wednesday", thu: "Thursday", fri: "Friday", sat: "Saturday", sun: "Sunday" };
const label = (s) => (!s ? "—" : s.mode === "interval" ? `every ${s.hours} h` : s.mode === "daily" ? `daily at ${s.time}`
  : s.mode === "weekly" ? `weekly on ${DAYS[s.weekday]} at ${s.time}` : "manual only");
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// one schedule's controls: how often (every N h / daily / weekly / manual), and the time / day when it applies
function When({ value, onChange, hours, disabled = false }) {
  const pick = (v) => {
    if (v.startsWith("h")) onChange({ mode: "interval", hours: Number(v.slice(1)) });
    else if (v === "daily") onChange({ mode: "daily", time: value.time || "02:00" });
    else if (v === "weekly") onChange({ mode: "weekly", weekday: value.weekday || "mon", time: value.time || "02:00" });
    else onChange({ mode: "manual" });
  };
  const current = value.mode === "interval" ? `h${value.hours}` : value.mode;
  return (
    <div className="sm-when">
      <Select value={current} disabled={disabled} onChange={(e) => pick(e.target.value)}>
        {hours.map((h) => <option key={h} value={`h${h}`}>{`Every ${h} hour${h > 1 ? "s" : ""}`}</option>)}
        <option value="daily">Daily</option>
        <option value="weekly">Weekly</option>
        <option value="manual">Manual only</option>
      </Select>
      {value.mode === "weekly" && (
        <Select value={value.weekday} disabled={disabled} onChange={(e) => onChange({ ...value, weekday: e.target.value })}>
          {Object.entries(DAYS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </Select>
      )}
      {(value.mode === "daily" || value.mode === "weekly") && (
        <input className="input sm-time" type="time" value={value.time} aria-label="Time" disabled={disabled}
          onChange={(e) => onChange({ ...value, time: e.target.value })} />
      )}
    </div>
  );
}

// Admin › Scraping schedule: when each collected source is scraped (saved per source; the scheduler applies it within
// 2 minutes, no restart). Manual sync is not affected.
// scheduler: the auto-sync's state ({ alive, auto_sync, heartbeat }); when it is not running, the schedules below are
// saved but nothing collects on them, so the dialog says so instead of looking like it worked
export default function ScheduleModal({ open, onClose, sources, options, onSaved, toast, readOnly = false, scheduler }) {
  const collected = sources.filter((x) => x.crawler && x.schedule);
  const [draft, setDraft] = useState({});
  const [all, setAll] = useState({ mode: "interval", hours: 6 });
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (open) setDraft(Object.fromEntries(collected.map((x) => [x.code, x.schedule])));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  useEffect(() => {
    if (!open) return undefined;
    const esc = (e) => { if (e.key === "Escape" && !document.querySelector(".sel-pop")) onClose(); };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [open, onClose]);
  if (!open) return null;
  const changed = collected.filter((x) => draft[x.code] && !same(draft[x.code], x.schedule));
  const save = async () => {
    setBusy(true);
    try {
      for (const x of changed) await portal.setSchedule({ source: x.code, ...draft[x.code] });
      toast(changed.length ? `Schedule saved for ${changed.length} source${changed.length > 1 ? "s" : ""}; applies within 2 minutes` : "No changes");
      onSaved(); onClose();
    } catch (e) { toast(`Could not save: ${e.message}`); } finally { setBusy(false); }
  };
  // drawn at the top of the document, not inside the page: a page container's animation would otherwise confine the
  // fixed backdrop to the page area, leaving the menu and the header undimmed
  return createPortal(
    <div className="portal">
      <div className="backdrop show" onClick={onClose} />
      <div className="sm-modal" role="dialog" aria-modal="true" aria-labelledby="sm-title">
        <div className="sm-head">
          <div>
            <h2 id="sm-title">Scraping schedule</h2>
            <p className="sub">When each source is collected automatically. Times are {options?.timezone || "IST"}; a change applies within 2 minutes. <b>Sync</b> on this page still runs a source any time.</p>
          </div>
          <button className="close" aria-label="Close" onClick={onClose}>×</button>
        </div>
        {readOnly && <p className="sm-ro">You can view the schedule; only an admin can change it.</p>}
        {scheduler && !scheduler.alive && (
          <div className="sm-warn" role="alert">
            <strong>Auto-sync is not running on this server</strong>
            <span>Schedules are saved, but no source is collected automatically until the auto-sync process is started
              ({"python -m regtrack.cli schedule"}, kept running like the API).
              {scheduler.heartbeat ? ` It last reported ${new Date(scheduler.heartbeat).toLocaleString()}.` : " It has never reported on this server."} <b>Sync</b> still works.</span>
          </div>
        )}
        {scheduler && scheduler.alive && !scheduler.auto_sync && (
          <div className="sm-warn paused" role="status">
            <strong>Auto-sync is paused</strong>
            <span>The schedules below wait until it is switched back on (Admin › settings). <b>Sync</b> still works.</span>
          </div>
        )}
        {!readOnly && <div className="sm-all">
          <strong>All sources</strong>
          <When value={all} onChange={setAll} hours={options?.hours || [1, 3, 6, 12]} />
          <button className="btn secondary" onClick={() => setDraft(Object.fromEntries(collected.map((x) => [x.code, all])))}>Apply to all</button>
        </div>}
        <div className="sm-list">
          {collected.map((x) => (
            <div key={x.code} className={`sm-row${draft[x.code] && !same(draft[x.code], x.schedule) ? " changed" : ""}`}>
              <div className="sm-name"><strong>{x.name}</strong>
                <small>{x.code} · now: {label(x.schedule)}{draft[x.code] && !same(draft[x.code], x.schedule) && <> → <b>{label(draft[x.code])}</b></>}</small></div>
              {draft[x.code] && <When value={draft[x.code]} disabled={readOnly} onChange={(v) => setDraft({ ...draft, [x.code]: v })} hours={options?.hours || [1, 3, 6, 12]} />}
            </div>
          ))}
          {!collected.length && <p className="note">This country has no automatically collected sources.</p>}
        </div>
        <div className="sm-foot">
          <span className="sub">{changed.length ? `${changed.length} change${changed.length > 1 ? "s" : ""} not saved yet` : "No changes"}</span>
          <div style={{ display: "flex", gap: 8 }}>
            <button className="btn secondary" onClick={onClose}>{readOnly ? "Close" : "Cancel"}</button>
            {!readOnly && <button className="btn primary" disabled={busy || !changed.length} onClick={save}>{busy ? "Saving…" : "Save schedule"}</button>}
          </div>
        </div>
      </div>
    </div>,
    document.body,
  );
}
