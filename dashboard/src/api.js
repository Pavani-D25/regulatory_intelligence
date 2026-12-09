// Thin client for the RegTrack read API (regtrack/api/app.py).
// /api = the API through the dev / preview server's proxy (vite.config.js): same origin as the page, so the
// sign-in cookie (HttpOnly, set by POST /auth/login) goes with every request, downloads included.
export const API = (import.meta.env.VITE_API_URL || "/api").replace(/\/$/, "");

// 401 = not signed in (or the session ended): to the sign-in page, back here afterwards
function toLogin() {
  if (window.location.pathname !== "/login") {
    const next = encodeURIComponent(window.location.pathname + window.location.search);
    window.location.assign(`/login?next=${next}`);
  }
}

// The selected country, injected into every request below so a page author never has to pass it explicitly.
// PortalLayout is the only writer (setApiCountry), and persists it under the same key it reads on load.
let currentCountry = (() => {
  try { return localStorage.getItem("ri.country") || "IN"; } catch { return "IN"; }
})();

export function setApiCountry(cc) {
  currentCountry = cc;
}

// The selected publication year ("" = all years), injected the same way: every list view on every page shows that
// year's regulations (the API's ?year=). PortalLayout writes it (setApiYear) and persists it as "ri.year".
let currentYear = (() => {
  try { return localStorage.getItem("ri.year") || ""; } catch { return ""; }
})();

export function setApiYear(y) {
  currentYear = y || "";
}

// The selected powertrain variant ("" = all, "ev", "hybrid", "ice"): regulations specific to it (the API's ?variant=).
let currentVariant = (() => {
  try { return localStorage.getItem("ri.variant") || ""; } catch { return ""; }
})();

export function setApiVariant(v) {
  currentVariant = v || "";
}

function qs(params = {}) {
  const p = new URLSearchParams();
  Object.entries({ country: currentCountry, year: currentYear, variant: currentVariant, ...params }).forEach(([k, v]) => {
    if (Array.isArray(v)) v.forEach((x) => p.append(k, x)); // ?ids=A&ids=B
    else if (v !== undefined && v !== null && v !== "" && v !== false) p.set(k, v);
  });
  const s = p.toString();
  return s ? `?${s}` : "";
}

async function get(path, params) {
  const r = await fetch(`${API}${path}${qs(params)}`, { credentials: "include" });
  if (r.status === 401) toLogin();
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail || detail; } catch { /* not json */ }
    throw new Error(`${r.status}: ${detail}`);
  }
  return r.json();
}

const enc = (s) => encodeURIComponent(s);

export const api = {
  meta: () => get("/meta"),
  applicable: (p) => get("/vehicles/applicable", p),
  documents: (p) => get("/documents", p),
  document: (id) => get(`/documents/${enc(id)}`),
  families: (q) => get("/families", { q }),
  family: (key) => get(`/families/${enc(key)}/versions`),
  changes: (since) => get("/changes", { since, limit: 500 }),
  search: (p) => get("/search", p),
};

// asPdf: a Word / web-page original converted to PDF (the original itself is kept as stored)
export const fileUrl = (sha, download = false, asPdf = false) =>
  `${API}/files/${sha}${qs({ download: download || undefined, as: asPdf ? "pdf" : undefined })}`;
export const sharePackUrl = (p) => `${API}/share-pack${qs(p)}`;
// a page of the OCR Demo's PDF as an image (src: { sha } or { upload })
export const ocrPageUrl = (src, page) => `${API}/portal/ocr/page.png${qs({ ...src, page })}`;
export const docPath = (id) => `/doc/${enc(id)}`;
export const familyPath = (key) => `/versions/${enc(key)}`;

// ---- portal (approved design v2) -------------------------------------------------------------
// signal: an AbortController's, to stop waiting for a slow answer (Ask AI's Stop button)
async function send(method, path, body, signal) {
  const payload = { country: currentCountry, ...(body || {}) };
  const r = await fetch(`${API}${path}${qs()}`, {
    method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload), credentials: "include", signal,
  });
  if (r.status === 401) toLogin();
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail || detail; } catch { /* not json */ }
    throw new Error(`${r.status}: ${detail}`);
  }
  return r.json();
}

