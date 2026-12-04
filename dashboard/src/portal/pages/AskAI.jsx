import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { portal } from "../../api";
import { usePortal } from "../PortalLayout";
import useLoad from "../../useLoad";
import Icon from "../Icon";
import AnswerText, { SourceCards } from "../AnswerText";

// Ask Regulatory AI, laid out like a chat app:
//   left   conversations (pinned first, then by day; search, rename, pin, delete)
//   middle the conversation: answers appear word by word, with citations, sources, follow-up questions, copy,
//          regenerate and thumbs up / down; a question can be edited and asked again
//   right  the source panel: a cited clause in full, the question's words highlighted
//   bottom the message box: focus (vehicle category, topic, one regulation), voice input, Stop
// Answers come from the indexed regulation clauses (Qwen writes them when LM Studio is reachable; otherwise the
// best-matching clauses are listed). A follow-up ("and from when?") is searched with the question before it.

// small line icons for the chat's own buttons
const PATHS = {
  copy: "M9 9h10v10H9zM5 15V5h10",
  redo: "M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7",
  up: "M7 11v9H4v-9zM7 11l4-8a2 2 0 0 1 3 2l-1 4h6a2 2 0 0 1 2 2.3l-1.4 7A2 2 0 0 1 17.6 20H7",
  down: "M17 13V4h3v9zM17 13l-4 8a2 2 0 0 1-3-2l1-4H5a2 2 0 0 1-2-2.3l1.4-7A2 2 0 0 1 6.4 4H17",
  edit: "M4 20h4L19 9l-4-4L4 16zM13.5 6.5l4 4",
  mic: "M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3",
  stop: "M7 7h10v10H7z",
  send: "M12 19V5M5 12l7-7 7 7",
  download: "M12 4v11M7 10l5 5 5-5M5 20h14",
  pin: "M9 4h6l-1 5 4 4H6l4-4zM12 13v7",
  trash: "M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13",
  more: "M5 12h.01M12 12h.01M19 12h.01",
  close: "M6 6l12 12M18 6L6 18",
  panel: "M4 5h16v14H4zM14 5v14",
  down2: "M12 5v14M6 13l6 6 6-6",
  open: "M14 4h6v6M20 4l-9 9M18 14v6H4V6h6",
  filter: "M4 5h16l-6 8v6l-4-2v-4z",
  menu: "M4 7h16M4 12h16M4 17h16",
  plus: "M12 5v14M5 12h14",
};
function I({ name, size = 16, fill = false }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill={fill ? "currentColor" : "none"} stroke="currentColor"
      strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={PATHS[name]} /></svg>
  );
}

// the history list, grouped by when a conversation was last used
function groupOf(t) {
  if (!t) return "Older";
  const d = new Date(t);
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const days = (today - d) / 864e5;
  if (d >= today) return "Today";
  if (days < 1) return "Yesterday";
  if (days < 7) return "Previous 7 days";
  if (days < 30) return "Previous 30 days";
  return "Older";
}
const GROUPS = ["Pinned", "Today", "Yesterday", "Previous 7 days", "Previous 30 days", "Older"];
const STOP = new Set("what which when where does from with that this have about apply under rules rule there their the and for are".split(" "));
const termsOf = (q) => [...new Set((q || "").toLowerCase().match(/[\p{L}\p{N}-]{3,}/gu) || [])].filter((w) => !STOP.has(w));
const escapeRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const reduceMotion = () => typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

// text with the question's words marked
function Marked({ text, terms }) {
  if (!terms.length || !text) return text || null;
  const re = new RegExp(`(${terms.map(escapeRe).join("|")})`, "gi");
  return text.split(re).map((part, i) => (i % 2 ? <mark key={i}>{part}</mark> : part));
}

// an answer that has just arrived is revealed word by word (about a second and a half, whatever its length)
function useReveal(text, active) {
  const [n, setN] = useState(active ? 0 : text.length);
  useEffect(() => {
    if (!active || reduceMotion()) { setN(text.length); return undefined; }
    const step = Math.max(3, Math.ceil(text.length / 90));
    const t = setInterval(() => setN((x) => { if (x + step >= text.length) { clearInterval(t); return text.length; } return x + step; }), 16);
    return () => clearInterval(t);
  }, [text, active]);
  // cut at a word boundary, and never inside a [n] citation
  let cut = text.slice(0, n);
  if (n < text.length) cut = cut.replace(/\S*$/, "").replace(/\[[^\]]*$/, "");
  return [cut, n >= text.length];
}

