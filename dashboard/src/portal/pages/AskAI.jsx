import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { portal } from "../../api";
import { usePortal } from "../PortalLayout";
import useLoad from "../../useLoad";
import { ago, Card, Loading } from "../ui";
import Icon from "../Icon";
import AnswerText, { SourceCards } from "../AnswerText";

const welcome = (name) => ({ role: "ai", text: `Ask about ${name} vehicle regulations. Answers cite the regulation and clause they come from.` });

export default function AskAI() {
  const [sp] = useSearchParams();
  const { openReg, meta, version, country, countryName } = usePortal();
  const { data: ctx } = useLoad(() => portal.askContext(), [version]);
  const [histTick, setHistTick] = useState(0);
  const { data: hist } = useLoad(() => portal.conversations(), [histTick, version]);
  const cats = (meta?.categories || []).map((c) => c.code).join(", ");
  const [msgs, setMsgs] = useState([welcome(countryName)]);
  const [conv, setConv] = useState(null);  // the conversation follow-up questions belong to
  // a conversation from the previous country would mix clause search results from both
  useEffect(() => { setConv(null); setMsgs([welcome(countryName)]); }, [country, countryName]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef(null);
  const asked = useRef(false);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth", block: "nearest" }); }, [msgs]);

  const ask = async (question) => {
    const text = (question ?? q).trim();
    if (!text || busy) return;
    setQ(""); setBusy(true);
    setMsgs((m) => [...m, { role: "user", text }]);
    try {
      const r = await portal.ask(text, conv);
      setConv(r.conversation_id);
      setHistTick((t) => t + 1);
      setMsgs((m) => [...m, { role: "ai", text: r.answer, sources: r.sources, note: r.note, mode: r.mode }]);
    } catch (e) {
      setMsgs((m) => [...m, { role: "ai", text: `Could not answer: ${e.message}` }]);
    } finally { setBusy(false); }
  };
  const open = async (id) => {
    const c = await portal.conversation(id);
    setConv(id);
    setMsgs([welcome(countryName), ...c.messages.filter((m) => m.role !== "system").map((m) => (m.role === "user" ? { role: "user", text: m.content }
      : { role: "ai", text: m.content, sources: m.citations.filter((x) => x.canonical_id).map((x) => ({ canonical_id: x.canonical_id, clause: x.clause_no })) }))]);
  };
  const fresh = () => { setConv(null); setMsgs([welcome(countryName)]); };
  useEffect(() => {
    const pre = sp.get("q");
    if (pre && !asked.current) { asked.current = true; ask(pre); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <section className="view">
      <div className="pagehead">
        <div><h1>Ask Regulatory AI</h1><p>Questions answered from the clause-level text of the regulations, with citations.</p></div>
        <div className="actions"><button className="btn secondary" disabled={!conv || busy} onClick={fresh}>New conversation</button></div>
      </div>
      <div className="aiLayout">
        <Card className="chat" title="Regulatory Assistant" sub={`Answers only from indexed ${countryName} regulations`}>
          <div className="messages">
            {msgs.length === 1 && !busy && (
              <div className="ai-empty">
                <div className="ai-orb"><Icon name="ai" size={30} /></div>
                <h3>Ask anything about {countryName} vehicle regulations</h3>
                <p>Answers come from the clause-level text of the regulations, with the regulation and clause cited.
                  Click a cited regulation to open it.</p>
                <div className="ai-starters">
                  {(ctx?.suggestions || []).slice(0, 4).map((s) => (
                    <button key={s} type="button" onClick={() => ask(s)}><Icon name="ai" size={14} />{s}</button>))}
                </div>
              </div>
            )}
            {msgs.map((m, i) => (msgs.length === 1 && i === 0 && !busy) ? null : (
              <div key={i} className={`chatrow ${m.role}`}>
                <span className={`avatar ${m.role}`} aria-hidden="true">{m.role === "ai" ? <Icon name="ai" size={16} /> : "You"}</span>
                <div className={`msg ${m.role}`}>
                  <div className="role">{m.role === "ai" ? (m.mode === "search" ? "REGULATORY SEARCH" : "REGULATORY AI") : "YOU"}</div>
                  {m.role === "ai" ? <AnswerText text={m.text} sources={m.sources} onOpen={openReg} /> : m.text}
                  {m.sources?.length > 0 && (
                    <>
                      <div className="srchead">Sources</div>
                      <SourceCards sources={m.sources} onOpen={openReg} />
                    </>
                  )}
                  {m.note && <div className="aitag" style={{ marginTop: 8 }}>✦ {m.note}</div>}
                </div>
              </div>
            ))}
            {busy && <div className="chatrow ai"><span className="avatar ai" aria-hidden="true"><Icon name="ai" size={16} /></span>
              <div className="msg ai"><div className="role">REGULATORY AI</div>
                <span className="ai-typing" aria-label="Searching"><i /><i /><i /></span> Searching the regulations and writing an answer…</div></div>}
            <div ref={end} />
          </div>
          <div className="composer">
            <textarea value={q} placeholder="e.g. Which lighting rules changed for M1?" onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(); } }} />
            <button className="btn primary" disabled={busy || !q.trim()} onClick={() => ask()}>Ask</button>
          </div>
        </Card>
        <div>
          <Card title="History" sub="Earlier conversations · click to continue one">
            {!hist ? <Loading /> : (
              <div className="stack">
                {hist.conversations.slice(0, 8).map((c) => (
                  <button key={c.id} className={`taskitem ${c.id === conv ? "active" : ""}`} style={{ cursor: "pointer", background: c.id === conv ? "var(--blueSoft)" : "var(--surface)", textAlign: "left" }}
                    onClick={() => open(c.id)}>
                    <div className="itemmain"><div><strong className="histq" style={{ fontSize: 12 }}>{c.first_question || "—"}</strong>
                      <small>{c.questions} question{c.questions === 1 ? "" : "s"} · {ago(c.last_at || c.started_at)}</small></div></div>
                  </button>
                ))}
                {!hist.conversations.length && <p className="note">No questions asked yet.</p>}
              </div>
            )}
          </Card>
          <Card title="Suggested Questions" sub="Built from the most-regulated topics and latest high-impact items">
            {!ctx ? <Loading /> : <div className="suggest">{ctx.suggestions.map((s) => <button key={s} onClick={() => ask(s)}>{s}</button>)}</div>}
          </Card>
          <Card title="Knowledge Sources" sub={ctx ? `${ctx.chunks.toLocaleString()} indexed clauses · categories ${cats}` : "What the assistant searches"}>
            <div className="stack">
              {ctx?.sources.map((s) => (
                <div key={s.code} className="sourceitem"><div className="itemmain">
                  <span className="dot" style={{ background: s.last_status === "ok" ? "#22c55e" : s.last_status === "partial" ? "#f59e0b" : "#cbd5e1" }} />
                  <div><strong style={{ fontSize: 12 }}>{s.name}</strong><small>{s.documents} in-scope documents · last run {s.last_run_at ? ago(s.last_run_at) : "never"}</small></div>
                </div></div>
              ))}
            </div>
            <p className="note" style={{ marginTop: 12 }}>Written answers come from the local Qwen model once LM Studio is connected. Until then the assistant returns the best-matching clauses with links.</p>
          </Card>
        </div>
      </div>
    </section>
  );
}