export const portal = {
  meta: () => get("/portal/meta"),
  summary: (p) => get("/portal/summary", p),
  regulations: (p) => get("/portal/regulations", p),
  detail: (id) => get(`/portal/regulations/${enc(id)}/detail`),
  regSummary: (id) => get(`/portal/regulations/${enc(id)}/summary`),
  regSummaries: (ids) => get("/portal/regulation-summaries", { ids }),
  // f = { year, variant }: the report builder's own filters, over the header's ("" = all)
  groupSummary: (kind, code, f = {}) => get(`/portal/${kind === "topic" ? "topics" : "categories"}/${enc(code)}/summary`, f),
  review: (id, body) => send("PUT", `/portal/regulations/${enc(id)}/review`, body),
  setKpi: (id, body) => send("POST", `/portal/regulations/${enc(id)}/kpi`, body),
  changes: (days, segment) => get("/portal/changes", { days, segment }),
  markReviewed: (ids) => send("POST", "/portal/changes/review", { ids }),
  compliance: (category, segment) => get("/portal/compliance", { category, segment }),
  saveCompliance: (key, body) => send("PUT", `/portal/compliance/${enc(key)}`, body),
  impact: (segment) => get("/portal/impact", { segment }),
  impactCell: (category, domain, segment) => get("/portal/impact/cell", { category, domain, segment }),
  // body: question, conversation_id, and optionally category / domain / regulation (focus), replace_last (regenerate)
  ask: (body, signal) => send("POST", "/portal/ask", body, signal),
  // p: { limit, q, details } (the Chat History page searches every question and answer)
  conversations: (p) => get("/portal/ask/conversations", p),
  questions: (p) => get("/portal/ask/questions", p),
  conversation: (id) => get(`/portal/ask/conversations/${id}`),
  updateConversation: (id, body) => send("PATCH", `/portal/ask/conversations/${id}`, body),
  deleteConversation: (id) => send("DELETE", `/portal/ask/conversations/${id}`),
  feedback: (messageId, value) => send("POST", `/portal/ask/messages/${messageId}/feedback`, { value }),
  clause: (chunkId) => get(`/portal/ask/clause/${chunkId}`),
  aiStatus: (recheck = false) => get("/portal/ask/status", { recheck: recheck || undefined }),
  // Tools > OCR Demo: a stored scanned PDF (sha) or an uploaded one (upload id), read page by page
  ocrEngines: () => get("/portal/ocr/engines"),
  ocrSamples: () => get("/portal/ocr/samples"),
  ocrInfo: (src) => get("/portal/ocr/info", src),
  ocrRun: (body) => send("POST", "/portal/ocr/run", body),
  ocrUpload: async (file) => {
    const r = await fetch(`${API}/portal/ocr/upload${qs()}`, {
      method: "POST", headers: { "Content-Type": "application/pdf" }, body: file, credentials: "include",
    });
    if (r.status === 401) toLogin();
    if (!r.ok) {
      let detail = r.statusText;
      try { detail = (await r.json()).detail || detail; } catch { /* not json */ }
      throw new Error(detail);
    }
    return r.json();
  },
  team: () => get("/portal/team"),
  addTeam: (name) => send("POST", "/portal/teams", { name }),
  users: () => get("/portal/users"),  // admins only
  addUser: (body) => send("POST", "/portal/users", body),
  setUserPassword: (id, password) => send("POST", `/portal/users/${id}/password`, { password }),
  updateUser: (id, body) => send("PATCH", `/portal/users/${id}`, body),
  watches: (canonical_id) => get("/portal/watches", { canonical_id }),
  addWatch: (body) => send("POST", "/portal/watches", body),
  deleteWatch: (id) => send("DELETE", `/portal/watches/${id}`),
  schedules: () => get("/portal/report-schedules"),
  addSchedule: (body) => send("POST", "/portal/report-schedules", body),
  toggleSchedule: (id, is_active) => send("PATCH", `/portal/report-schedules/${id}`, { is_active }),
  deleteSchedule: (id) => send("DELETE", `/portal/report-schedules/${id}`),
  askContext: () => get("/portal/ask/context"),
  reports: (segment) => get("/portal/reports", { segment }),
  alerts: () => get("/portal/alerts"),
  addAlert: (body) => send("POST", "/portal/alerts", body),
  toggleAlert: (id, enabled) => send("PATCH", `/portal/alerts/${id}`, { enabled }),
  deleteAlert: (id) => send("DELETE", `/portal/alerts/${id}`),
  admin: () => get("/portal/admin"),
  saveSettings: (body) => send("PUT", "/portal/settings", body),
  sync: (source) => send("POST", "/portal/admin/sync", { source }),
  setSchedule: (body) => send("PUT", "/portal/admin/schedule", body),
  requirements: (segment) => get("/portal/requirements", { segment }),
};
// summary PDFs: inline = shown in the Reports preview, otherwise downloaded; f = { year, variant } as groupSummary
export const groupSummaryPdfUrl = (kind, code, f = {}, inline = false, fmt = "pdf") =>
  `${API}/portal/${kind === "topic" ? "topics" : "categories"}/${enc(code)}/summary${qs({ ...f, fmt, inline })}`;
// fmt: "pdf" or "docx" (the same report as a Word file)
export const regSummariesPdfUrl = (ids, inline = false, fmt = "pdf") => `${API}/portal/regulation-summaries${qs({ ids, fmt, inline })}`;
export const regSummaryPdfUrl = (id, inline = false, fmt = "pdf") => `${API}/portal/regulations/${enc(id)}/summary${qs({ fmt, inline })}`;
export const reportUrl = (kind, fmt = "html", segment = "") => `${API}/portal/reports/${kind}${qs({ fmt, segment })}`;

// ---- sign-in (regtrack/auth.py) ------------------------------------------------------------
async function authCall(path, body) {
  const r = await fetch(`${API}${path}`, {
    method: body ? "POST" : "GET", credentials: "include",
    headers: body ? { "Content-Type": "application/json" } : undefined, body: body ? JSON.stringify(body) : undefined,
  });
  let data = {};
  try { data = await r.json(); } catch { /* not json */ }
  if (!r.ok) throw Object.assign(new Error(data.detail || r.statusText), { status: r.status });
  return data;
}

export const auth = {
  login: (email, password) => authCall("/auth/login", { email, password }),
  logout: () => authCall("/auth/logout", {}),
  me: () => authCall("/auth/me"),
  changePassword: (current, next) => authCall("/auth/password", { current, new: next }),
};
