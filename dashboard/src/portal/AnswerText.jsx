// An Ask AI answer as formatted text: paragraphs, bullet / numbered lists, **bold**, and the model's citations
// ([1], [1][5], [3-8]) as small numbered badges that open the cited regulation. Built as React elements (no HTML
// injection): the answer text is the model's, never trusted markup.

const CITE = /\[(\d{1,2}(?:\s*[-–,]\s*\d{1,2})*)\]/g;

function citeNumbers(spec) {
  const out = [];
  for (const part of spec.split(/\s*,\s*/)) {
    const [a, b] = part.split(/\s*[-–]\s*/).map(Number);
    for (let n = a; n <= (b || a) && n - a < 12; n += 1) out.push(n);
  }
  return out;
}

// one line: **bold**, `code` and citation badges (onCite: a badge shows its source; else it opens the regulation)
function inline(text, sources, onOpen, key, onCite) {
  const out = [];
  let i = 0;
  text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).forEach((seg, si) => {
    if (/^\*\*[^*]+\*\*$/.test(seg)) {
      out.push(<b key={`${key}b${si}`}>{seg.slice(2, -2)}</b>);
      return;
    }
    if (/^`[^`]+`$/.test(seg)) {
      out.push(<code key={`${key}k${si}`}>{seg.slice(1, -1)}</code>);
      return;
    }
    let last = 0;
    for (const m of seg.matchAll(CITE)) {
      if (m.index > last) out.push(seg.slice(last, m.index));
      for (const n of citeNumbers(m[1])) {
        const s = sources?.[n - 1];
        out.push(
          <button key={`${key}c${si}-${i++}`} type="button" className="cite" disabled={!s}
            title={s ? `${s.canonical_id}${s.clause ? ` · clause ${s.clause}` : ""}${s.title ? ` — ${s.title}` : ""}` : `source ${n}`}
            onClick={() => s && (onCite ? onCite(n - 1) : onOpen(s.canonical_id))}>{n}</button>,
        );
      }
      last = m.index + m[0].length;
    }
    if (last < seg.length) out.push(seg.slice(last));
  });
  return out;
}

export default function AnswerText({ text, sources, onOpen, onCite }) {
  const blocks = [];
  let list = null;
  const flush = () => { if (list) { blocks.push(list); list = null; } };
  String(text || "").split("\n").forEach((raw, li) => {
    const line = raw.trimEnd();
    const head = line.match(/^\s*#{1,4}\s+(.*)$/);
    if (head) { flush(); blocks.push({ head: head[1] }); return; }
    const bullet = line.match(/^\s*(?:[*•-]|\d{1,2}[.)])\s+(.*)$/);
    if (bullet) {
      const ordered = /^\s*\d/.test(line);
      if (!list || list.ordered !== ordered) { flush(); list = { ordered, items: [] }; }
      list.items.push(bullet[1]);
      return;
    }
    flush();
    if (line.trim()) blocks.push(line.trim());
    else blocks.push(null);  // blank line: paragraph break
  });
  flush();
  return (
    <div className="answer">
      {blocks.map((b, bi) => {
        if (b === null) return null;
        if (typeof b === "string") return <p key={bi}>{inline(b, sources, onOpen, bi, onCite)}</p>;
        if (b.head) return <h4 key={bi}>{inline(b.head, sources, onOpen, bi, onCite)}</h4>;
        const Tag = b.ordered ? "ol" : "ul";
        return <Tag key={bi}>{b.items.map((it, ii) => <li key={ii}>{inline(it, sources, onOpen, `${bi}-${ii}`, onCite)}</li>)}</Tag>;
      })}
    </div>
  );
}

// the sources of an answer, one card per regulation, with the citation numbers that point at it
// onPick(index): show that source (the chat's source panel); without it a card opens the regulation
export function SourceCards({ sources, onOpen, onPick }) {
  const byReg = new Map();
  (sources || []).forEach((s, i) => {
    const e = byReg.get(s.canonical_id) || { ...s, first: i, nums: [] };
    e.nums.push(i + 1);
    byReg.set(s.canonical_id, e);
  });
  return (
    <div className="srccards">
      {[...byReg.values()].slice(0, 8).map((s) => (
        <button key={s.canonical_id} type="button" className="srccard" title={onPick ? "Show the cited clause" : "Open this regulation"}
          onClick={() => (onPick ? onPick(s.first) : onOpen(s.canonical_id))}>
          <span className="srcnums">{s.nums.slice(0, 4).join(" · ")}</span>
          <span className="srcmain">
            <span className="srcid mono">{s.canonical_id}{s.clause ? <em> · cl. {s.clause}</em> : null}</span>
            {s.title && <span className="srctitle">{s.title}</span>}
          </span>
          <span className="srcgo" aria-hidden="true">›</span>
        </button>
      ))}
    </div>
  );
}
