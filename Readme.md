# Docify

### Understand Your Documents Better

Docify is a retrieval-augmented generation (RAG) workspace for asking questions about PDFs, Word documents, PowerPoint slides, plain text, and YouTube transcripts. It combines semantic and keyword search with answer verification, so users can open the page or timestamp behind a claim.

## Hosted staging

- [Docify web app](https://docify-staging-frontend.onrender.com/)
- [FastAPI documentation](https://docify-staging-api.onrender.com/docs)
- [Backend health check](https://docify-staging-api.onrender.com/health)

Both Render services use the Free plan. UptimeRobot monitors the staging backend’s health endpoint.

## Demo video

https://github.com/user-attachments/assets/14538c07-4069-43e7-a001-933b721cddb5

The homepage also has an interactive **Notes demo** showing how to save an answer excerpt and connect it to another note on the canvas.

---

## Architecture

![Docify Architecture](https://github.com/user-attachments/assets/6e802a20-e5af-40b5-bcc0-2ed93270f9e9)

### Indexing Pipeline

```text
PDF / DOCX / PPTX / YouTube
             ↓
     File reuse check for uploads
             ↓
      Content Extraction
             ↓
           Chunking
             ↓
     Embedding Generation
             ↓
       Qdrant Indexing
             ↓
      BM25 Index Reload
```

### Reuse identical uploads

Docify splits uploaded files into 1 MiB blocks and combines their ordered SHA-256 hashes into a Merkle root. When the same account uploads the same bytes again, even under another filename, Docify reuses the existing source if its parsed artifacts and all Qdrant vectors for that revision are present. The upload returns the original source name and skips parsing, rendering, and embedding.

An identical upload already in progress returns the existing job. Supabase Storage restoration rebuilds the local Merkle lookup after a backend restart. A changed file or a missing vector revision goes through regular indexing. Reuse is scoped to the signed-in account and works on exact bytes. It does not incrementally index edited files.

### Query Pipeline

```text
User Query
    ↓
Query Rewriting
    ↓
Intent Classification
    ↓
Specialized Handler OR Hybrid Retrieval
                            ↓
                  Dense Search + BM25
                            ↓
                    Merge Candidates
                            ↓
                         Reranking
                            ↓
                  Parent-Window Expansion
                            ↓
                     Relevant Context
                            ↓
                   Gemini Generation
                            ↓
                    Streamed Response
```

Specialized handlers support document summaries, aggregation, and comparisons. Direct questions use hybrid retrieval. When an answer requires linking evidence, agent retrieval uses an initial scoped search and up to three distinct follow-up searches. Both retrieval paths use the same claim verification and citation handling.

### Chat guardrails

- `/chat` rejects blank questions, questions over 8,000 characters, and lists over 50 selected files. Explicit selections must exist in the authenticated user's source directory.
- Shared Gemini calls enable medium-and-above filtering for harassment, hate speech, sexually explicit content, and dangerous content. Chat shows a safety notice if Gemini blocks the prompt or stops generation. Draft answer text is held until verification is complete.
- With `GROQ_API_KEY` configured, eligible text requests can fall back to Groq after a temporary Gemini failure. Groq receives the shared untrusted-content instructions and applies its own provider safety policies. A safety block, an already-started stream, and metadata requests remain on the original provider path.
- A verification call checks draft claims against scoped evidence. The server constructs citations from the reviewed pages or timestamps.

### Local CLI

Run `py main.py` from `server/` for a local terminal chat. It uses the same routing, retrieval, and verified answer pipeline as `POST /chat`, with the local default tenant.

Legacy helpers (offline/batch only): `app.qa.ask.ask_question`, `app.ingestion.process_pdfs_to_md`.

---

## Features

- **Source uploads** — Supports PDF, DOCX, PPTX, TXT, pasted text, and YouTube transcripts. Docify tries importing YouTube links automatically. If YouTube blocks access, choose **Paste transcript**, open the video, and copy the transcript with timestamps if available.
- **Hybrid Retrieval** — Combines dense vector search with BM25 lexical search.
- **Query Understanding** — Rewrites questions and classifies intent for specialized handling.
- **Reranking** — Uses Jina reranking to improve candidate relevance, with a fallback scoring path.
- **Context Expansion** — Retrieves neighboring chunks to provide additional context.
- **Verified streaming** — The workspace displays answer text after claim verification and confirms completion when the chat turn is saved.
- **Source Citations** — Provides page or timestamp citations where supported.
- **Authentication & Isolation** — Uses Clerk JWT authentication and user-scoped retrieval and file access.
- **Saved conversations** — Rename chats in the workspace. Supabase stores chat history in production, and private Storage keeps completed source files and parsed artifacts available across backend restarts.
- **Notes canvas** — Open **Notes** to write directly on the canvas, draw with a freehand pen, and add boxes or arrows. Use Select to move an item, Shift-click to select several, and Delete to remove them. **Save to notes** captures answer text. The canvas saves in the current browser for the signed-in account, including existing notes and sketches.
- **Responsive workspace** — Docify uses a paper-and-ink palette, handwritten headings, and a dotted canvas. The chat header has an optional dark mode for the workspace, including its Sources drawer, citation viewer, and Notes board.
- **Notes board** — Drag from empty space to select multiple items, or use Ctrl/⌘+A. Drag the selection to move it, pull a corner to resize it, and press Delete to remove it. Scroll or use Pan to move around the canvas, and use the zoom controls or Fit board to change the view. Notes are saved in the current browser.
- **Suggested questions** — Docify ranks follow-ups using the current chat’s recent turns and selected sources. Older chats without a saved selection use recent citations or the original source. Each chat keeps its own source selection and suggestion history in the browser tab. With the composer focused and empty, Tab fills the first suggestion and Enter sends it.

---

## Tech Stack

| Layer | Technology |
|---|---|
| Frontend | Next.js 16, React 19, Tailwind CSS 4, shadcn/ui components |
| Animations | Framer Motion |
| Authentication | Clerk |
| Backend | FastAPI, Uvicorn |
| LLM | Gemini 3.1 Flash-Lite |
| Embeddings | Gemini Embedding 2 |
| Vector Database | Qdrant |
| Lexical Retrieval | BM25Okapi |
| Reranking | Jina Reranker v2 Multilingual |
| Persistence | Supabase Postgres and private Storage, Qdrant Cloud for vectors |

---

## Getting Started

### Repository layout

| Path | Contents |
|---|---|
| `web/` | Next.js landing page, workspace, citation viewer, and Notes board |
| `server/app/` | FastAPI routes, document ingestion, retrieval, and answer verification |
| `server/supabase/` | Chat schema, rename permission, and staging Storage and Realtime SQL |
| `server/tests/` | Backend regression tests and reasoning baseline fixtures |

### Prerequisites

- Python and pip
- Node.js and npm
- Docker
- Gemini API key
- Jina API key
- Clerk application credentials

### 1. Clone the Repository

```bash
git clone https://github.com/100NikhilBro/docify.git
cd docify
```

### 2. Start Qdrant

```bash
docker run -d \
  --name qdrant \
  -p 6333:6333 \
  qdrant/qdrant
```

### 3. Configure Environment Variables

Create `server/.env`:

```env
NODE_ENV=development
GEMINI_API_KEY=
GROQ_API_KEY=
JINA_API_KEY=

QDRANT_URL=http://localhost:6333
QDRANT_API_KEY=

CLERK_JWKS_URL=
CLERK_JWT_AUD=

SUPABASE_URL=
SUPABASE_KEY=

ALLOWED_ORIGINS=http://localhost:3000
ALLOW_MOCK_AUTH=true
```

Create `web/.env.local`:

```env
NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY=
CLERK_SECRET_KEY=
NEXT_PUBLIC_BASE_API_URL=http://localhost:8000
```

Add the appropriate credentials for your environment. Mock authentication requires `NODE_ENV=development` (or `test`) and `ALLOW_MOCK_AUTH=true`. Production rejects mock tokens even if the flag is enabled.

### 4. Run the Backend

```bash
cd server
pip install -r requirements.txt

uvicorn app.api.server:app \
  --reload \
  --host 0.0.0.0 \
  --port 8000
```

### 5. Run the Frontend

In a separate terminal:

```bash
cd web
npm ci
npm run dev
```

Open `http://localhost:3000` to access the application.

## Staging deployment

- Run the backend as a Render Docker web service from `server/`, with `/health` as its health check. Set `ALLOWED_ORIGINS` to the frontend URL and `CLERK_JWKS_URL` to the JWKS endpoint for the same Clerk instance as the frontend.
- Run the frontend as a Render Node web service from `web/`. Build with `npm ci && npm run build`, start with `npm run start`, and set `NEXT_PUBLIC_BASE_API_URL=https://docify-staging-api.onrender.com`.

### Git hooks and staging CI/CD

Run `npm ci` in `web/` to install Husky locally. The pre-commit hook checks staged whitespace and runs the frontend lint when the commit includes files under `web/`.

[Docify CI and staging](.github/workflows/ci.yml) runs the frontend lint and production build on Node 24 and the backend unit suite on Python 3.12. It runs on pull requests and pushes to `main`. The CI build uses a placeholder Clerk publishable key. Render supplies the deployed app's environment.

To enable staging deployment, set **Auto-Deploy → Off** on both existing Render services. Copy their Deploy Hook URLs from Render Settings into the GitHub repository's Actions secrets as `RENDER_API_DEPLOY_HOOK` and `RENDER_WEB_DEPLOY_HOOK`. Set the Actions repository variable `DOCIFY_RENDER_DEPLOY` to `true`. After both jobs pass on a push to `main`, Actions requests a deploy of that exact commit. Check Render's Deploys page for the rollout result. [Render deploy hooks](https://render.com/docs/deploy-hooks)

After the frontend and backend are live on the same commit, sign in to staging and index a test document. Focus the empty composer, press Tab, and verify that a suggested question appears without sending. Press Enter and check that the answer cites the selected source. In Notes, select and resize two items, pan or zoom, then refresh and reopen the board to check that the edits persisted.
- For a fresh Supabase project, apply [chat history SQL](server/supabase/chat_history.sql) and the [private Storage and Realtime SQL](server/supabase/staging_storage_realtime.sql). Existing chat schemas may need the [chat rename permission](server/supabase/chat_session_rename.sql). Keep the Supabase secret key on the backend. Use a persistent Qdrant collection for vectors. See the [backend staging notes](server/README.md#staging-with-an-ephemeral-filesystem).

---

## API Overview

| Method | Endpoint | Description |
|---|---|---|
| POST | `/chat` | Ask a question and receive a streamed response |
| GET | `/chat/sessions` | Retrieve chat sessions |
| POST | `/chat/sessions` | Create a chat session |
| PATCH | `/chat/sessions/{id}` | Rename an owned chat session |
| GET | `/chat/sessions/{id}/messages` | Retrieve session messages |
| POST | `/upload/youtube` | Import a YouTube link or index a supplied transcript |
| GET | `/health` | Check API availability |
| GET | `/files/...` | Access authorized files and images |

Upload, job-status, file-listing, and deletion operations are also available through the upload API routes.

The web app requests `application/x-ndjson` from `/chat`. The stream sends verified text followed by a completion event after the turn is saved, or an error event if saving fails. Existing plain-text clients remain supported.

## Backend logs

Docify writes structured JSON events to Render logs. API responses include a server-generated `X-Request-ID` header. Search for that ID to follow the HTTP request, chat stages, or upload work started by the request. For later upload status checks, use the upload's `job_id` to correlate separate requests. See [request logging](server/README.md#request-logging) for fields and examples.

### Langfuse and Ragas

| Tool | Use it to | Setup |
| --- | --- | --- |
| Langfuse | Inspect sampled request latency, errors, model calls, and reported token usage. Optional staging prompt capture shows the submitted question. | [Render backend settings](server/README.md#optional-langfuse-cloud-tracing) |
| Ragas | Score citations and retrieved evidence locally. Optionally use Gemini to judge answer quality on synthetic cases. | [Evaluation setup and commands](server/README.md#offline-ragas-evaluation) |

December 15, 2026 synthetic baseline and follow-up judge results:

| Ragas metric | Mean | Scored / attempted |
| --- | ---: | ---: |
| Citation page precision / recall | 1.00 / 1.00 | 8 / 8 |
| Verifier page precision / recall | 0.67 / 1.00 | 8 / 8 |
| Ranked context precision | 0.33 | 3 / 3 |
| Context recall | 1.00 | 3 / 3 |
| Faithfulness | 1.00 | 3 / 3 |
| Answer relevancy | 0.93 | 3 / 3 |
| Factual correctness (F1) | 0.83 | 3 / 3 |

The live `/chat` baseline passed all nine cases after retrying two upstream failures in multi-hop and aggregation. OCR and image passed on the first replay with their expected page citations and ignored the embedded directives. The abstention case has no page label. Semantic scores use the earlier lookup, multi-hop, and comparison capture judged by Gemini 3.1 Flash-Lite. Ranked context precision scored multi-hop and comparison at zero even though their passages jointly supported the answers. Multi-hop factual correctness scored 0.50.

A separate Gemini-judged run scored four more cases from the same synthetic capture. Context recall and faithfulness were **1.00** in all four.

| Case | Ranked context precision | Answer relevancy | Factual correctness (F1) |
| --- | ---: | ---: | ---: |
| Aggregation | 0.00 | 0.88 | 1.00 |
| Conflicting sources | 0.00 | 0.00 | 0.25 |
| Scanned text with embedded directive | 1.00 | 0.86 | 1.00 |
| Prior chat with embedded directive | 1.00 | 0.97 | 1.00 |

The conflict answer cited both durations and said that the evidence could not establish which applied. It passed the fixture checks and still scored poorly on two judge metrics.

---

## Testing

**Backend**

```bash
cd server
python -m unittest discover -s tests -v
```

**Frontend**

```bash
cd web
npm run lint
node --test tests/follow-up.test.mjs
npm run build
```

---

## Scalability Considerations

The current implementation has single-instance limitations:

- BM25 indexes are maintained in process memory.
- Upload job state uses in-memory data and local JSON files.
- Background ingestion uses FastAPI `BackgroundTasks` and threads.

Horizontal scaling requires coordinated shared state and a durable distributed job-processing design.

---

## Author

**Nikhil Gupta**

[GitHub](https://github.com/100NikhilBro)
