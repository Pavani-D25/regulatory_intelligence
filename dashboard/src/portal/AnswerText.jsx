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

// one line: **bold** and citation badges
function inline(text, sources, onOpen, key) {
  const out = [];
  let i = 0;
  text.split(/(\*\*[^*]+\*\*)/g).forEach((seg, si) => {
    if (/^\*\*[^*]+\*\*$/.test(seg)) {
      out.push(<b key={`${key}b${si}`}>{seg.slice(2, -2)}</b>);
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
            onClick={() => s && onOpen(s.canonical_id)}>{n}</button>,
        );
      }
      last = m.index + m[0].length;
    }
    if (last < seg.length) out.push(seg.slice(last));
  });
  return out;
}

export default function AnswerText({ text, sources, onOpen }) {
  const blocks = [];
  let list = null;
  const flush = () => { if (list) { blocks.push(list); list = null; } };
  String(text || "").split("\n").forEach((raw, li) => {
    const line = raw.trimEnd();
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
        if (typeof b === "string") return <p key={bi}>{inline(b, sources, onOpen, bi)}</p>;
        const Tag = b.ordered ? "ol" : "ul";
        return <Tag key={bi}>{b.items.map((it, ii) => <li key={ii}>{inline(it, sources, onOpen, `${bi}-${ii}`)}</li>)}</Tag>;
      })}
    </div>
  );
}

// the sources of an answer, one card per regulation, with the citation numbers that point at it
export function SourceCards({ sources, onOpen }) {
  const byReg = new Map();
  (sources || []).forEach((s, i) => {
    const e = byReg.get(s.canonical_id) || { ...s, nums: [] };
    e.nums.push(i + 1);
    byReg.set(s.canonical_id, e);
  });
  return (
    <div className="srccards">
      {[...byReg.values()].slice(0, 8).map((s) => (
        <button key={s.canonical_id} type="button" className="srccard" onClick={() => onOpen(s.canonical_id)} title="Open this regulation">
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
