# CogniRAG v1 API

The local server listens on `http://127.0.0.1:8000`. Add `/api/v1` to each path below. Vite proxies the same paths. Interactive schemas are at `/docs` and `/openapi.json`. There is no account, token or cloud dependency. Use JSON, UTC ISO 8601 timestamps and opaque string IDs. The exceptions are PDF uploads, PDF downloads and SSE.

## Documents

| Method | Path | Input and response |
| --- | --- | --- |
| GET | /health | `{"status":"ok"}` |
| GET | /capabilities | `provider`, `demo`, `sse`, `modes` and `graph: false` |
| POST | /documents | Multipart, one or more parts named `files`. Returns 202 and `items[]`. |
| GET | /documents | Optional `q` (title or authors), `status`, `offset` (0) and `limit` (100, max 1000). Returns `items` and `total`. |
| GET, PATCH | /documents/{id} | Return metadata or update any of `title`, `authors` (array), `year`. |
| GET | /documents/{id}/file | Inline PDF with byte ranges (206). |
| POST | /documents/{id}/retry | Failed documents only. Returns 202 with a new job ID. |
| DELETE | /documents/{id} | 204. Removes the file, extraction and jobs. Active run references return 409. Old results retain quotations, but file links no longer resolve. |
| GET | /ingestion-jobs/{id} | Current status, stage, progress, document ID, error and sequence. |
| GET | /ingestion-jobs/{id}/events | Replayable SSE, same cursor rules as run events. |

Upload a batch using `curl -F files=@a.pdf -F files=@b.pdf http://127.0.0.1:8000/api/v1/documents`. Each row contains `filename`, `status`, and available IDs. A queued item has `document_id` and `job_id`. A SHA-256 duplicate returns the existing document ID and a null job ID. A rejected item includes `error.code` and `error.message`. The file limit is 50 MiB. The whole HTTP request including multipart overhead is limited to 260 MiB.

Documents expose `id, title, authors, year, filename, page_count, size_bytes, sha256, sample, status, progress, processing_stage, chunk_count, version, error, created_at`. Progress is 0–100. Status follows `queued → processing → ready | failed`. Stages are queued, parsing, indexing, completed or failed. One nonempty page counts as one text chunk. Encrypted, unreadable or over-1,500-page documents fail extraction. Image-only pages are viewable without OCR.

## Sessions and runs

| Method | Path | Input and response |
| --- | --- | --- |
| POST | /sessions | 201. Accepts `{}` or optional title, default_mode and document_ids. |
| GET | /sessions | Optional q, offset, limit. Returns items and total, newest update first. |
| GET, PATCH | /sessions/{id} | Read or edit session defaults. Also contains id, created_at, updated_at and run_count. |
| DELETE | /sessions/{id} | 204. Removes runs, events and checklists, keeps library files. |
| GET | /sessions/{id}/messages | Ordered items, user `content` and assistant `run` snapshot paired by run_id. |
| POST | /sessions/{id}/runs | 202. Optional `Idempotency-Key` per session. Same key and request return the existing run. Different body returns 409. |
| GET | /runs/{id} | Request fields, session_id, id, status, seq, document_versions, stages, citations, result, error and timestamps. |
| GET | /runs/{id}/events | Replay and follow via SSE. |
| POST | /runs/{id}/cancel | Terminal snapshot, or 409 if already terminal. |
| GET | /runs/{id}/citations | All evidence as `items`. |
| GET | /runs/{id}/citations/{citation_id} | Single Citation. |
| GET | /sessions/{id}/experiments | Checklist items from all completed turns. |
| PATCH | /sessions/{id}/experiments/{experiment_id} | Send `{"completed":true}` or false. Returns the saved item and updates the historical run. |

Create a session and use its ID in the next URL. Example request bodies for three successive runs follow. Use actual IDs from the library when changing the sample collection.

```json
{"mode":"qa","query":"What limits reliability?","document_ids":["rag","selfrag","reflexion"],"options":{"enable_reflection":true,"retrieval_strategy":"auto"}}
```

```json
{"mode":"compare","query":"Compare the interventions.","document_ids":["rag","selfrag"],"options":{"dimensions":["Method","Metrics","Latency"],"detect_conflicts":true}}
```

```json
{"mode":"socratic","query":"Could a critic reduce unsupported claims?","document_ids":[],"options":{"max_questions":3,"focus":"hypothesis"}}
```

Queries contain 1–6,000 trimmed characters. Use distinct ready documents, at most 50. Minimums are 1 for QA, 2 for Compare and 0 for Socratic. Compare accepts 1–16 nonblank dimensions. Omit the dimensions key to use five standard dimensions. Set `parent_run_id` to a run in this session and `options.response_to_question_id` to the selected question ID for a guided reply. The mock accepts auto, dense and hybrid as strategy hints and uses sample lookup. The reserved graph strategy returns 422.

The 202 response includes run_id, session_id, status, events_url and created_at. Generation starts independently of subscribers. States are queued, running and one of completed, cancelled or failed. A completed snapshot has a structured result. A failed snapshot has an error code and message. On restart, unfinished runs terminate with INTERRUPTED and unfinished ingestion jobs resume.