// what happens while the AI model (LM Studio) is not reachable: questions are still answered, from the clauses
function OfflineInfo({ chunks, countryName, checking, checkedAt, onCheck, compact = false }) {
  return (
    <div className={`ca-offline${compact ? " compact" : ""}`} role="note">
      <div className="ca-off-head">
        <span className="ca-off-dot" aria-hidden="true" />
        <div>
          <strong>The AI writer is offline — you can still ask</strong>
          <span>Here is how your questions are answered until it is back.</span>
        </div>
      </div>
      <ol className="ca-off-steps">
        <li><b>Your question is still searched</b> across {chunks ? chunks.toLocaleString() : "all the"} indexed clauses of the {countryName} regulations,
          by meaning and by keyword.</li>
        <li><b>You get the best-matching clauses</b>, quoted word for word, each with its regulation, clause number and a link to read it in full —
          instead of a written summary.</li>
        <li><b>Nothing else changes</b>: sources, follow-up questions, focus filters, history and export all work.</li>
        <li><b>When the AI is back</b>, new questions get written answers automatically, and <b>Get a written answer</b> rewrites earlier ones
          from the same sources. This page checks every minute.</li>
      </ol>
      <div className="ca-off-foot">
        <button type="button" className="btn ghost" onClick={onCheck} disabled={checking}>{checking ? "Checking…" : "Check again now"}</button>
        {checkedAt && <span>Last checked {new Date(checkedAt).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>}
      </div>
    </div>
  );
}

function Copy({ text, label = "Copy" }) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); setDone(true); setTimeout(() => setDone(false), 1500); } catch { /* clipboard blocked */ }
  };
  return (
    <button type="button" className="ca-ic" onClick={copy} title={done ? "Copied" : label} aria-label={label}>
      {done ? <span className="ca-ok">✓</span> : <I name="copy" />}
    </button>
  );
}

