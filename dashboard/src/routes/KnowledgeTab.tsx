import { useEffect, useRef, useState, type FormEvent } from "react";
import { Badge, Empty, Icon, PageTitle, Panel, State, explain, kb, number, stamp, useLoad } from "../ui";

interface Citation { chunk_id: string; score: number; citation: { title: string; source_uri: string; locator: string }; }
interface Answer { conversation_id: string; answer: string; citations: Citation[]; abstained: boolean; escalation_id?: string; abstention_reason?: string; latency_ms: number; }
interface Turn { question: string; answer: Answer; }
interface Review { id: string; query: string; reason: string; status: string; }
interface Crawl {
  checkpoint: { processed: number; discovered: number; failed: number } | null;
  latest_run: { status: string; mode: string; error?: string } | null;
  last_sync: string | null; next_sync_in_seconds: number;
}
interface Ingest { job_id: string; status: string; document_id: string; }
const crawlStatus = async () => (await kb.get<Crawl>("/sync/status")).data;
const imageStatus = async () => (await kb.get<Record<string, number>>("/images/status")).data;

function sourceHref(value: string) {
  if (/^\/api\/v1\/documents\/[\w-]+\/source$/.test(value)) return "/api/kb" + value;
  try {
    const url = new URL(value);
    return ["https:", "http:"].includes(url.protocol) && !url.username && !url.password ? url.href : undefined;
  } catch { return undefined; }
}

function Feedback({ turn }: { turn: Turn }) {
  const [name, setName] = useState("");
  const [rating, setRating] = useState(5);
  const [correction, setCorrection] = useState("");
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError(""); setStatus("");
    try {
      const { data } = await kb.post<{ status: string }>("/feedback", {
        query: turn.question, answer: turn.answer.answer, created_by: name.trim(), rating,
        correction: correction.trim() || null, citations: turn.answer.citations.map(item => ({
          chunk_id: item.chunk_id, relevance_score: item.score,
        })),
      });
      setStatus(data.status === "pending_review" ? "Feedback sent to expert review." : "Feedback recorded.");
    } catch (failure) { setError(explain(failure, "Feedback could not be recorded.")); }
    finally { setBusy(false); }
  }
  return <details><summary>Rate or correct this answer</summary><form onSubmit={event => void submit(event)}>
    <div className="toolbar"><label>Your name<input className="form-input" required maxLength={120} value={name} onChange={event => setName(event.target.value)} /></label>
      <label>Rating<select className="form-select" value={rating} onChange={event => setRating(Number(event.target.value))}>
        {[5, 4, 3, 2, 1].map(value => <option value={value} key={value}>{value} / 5</option>)}</select></label></div>
    <label className="field">Suggested correction<textarea className="form-textarea" maxLength={6000} value={correction} onChange={event => setCorrection(event.target.value)} /></label>
    <button type="submit" disabled={busy || !name.trim() || Boolean(status)}>{busy ? "Saving…" : "Record feedback"}</button>
    {status && <p role="status" className="notice">{status}</p>}{error && <p role="alert" className="notice notice-error">{error}</p>}
  </form></details>;
}

function ExpertReview() {
  const [reviews, setReviews] = useState<Review[]>();
  const [selected, setSelected] = useState<Review>();
  const [name, setName] = useState("");
  const [token, setToken] = useState("");
  const [correction, setCorrection] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const headers = { Authorization: "Bearer " + token };

  async function load() {
    setBusy(true); setError("");
    try { setReviews((await kb.get<Review[]>("/reviews", { headers })).data); }
    catch (failure) { setError(explain(failure, "Expert review queue is unavailable.")); }
    finally { setBusy(false); }
  }

  async function decide(approve: boolean) {
    if (!selected) return;
    setBusy(true); setError(""); setStatus("");
    try {
      const { data } = await kb.post<{ status: string }>("/reviews/" + selected.id + "/decision",
        { approve, correction: correction.trim() || null, reviewer: name.trim() }, { headers });
      setSelected(undefined); setCorrection(""); setStatus("Review " + data.status + ".");
      await load();
    } catch (failure) { setError(explain(failure, "The review could not be saved.")); }
    finally { setBusy(false); }
  }
  return <Panel title="Expert review">
    <label className="field">Expert token<input className="form-input" type="password" autoComplete="off" value={token}
      onChange={event => { setToken(event.target.value); setReviews(undefined); setSelected(undefined); }} /></label>
    <button disabled={busy || !token} onClick={() => void load()}>Load review queue</button>
    {reviews && (reviews.length ? <ul className="row-list">{reviews.map(row => <li key={row.id}>
      <div>{row.query}<small style={{ display: "block" }}>{row.reason.replaceAll("_", " ")}</small></div>
      {row.status === "pending" ? <button onClick={() => setSelected(row)}>Review</button> : <Badge value={row.status} />}
    </li>)}</ul> : <Empty>The review queue is empty.</Empty>)}
    {selected && <div>
      <h3>{selected.query}</h3>
      <label className="field">Reviewer name<input className="form-input" maxLength={120} value={name} onChange={event => setName(event.target.value)} /></label>
      <label className="field">Verified correction<textarea className="form-textarea" maxLength={6000} value={correction} onChange={event => setCorrection(event.target.value)} /></label>
      <div className="toolbar"><button className="primary" disabled={busy || !name.trim() || !correction.trim()} onClick={() => void decide(true)}>Approve correction</button>
        <button className="danger" disabled={busy || !name.trim()} onClick={() => void decide(false)}>Reject correction</button></div>
    </div>}
    {status && <p role="status" className="notice">{status}</p>}{error && <p role="alert" className="notice notice-error">{error}</p>}
  </Panel>;
}

