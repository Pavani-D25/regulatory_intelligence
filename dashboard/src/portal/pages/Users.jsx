import { useMemo, useState } from "react";
import { portal } from "../../api";
import { usePortal } from "../PortalLayout";
import useLoad from "../../useLoad";
import Select from "../Select";
import { ago, Card, ErrorBox, fmtTime, Kpi, Loading } from "../ui";

// Admin › Users: who can sign in. Add a person (name, e-mail, role, team, first password), change a role, set a new
// password, switch an account off or on again. Admins only (the menu entry and the API both check the role).

const ROLE_HELP = {
  viewer: "Reads everything: dashboard, library, Ask AI, reports",
  editor: "Also changes things: statuses, owners, reviews, report schedules",
  admin: "Also manages users, settings, scraping schedules and Sync",
};
const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

// a strong first password to hand over (the person can change it after signing in)
function makePassword() {
  const sets = ["ABCDEFGHJKLMNPQRSTUVWXYZ", "abcdefghijkmnpqrstuvwxyz", "23456789", "!@#$%&*?"];
  const pick = (s) => s[crypto.getRandomValues(new Uint32Array(1))[0] % s.length];
  const chars = [...sets.map(pick), ...Array.from({ length: 10 }, () => pick(sets.join("")))];
  for (let i = chars.length - 1; i > 0; i -= 1) {
    const j = crypto.getRandomValues(new Uint32Array(1))[0] % (i + 1);
    [chars[i], chars[j]] = [chars[j], chars[i]];
  }
  return chars.join("");
}

function PasswordInput({ value, onChange, min, autoFocus }) {
  const [show, setShow] = useState(false);
  const [copied, setCopied] = useState(false);
  const copy = async () => { try { await navigator.clipboard.writeText(value); setCopied(true); setTimeout(() => setCopied(false), 1400); } catch { /* blocked */ } };
  return (
    <div className="us-pw">
      <input className="input" type={show ? "text" : "password"} autoComplete="new-password" value={value} autoFocus={autoFocus}
        placeholder={`${min}+ characters`} onChange={(e) => onChange(e.target.value)} aria-label="Password" />
      <button type="button" className="btn ghost" onClick={() => setShow(!show)}>{show ? "Hide" : "Show"}</button>
      <button type="button" className="btn ghost" onClick={() => { onChange(makePassword()); setShow(true); }} title="Make a strong password">Generate</button>
      {value && <button type="button" className="btn ghost" onClick={copy}>{copied ? "✓ Copied" : "Copy"}</button>}
    </div>
  );
}

