import { useEffect, useMemo, useRef, useState } from "react";
import { ocrPageUrl, portal } from "../../api";
import { usePortal } from "../PortalLayout";
import useLoad from "../../useLoad";
import Select from "../Select";
import Icon from "../Icon";
import { Card, ErrorBox, Loading } from "../ui";

// Tools › OCR Demo: how RegTrack reads a scanned page, live. Pick a stored scanned regulation (or upload a PDF),
// pick a page and an engine, and see the page image next to the text the engine reads from it, with the time taken
// and RegTrack's confidence score; the text RegTrack stored for that page is shown for comparison.

const ENGINE_HELP = {
  pdf_text: "No OCR: copies the words already stored in the file. Instant and exact",
  tesseract: "RegTrack's OCR engine: open source, runs on any server; English, Thai, Malay",
  qwen_vision: "The AI model looks at the page image: for pages Tesseract cannot read; slowest",
  windows_ocr: "Built into Windows only; not used by RegTrack unless switched on (for comparison)",
};
const STEPS = [
  ["1", "Scanned page", "A photo of paper inside the PDF: the computer sees pixels, not words"],
  ["2", "Page image", "The page is rendered as a 200 dpi image"],
  ["3", "OCR engine", "Windows OCR, Tesseract or Qwen vision turns the image into text"],
  ["4", "Searchable text", "Stored with the regulation, split into clauses, used by search and Ask AI"],
];

function confidenceLabel(c) {
  if (c >= 0.8) return ["Good", "good"];
  if (c >= 0.5) return ["Fair", "fair"];
  return ["Low", "low"];
}

function Result({ r, title }) {
  const [label, tone] = confidenceLabel(r.confidence);
  const [copied, setCopied] = useState(false);
  const copy = async () => { try { await navigator.clipboard.writeText(r.text); setCopied(true); setTimeout(() => setCopied(false), 1400); } catch { /* blocked */ } };
  return (
    <div className="od-result">
      {title && <div className="od-rtitle">{title}</div>}
      <div className="od-stats">
        <span><b>{r.seconds}</b> s</span>
        <span><b>{r.chars.toLocaleString()}</b> characters</span>
        <span><b>{r.words.toLocaleString()}</b> words</span>
        {r.engine === "pdf_text" ? (
          <span className="od-conf good" title="Copied from the file itself: nothing is guessed">Exact <b>(no OCR)</b></span>
        ) : (
          <span className={`od-conf ${tone}`} title="RegTrack's check of how readable the OCR text is (real words, script, numbers)">
            Confidence <b>{Math.round(r.confidence * 100)}%</b> · {label}</span>
        )}
        <button type="button" className="od-copy" onClick={copy} disabled={!r.text}>{copied ? "✓ Copied" : "Copy"}</button>
      </div>
      <pre className="od-text">{r.text || "No text found on this page (blank, a logo or a signature only)."}</pre>
    </div>
  );
}