export default function KnowledgeTab() {
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [file, setFile] = useState<File>();
  const [url, setUrl] = useState("");
  const [sourceBusy, setSourceBusy] = useState(false);
  const [sourceError, setSourceError] = useState("");
  const [sourceStatus, setSourceStatus] = useState("");
  const [ingestion, setIngestion] = useState<Ingest>();
  const [crawlJob, setCrawlJob] = useState<{ id: string; status: string }>();
  const [crawlError, setCrawlError] = useState("");
  const [crawlBusy, setCrawlBusy] = useState(false);
  const [imageBusy, setImageBusy] = useState(false);
  const [imageError, setImageError] = useState("");
  const fileInput = useRef<HTMLInputElement>(null);
  const crawl = useLoad(crawlStatus, 8000);
  const images = useLoad(imageStatus, 15000);

  useEffect(() => {
    if (!crawlJob || !["queued", "running"].includes(crawlJob.status)) return;
    const timer = window.setTimeout(async () => {
      try {
        const response = await kb.get<{ status: string }>("/crawl/jobs/" + crawlJob.id);
        setCrawlJob({ id: crawlJob.id, status: response.data.status });
      } catch (failure) { setCrawlError(explain(failure, "Could not refresh the crawl job.")); }
    }, 1800);
    return () => window.clearTimeout(timer);
  }, [crawlJob]);

  async function ask(event: FormEvent) {
    event.preventDefault();
    const query = question.trim();
    if (!query) return;
    setBusy(true); setError("");
    try {
      const previous = turns.at(-1);
      const { data } = await kb.post<Answer>("/answer", { query, top_k: 5, conversation_id: previous?.answer.conversation_id });
      setTurns(old => [...old.slice(-19), { question: query, answer: data }]); setQuestion("");
    } catch (failure) { setError(explain(failure, "The answer service could not respond.")); }
    finally { setBusy(false); }
  }

  async function ingest(kind: "file" | "url") {
    setSourceBusy(true); setSourceError(""); setSourceStatus(""); setIngestion(undefined);
    try {
      const response = kind === "file" && file ? await (() => {
        const body = new FormData(); body.append("file", file); body.append("source_type", file.name.split(".").at(-1)?.toLowerCase() ?? "");
        return kb.post<Ingest>("/ingest", body);
      })() : await kb.post<Ingest>("/ingest/url", { url: url.trim() });
      setIngestion(response.data);
      const checked = await kb.get<{ stage: string; status: string }>("/ingest/" + response.data.job_id);
      setSourceStatus("Ingestion " + checked.data.status + " · " + checked.data.stage);
      if (response.data.status === "completed") {
        setFile(undefined); setUrl(""); if (fileInput.current) fileInput.current.value = "";
      }
      await images.refresh();
    } catch (failure) { setSourceError(explain(failure, "This source could not be indexed.")); }
    finally { setSourceBusy(false); }
  }

  async function startCrawl(sync: boolean) {
    setCrawlBusy(true); setCrawlError("");
    try {
      const response = sync ? await kb.post<{ job_id: string; status: string }>("/sync/trigger") :
        await kb.post<{ job_id: string; status: string }>("/ingest/sitemap", {
          sitemap_url: "https://support.brilliantdirectories.com/support/sitemap.xml", respect_robots_txt: true,
        });
      setCrawlJob({ id: response.data.job_id, status: response.data.status });
      await crawl.refresh();
    } catch (failure) { setCrawlError(explain(failure, "The crawl could not be queued.")); }
    finally { setCrawlBusy(false); }
  }

  async function processImages() {
    setImageBusy(true); setImageError("");
    try { await kb.post("/images/process", undefined, { params: { limit: 1 } }); await images.refresh(); }
    catch (failure) { setImageError(explain(failure, "Image processing is temporarily unavailable.")); }
    finally { setImageBusy(false); }
  }

  const checkpoint = crawl.data?.checkpoint;
  const crawlActive = crawl.data?.latest_run?.status === "running" || ["running", "queued"].includes(crawlJob?.status ?? "");

  return <><PageTitle title="Knowledge Brain">Ask grounded questions, manage indexed sources, and review corrections.</PageTitle>
    <div className="columns">
      <div className="stack">
        <Panel title="Knowledge conversation" action={<button onClick={() => { setTurns([]); setError(""); setQuestion(""); }} disabled={!turns.length || busy}>New conversation</button>}>
          {!turns.length && <Empty>Ask a question about your indexed documentation. Answers include links to supporting sources.</Empty>}
          <div aria-live="polite">{turns.map((turn, index) => <article className="chat-turn" key={index}>
            <div className="chat-user">{turn.question}</div>
            <div className="chat-answer">{turn.answer.answer}
              <div className="chat-sources">{turn.answer.citations.map(({ chunk_id, citation }) => {
                const href = sourceHref(citation.source_uri);
                return href ? <a key={chunk_id} href={href} target="_blank" rel="noreferrer">{citation.title} ↗</a> :
                  <span key={chunk_id}>{citation.title}</span>;
              })}</div>
              <small>{turn.answer.abstained ? "Insufficient evidence" : "Grounded answer"} · {turn.answer.latency_ms} ms
                {turn.answer.escalation_id && " · Queued for expert review"}
                {turn.answer.abstention_reason === "provider_unavailable" && " · Model temporarily unavailable"}</small>
            </div><Feedback turn={turn} />
          </article>)}</div>
          <form onSubmit={event => void ask(event)}>
            <label className="field">Question<textarea className="form-textarea" rows={3} maxLength={2000} value={question}
              onChange={event => setQuestion(event.target.value)} placeholder="How do I configure a trial for a membership plan?" /></label>
            <button type="submit" className="primary" disabled={busy || !question.trim()}><Icon name="search" />{busy ? "Finding evidence…" : "Ask Knowledge Brain"}</button>
          </form>
          {error && <p className="notice notice-error" role="alert">{error}</p>}
        </Panel>
        <ExpertReview />
      </div>
      <div className="stack">
        <Panel title="Add a source">
          <form onSubmit={event => { event.preventDefault(); void ingest("file"); }}>
            <label className="field">Document<input ref={fileInput} className="form-input" type="file" accept=".pdf,.docx,.txt,.md,.html,.eml"
              onChange={event => setFile(event.target.files?.[0])} /></label>
            <button type="submit" disabled={sourceBusy || !file}><Icon name="upload" /> Index document</button>
          </form>
          <form onSubmit={event => { event.preventDefault(); void ingest("url"); }}>
            <label className="field">Public URL<input className="form-input" type="url" value={url} onChange={event => setUrl(event.target.value)} /></label>
            <button type="submit" disabled={sourceBusy || !url.trim()}>Index URL</button>
          </form>
          {sourceBusy && <State busy />}{sourceError && <p role="alert" className="notice notice-error">{sourceError}</p>}
          {sourceStatus && <p role="status" className="notice">{sourceStatus}{ingestion && <> · <a href={"/api/kb/api/v1/documents/" + ingestion.document_id + "/source"} target="_blank" rel="noreferrer">Open indexed text</a></>}</p>}
        </Panel>
        <Panel title="Crawler">
          <State busy={!crawl.data && crawl.busy} error={crawl.error} retry={() => void crawl.refresh()}>
            {checkpoint ? <>
              <div className="progress-amount"><strong>{number(checkpoint.processed)} / {number(checkpoint.discovered)}</strong><Badge value={crawl.data?.latest_run?.status} /></div>
              <progress className="progress-track" aria-label="Crawl progress" value={checkpoint.processed} max={checkpoint.discovered || 1} />
              <div className="progress-detail"><small>{number(checkpoint.failed)} retryable</small><small>Last sync {stamp(crawl.data?.last_sync)}</small></div>
            </> : <Empty>No crawl checkpoint yet.</Empty>}
            <div className="toolbar" style={{ marginTop: 12 }}>
              <button disabled={crawlBusy || crawlActive} onClick={() => void startCrawl(false)}>Resume full crawl</button>
              <button disabled={crawlBusy || crawlActive} onClick={() => void startCrawl(true)}>Run incremental sync</button>
            </div>
            {crawlJob && <p className="notice" role="status">Crawl job <Badge value={crawlJob.status} /></p>}
            {crawlError && <p className="notice notice-error" role="alert">{crawlError}</p>}
          </State>
        </Panel>
        <Panel title="Image processing">
          <State busy={!images.data && images.busy} error={images.error} retry={() => void images.refresh()}>
            {images.data && Object.keys(images.data).length ? <ul className="row-list">{Object.entries(images.data).map(([status, total]) =>
              <li key={status}><Badge value={status} /><strong>{number(total)}</strong></li>)}</ul> : <Empty>No image records yet.</Empty>}
            <button disabled={imageBusy || !(images.data?.pending || images.data?.deferred || images.data?.failed)}
              onClick={() => void processImages()}>{imageBusy ? "Processing…" : "Process one image"}</button>
            {imageError && <p role="alert" className="notice notice-error">{imageError}</p>}
          </State>
        </Panel>
      </div>
    </div>
  </>;
}
