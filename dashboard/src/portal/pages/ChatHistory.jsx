import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { portal } from "../../api";
import { usePortal } from "../PortalLayout";
import useLoad from "../../useLoad";
import Icon from "../Icon";
import Select from "../Select";
import AnswerText, { SourceCards } from "../AnswerText";
import { ago, Card, ErrorBox, fmtTime, Kpi, Loading } from "../ui";

// Chat History: every Ask Regulatory AI conversation in one place. Search finds words in any question or answer;
// a chat can be read here (right), continued in Ask AI, renamed, pinned, exported or deleted (one or several).

const PERIODS = [["", "Any time"], ["1", "Today"], ["7", "Last 7 days"], ["30", "Last 30 days"], ["90", "Last 90 days"]];
const SHOWS = [["", "All chats"], ["pinned", "Pinned"], ["rated", "Rated answers"], ["good", "Rated good"], ["bad", "Rated bad"], ["multi", "With follow-up questions"]];
const SORTS = [["recent", "Most recent"], ["oldest", "Oldest"], ["questions", "Most questions"], ["name", "Name A–Z"]];

const titleOf = (c) => c.title || c.first_question || "Untitled chat";
const clip = (t, n) => { const s = String(t || "").replace(/\s+/g, " ").trim(); return s.length > n ? `${s.slice(0, n).replace(/\S*$/, "")}…` : s; };

