import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { portal } from "../../api";
import { usePortal } from "../PortalLayout";
import useLoad from "../../useLoad";
import Icon from "../Icon";
import AnswerText, { SourceCards } from "../AnswerText";

// Ask Regulatory AI, laid out like a chat app: conversations on the left, the conversation in a centred column,
// the message box fixed at the bottom. Answers come from the indexed regulation clauses (Qwen writes them when LM
// Studio is reachable; otherwise the best-matching clauses are listed), each citation opening its regulation.

// the history list, grouped by when a conversation was last used
function groupOf(t) {
  if (!t) return "Older";
  const days = (Date.now() - new Date(t).getTime()) / 864e5;
  const today = new Date(); today.setHours(0, 0, 0, 0);
  if (new Date(t) >= today) return "Today";
  if (days < 2) return "Yesterday";
  if (days < 7) return "Previous 7 days";
  if (days < 30) return "Previous 30 days";
  return "Older";
}
const GROUPS = ["Today", "Yesterday", "Previous 7 days", "Previous 30 days", "Older"];

function CopyButton({ text }) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); setDone(true); setTimeout(() => setDone(false), 1500); } catch { /* clipboard blocked */ }
  };
  return <button type="button" className="ca-act" onClick={copy} title="Copy the answer">{done ? "✓ Copied" : "Copy"}</button>;
}

