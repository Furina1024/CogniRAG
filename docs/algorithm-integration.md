# Connecting research algorithms

Keep the browser contract stable. The FastAPI layer owns uploads, validation, SQLite, job lifetimes, event IDs, retries, cancellation and history. Algorithms receive a request and context. They return evidence or structured results. The shared pipeline turns these into stage summaries and incremental UI events.

## Where to work

| Owner | Entry point | Responsibility |
| --- | --- | --- |
| Retrieval and PDF evidence | RetrievalAdapter.retrieve | Rank passages within the selected versions, return literal quotes and page geometry, support a second retrieval round |
| Planning, synthesis and verification | ReasoningAdapter.synthesize and providers/pipeline.py | Produce cited QA blocks, check coverage, decide whether another retrieval is necessary |
| Comparison and guided ideation | ComparisonAdapter.compare and SocraticAdapter.guide | Align dimensions, classify disagreements, use prior turns to refine questions, design measurable experiments |

Paths below are relative to backend. Protocols are in `adapters/__init__.py`. Request, context, bounding box and citation definitions live in `providers/base.py`. Read `providers/mock/answers.py` for runnable examples of each return shape. Client interfaces live in `../frontend/src/api.ts`. Keep the published [API contract](api-contract.md) in sync with both ends.

## Switching implementations

Set variables in the shell before starting the server. Restart after changing them. The launcher does not read .env files.

```bash
COGNIRAG_PROVIDER=mock ./start.sh

COGNIRAG_PROVIDER=hybrid \
RETRIEVAL_PROVIDER=real REASONING_PROVIDER=mock \
COMPARISON_PROVIDER=mock SOCRATIC_PROVIDER=mock ./start.sh

COGNIRAG_PROVIDER=real ./start.sh
```

Run one command at a time from the repository root. Hybrid defaults each slot to mock and accepts mock or real independently. Replace the corresponding value returned by `providers/real/__init__.py::adapters()`. Keep expensive model construction lazy. A missing real implementation raises NotImplementedError, serialized as ADAPTER_PENDING, without substituting canned results. Use a separate COGNIRAG_DATA directory when comparing implementations so earlier mock sessions are easy to distinguish.

## Inputs

`ResearchRequest` carries mode, query, document_ids, parent_run_id and options. `ResearchContext` carries session_id, run_id, documents and history. Each selected document has metadata plus `pages`, a zero-based list of extracted strings, and `evidence`, a prepared list for the three teaching papers. Each history entry is a previous run snapshot. Follow parent_run_id when the user branches. Ignore failed or cancelled drafts when deriving conclusions. For Socratic follow-ups, match response_to_question_id within the parent result. Never assume a document exists in a zero-source inquiry.

## Language handling for every adapter

Read `request.options.language` for each run. The UI sends `en` or `zh-CN`. The default is English, and the legacy input `en-US` also uses English. Avoid process-wide locale state. A single session can contain both languages, including a follow-up with a different language from its parent.

1. **Retrieval** can translate or expand a search query internally. Keep the original query, document identifiers, citation IDs, physical page, geometry and literal quote unchanged. Preserve every character of `Citation.quote` for copy and PDF text-layer fallback. The mock maintains separate Chinese paraphrases in `providers/mock/zh.py`, keyed by chunk ID. A translated passage must never replace or mutate the evidence object.
2. **Reasoning** should use the requested language for human-readable plan, retrieval and reflection summaries, answer text and follow-ups. The pipeline uses `request.options.tr(english, chinese)` for fixed text. For a model adapter, specify the output language in its prompt. Stream lossless Unicode chunks. Test concatenated deltas against the corresponding completed block.
3. **Comparison and Socratic** should localize built-in dimensions, supported cell text, missing-evidence text, explanations, validation proposals, guiding questions, answer options, hypotheses and checklist descriptions and metrics. Preserve custom dimension labels, source titles, user text, identifiers, enums and parent context. Associate experiments and guided replies using IDs even when the language changes.
4. **Client integration** uses `frontend/src/i18n/en.ts` as the dictionary schema. The Chinese dictionary in `zh.ts` must satisfy the same shape. The interface preference is stored under `cognirag.language`. The client translates labels immediately and keeps historical generated content in its original language. Server errors should expose a stable code for the translated dictionary.