export default function Users() {
  const { toast, user: me } = usePortal();
  const [tick, setTick] = useState(0);
  const { data, error, loading } = useLoad(() => portal.users(), [tick]);
  const [form, setForm] = useState(null);       // the new user being added
  const [pwFor, setPwFor] = useState(null);     // { id, value }: a new password being set
  const [confirmOff, setConfirmOff] = useState(null);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [tried, setTried] = useState(false);  // show what is missing once Add was pressed, then live

  const min = data?.min_password || 10;
  const reload = () => setTick((t) => t + 1);
  const act = async (fn, done) => {
    setBusy(true);
    try { await fn(); toast?.(done); reload(); return true; } catch (e) { toast?.(e.message); return false; } finally { setBusy(false); }
  };
  const users = useMemo(() => {
    const n = q.trim().toLowerCase();
    return (data?.users || []).filter((u) => !n || `${u.name} ${u.email} ${u.role} ${u.team || ""}`.toLowerCase().includes(n));
  }, [data, q]);

  if (me && me.role !== "admin") return <div className="errorbox">Only admins can manage users.</div>;
  if (error) return <ErrorBox error={error} />;
  if (loading && !data) return <Loading />;

  const all = data.users;
  const active = all.filter((u) => u.is_active);
  const count = (r) => active.filter((u) => u.role === r).length;
  const problem = form && (!form.name.trim() ? "Enter the person's name"
    : !EMAIL.test(form.email.trim()) ? "Enter a valid e-mail address"
      : all.some((u) => u.email === form.email.trim().toLowerCase()) ? "A user with this e-mail address already exists"
        : form.password.length < min ? `The password needs at least ${min} characters` : "");
  const add = async () => {
    setTried(true);
    if (problem) return;
    const ok = await act(() => portal.addUser({ ...form, email: form.email.trim().toLowerCase(), name: form.name.trim(), team_id: form.team_id || null }),
      `${form.name.trim()} can now sign in as ${form.role}`);
    if (ok) { setForm(null); setTried(false); }
  };

  return (
    <section className="view users-page">
      <div className="pagehead">
        <div><h1>Users</h1><p>Who can sign in to RegTrack, and what they can do.</p></div>
        <div className="actions">
          <button className="btn primary" onClick={() => { setForm({ name: "", email: "", role: "viewer", team_id: "", password: makePassword() }); setTried(false); }}>+ Add user</button>
        </div>
      </div>

      <div className="kpis">
        <Kpi label="Active Users" value={active.length} small={`${all.length - active.length} switched off`} corner="☺" tone="green" />
        <Kpi label="Admins" value={count("admin")} small={ROLE_HELP.admin} corner="!" tone="red" />
        <Kpi label="Editors" value={count("editor")} small={ROLE_HELP.editor} corner="✓" tone="amber" />
        <Kpi label="Viewers" value={count("viewer")} small={ROLE_HELP.viewer} corner="L" />
      </div>

      {form && (
        <Card title="Add a user" sub="They sign in with this e-mail address and password; they can change the password afterwards (profile menu)">
          <div className="us-form">
            <label className="formlabel">Name<input className="input" autoFocus value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="e.g. Priya Sharma" /></label>
            <label className="formlabel">E-mail address<input className="input" type="email" autoComplete="off" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} placeholder="name@company.com" /></label>
            <label className="formlabel">Role
              <Select className="select" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
                {data.roles.map((r) => <option key={r} value={r}>{r}</option>)}
              </Select>
              <small className="us-help">{ROLE_HELP[form.role]}</small>
            </label>
            <label className="formlabel">Team <span className="us-opt">(optional)</span>
              <Select className="select" value={String(form.team_id)} onChange={(e) => setForm({ ...form, team_id: e.target.value })}>
                <option value="">No team</option>
                {data.teams.map((t) => <option key={t.id} value={String(t.id)}>{t.name}</option>)}
              </Select>
            </label>
            <div className="formlabel us-span">First password
              <PasswordInput value={form.password} min={min} onChange={(v) => setForm({ ...form, password: v })} />
              <small className="us-help">A strong password is filled in: copy it and give it to the person privately.</small>
            </div>
          </div>
          {tried && problem && <div className="us-err">{problem}</div>}
          <div className="us-actions">
            <button className="btn ghost" onClick={() => { setForm(null); setTried(false); }}>Cancel</button>
            <button className="btn primary" disabled={busy} onClick={add}>{busy ? "Adding…" : "Add user"}</button>
          </div>
        </Card>
      )}

      <Card title="People" sub={`${users.length} of ${all.length}`}
        right={<input className="input us-search" placeholder="Search name, e-mail, role…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search users" />}>
        <div className="tablewrap"><table>
          <thead><tr><th>Name</th><th>Role</th><th>Team</th><th>Status</th><th>Last sign-in</th><th>Password</th><th></th></tr></thead>
          <tbody>{users.map((u) => {
            const self = u.id === data.me;
            return (
              <tr key={u.id} className={u.is_active ? "" : "us-off"}>
                <td><strong>{u.name}</strong>{self && <span className="us-you">you</span>}<br /><small className="us-mail">{u.email}</small></td>
                <td>
                  <Select className="select" value={u.role} disabled={self || !u.is_active} title={self ? "You cannot change your own role" : ROLE_HELP[u.role]}
                    onChange={(e) => act(() => portal.updateUser(u.id, { role: e.target.value }), `${u.name} is now ${e.target.value}`)}>
                    {data.roles.map((r) => <option key={r} value={r}>{r}</option>)}
                  </Select>
                </td>
                <td>
                  <Select className="select" value={String(u.team_id || "")} disabled={!u.is_active}
                    onChange={(e) => act(() => portal.updateUser(u.id, { team_id: e.target.value || null }), "Team changed")}>
                    <option value="">No team</option>
                    {data.teams.map((t) => <option key={t.id} value={String(t.id)}>{t.name}</option>)}
                  </Select>
                </td>
                <td><span className={`us-status ${u.is_active ? "on" : "off"}`}>{u.is_active ? "Active" : "Switched off"}</span></td>
                <td title={u.last_login_at ? fmtTime(u.last_login_at) : ""}>{u.last_login_at ? ago(u.last_login_at) : "never"}</td>
                <td>
                  {pwFor?.id === u.id ? (
                    <div className="us-pwrow">
                      <PasswordInput value={pwFor.value} min={min} autoFocus onChange={(v) => setPwFor({ id: u.id, value: v })} />
                      <button className="btn primary" disabled={busy || pwFor.value.length < min}
                        onClick={() => act(() => portal.setUserPassword(u.id, pwFor.value), `New password set for ${u.name} (signed out everywhere)`).then((ok) => ok && setPwFor(null))}>Save</button>
                      <button className="btn ghost" onClick={() => setPwFor(null)}>Cancel</button>
                    </div>
                  ) : u.is_active ? (
                    <button className="btn ghost" onClick={() => setPwFor({ id: u.id, value: makePassword() })}>{u.has_password ? "Set new password" : "Set password"}</button>
                  ) : "—"}
                </td>
                <td className="us-row-acts">
                  {self ? null : confirmOff === u.id ? (
                    <span className="us-confirm">Switch off {u.name}?
                      <button className="btn danger" onClick={() => act(() => portal.updateUser(u.id, { is_active: false }), `${u.name} can no longer sign in`).then(() => setConfirmOff(null))}>Switch off</button>
                      <button className="btn ghost" onClick={() => setConfirmOff(null)}>Cancel</button></span>
                  ) : u.is_active ? (
                    <button className="btn ghost" onClick={() => setConfirmOff(u.id)}>Switch off</button>
                  ) : (
                    <button className="btn ghost" onClick={() => act(() => portal.updateUser(u.id, { is_active: true }), `${u.name} can sign in again`)}>Switch on</button>
                  )}
                </td>
              </tr>
            );
          })}
          {!users.length && <tr><td colSpan={7} className="empty">No user matches.</td></tr>}
          </tbody>
        </table></div>
        <p className="us-note">Switching someone off signs them out everywhere and stops them signing in; their history stays. Setting a new password also signs them out.</p>
      </Card>
    </section>
  );
}
