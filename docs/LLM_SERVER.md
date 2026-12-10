# RegTrack — AI Server Requirements

What a server must provide to host RegTrack's AI models (Qwen and the embedding model), how big the work is, and
how RegTrack connects to it. Taken from the RegTrack code (`regtrack/llm.py`, `regtrack/config.py`).

---

## 1. The models

| Model | What RegTrack uses it for | Requirement |
|---|---|---|
| **Qwen3.8-27B** (chat) | reading regulations, Ask AI answers, change summaries, Thai translations | this model or a similar one; used so far: the **4-bit GGUF build** `unsloth/Qwen3.8-27B-GGUF`, quant **UD-Q4_K_M** |
| **nomic-embed-text v1.5** (embeddings) | search by meaning: a vector for every clause | **exactly this model, 768 dimensions** — about 80,000 clauses already have vectors from it; another model means computing them all again |
| a Qwen vision model *(optional)* | reading difficult scanned pages | any Qwen-VL model that accepts images; Tesseract covers OCR without it |

---

## 2. What the server must provide

An **OpenAI-compatible API** at one base address, for example `http://llm-server:8000/v1`:

| Endpoint | Used for | Requirement |
|---|---|---|
| `GET /v1/models` | health check (RegTrack asks every 2 minutes) | returns `{"data": [...]}` |
| `POST /v1/chat/completions` | every chat call | **structured output**: `response_format: {"type": "json_schema", ...}`, and `temperature: 0` |
| `POST /v1/embeddings` | search vectors | returns 768 numbers per text |
| image input in chat *(optional)* | vision OCR | `image_url` with a base64 PNG |

**The chat model and the embedding model must be reachable at the same base address**: RegTrack has one setting
(`LLM_BASE_URL`) for both. Ollama and LM Studio serve both from one address. vLLM runs one model per process, so it
needs a small proxy in front of the two (for example LiteLLM), or a separate `EMBED_BASE_URL` setting added to
RegTrack.

---

## 3. Size of the work

- **Context window: at least 16,000 tokens, 32,000 recommended.** A regulation sends up to about 24,000 characters
  of text plus the answer form; an Ask AI question sends up to about 16,000 characters of clauses. Thai text uses more
  tokens per character.
- **Time limits:** 10 minutes per reading call, 3 minutes per Ask AI answer.
- **Volume:** a one-time backlog of about **1,400** India documents waiting for the AI, then only **5–15 new
  documents a week**, plus Ask AI questions.
- **Parallel requests:** RegTrack sends `LLM_WORKERS` documents at once (1 today, for the laptop). On a server set
  it to the number of parallel slots, for example **4–8**.

---

## 4. Hardware (approximate)

| GPU memory | Example GPUs | What fits |
|---|---|---|
| 24 GB | L4, A10G, RTX 4090 | 4-bit model, short context, 1–2 requests at once: workable but slow |
| **48 GB (recommended)** | L40S, RTX A6000 | 4-bit model, 32k context, 4–8 requests at once, plus the embedding model |
| 80 GB | A100, H100 | full-precision model, fastest |

The embedding model is small (under 1 GB) and can share the same GPU.

---

## 5. Server software (pick one)

| Option | Good for | Notes |
|---|---|---|
| **Ollama** | the simplest | serves chat, embeddings and vision at one address; RegTrack has used it before |
| **LM Studio** | the same as the laptop today | has a desktop interface; less suited to a server without a screen |
| **vLLM** | the fastest, many parallel requests | needs a proxy for the embedding model (section 2) |

---

## 6. RegTrack settings

In the `.env` of the RegTrack server:

```
LLM_BASE_URL=http://<llm-server>:<port>/v1
LLM_MODEL=<chat model name exactly as GET /v1/models lists it>
LLM_API_KEY=<the AI server's API key>
EMBED_MODEL=<embedding model name exactly as listed>
EMBED_DIM=768
LLM_WORKERS=4
LLM_REASONING_EFFORT=none        # keeps Qwen3's "thinking" off: needed for structured answers
```

Then restart the RegTrack API and the auto-sync. The waiting documents are read automatically, 200 per run.

---

## 7. Security

- Keep the AI server on a **private network** or behind a firewall; **never expose it to the internet without an
  API key**. RegTrack sends `LLM_API_KEY` as a Bearer token.
- Regulation text is sent to this server: it should be one the company controls.

---

## 8. How to test it

From the RegTrack server:

```
python -m regtrack.cli check                      # AI reachable, structured output, embedding size 768
python -m regtrack.cli llm-smoke --n 5 --dry-run  # Qwen reads 5 real documents, nothing is saved
```

Or directly:

```
curl http://<llm-server>:<port>/v1/models -H "Authorization: Bearer <key>"
curl http://<llm-server>:<port>/v1/embeddings -H "Authorization: Bearer <key>" -H "Content-Type: application/json" \
     -d '{"model":"<embedding model>","input":"seat belt reminder"}'      # must return 768 numbers
```