## Response language

`POST /sessions/{id}/runs` accepts `options.language` in every mode. Use `"en"` (default) or `"zh-CN"` (Simplified Chinese). Existing clients may still send `"en-US"` for English. Other values return HTTP 422 with code `INVALID_REQUEST`. Language is independent of the query text.

```json
{
  "mode": "qa",
  "query": "这些方法有哪些主要局限？",
  "document_ids": ["rag", "selfrag", "reflexion"],
  "options": {"language": "zh-CN", "enable_reflection": true}
}
```

- Each run stores the requested language in `options`. New questions, guided replies, investigations and regenerations use the current selection. Changing the interface language leaves active streams and completed runs intact. A new language requires a new run and a fresh idempotency key.
- Mock stage summaries, QA blocks, reflection text, follow-ups, comparison labels, cell descriptions, conflict narratives, questions, options, hypotheses and experiment instructions use the run language. Protocol identifiers and enum values such as `stage`, `state`, `category`, `comparability` and `not_reported` remain stable. The client translates their display labels and maps server error codes to interface messages.
- Source titles, user input and custom dimension names retain their original text. The mock recognizes standard comparison dimensions in English and Chinese. The client sends the built-in dimensions using their English keys.
- `Citation.quote` is always verbatim source text. In both languages the three sample PDFs have English quotations, identical page numbers and identical normalized boxes for the same passage. Use the original quote for text matching and copying. Translated paraphrases belong in the answer or cell, never in citation data.
- SSE and JSON use UTF-8. Append `answer.delta.delta` exactly as received, without inserted spaces. Chinese deltas may split a sentence without whitespace. The final structured result and session history retain the original generation language.

## Streaming and persistence

```text
id: 7
event: stage.started
data: {"run_id":"run_example","seq":7,"timestamp":"2026-12-14T00:00:00+00:00","payload":{"stage_id":"retrieve_1","stage":"retrieve","round":1,"summary":"Locating relevant passages.","state":"running"}}

```

Treat stage.started as running. A stage.completed payload supplies its final state. Sequences start at 1 within each stream. Resume strictly after the greater of `?after=N` and `Last-Event-ID: N`. Ignore repeated or older seq values. Events are committed in SQLite before delivery. Heartbeat comments arrive after about 15 idle seconds. Close EventSource on terminal events. Fetch GET /runs/{id} if streaming fails or to reload saved checklist edits. An event replay represents the original run.

| Event | Payload |
| --- | --- |
| run.started | mode |
| stage.started, stage.progress, stage.completed | stage_id, stage (plan, retrieve, reason, reflect), round, state, summary and optional citation_ids |
| plan.ready, reflection.ready | Stage summary. A gap may lead to a second retrieval. |
| citation.upsert | Complete Citation keyed by id |
| answer.delta | block_id, type and delta to append |
| answer.block.completed | Replace draft block by id |
| comparison.columns, comparison.row.upsert, conflict.upsert | Columns object, one row or one conflict |
| socratic.idea, socratic.question.upsert, experiment.upsert | Idea summary object, one question or one experiment |
| result.ready | Entire final result replaces the streamed draft |
| run.completed, run.cancelled | Terminal status |
| stage.failed, run.failed | code and message. run.failed is terminal. |
| document.progress, document.ready, document.failed | Job snapshot with document_id. Envelope uses job_id in place of run_id. Last two are terminal. |

## Evidence and result shapes

A Citation has id, document_id, document_version, document_title, chunk_id, page, page_label, section, quote, bboxes and extensions. See the Citation and Box schemas in OpenAPI. Use one physical PDF page per quotation, starting at 1. page_label is for display. Each rectangle has `x, y, width, height` in [0,1] relative to the displayed page with the origin at top left. Use one rectangle per line and strictly positive extents. A missing rectangle list defaults to []. The viewer then matches whitespace-normalized text and retains the quotation even if the match fails. `extensions.graph` is null in the sample corpus.

- **QA** returns mode, blocks (id, type, text, citation_ids), reflection (status, summary, limitations, citation_ids) and suggested_followups. Block types are heading and paragraph. Paragraphs support Markdown and math.
- **Compare** returns columns (document_id, title), rows (id, label, cells keyed by document_id), conflicts and summary. A cell has text, status, citation_ids and conflict_ids. Status is supported, conflicting, uncertain or not_reported. Conflicts contain id, type, title, claims (document_id, text, citation_ids), comparability, explanation and suggested_validation.
- **Socratic** returns topic, target, stage, idea_summary, questions, hypotheses, experiments and suggested_followups. Questions include id, category, question, purpose, options (id, text) and citation_ids. Hypotheses are proposals. Experiments have a session-unique id, title, description, metrics, priority, completed and citation_ids.

The client numbers evidence by first appearance. IDs are stable within a run. Empty citation lists must remain empty when no selected paper supports a claim. API validation failures use HTTP 400/404/409/422 with `{"error":{"code":"…","message":"…","retryable":false,"details":{}},"request_id":"…"}`. Provider errors after acceptance are delivered through the stream and snapshot.