export default function OcrDemo() {
  const { version, countryName, toast } = usePortal();
  const { data: samples, error } = useLoad(() => portal.ocrSamples(), [version]);
  const { data: eng } = useLoad(() => portal.ocrEngines(), [version]);
  const [src, setSrc] = useState(null);            // { sha } or { upload }
  const [uploadName, setUploadName] = useState("");
  const [info, setInfo] = useState(null);
  const [page, setPage] = useState(1);
  const [engine, setEngine] = useState("");
  const [lang, setLang] = useState("en");
  const [results, setResults] = useState({});      // "page|engine|lang" -> result
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [tab, setTab] = useState("");
  const [imgLoading, setImgLoading] = useState(true);
  const fileRef = useRef(null);

  const available = useMemo(() => (eng?.engines || []).filter((e) => e.available), [eng]);
  // the first sample once loaded; the country's language
  useEffect(() => {
    if (samples && !src && samples.samples.length) setSrc({ sha: samples.samples[0].sha });
    if (samples?.language) setLang(samples.language);
  }, [samples]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (!engine && available.length) setEngine(available[0].id); }, [available, engine]);
  useEffect(() => {
    if (!info || !available.length) return;
    const hasText = (info.text_chars?.[page - 1] ?? 0) >= 100;
    const firstOcr = available.find((e) => e.id !== "pdf_text" && e.languages.includes(lang)) || available.find((e) => e.id !== "pdf_text");
    setEngine(hasText ? "pdf_text" : (firstOcr || available[0]).id);
  }, [info, page, available.length]); // eslint-disable-line react-hooks/exhaustive-deps
  // a new document: its pages; open on the first real scanned page
  useEffect(() => {
    if (!src) return;
    let live = true;
    setInfo(null); setResults({}); setErr(""); setTab("");
    portal.ocrInfo(src).then((d) => {
      if (!live) return;
      setInfo(d);
      setPage(d.scanned[0] || 1);  // a text PDF has no scanned page: page 1
      if (d.language) setLang(d.language);
    }).catch((e) => live && setErr(e.message));
    return () => { live = false; };
  }, [src]);
  useEffect(() => { setImgLoading(true); setTab(""); }, [src, page]);

  const key = (e) => `${page}|${e}|${lang}`;
  const read = async (e = engine) => {
    setBusy(e); setErr("");
    try {
      const r = await portal.ocrRun({ ...src, page, engine: e, language: lang });
      setResults((x) => ({ ...x, [`${page}|${e}|${lang}`]: r }));
      setTab(e);
      return r;
    } catch (ex) { setErr(ex.message); return null; } finally { setBusy(""); }
  };
  const readAll = async () => { for (const e of available.filter((x) => x.languages.includes(lang))) await read(e.id); setTab("compare"); };
  const onUpload = async (f) => {
    if (!f) return;
    setBusy("upload"); setErr("");
    try {
      const r = await portal.ocrUpload(f);
      setUploadName(f.name); setSrc({ upload: r.upload });
      toast?.(`${f.name}: ${r.pages} page${r.pages === 1 ? "" : "s"} uploaded for the demo`);
    } catch (ex) { setErr(`Upload failed: ${ex.message}`); } finally { setBusy(""); if (fileRef.current) fileRef.current.value = ""; }
  };

  if (error) return <ErrorBox error={error} />;
  if (!samples || !eng) return <Loading />;
  const sample = src?.sha ? samples.samples.find((s) => s.sha === src.sha) : null;
  const here = Object.fromEntries(available.map((e) => [e.id, results[key(e.id)]]).filter(([, r]) => r));
  const anyResult = Object.values(here)[0];
  const stored = anyResult?.stored;
  const chars = info?.text_chars?.[page - 1];
  const isBlank = info?.blank?.includes(page);
  const shown = tab || Object.keys(here)[0] || "";
  const usage = eng.usage || {};
  const engName = (id) => eng.engines.find((e) => e.id === id)?.name || id;
  // the chosen engine cannot read the chosen language here (Windows OCR without the Thai language pack)
  const chosen = eng.engines.find((e) => e.id === engine);
  const cannot = chosen && chosen.available && !chosen.languages.includes(lang);
  const canRead = available.filter((e) => e.languages.includes(lang)).map((e) => e.name);

  return (
    <section className="view ocrdemo">
      <div className="pagehead">
        <div>
          <h1>OCR Demo</h1>
          <p>How RegTrack reads scanned regulations: a scanned page has no text inside, so it is turned into an image and read by an
            OCR engine. Try it live on {countryName}'s scanned documents, or upload your own PDF.</p>
        </div>
      </div>

      <div className="od-steps">
        {STEPS.map(([n, t, d], i) => (
          <div key={n} className="od-step"><span className="od-num">{n}</span><div><strong>{t}</strong><small>{d}</small></div>
            {i < STEPS.length - 1 && <span className="od-arrow" aria-hidden="true">→</span>}</div>
        ))}
      </div>

      <div className="od-grid">
        <Card title="1–2 · The page" sub={sample ? `${sample.canonical_id || "Document"} · ${sample.pages} pages, ${sample.kind === "text" ? "all with text: no OCR needed" : `${sample.scanned} scanned`}` : uploadName ? `Uploaded: ${uploadName}` : ""}>
          <div className="od-pick">
            <Select value={src?.sha || "__upload"} onChange={(e) => e.target.value !== "__upload" && setSrc({ sha: e.target.value })} title="Scanned document">
              {samples.samples.map((s) => (
                <option key={s.sha} value={s.sha}>{`${s.canonical_id || "Document"} — ${(s.title || "").slice(0, 60)} ${s.kind === "text" ? "(text PDF: no OCR needed)" : `(${s.scanned} scanned page${s.scanned === 1 ? "" : "s"})`}`}</option>
              ))}
              {src?.upload && <option value="__upload">{`Uploaded: ${uploadName}`}</option>}
            </Select>
            <input ref={fileRef} type="file" accept="application/pdf,.pdf" hidden onChange={(e) => onUpload(e.target.files?.[0])} />
            <button type="button" className="btn ghost" onClick={() => fileRef.current?.click()} disabled={busy === "upload"}>
              <Icon name="file" size={15} /> {busy === "upload" ? "Uploading…" : "Upload a PDF"}</button>
          </div>
          {!samples.samples.length && <p className="od-note">No scanned documents for {countryName} yet: upload a PDF to try.</p>}

          {info && (
            <>
              <div className="od-pages">
                <button type="button" className="btn ghost" disabled={page <= 1} onClick={() => setPage(page - 1)} aria-label="Previous page">‹</button>
                <span>Page <b>{page}</b> of {info.pages}</span>
                <button type="button" className="btn ghost" disabled={page >= info.pages} onClick={() => setPage(page + 1)} aria-label="Next page">›</button>
                {info.scanned.length > 0 && (
                  <span className="od-chips">Scanned pages:
                    {info.scanned.slice(0, 14).map((n) => (
                      <button key={n} type="button" className={n === page ? "on" : ""} onClick={() => setPage(n)}>{n}</button>))}
                    {info.scanned.length > 14 && <em>+{info.scanned.length - 14}</em>}
                  </span>
                )}
              </div>
              <div className="od-imgwrap">
                {imgLoading && <div className="od-imgload"><span className="ai-typing"><i /><i /><i /></span> Rendering page…</div>}
                <img src={ocrPageUrl(src, page)} alt={`Page ${page}`} onLoad={() => setImgLoading(false)} onError={() => setImgLoading(false)}
                  className={imgLoading ? "loading" : ""} />
              </div>
              <div className={`od-layer ${isBlank ? "blank" : chars < 100 ? "scan" : "text"}`}>
                <b>Text inside this PDF page: {chars?.toLocaleString() ?? "—"} characters.</b>{" "}
                {isBlank ? "The page is empty: nothing to read." : chars < 100
                  ? "Almost none: this page is a scanned image, so RegTrack needs OCR to read it."
                  : "This page already contains its words, so RegTrack copies them directly ('Text inside the PDF'): no OCR needed. You can still try OCR to compare."}
              </div>
            </>
          )}
          {!info && src && !err && <Loading />}
        </Card>

        <Card title="3–4 · What the OCR engine reads" sub="Pick an engine and read the page">
          <div className="od-engines" role="radiogroup" aria-label="OCR engine">
            {eng.engines.map((e) => (
              <button key={e.id} type="button" role="radio" aria-checked={engine === e.id} disabled={!e.available}
                className={`od-eng${engine === e.id ? " on" : ""}`} onClick={() => setEngine(e.id)} title={e.note}>
                <strong>{e.name}</strong>
                <small>{e.available ? ENGINE_HELP[e.id] : e.note}</small>
                {usage[e.id] && <em>Used on {usage[e.id].files.toLocaleString()} files ({usage[e.id].pages.toLocaleString()} pages)</em>}
              </button>
            ))}
          </div>
          <div className="od-run">
            <label className="od-lang">Language
              <Select value={lang} onChange={(e) => setLang(e.target.value)} title="Language of the page">
                {Object.entries(eng.languages).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </Select>
            </label>
            <button type="button" className="btn primary" onClick={() => read()} disabled={!src || !engine || !!busy || !info || cannot}>
              {busy && busy !== "upload" ? `Reading with ${engName(busy)}…` : "Read this page"}</button>
            {available.length > 1 && (
              <button type="button" className="btn ghost" onClick={readAll} disabled={!src || !!busy || !info}>Compare all engines</button>
            )}
          </div>
          {cannot && (
            <div className="od-warn">{chosen.name} cannot read {eng.languages[lang]} on this machine.
              {canRead.length ? ` Pick ${canRead.join(" or ")}, or change the language.` : " Change the language."}</div>
          )}
          {err && <div className="od-err">{err}</div>}

          {busy && busy !== "upload" && (
            <div className="od-busy"><span className="ai-typing"><i /><i /><i /></span> {engName(busy)} is reading page {page}…
              {busy === "qwen_vision" ? " (the AI can take up to a minute)" : ""}</div>
          )}

          {!busy && !anyResult && (
            <div className="od-empty">
              <Icon name="file" size={26} />
              <p>Choose an engine and press <b>Read this page</b>: the text appears here, with how long it took and how readable it is.</p>
            </div>
          )}

          {anyResult && (
            <>
              <div className="od-tabs" role="tablist">
                {Object.keys(here).map((e) => (
                  <button key={e} type="button" role="tab" aria-selected={shown === e} className={shown === e ? "on" : ""} onClick={() => setTab(e)}>{engName(e)}</button>))}
                {Object.keys(here).length > 1 && (
                  <button type="button" role="tab" aria-selected={shown === "compare"} className={shown === "compare" ? "on" : ""} onClick={() => setTab("compare")}>Side by side</button>)}
                {stored && (
                  <button type="button" role="tab" aria-selected={shown === "stored"} className={shown === "stored" ? "on" : ""} onClick={() => setTab("stored")}>Stored by RegTrack</button>)}
              </div>
              {shown === "compare" ? (
                <div className="od-compare">
                  {Object.entries(here).map(([e, r]) => <Result key={e} r={r} title={engName(e)} />)}
                </div>
              ) : shown === "stored" && stored ? (
                <div className="od-result">
                  <div className="od-rtitle">What RegTrack's pipeline stored for this page (read with {engName(stored.engine)})</div>
                  <pre className="od-text">{stored.text}</pre>
                </div>
              ) : here[shown] ? <Result r={here[shown]} /> : null}
            </>
          )}
        </Card>
      </div>

      <Card title="How RegTrack reads a document: two paths" className="od-paths-card">
        <div className="od-paths">
          <div className="od-path text">
            <div className="od-ptitle"><span>A</span> PDF with text <em>most documents</em></div>
            <p>The words are stored inside the file. RegTrack <b>copies them out page by page</b> (PyMuPDF): instant and exact.
              Word files, web pages and spreadsheets are read the same way.</p>
          </div>
          <div className="od-path scan">
            <div className="od-ptitle"><span>B</span> Scanned PDF <em>a photo of paper</em></div>
            <p>The page has no words inside (under 100 characters). It is turned into an image and an <b>OCR engine reads the
              image</b> with Tesseract (on any server), and Qwen vision for pages Tesseract cannot read when the AI is connected.</p>
          </div>
        </div>
        <div className="od-then">Then, for both</div>
        <ol className="od-flow">
          <li><b>Save the text</b> of each page, so the file never has to be read again.</li>
          <li><b>Check each page</b>: which language (English, Hindi, or old Hindi typed in the Kruti Dev font). Indian Gazette
            PDFs are usually Hindi first, then English: RegTrack uses the English pages. Thai letters stored in odd codes are fixed.</li>
          <li><b>Find the key facts with rules</b>: the number (G.S.R. 659(E)), the date, draft or final, the kind of document.</li>
          <li><b>Split</b> a PDF that holds several notifications, so each becomes its own regulation.</li>
          <li><b>Pick out the details</b>: the rules take what is easy to find; Qwen (the AI) reads the dates requirements apply
            from, which vehicles it covers and what it changes.</li>
          <li><b>Make it searchable</b>: the text is cut into clauses and stored, so search and Ask AI find the exact clause.</li>
        </ol>
      </Card>

      <Card title="Where RegTrack uses OCR" className="od-facts">
        <div className="od-factgrid">
          <div><strong>When</strong><span>Only for PDF pages with almost no text (under 100 characters): scans of paper. Pages with text are read directly.</span></div>
          <div><strong>Which engine</strong><span>Tesseract for every country (English, Thai, Malay), on the laptop and on any server. Qwen vision reads pages Tesseract cannot, when LM Studio offers a vision model. Windows OCR is off (Windows only).</span></div>
          <div><strong>What happens next</strong><span>The text is stored with the page, checked (a confidence below 60% raises a quality flag), split into clauses and made searchable.</span></div>
          <div><strong>So far</strong><span>
            {Object.entries(usage).filter(([k]) => k !== "waiting").map(([k, v]) => `${engName(k)} ${v.files.toLocaleString()} files`).join(" · ")}
            {usage.waiting ? ` · ${usage.waiting.files.toLocaleString()} partly scanned files wait (India: re-checked separately)` : ""}
          </span></div>
        </div>
      </Card>
    </section>
  );
}