function AiMessage({ m, last, busy, online, onCite, onOpen, onRegenerate, onFeedback, onAsk }) {
  const [shown, done] = useReveal(m.text, !!m.fresh);
  const n = m.sources?.length || 0;
  return (
    <div className={`ca-msg ai${m.error ? " err" : ""}`}>
      <span className="ca-av" aria-hidden="true"><Icon name="ai" size={15} /></span>
      <div className="ca-body">
        <div className="ca-who">
          Regulatory AI
          {m.mode && !m.error && <span className={`ca-mode ${m.mode}`}>{m.mode === "qwen" ? "AI answer" : "Clause search"}</span>}
          {m.stopped && <span className="ca-mode stopped">Stopped</span>}
        </div>
        <AnswerText text={shown} sources={m.sources} onOpen={onOpen} onCite={(i) => onCite(m, i)} />
        {!done && <span className="ca-caret" aria-hidden="true" />}
        {done && (
          <>
            {n > 0 && (
              <>
                <div className="srchead">Sources <span className="ca-srcn">{n} clause{n === 1 ? "" : "s"} · click to read</span></div>
                <SourceCards sources={m.sources} onOpen={onOpen} onPick={(i) => onCite(m, i)} />
              </>
            )}
            {m.note && (
              <div className={`ca-how ${m.reason || ""}`}>
                <div className="ca-how-t">{m.reason === "no_match" ? "No matching clause" : "How this answer was made"}</div>
                <p>{m.note}</p>
                {online && (m.reason === "offline" || m.reason === "failed") && (
                  last
                    ? <button type="button" className="btn" onClick={onRegenerate} disabled={busy}><Icon name="ai" size={14} /> The AI is back — get a written answer</button>
                    : <span className="ca-how-hint">The AI is back: ask this again for a written answer.</span>
                )}
              </div>
            )}
            {!m.error && !m.stopped && (
              <div className="ca-acts">
                <Copy text={m.text} label="Copy the answer" />
                {last && <button type="button" className="ca-ic" onClick={onRegenerate} disabled={busy} title="Regenerate" aria-label="Regenerate"><I name="redo" /></button>}
                {m.id && (
                  <>
                    <button type="button" className={`ca-ic${m.feedback === 1 ? " on" : ""}`} onClick={() => onFeedback(m, m.feedback === 1 ? 0 : 1)}
                      title="Good answer" aria-label="Good answer" aria-pressed={m.feedback === 1}><I name="up" fill={m.feedback === 1} /></button>
                    <button type="button" className={`ca-ic${m.feedback === -1 ? " on bad" : ""}`} onClick={() => onFeedback(m, m.feedback === -1 ? 0 : -1)}
                      title="Bad answer" aria-label="Bad answer" aria-pressed={m.feedback === -1}><I name="down" fill={m.feedback === -1} /></button>
                  </>
                )}
                {m.seconds != null && <span className="ca-meta">{m.seconds < 1 ? "<1" : m.seconds} s</span>}
              </div>
            )}
            {last && !busy && m.follow_ups?.length > 0 && (
              <div className="ca-follow" aria-label="Follow-up questions">
                {m.follow_ups.map((f) => (
                  <button key={f} type="button" className="ca-fchip" onClick={() => onAsk(f)}><span aria-hidden="true">↳</span> {f}</button>
                ))}
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}

function UserMessage({ m, editable, onEdit }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(m.text);
  if (editing) {
    return (
      <div className="ca-msg user">
        <div className="ca-edit">
          <textarea value={text} autoFocus rows={Math.min(6, text.split("\n").length + 1)} onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); if (text.trim()) { setEditing(false); onEdit(text); } }
              if (e.key === "Escape") { setEditing(false); setText(m.text); }
            }} aria-label="Edit your question" />
          <div className="ca-edit-acts">
            <button type="button" className="btn ghost" onClick={() => { setEditing(false); setText(m.text); }}>Cancel</button>
            <button type="button" className="btn" disabled={!text.trim()} onClick={() => { setEditing(false); onEdit(text); }}>Send</button>
          </div>
        </div>
      </div>
    );
  }
  return (
    <div className="ca-msg user">
      <div className="ca-uwrap">
        <div className="ca-bubble">{m.text}</div>
        <div className="ca-uacts">
          <Copy text={m.text} label="Copy the question" />
          {editable && <button type="button" className="ca-ic" onClick={() => setEditing(true)} title="Edit and ask again" aria-label="Edit"><I name="edit" /></button>}
        </div>
      </div>
    </div>
  );
}

// the right-hand panel: one cited clause in full
function SourcePanel({ src, onClose, onPick, onOpen, onFocus, terms }) {
  const { msg, index } = src;
  const s = msg.sources[index];
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    let live = true;
    setData(null); setErr("");
    if (!s?.chunk_id) { setErr("The clause text is not available for this source."); return undefined; }
    portal.clause(s.chunk_id).then((d) => live && setData(d)).catch((e) => live && setErr(e.message));
    return () => { live = false; };
  }, [s?.chunk_id]);
  if (!s) return null;
  return (
    <aside className="ca-panel" aria-label="Source">
      <div className="ca-phead">
        <div className="ca-ptabs" role="tablist">
          {msg.sources.map((x, i) => (
            <button key={i} type="button" role="tab" aria-selected={i === index} className={i === index ? "on" : ""}
              onClick={() => onPick(i)} title={`${x.canonical_id}${x.clause ? ` · clause ${x.clause}` : ""}`}>{i + 1}</button>
          ))}
        </div>
        <button type="button" className="ca-ic" onClick={onClose} aria-label="Close the source panel" title="Close (Esc)"><I name="close" /></button>
      </div>
      <div className="ca-pbody">
        <div className="ca-pid mono">{s.canonical_id}</div>
        {(data?.title || s.title) && <div className="ca-ptitle">{data?.title || s.title}</div>}
        <div className="ca-pmeta">
          {(data?.clause_no || s.clause) && <span>Clause {data?.clause_no || s.clause}</span>}
          {data?.page_from && <span>Page{data.page_to && data.page_to !== data.page_from ? `s ${data.page_from}–${data.page_to}` : ` ${data.page_from}`}</span>}
          {data?.published_date && <span>Published {data.published_date}</span>}
          {data?.effective_date && <span>In force {data.effective_date}</span>}
        </div>
        <div className="ca-pacts">
          <button type="button" className="btn" onClick={() => onOpen(s.canonical_id)}><I name="open" size={14} /> Open regulation</button>
          <button type="button" className="btn ghost" onClick={() => onFocus(s.canonical_id)} title="Ask the next questions about this regulation only">
            <I name="filter" size={14} /> Ask about this</button>
          {data?.content && <Copy text={data.content} label="Copy the clause" />}
        </div>
        {err && <p className="ca-muted">{err}</p>}
        {!data && !err && <div className="ca-pload"><span className="ai-typing"><i /><i /><i /></span> Loading the clause…</div>}
        {data && (
          <div className="ca-clause">
            {data.heading && <div className="ca-chead">{data.heading}</div>}
            {data.prev && <p className="ca-ctx">…{data.prev}</p>}
            <div className="ca-ctext"><Marked text={data.content} terms={terms} /></div>
            {data.next && <p className="ca-ctx">{data.next}…</p>}
          </div>
        )}
      </div>
    </aside>
  );
}