export default function AskAI() {
  const [sp] = useSearchParams();
  const { openReg, version, country, countryName } = usePortal();
  const { data: ctx } = useLoad(() => portal.askContext(), [version]);
  const [histTick, setHistTick] = useState(0);
  const { data: hist } = useLoad(() => portal.conversations(), [histTick, version]);
  const [msgs, setMsgs] = useState([]);
  const [conv, setConv] = useState(null);  // the conversation follow-up questions belong to
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [find, setFind] = useState("");
  const [sideOpen, setSideOpen] = useState(false);  // the history panel on a phone
  const scroller = useRef(null);
  const box = useRef(null);
  const asked = useRef(false);
  // a conversation from the previous country would mix clause search results from both
  useEffect(() => { setConv(null); setMsgs([]); }, [country, countryName]);
  useEffect(() => { const el = scroller.current; if (el) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" }); }, [msgs, busy]);
  // the message box grows with its text, up to 8 lines
  useEffect(() => { const el = box.current; if (el) { el.style.height = "auto"; el.style.height = `${Math.min(el.scrollHeight, 200)}px`; } }, [q]);

  const ask = async (question) => {
    const text = (question ?? q).trim();
    if (!text || busy) return;
    setQ(""); setBusy(true); setSideOpen(false);
    setMsgs((m) => [...m, { role: "user", text }]);
    try {
      const r = await portal.ask(text, conv);
      setConv(r.conversation_id);
      setHistTick((t) => t + 1);
      setMsgs((m) => [...m, { role: "ai", text: r.answer, sources: r.sources, note: r.note, mode: r.mode }]);
    } catch (e) {
      setMsgs((m) => [...m, { role: "ai", text: `Could not answer: ${e.message}`, error: true }]);
    } finally { setBusy(false); box.current?.focus(); }
  };
  const open = async (id) => {
    const c = await portal.conversation(id);
    setConv(id); setSideOpen(false);
    setMsgs(c.messages.filter((m) => m.role !== "system").map((m) => (m.role === "user" ? { role: "user", text: m.content }
      : { role: "ai", text: m.content, sources: m.citations.filter((x) => x.canonical_id).map((x) => ({ canonical_id: x.canonical_id, clause: x.clause_no })) })));
  };
  const fresh = () => { setConv(null); setMsgs([]); setSideOpen(false); setTimeout(() => box.current?.focus(), 0); };
  useEffect(() => {
    const pre = sp.get("q");
    if (pre && !asked.current) { asked.current = true; ask(pre); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const groups = useMemo(() => {
    const needle = find.trim().toLowerCase();
    const list = (hist?.conversations || []).filter((c) => !needle || (c.first_question || "").toLowerCase().includes(needle));
    return GROUPS.map((g) => [g, list.filter((c) => groupOf(c.last_at || c.started_at) === g)]).filter(([, l]) => l.length);
  }, [hist, find]);
  const online = ctx?.ai_online;

  return (
    <section className="chatapp">
      <aside className={`ca-side${sideOpen ? " open" : ""}`} aria-label="Conversations">
        <button type="button" className="ca-new" onClick={fresh}><span aria-hidden="true">＋</span> New chat</button>
        <div className="ca-find"><span aria-hidden="true">⌕</span>
          <input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Search chats" aria-label="Search chats" /></div>
        <div className="ca-hist">
          {!hist ? <p className="ca-muted">Loading…</p> : !groups.length ? <p className="ca-muted">{find ? "No chat matches." : "No questions asked yet."}</p>
            : groups.map(([g, list]) => (
              <div key={g} className="ca-group">
                <div className="ca-glabel">{g}</div>
                {list.map((c) => (
                  <button key={c.id} type="button" className={`ca-item${c.id === conv ? " on" : ""}`} onClick={() => open(c.id)}
                    title={c.first_question || ""}>
                    <span className="ca-item-q">{c.first_question || "—"}</span>
                    {c.questions > 1 && <span className="ca-item-n">{c.questions}</span>}
                  </button>))}
              </div>))}
        </div>
        <div className="ca-know">
          <Icon name="book" size={14} />
          <span>{ctx ? `${ctx.chunks.toLocaleString()} indexed clauses · ${countryName}` : "Loading the knowledge base…"}</span>
        </div>
      </aside>
      {sideOpen && <div className="ca-scrim" onClick={() => setSideOpen(false)} />}

      <div className="ca-main">
        <header className="ca-head">
          <button type="button" className="ca-menu" onClick={() => setSideOpen(true)} aria-label="Show conversations">☰</button>
          <div className="ca-title">Ask Regulatory AI <span>· {countryName}</span></div>
          <span className={`ca-status ${online ? "on" : online === false ? "off" : ""}`}
            title={online ? "Written answers from the AI model, with citations" : "The AI model is not reachable: answers list the best-matching clauses"}>
            <i />{online ? `AI online${ctx?.model ? ` · ${ctx.model.split("/").pop()}` : ""}` : online === false ? "AI offline · showing matching clauses" : "Checking AI…"}
          </span>
          <button type="button" className="ca-newsm" onClick={fresh} disabled={!msgs.length} title="New chat">＋</button>
        </header>

        <div className="ca-scroll" ref={scroller}>
          <div className="ca-col">
            {!msgs.length && !busy && (
              <div className="ca-welcome">
                <div className="ca-orb"><Icon name="ai" size={28} /></div>
                <h2>How can I help with {countryName} vehicle regulations?</h2>
                <p>Ask about requirements, deadlines, vehicle categories or a specific regulation. Every answer cites the regulation
                  and clause it comes from — click a citation to open it.</p>
                <div className="ca-cards">
                  {(ctx?.suggestions || []).slice(0, 4).map((s) => (
                    <button key={s} type="button" className="ca-card" onClick={() => ask(s)}>
                      <Icon name="ai" size={15} /><span>{s}</span></button>))}
                </div>
              </div>
            )}
            {msgs.map((m, i) => (m.role === "user" ? (
              <div key={i} className="ca-msg user"><div className="ca-bubble">{m.text}</div></div>
            ) : (
              <div key={i} className={`ca-msg ai${m.error ? " err" : ""}`}>
                <span className="ca-av" aria-hidden="true"><Icon name="ai" size={15} /></span>
                <div className="ca-body">
                  <div className="ca-who">{m.mode === "search" ? "Regulatory search" : "Regulatory AI"}</div>
                  <AnswerText text={m.text} sources={m.sources} onOpen={openReg} />
                  {m.sources?.length > 0 && (<><div className="srchead">Sources</div><SourceCards sources={m.sources} onOpen={openReg} /></>)}
                  {m.note && <div className="ca-note">✦ {m.note}</div>}
                  {!m.error && <div className="ca-acts"><CopyButton text={m.text} /></div>}
                </div>
              </div>
            )))}
            {busy && (
              <div className="ca-msg ai">
                <span className="ca-av" aria-hidden="true"><Icon name="ai" size={15} /></span>
                <div className="ca-body"><div className="ca-who">Regulatory AI</div>
                  <div className="ca-thinking"><span className="ai-typing"><i /><i /><i /></span> Searching the regulations and writing an answer…</div></div>
              </div>
            )}
          </div>
        </div>

        <div className="ca-compose">
          <div className="ca-box">
            <textarea ref={box} rows={1} value={q} placeholder={`Ask about ${countryName} vehicle regulations…`} aria-label="Your question"
              onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(); } }} />
            <button type="button" className="ca-send" disabled={busy || !q.trim()} onClick={() => ask()} aria-label="Send">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 19V5M5 12l7-7 7 7" /></svg>
            </button>
          </div>
          <p className="ca-hint">Enter to send · Shift + Enter for a new line · Answers come only from the indexed regulations; check important decisions against the original document.</p>
        </div>
      </div>
    </section>
  );
}