function exportMarkdown(title, messages) {
  const lines = [`# ${title}`, "", `Exported ${new Date().toLocaleString()}`, ""];
  messages.filter((m) => m.role !== "system").forEach((m) => {
    if (m.role === "user") lines.push(`## Q: ${m.content}`, "");
    else {
      lines.push(m.content, "");
      const cites = (m.citations || []).filter((c) => c.canonical_id);
      if (cites.length) lines.push("Sources:", ...cites.map((c, i) => `[${i + 1}] ${c.canonical_id}${c.clause_no ? ` clause ${c.clause_no}` : ""}${c.title ? ` — ${c.title}` : ""}`), "");
    }
  });
  const url = URL.createObjectURL(new Blob([lines.join("\n")], { type: "text/markdown;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url; a.download = `${title.replace(/[^\w\- ]+/g, "").trim().slice(0, 60) || "chat"}.md`; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// the chat being read, on the right
function Transcript({ conv, onClose, onContinue, onOpenReg, onExport }) {
  const { data, error, loading } = useLoad(() => portal.conversation(conv.id), [conv.id]);
  const msgs = (data?.messages || []).filter((m) => m.role !== "system");
  return (
    <aside className="ch-read" aria-label="Chat transcript">
      <div className="ch-read-head">
        <div className="ch-read-title">
          <strong title={titleOf(conv)}>{titleOf(conv)}</strong>
          <span>{conv.questions} question{conv.questions === 1 ? "" : "s"} · started {fmtTime(conv.started_at)}</span>
        </div>
        <button type="button" className="btn" onClick={onContinue}><Icon name="ai" size={14} /> Continue chat</button>
        <button type="button" className="btn ghost" onClick={() => data && onExport(data.messages)} disabled={!data}>Export</button>
        <button type="button" className="ch-x" onClick={onClose} aria-label="Close">×</button>
      </div>
      <div className="ch-read-body">
        {loading && !data && <Loading />}
        <ErrorBox error={error} />
        {msgs.map((m) => (m.role === "user" ? (
          <div key={m.id} className="ch-q"><span className="ch-q-l">Q</span><div>{m.content}<time>{fmtTime(m.created_at)}</time></div></div>
        ) : (
          <div key={m.id} className="ch-a">
            <div className="ch-a-head">
              <span className="ca-av" aria-hidden="true"><Icon name="ai" size={13} /></span> Regulatory AI
              {m.feedback === 1 && <span className="ch-rate good">👍 Rated good</span>}
              {m.feedback === -1 && <span className="ch-rate bad">👎 Rated bad</span>}
            </div>
            <AnswerText text={m.content} onOpen={onOpenReg}
              sources={m.citations.filter((c) => c.canonical_id).map((c) => ({ canonical_id: c.canonical_id, clause: c.clause_no, title: c.title }))} />
            {m.citations.some((c) => c.canonical_id) && (
              <SourceCards onOpen={onOpenReg}
                sources={m.citations.filter((c) => c.canonical_id).map((c) => ({ canonical_id: c.canonical_id, clause: c.clause_no, title: c.title }))} />
            )}
          </div>
        )))}
      </div>
    </aside>
  );
}

export default function ChatHistory() {
  const nav = useNavigate();
  const { openReg, version, toast } = usePortal();
  const [q, setQ] = useState("");
  const [term, setTerm] = useState("");  // the search sent to the server (typing settles first)
  const [period, setPeriod] = useState("");
  const [show, setShow] = useState("");
  const [sort, setSort] = useState("recent");
  const [tick, setTick] = useState(0);
  const [reading, setReading] = useState(null);
  const [picked, setPicked] = useState(new Set());
  const [confirm, setConfirm] = useState(null);  // ids waiting for a delete confirmation
  const [renaming, setRenaming] = useState(null);
  const [view, setView] = useState("chats");  // chats | questions (the Questions Asked tile)
  useEffect(() => { const t = setTimeout(() => setTerm(q.trim()), 300); return () => clearTimeout(t); }, [q]);
  const { data, error, loading } = useLoad(() => portal.conversations({ limit: 1000, q: term, details: true }), [term, tick, version]);
  const all = useMemo(() => data?.conversations || [], [data]);
  // the tiles count every chat, whatever is searched
  const { data: full } = useLoad(() => (term ? portal.conversations({ limit: 1000, details: true }) : Promise.resolve(null)), [term, tick, version]);
  const every = useMemo(() => (term ? full?.conversations || all : all), [term, full, all]);
  // every question on its own (only loaded when that view is open)
  const { data: qdata } = useLoad(() => (view === "questions" ? portal.questions({ q: term }) : Promise.resolve(null)), [view, term, tick, version]);
  const qrows = useMemo(() => {
    const since = period ? Date.now() - Number(period) * 864e5 : 0;
    const today = new Date(); today.setHours(0, 0, 0, 0);
    const r = (qdata?.questions || []).filter((x) => {
      const t = new Date(x.created_at).getTime();
      if (period === "1" ? t < today.getTime() : since && t < since) return false;
      if (show === "pinned") return x.pinned;
      if (show === "rated") return x.feedback != null;
      if (show === "good") return x.feedback === 1;
      if (show === "bad") return x.feedback === -1;
      if (show === "multi") return x.questions > 1;
      return true;
    });
    const key = { recent: (x) => -new Date(x.created_at), oldest: (x) => +new Date(x.created_at),
      questions: (x) => -x.questions, name: (x) => x.question.toLowerCase() }[sort];
    return [...r].sort((a, b) => (key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0));
  }, [qdata, period, show, sort]);

  const rows = useMemo(() => {
    const since = period ? Date.now() - Number(period) * 864e5 : 0;
    const today = new Date(); today.setHours(0, 0, 0, 0);
    const r = all.filter((c) => {
      const t = new Date(c.last_at || c.started_at).getTime();
      if (period === "1" ? t < today.getTime() : since && t < since) return false;
      if (show === "pinned") return c.pinned;
      if (show === "rated") return c.good > 0 || c.bad > 0;
      if (show === "good") return c.good > 0;
      if (show === "bad") return c.bad > 0;
      if (show === "multi") return c.questions > 1;
      return true;
    });
    const key = { recent: (c) => -new Date(c.last_at || c.started_at), oldest: (c) => +new Date(c.last_at || c.started_at),
      questions: (c) => -c.questions, name: (c) => titleOf(c).toLowerCase() }[sort];
    return [...r].sort((a, b) => (b.pinned - a.pinned) || (key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0));
  }, [all, period, show, sort]);

  const stats = useMemo(() => {
    const week = Date.now() - 7 * 864e5;
    return {
      chats: every.length,
      questions: every.reduce((n, c) => n + (c.questions || 0), 0),
      week: every.filter((c) => new Date(c.last_at || c.started_at).getTime() >= week).length,
      good: every.reduce((n, c) => n + (c.good || 0), 0),
      bad: every.reduce((n, c) => n + (c.bad || 0), 0),
      regs: new Set(every.flatMap((c) => c.regulations || [])).size,
    };
  }, [every]);

  const refresh = () => setTick((t) => t + 1);
  const pin = async (c) => {
    try { await portal.updateConversation(c.id, { pinned: !c.pinned }); refresh(); } catch (e) { toast?.(`Not changed: ${e.message}`); }
  };
  const rename = async (id, title) => {
    setRenaming(null);
    try { await portal.updateConversation(id, { title }); refresh(); if (reading?.id === id) setReading((r) => ({ ...r, title })); } catch (e) { toast?.(`Not renamed: ${e.message}`); }
  };
  const remove = async (ids) => {
    setConfirm(null);
    let done = 0;
    for (const id of ids) { try { await portal.deleteConversation(id); done += 1; } catch { /* already gone */ } }
    setPicked(new Set()); if (reading && ids.includes(reading.id)) setReading(null);
    refresh(); toast?.(`${done} chat${done === 1 ? "" : "s"} deleted`);
  };
  const toggle = (id) => setPicked((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const allPicked = rows.length > 0 && rows.every((c) => picked.has(c.id));
  const exportOne = async (c, messages) => {
    try { exportMarkdown(titleOf(c), messages || (await portal.conversation(c.id)).messages); } catch (e) { toast?.(`Not exported: ${e.message}`); }
  };
  const filtered = q || period || show;

  if (loading && !data) return <Loading />;
  return (
    <section className="chathist">
      <div className="ch-top">
        <div>
          <h1>Chat History</h1>
          <p>Every question asked in Ask Regulatory AI, with its answers and sources. Search finds words in any question or answer.</p>
        </div>
        <button type="button" className="btn" onClick={() => nav("/ai")}><Icon name="ai" size={15} /> New chat</button>
      </div>

      <div className="kpis">
        <Kpi label="Chats" value={stats.chats} small={`${stats.week} active in the last 7 days`} corner="…"
          onClick={() => { setView("chats"); setShow(""); setPeriod(""); }} active={view === "chats" && !show && !period} hint="Show all chats" />
        {/* every question on its own row (a chat holds one or more questions) */}
        <Kpi label="Questions Asked" value={stats.questions} small={`In ${stats.chats} chat${stats.chats === 1 ? "" : "s"} · click to list each one`} corner="?" tone="green"
          onClick={() => setView(view === "questions" ? "chats" : "questions")} active={view === "questions"} hint="List every question asked" />
        <Kpi label="Rated Answers" value={stats.good + stats.bad} small={`👍 ${stats.good} good · 👎 ${stats.bad} bad`} corner="✓" tone="amber"
          onClick={() => setShow(show === "rated" ? "" : "rated")} active={show === "rated"} hint="Show the chats with a rated answer" />
        <Kpi label="Regulations Cited" value={stats.regs} small="Distinct regulations in the answers" corner="L" tone="red" />
      </div>

      <ErrorBox error={error} />
      <div className={`ch-wrap${reading ? " reading" : ""}`}>
        <Card title={view === "questions" ? "Questions" : "Conversations"} className="ch-list"
          sub={view === "questions"
            ? `${qrows.length} of ${stats.questions} question${stats.questions === 1 ? "" : "s"}${term ? ` containing “${term}”` : ""} · click one to read its chat`
            : `${rows.length} of ${every.length} chat${every.length === 1 ? "" : "s"}${term ? ` containing “${term}”` : ""}`}
          right={(
            <div className="ch-views" role="tablist" aria-label="List">
              <button type="button" role="tab" aria-selected={view === "chats"} className={view === "chats" ? "on" : ""} onClick={() => setView("chats")}>Chats</button>
              <button type="button" role="tab" aria-selected={view === "questions"} className={view === "questions" ? "on" : ""} onClick={() => setView("questions")}>Questions</button>
            </div>
          )}>
          <div className="ch-tools">
            <div className="ch-search">
              <span aria-hidden="true">⌕</span>
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search questions and answers…" aria-label="Search chats" />
              {q && <button type="button" onClick={() => setQ("")} aria-label="Clear the search">×</button>}
            </div>
            <Select value={period} onChange={(e) => setPeriod(e.target.value)} title="When">
              {PERIODS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </Select>
            <Select value={show} onChange={(e) => setShow(e.target.value)} title="Show">
              {SHOWS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </Select>
            <Select value={sort} onChange={(e) => setSort(e.target.value)} title="Sort">
              {SORTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </Select>
            {filtered && <button type="button" className="btn ghost" onClick={() => { setQ(""); setPeriod(""); setShow(""); }}>Clear</button>}
          </div>

          {view === "questions" && (
            !qdata ? <Loading /> : !qrows.length ? (
              <div className="ch-empty"><Icon name="ai" size={26} /><p>No question matches these filters.</p></div>
            ) : (
              <div className="ch-rows" role="list">
                {qrows.map((x) => {
                  const conv = every.find((c) => c.id === x.conversation_id) || {
                    id: x.conversation_id, title: x.title, first_question: x.first_question, questions: x.questions, started_at: x.started_at,
                  };
                  const chatName = x.title || x.first_question;
                  return (
                    <div key={x.id} role="listitem" className={`ch-row ch-qrow${reading?.id === x.conversation_id ? " on" : ""}`}>
                      <span className="ch-q-l" aria-hidden="true">Q</span>
                      <div className="ch-main" role="button" tabIndex={0} onClick={() => setReading(conv)}
                        onKeyDown={(e) => { if (e.key === "Enter") setReading(conv); }}>
                        <div className="ch-name"><strong title={x.question}>{x.question}</strong></div>
                        {x.answer && <div className="ch-snip">{clip(x.answer.replace(/\[\d[\d,\s–-]*\]/g, ""), 180)}</div>}
                        <div className="ch-meta">
                          <span title={fmtTime(x.created_at)}>{ago(x.created_at)}</span>
                          {x.questions > 1 && <span title={chatName}>In chat: {clip(chatName, 40)}</span>}
                          {x.cited > 0 && <span>{x.cited} regulation{x.cited === 1 ? "" : "s"} cited</span>}
                          {x.feedback === 1 && <span className="good">👍 Rated good</span>}
                          {x.feedback === -1 && <span className="bad">👎 Rated bad</span>}
                          {!x.answer && <span>No answer</span>}
                        </div>
                      </div>
                      <div className="ch-acts">
                        <button type="button" className="ca-ic" title="Continue this chat" aria-label="Continue this chat" onClick={() => nav(`/ai?c=${x.conversation_id}`)}><Icon name="ai" size={15} /></button>
                        <button type="button" className="ca-ic" title="Ask this again in a new chat" aria-label="Ask again" onClick={() => nav(`/ai?q=${encodeURIComponent(x.question)}`)}>↻</button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )
          )}

          {view === "chats" && picked.size > 0 && (
            <div className="ch-bulk">
              <b>{picked.size} selected</b>
              {confirm ? (
                <>
                  <span>Delete {confirm.length} chat{confirm.length === 1 ? "" : "s"} for good?</span>
                  <button type="button" className="btn danger" onClick={() => remove(confirm)}>Delete</button>
                  <button type="button" className="btn ghost" onClick={() => setConfirm(null)}>Cancel</button>
                </>
              ) : (
                <>
                  <button type="button" className="btn ghost" onClick={() => setConfirm([...picked])}>Delete selected</button>
                  <button type="button" className="btn ghost" onClick={() => setPicked(new Set())}>Unselect</button>
                </>
              )}
            </div>
          )}

          {view === "chats" && (!rows.length ? (
            <div className="ch-empty">
              <Icon name="ai" size={26} />
              <p>{all.length ? "No chat matches these filters." : "No questions asked yet."}</p>
              {all.length ? <button type="button" className="btn ghost" onClick={() => { setQ(""); setPeriod(""); setShow(""); }}>Show all chats</button>
                : <button type="button" className="btn" onClick={() => nav("/ai")}>Ask the first question</button>}
            </div>
          ) : (
            <div className="ch-rows" role="list">
              <label className="ch-selall">
                <input type="checkbox" checked={allPicked} onChange={() => setPicked(allPicked ? new Set() : new Set(rows.map((c) => c.id)))} /> Select all shown
              </label>
              {rows.map((c) => (
                <div key={c.id} role="listitem" className={`ch-row${reading?.id === c.id ? " on" : ""}${picked.has(c.id) ? " picked" : ""}`}>
                  <input type="checkbox" checked={picked.has(c.id)} onChange={() => toggle(c.id)} aria-label={`Select ${titleOf(c)}`} />
                  <div className="ch-main" onClick={() => renaming?.id !== c.id && setReading(c)} role="button" tabIndex={0}
                    onKeyDown={(e) => { if (e.key === "Enter" && renaming?.id !== c.id) setReading(c); }}>
                    <div className="ch-name">
                      {c.pinned && <span className="ch-pin" title="Pinned">📌</span>}
                      {renaming?.id === c.id ? (
                        <input className="ch-rename" autoFocus value={renaming.title} aria-label="Chat name" onClick={(e) => e.stopPropagation()}
                          onChange={(e) => setRenaming({ id: c.id, title: e.target.value })}
                          onKeyDown={(e) => { e.stopPropagation(); if (e.key === "Enter") rename(c.id, renaming.title); if (e.key === "Escape") setRenaming(null); }}
                          onBlur={() => rename(c.id, renaming.title)} />
                      ) : <strong>{titleOf(c)}</strong>}
                    </div>
                    {c.title && c.first_question && <div className="ch-first">Q: {clip(c.first_question, 120)}</div>}
                    {c.last_answer && <div className="ch-snip">{clip(c.last_answer.replace(/\[\d[\d,\s–-]*\]/g, ""), 180)}</div>}
                    <div className="ch-meta">
                      <span>{c.questions} question{c.questions === 1 ? "" : "s"}</span>
                      <span title={fmtTime(c.last_at || c.started_at)}>{ago(c.last_at || c.started_at)}</span>
                      {c.good > 0 && <span className="good">👍 {c.good}</span>}
                      {c.bad > 0 && <span className="bad">👎 {c.bad}</span>}
                      {(c.regulations || []).slice(0, 3).map((r) => <span key={r} className="ch-reg mono">{r}</span>)}
                      {(c.regulations || []).length > 3 && <span>+{c.regulations.length - 3} more</span>}
                    </div>
                  </div>
                  <div className="ch-acts">
                    <button type="button" className="ca-ic" title="Continue this chat" aria-label="Continue this chat" onClick={() => nav(`/ai?c=${c.id}`)}><Icon name="ai" size={15} /></button>
                    <button type="button" className="ca-ic" title={c.pinned ? "Unpin" : "Pin to top"} aria-label={c.pinned ? "Unpin" : "Pin"} onClick={() => pin(c)}>📌</button>
                    <button type="button" className="ca-ic" title="Rename" aria-label="Rename" onClick={() => setRenaming({ id: c.id, title: c.title || c.first_question || "" })}>✎</button>
                    <button type="button" className="ca-ic" title="Export (Markdown)" aria-label="Export" onClick={() => exportOne(c)}>⤓</button>
                    <button type="button" className="ca-ic danger" title="Delete" aria-label="Delete" onClick={() => { setPicked(new Set([c.id])); setConfirm([c.id]); }}>🗑</button>
                  </div>
                </div>
              ))}
            </div>
          ))}
        </Card>

        {reading && (
          <Transcript conv={reading} onClose={() => setReading(null)} onContinue={() => nav(`/ai?c=${reading.id}`)} onOpenReg={openReg}
            onExport={(messages) => exportOne(reading, messages)} />
        )}
      </div>
    </section>
  );
}