export default function AskAI() {
  const [sp, setSp] = useSearchParams();
  const navTo = useNavigate();
  const { openReg, version, country, countryName, toast } = usePortal();
  const { data: ctx } = useLoad(() => portal.askContext(), [version]);
  const [histTick, setHistTick] = useState(0);
  const { data: hist } = useLoad(() => portal.conversations(), [histTick, version]);
  const [msgs, setMsgs] = useState([]);
  const [conv, setConv] = useState(null);  // the conversation follow-up questions belong to
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [find, setFind] = useState("");
  const [sideOpen, setSideOpen] = useState(false);  // the history panel on a small screen
  const [focus, setFocus] = useState({ category: "", domain: "", regulation: sp.get("reg") || "" });
  const [src, setSrc] = useState(null);  // the source panel: { msg, index }
  const [menu, setMenu] = useState(null);  // a history item's menu: its id
  const [renaming, setRenaming] = useState(null);  // { id, title }
  const [confirmDel, setConfirmDel] = useState(null);
  const [listening, setListening] = useState(false);
  const [atBottom, setAtBottom] = useState(true);
  const [ai, setAi] = useState(null);  // the latest status check (else the context's)
  const [checking, setChecking] = useState(false);
  const [statusOpen, setStatusOpen] = useState(false);
  const online = ai ? ai.ai_online : ctx?.ai_online;
  const model = ai ? ai.model : ctx?.model;
  const scroller = useRef(null);
  const box = useRef(null);
  const abort = useRef(null);
  const recog = useRef(null);
  const asked = useRef(false);
  const Speech = typeof window !== "undefined" && (window.SpeechRecognition || window.webkitSpeechRecognition);

  // a conversation from the previous country would mix clause search results from both
  useEffect(() => { setConv(null); setMsgs([]); setSrc(null); setFocus((f) => ({ ...f, category: "", domain: "", regulation: "" })); }, [country]);
  const toBottom = useCallback((smooth = true) => {
    const el = scroller.current; if (el) el.scrollTo({ top: el.scrollHeight, behavior: smooth ? "smooth" : "auto" });
  }, []);
  useEffect(() => { toBottom(); }, [msgs.length, busy, toBottom]);
  useEffect(() => {
    const el = scroller.current; if (!el) return undefined;
    const on = () => setAtBottom(el.scrollHeight - el.scrollTop - el.clientHeight < 160);
    el.addEventListener("scroll", on, { passive: true }); return () => el.removeEventListener("scroll", on);
  }, []);
  // the message box grows with its text, up to 8 lines
  useEffect(() => { const el = box.current; if (el) { el.style.height = "auto"; el.style.height = `${Math.min(el.scrollHeight, 200)}px`; } }, [q]);

  const ask = async (question, { replaceLast = false } = {}) => {
    const text = (question ?? q).trim();
    if (!text || busy) return;
    setQ(""); setBusy(true); setSideOpen(false);
    setMsgs((m) => {
      let base = m;
      if (replaceLast) { const lastUser = m.map((x) => x.role).lastIndexOf("user"); base = lastUser >= 0 ? m.slice(0, lastUser) : m; }
      return [...base, { role: "user", text }];
    });
    const ctl = new AbortController(); abort.current = ctl;
    try {
      const r = await portal.ask({
        question: text, conversation_id: conv, replace_last: replaceLast || undefined,
        category: focus.category || undefined, domain: focus.domain || undefined, regulation: focus.regulation || undefined,
      }, ctl.signal);
      setConv(r.conversation_id);
      setHistTick((t) => t + 1);
      setMsgs((m) => [...m, {
        role: "ai", text: r.answer, sources: r.sources, note: r.note, reason: r.reason, mode: r.mode, id: r.message_id,
        follow_ups: r.follow_ups, seconds: r.seconds, fresh: true, question: text,
      }]);
    } catch (e) {
      const stopped = e.name === "AbortError";
      setMsgs((m) => [...m, stopped
        ? { role: "ai", text: "Stopped before the answer arrived.", stopped: true, question: text }
        : { role: "ai", text: `Could not answer: ${e.message}`, error: true, question: text }]);
    } finally { abort.current = null; setBusy(false); box.current?.focus(); }
  };
  const stop = () => abort.current?.abort();
  const lastUserText = [...msgs].reverse().find((m) => m.role === "user")?.text;
  const regenerate = () => lastUserText && ask(lastUserText, { replaceLast: true });

  const open = async (id) => {
    if (busy) return;
    try {
      const c = await portal.conversation(id);
      setConv(id); setSideOpen(false); setSrc(null); setMenu(null);
      let question = "";
      setMsgs(c.messages.filter((m) => m.role !== "system").map((m) => {
        if (m.role === "user") { question = m.content; return { role: "user", text: m.content }; }
        return {
          role: "ai", text: m.content, id: m.id, feedback: m.feedback, question,
          sources: m.citations.filter((x) => x.canonical_id).map((x) => ({ chunk_id: x.chunk_id, canonical_id: x.canonical_id, clause: x.clause_no, title: x.title })),
        };
      }));
      setTimeout(() => toBottom(false), 30);
    } catch (e) { toast?.(`Could not open the chat: ${e.message}`); }
  };
  const fresh = () => { if (busy) stop(); setConv(null); setMsgs([]); setSrc(null); setSideOpen(false); setTimeout(() => box.current?.focus(), 0); };

  const feedback = async (m, value) => {
    setMsgs((all) => all.map((x) => (x === m ? { ...x, feedback: value || null } : x)));
    try { await portal.feedback(m.id, value); if (value) toast?.(value === 1 ? "Thanks — marked as a good answer" : "Thanks — marked as a bad answer"); } catch (e) { toast?.(`Feedback not saved: ${e.message}`); }
  };
  const rename = async (id, title) => {
    setRenaming(null);
    try { await portal.updateConversation(id, { title }); setHistTick((t) => t + 1); } catch (e) { toast?.(`Not renamed: ${e.message}`); }
  };
  const pin = async (c) => {
    setMenu(null);
    try { await portal.updateConversation(c.id, { pinned: !c.pinned }); setHistTick((t) => t + 1); } catch (e) { toast?.(`Not changed: ${e.message}`); }
  };
  const remove = async (id) => {
    setConfirmDel(null); setMenu(null);
    try {
      await portal.deleteConversation(id);
      if (id === conv) fresh();
      setHistTick((t) => t + 1); toast?.("Chat deleted");
    } catch (e) { toast?.(`Not deleted: ${e.message}`); }
  };

  const listen = () => {
    if (!Speech) return;
    if (listening) { recog.current?.stop(); return; }
    const r = new Speech();
    r.lang = country === "TH" ? "th-TH" : country === "MY" ? "ms-MY" : "en-IN";
    r.interimResults = true; r.continuous = false;
    const start = q ? `${q.trimEnd()} ` : "";
    r.onresult = (e) => setQ(start + [...e.results].map((x) => x[0].transcript).join(""));
    r.onend = () => { setListening(false); box.current?.focus(); };
    r.onerror = () => setListening(false);
    recog.current = r; setListening(true); r.start();
  };

  const recheck = async (manual = true) => {
    if (manual) setChecking(true);
    try {
      const st = await portal.aiStatus(true);
      if (st.ai_online && online === false) toast?.("The AI is back — new questions get written answers");
      else if (manual && !st.ai_online) toast?.("Still offline — answers keep coming from clause search");
      setAi(st);
    } catch { /* the API itself is unreachable: keep the last state */ } finally { if (manual) setChecking(false); }
  };
  // while the AI is offline, look again every minute (written answers come back without a reload)
  useEffect(() => {
    if (online !== false) return undefined;
    const t = setInterval(() => recheck(false), 60000);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [online]);
  const checkedAt = ai?.checked_at;

  const exportChat = () => {
    const title = currentTitle || "Ask Regulatory AI";
    const lines = [`# ${title}`, "", `${countryName} · exported ${new Date().toLocaleString()}`, ""];
    msgs.forEach((m) => {
      if (m.role === "user") lines.push(`## Q: ${m.text}`, "");
      else {
        lines.push(m.text, "");
        if (m.sources?.length) lines.push("Sources:", ...m.sources.map((s, i) => `[${i + 1}] ${s.canonical_id}${s.clause ? ` clause ${s.clause}` : ""}${s.title ? ` — ${s.title}` : ""}`), "");
      }
    });
    const url = URL.createObjectURL(new Blob([lines.join("\n")], { type: "text/markdown;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url; a.download = `${title.replace(/[^\w\- ]+/g, "").trim().slice(0, 60) || "chat"}.md`; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  useEffect(() => {
    const pre = sp.get("q"), cid = Number(sp.get("c"));
    if (cid && !asked.current) { asked.current = true; open(cid); }
    else if (pre && !asked.current) { asked.current = true; ask(pre); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  // Esc stops an answer, then closes the source panel; Ctrl + Shift + O starts a new chat
  useEffect(() => {
    const on = (e) => {
      if (e.key === "Escape") { if (abort.current) stop(); else if (statusOpen) setStatusOpen(false); else if (src) setSrc(null); else setMenu(null); }
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && (e.key === "o" || e.key === "O")) { e.preventDefault(); fresh(); }
    };
    window.addEventListener("keydown", on); return () => window.removeEventListener("keydown", on);
  });
  useEffect(() => {
    if (!statusOpen) return undefined;
    const close = (e) => { if (!e.target.closest?.(".ca-statwrap, .ca-offstrip")) setStatusOpen(false); };
    document.addEventListener("mousedown", close); return () => document.removeEventListener("mousedown", close);
  }, [statusOpen]);
  useEffect(() => {
    if (menu == null) return undefined;
    const close = (e) => { if (!e.target.closest?.(".ca-imenu, .ca-more")) { setMenu(null); setConfirmDel(null); } };
    document.addEventListener("mousedown", close); return () => document.removeEventListener("mousedown", close);
  }, [menu]);

  const convs = hist?.conversations || [];
  const groups = useMemo(() => {
    const needle = find.trim().toLowerCase();
    const list = convs.filter((c) => !needle || `${c.title || ""} ${c.first_question || ""}`.toLowerCase().includes(needle));
    return GROUPS.map((g) => [g, list.filter((c) => (c.pinned ? g === "Pinned" : groupOf(c.last_at || c.started_at) === g))]).filter(([, l]) => l.length);
  }, [convs, find]);
  const current = convs.find((c) => c.id === conv);
  const currentTitle = current?.title || current?.first_question || msgs.find((m) => m.role === "user")?.text || "";
  const lastAi = msgs.map((m) => m.role).lastIndexOf("ai");
  const lastUser = msgs.map((m) => m.role).lastIndexOf("user");
  const catLabel = (c) => ctx?.categories?.find((x) => x.code === c)?.label || c;
  const domLabel = (d) => ctx?.domains?.find((x) => x.code === d)?.label || d;
  const panelTerms = termsOf(src?.msg?.question);
  const setRegFocus = (id) => {
    setFocus((f) => ({ ...f, regulation: id }));
    if (sp.get("reg") && !id) { const n = new URLSearchParams(sp); n.delete("reg"); setSp(n, { replace: true }); }
    if (id) { setSrc(null); setTimeout(() => box.current?.focus(), 0); toast?.(`The next questions are about ${id} only`); }
  };

  return (
    <section className={`chatapp${src ? " with-panel" : ""}`}>
      <aside className={`ca-side${sideOpen ? " open" : ""}`} aria-label="Conversations">
        <button type="button" className="ca-new" onClick={fresh} title="New chat (Ctrl + Shift + O)"><I name="plus" /> New chat</button>
        <div className="ca-find"><span aria-hidden="true">⌕</span>
          <input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Search chats" aria-label="Search chats" />
          {find && <button type="button" className="ca-x" onClick={() => setFind("")} aria-label="Clear">×</button>}
        </div>
        <div className="ca-hist">
          {!hist ? <p className="ca-muted">Loading…</p> : !groups.length ? <p className="ca-muted">{find ? "No chat matches." : "No questions asked yet."}</p>
            : groups.map(([g, list]) => (
              <div key={g} className="ca-group">
                <div className="ca-glabel">{g === "Pinned" && <I name="pin" size={11} />} {g}</div>
                {list.map((c) => (
                  <div key={c.id} className={`ca-item${c.id === conv ? " on" : ""}${menu === c.id ? " menu" : ""}`}>
                    {renaming?.id === c.id ? (
                      <input className="ca-rename" autoFocus value={renaming.title} aria-label="Chat name"
                        onChange={(e) => setRenaming({ id: c.id, title: e.target.value })}
                        onKeyDown={(e) => { if (e.key === "Enter") rename(c.id, renaming.title); if (e.key === "Escape") setRenaming(null); }}
                        onBlur={() => rename(c.id, renaming.title)} />
                    ) : (
                      <button type="button" className="ca-item-q" onClick={() => open(c.id)} title={c.title || c.first_question || ""}>
                        {c.title || c.first_question || "—"}
                      </button>
                    )}
                    {c.questions > 1 && renaming?.id !== c.id && <span className="ca-item-n" title={`${c.questions} questions`}>{c.questions}</span>}
                    <button type="button" className="ca-more" aria-label="Chat options" aria-expanded={menu === c.id}
                      onClick={() => { setMenu(menu === c.id ? null : c.id); setConfirmDel(null); }}><I name="more" /></button>
                    {menu === c.id && (
                      <div className="ca-imenu" role="menu">
                        {confirmDel === c.id ? (
                          <>
                            <div className="ca-imenu-q">Delete this chat?</div>
                            <button type="button" role="menuitem" className="danger" onClick={() => remove(c.id)}>Delete</button>
                            <button type="button" role="menuitem" onClick={() => setConfirmDel(null)}>Cancel</button>
                          </>
                        ) : (
                          <>
                            <button type="button" role="menuitem" onClick={() => { setMenu(null); setRenaming({ id: c.id, title: c.title || c.first_question || "" }); }}><I name="edit" size={14} /> Rename</button>
                            <button type="button" role="menuitem" onClick={() => pin(c)}><I name="pin" size={14} /> {c.pinned ? "Unpin" : "Pin to top"}</button>
                            <button type="button" role="menuitem" className="danger" onClick={() => setConfirmDel(c.id)}><I name="trash" size={14} /> Delete</button>
                          </>
                        )}
                      </div>
                    )}
                  </div>))}
              </div>))}
        </div>
        <button type="button" className="ca-allchats" onClick={() => navTo("/chat-history")}><Icon name="clock" size={14} /> All chats &amp; search</button>
        <div className="ca-know">
          <Icon name="book" size={14} />
          <span>{ctx ? `${ctx.chunks.toLocaleString()} indexed clauses · ${countryName}` : "Loading the knowledge base…"}</span>
        </div>
      </aside>
      {sideOpen && <div className="ca-scrim" onClick={() => setSideOpen(false)} />}

      <div className="ca-main">
        <header className="ca-head">
          <button type="button" className="ca-menu" onClick={() => setSideOpen(true)} aria-label="Show conversations"><I name="menu" /></button>
          <div className="ca-title" title={currentTitle}>{currentTitle || "Ask Regulatory AI"} {!currentTitle && <span>· {countryName}</span>}</div>
          <div className="ca-statwrap">
            <button type="button" className={`ca-status ${online ? "on" : online === false ? "off" : ""}`} onClick={() => setStatusOpen((o) => !o)}
              aria-expanded={statusOpen} title="How answers are made">
              <i />{online ? `AI online${model ? ` · ${model.split("/").pop()}` : ""}` : online === false ? "AI offline · clause search" : "Checking AI…"}
              <span className="ca-q" aria-hidden="true">?</span>
            </button>
            {statusOpen && (
              <div className="ca-statpop" role="dialog" aria-label="How answers are made">
                {online === false ? (
                  <OfflineInfo chunks={ctx?.chunks} countryName={countryName} checking={checking} checkedAt={checkedAt} onCheck={() => recheck()} compact />
                ) : (
                  <div className="ca-online">
                    <strong>The AI writer is online</strong>
                    <p>Each question is searched across the indexed clauses; the AI model{model ? ` (${model.split("/").pop()})` : ""} reads the best
                      8 and writes the answer from them only, citing each one as [n]. If it is ever unreachable, answers fall back to the matching
                      clauses themselves, and this badge turns amber.</p>
                    <button type="button" className="btn ghost" onClick={() => recheck()} disabled={checking}>{checking ? "Checking…" : "Check again now"}</button>
                  </div>
                )}
              </div>
            )}
          </div>
          <button type="button" className="ca-ic" onClick={exportChat} disabled={!msgs.length} title="Export the chat (Markdown)" aria-label="Export the chat"><I name="download" /></button>
          <button type="button" className="ca-ic ca-newsm" onClick={fresh} disabled={!msgs.length} title="New chat" aria-label="New chat"><I name="plus" /></button>
        </header>

        <div className="ca-scroll" ref={scroller}>
          <div className="ca-col">
            {!msgs.length && !busy && (
              <div className="ca-welcome">
                <div className="ca-orb"><Icon name="ai" size={28} /></div>
                <h2>How can I help with {countryName} vehicle regulations?</h2>
                <p>Ask about requirements, deadlines, vehicle categories or a specific regulation. Every answer cites the clause
                  it comes from — click a citation to read it.</p>
                {online === false && (
                  <OfflineInfo chunks={ctx?.chunks} countryName={countryName} checking={checking} checkedAt={checkedAt} onCheck={() => recheck()} />
                )}
                <div className="ca-cards">
                  {(ctx?.suggestions || []).slice(0, 4).map((s) => (
                    <button key={s} type="button" className="ca-card" onClick={() => ask(s)}>
                      <Icon name="ai" size={15} /><span>{s}</span></button>))}
                </div>
                <div className="ca-tips">
                  <span><kbd>Enter</kbd> send</span><span><kbd>Shift</kbd>+<kbd>Enter</kbd> new line</span>
                  <span><kbd>Esc</kbd> stop</span><span><kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>O</kbd> new chat</span>
                </div>
              </div>
            )}
            {online === false && msgs.length > 0 && (
              <div className="ca-offstrip" role="status">
                <span className="ca-off-dot" aria-hidden="true" />
                <span><b>AI writer offline.</b> Answers are the best-matching clauses, quoted with their sources — not written summaries.</span>
                <button type="button" onClick={() => setStatusOpen(true)}>How it works</button>
                <button type="button" onClick={() => recheck()} disabled={checking}>{checking ? "Checking…" : "Check again"}</button>
              </div>
            )}
            {msgs.map((m, i) => (m.role === "user"
              ? <UserMessage key={`u${i}-${m.text}`} m={m} editable={i === lastUser && !busy} onEdit={(t) => ask(t, { replaceLast: true })} />
              : <AiMessage key={`a${i}-${m.id || ""}`} m={m} last={i === lastAi} busy={busy} online={online} onOpen={openReg}
                  onCite={(msg, index) => setSrc({ msg, index })} onRegenerate={regenerate} onFeedback={feedback} onAsk={(t) => ask(t)} />))}
            {busy && (
              <div className="ca-msg ai">
                <span className="ca-av pulse" aria-hidden="true"><Icon name="ai" size={15} /></span>
                <div className="ca-body"><div className="ca-who">Regulatory AI</div>
                  <div className="ca-thinking">
                    <span className="ai-typing"><i /><i /><i /></span>
                    {online ? "Searching the regulations and writing an answer…" : "Searching the regulations…"}
                  </div>
                  <div className="ca-skel"><span /><span /><span /></div>
                </div>
              </div>
            )}
          </div>
        </div>
        <div className="ca-compose">
          {!atBottom && msgs.length > 0 && (
            <button type="button" className="ca-jump" onClick={() => toBottom()} aria-label="Jump to the latest message"><I name="down2" /></button>
          )}
          <div className="ca-box">
            <div className="ca-focus" aria-label="Focus">
              <span className="ca-flabel"><I name="filter" size={13} /> Focus</span>
              <label className={`ca-fsel${focus.category ? " on" : ""}`}>
                <select value={focus.category} onChange={(e) => setFocus((f) => ({ ...f, category: e.target.value }))} aria-label="Vehicle category">
                  <option value="">All vehicles</option>
                  {(ctx?.categories || []).map((c) => <option key={c.code} value={c.code}>{c.label}</option>)}
                </select>
              </label>
              <label className={`ca-fsel${focus.domain ? " on" : ""}`}>
                <select value={focus.domain} onChange={(e) => setFocus((f) => ({ ...f, domain: e.target.value }))} aria-label="Topic">
                  <option value="">All topics</option>
                  {(ctx?.domains || []).map((d) => <option key={d.code} value={d.code}>{d.label}</option>)}
                </select>
              </label>
              {focus.regulation && (
                <span className="ca-fchip-reg mono" title="Questions are answered from this regulation only">
                  {focus.regulation}<button type="button" onClick={() => setRegFocus("")} aria-label="Remove the regulation focus">×</button>
                </span>
              )}
              {(focus.category || focus.domain || focus.regulation) && (
                <button type="button" className="ca-fclear" onClick={() => { setFocus({ category: "", domain: "", regulation: "" }); setRegFocus(""); }}>Clear</button>
              )}
            </div>
            <div className="ca-inrow">
              <textarea ref={box} rows={1} value={q} aria-label="Your question"
                placeholder={focus.regulation ? `Ask about ${focus.regulation}…`
                  : focus.category || focus.domain ? `Ask about ${[focus.category && catLabel(focus.category), focus.domain && domLabel(focus.domain)].filter(Boolean).join(" · ")}…`
                    : `Ask about ${countryName} vehicle regulations…`}
                onChange={(e) => setQ(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(); } }} />
              {Speech && (
                <button type="button" className={`ca-ic ca-mic${listening ? " live" : ""}`} onClick={listen}
                  title={listening ? "Stop listening" : "Ask by voice"} aria-label={listening ? "Stop listening" : "Ask by voice"} aria-pressed={listening}><I name="mic" /></button>
              )}
              {busy ? (
                <button type="button" className="ca-send stop" onClick={stop} aria-label="Stop" title="Stop (Esc)"><I name="stop" size={14} fill /></button>
              ) : (
                <button type="button" className="ca-send" disabled={!q.trim()} onClick={() => ask()} aria-label="Send"><I name="send" size={18} /></button>
              )}
            </div>
          </div>
          <p className="ca-hint">{online === false
            ? "AI writer offline: you will get the best-matching clauses with their sources · written answers resume automatically"
            : "Answers come only from the indexed regulations · check important decisions against the original document"}</p>
        </div>
      </div>

      {src && (
        <>
          <div className="ca-pscrim" onClick={() => setSrc(null)} />
          <SourcePanel src={src} terms={panelTerms} onClose={() => setSrc(null)} onPick={(index) => setSrc((x) => ({ ...x, index }))}
            onOpen={openReg} onFocus={setRegFocus} />
        </>
      )}
    </section>
  );
}