Test the same documents and options in both languages. Compare entire citation objects and verify that all 24 sample excerpts match the original PDF rectangles. Exercise a Chinese inquiry with no sources followed by a grounded reply, switch to English and check saved experiments after a reload. See `tests/test_workflow.py` and `../frontend/i18n.smoke.mjs`.

## Smallest retrieval integration

The example below adapts a local index returning hits with document_id, chunk_id, page and text. Use a stable chunk ID and make it unique within its document. The second search should target missing context and return additional evidence. The frontend supports an empty box list while geometry is being implemented.

```python
class IndexRetrieval:
    def __init__(self, index):
        self.index = index

    async def retrieve(self, request, context, round_no):
        docs = {d["id"]: d for d in context.documents}
        hits = await self.index.search(
            query=request.query,
            versions={key: d["version"] for key, d in docs.items()},
            round_no=round_no,
        )
        evidence = []
        for hit in hits:
            doc = docs[hit.document_id]
            assert 1 <= hit.page <= doc["page_count"]
            page = doc["pages"][hit.page - 1]
            assert " ".join(hit.text.split()) in " ".join(page.split())
            evidence.append({
                "id": f"{hit.document_id}_{hit.chunk_id}",
                "document_id": hit.document_id,
                "document_version": doc["version"],
                "document_title": doc["title"],
                "chunk_id": hit.chunk_id,
                "page": hit.page,
                "quote": hit.text,
                "bboxes": [],
            })
        return evidence
```

The sample comparison adapter uses semantic chunk IDs such as rag_method and selfrag_findings. Unmapped fields become not_reported. For external documents, connect a comparison adapter that aligns evidence to dimensions instead of relying on those names. A hybrid test with sample synthesis validates transport and display only.

Use the displayed page crop and rotation for coordinates. For a rectangle (left, top, right, bottom), divide left and width by page width, top and height by page height. Apply the page rotation matrix first if the extractor returns unrotated positions. Keep one rectangle per line and split evidence across pages. Retain literal text even when coordinates are supplied. The server checks selection, version, page bounds, normalized rectangles and referenced IDs. The adapter is responsible for textual fidelity. The sample test reconstructs every quotation from its PDF rectangles.

## Results and streaming

- `synthesize(request, context, evidence)` returns a QA result. The demo calls it once for the first pass and again after supplemental retrieval. It checks for available evidence before requesting another pass. Replace the scripted gap decision in Pipeline.run with the verifier's own coverage decision for real inference. Keep the stage names plan, retrieve, reason and reflect. Emit concise observable summaries. Do not serialize hidden prompts, private reasoning or credentials.
- `compare(request, context, evidence)` returns one column per selected document and a cell for every requested dimension and column. Use not_reported with no citation for absent measurements. Include evidence on both sides of a conflict. Distinguish contradiction, assumption_conflict, empirical_disagreement, context_difference and insufficient_evidence. State comparability and propose a controlled test.
- `guide(request, context, evidence)` returns idea_summary, questions with options, hypotheses, experiments and suggested follow-ups. Keep proposals distinct from findings. Prefix experiment IDs with the run ID so checklist updates target one turn.
- The default pipeline emits events as `(name, payload)` tuples, streams sections from complete adapter outputs and terminates with result.ready. A native streaming provider can implement ResearchProvider.run directly and replace its registry entry in main.py. Emit citation.upsert before any referenced ID. The server supplies run.started and terminal events. Do not write HTTP frames or sequence numbers in the adapter.

## Acceptance checks

Run the backend tests from the README and exercise the browser with a separate data directory. Check each document subset, unsupported evidence, contradictory conditions, zero-source ideation and one guided reply. Verify that two subscriptions replay the same sequence and reconnecting with Last-Event-ID skips prior deltas. Confirm cancellation stops visible updates. The server times out a run after 300 seconds. Use asynchronous model calls with bounded timeouts and check cancellation between stages. Move blocking computation to a worker before using large models.

For evaluation, record the dataset version, selected documents, query, provider configuration, retrieval round, support labels, citation accuracy, elapsed time and changes after verification. Do not treat the simulated outcomes as measured algorithm performance.

