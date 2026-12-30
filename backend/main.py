import asyncio
import hashlib
import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import (
    APIRouter,
    FastAPI,
    Header,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from corpus import PAPERS, extract, typeset
from providers.base import Citation, Mode, ResearchContext, ResearchRequest
from providers.hybrid import HybridProvider
from providers.mock import MockProvider
from providers.real import create_real_provider
from cognirag_research_agent.model import ModelError
from store import ROOT, db, emit, fail, get, init, listing, now, save, uid

MODE = os.getenv("COGNIRAG_PROVIDER", "real")
provider = {"mock": MockProvider, "hybrid": HybridProvider, "real": create_real_provider}[
    MODE
]()
SPEED = float(os.getenv("COGNIRAG_SPEED", "0" if MODE == "real" else "1"))
ACTIVE = {"queued", "running", "processing"}
tasks = set()
pdf_pool = ThreadPoolExecutor(max_workers=1)
api = APIRouter(prefix="/api/v1")


def launch(coro):
    t = asyncio.create_task(coro)
    tasks.add(t)
    t.add_done_callback(tasks.discard)


def file(key):
    return ROOT / (key + ".pdf")


def document(key, title, filename, data, authors=None, year=None):
    return dict(
        id=key,
        title=title,
        filename=filename,
        authors=authors or [],
        year=year,
        version=1,
        sample=key in PAPERS,
        page_count=0,
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        created_at=now(),
        status="queued",
        progress=0,
        processing_stage="queued",
        chunk_count=0,
        error=None,
    )


def indexed(c, d, pages, evidence):
    save(
        c,
        "content",
        dict(id="text_" + d["id"], pages=pages, evidence=evidence),
        d["id"],
    )
    d.update(
        status="ready",
        progress=100,
        processing_stage="completed",
        page_count=len(pages),
        chunk_count=sum(bool(p.strip()) for p in pages),
    )
    save(c, "document", d)


def seed():
    with db() as c:
        if get(c, "flag", "seeded", False):
            return False
        for k, p in PAPERS.items():
            path = file(k)
            typeset(path, k)
            d = document(
                k, p["title"], path.name, path.read_bytes(), p["authors"], p["year"]
            )
            indexed(c, d, *extract(path, k))
        save(c, "flag", dict(id="seeded"))
        return True


def progress(c, j, d):
    j.update({k: d[k] for k in ("status", "progress", "error", "processing_stage")})
    emit(
        c,
        j,
        "document."
        + (d["status"] if d["status"] in {"ready", "failed"} else "progress"),
        dict(j),
    )
    save(c, "job", j, d["id"])
    save(c, "document", d)


def queue(c, d):
    j = dict(id=uid("job"), document_id=d["id"], seq=0)
    d.update(
        status="queued",
        progress=0,
        processing_stage="queued",
        error=None,
        job_id=j["id"],
    )
    progress(c, j, d)
    launch(ingest(j["id"]))
    return dict(
        document_id=d["id"], filename=d["filename"], job_id=j["id"], status="queued"
    )


async def ingest(jid):
    with db() as c:
        j = get(c, "job", jid, False)
        if not j:
            return
        key = j["document_id"]
        d = get(c, "document", key)
        d.update(progress=20, status="processing", processing_stage="parsing")
        progress(c, j, d)
    try:
        result = await asyncio.get_running_loop().run_in_executor(
            pdf_pool, extract, file(key), key
        )
        with db() as c:
            d = get(c, "document", key, False)
            if not d:
                return
            d.update(progress=85, processing_stage="indexing")
            progress(c, j, d)
        await asyncio.sleep(0.35 * SPEED)
        with db() as c:
            d = get(c, "document", key, False)
            if not d:
                return
            indexed(c, d, *result)
            progress(c, j, d)
    except Exception:
        with db() as c:
            d = get(c, "document", key, False)
            if d:
                d.update(
                    status="failed",
                    processing_stage="failed",
                    error=dict(
                        code="INVALID_PDF",
                        message="Cannot read this PDF. Check for encryption, damage or more than 1,500 pages.",
                    ),
                )
                progress(c, j, d)


@api.post("/documents", status_code=202)
async def upload(files: list[UploadFile]):
    items = []
    for f in files:
        name = Path(f.filename or "upload.pdf").name
        data = await f.read(50 * 1024**2 + 1)
        await f.close()
        if len(data) > 50 * 1024**2 or b"%PDF-" not in data[:1024]:
            items.append(
                dict(
                    filename=name,
                    status="rejected",
                    document_id=None,
                    job_id=None,
                    error=dict(
                        code="INVALID_PDF", message="Select a valid PDF up to 50 MB."
                    ),
                )
            )
            continue
        key = uid("doc")
        d = document(key, Path(name).stem or name, name, data)
        with db() as c:
            match = next(
                (x for x in listing(c, "document") if x["sha256"] == d["sha256"]), None
            )
            if match:
                items.append(
                    dict(
                        filename=name,
                        status="duplicate",
                        document_id=match["id"],
                        job_id=None,
                    )
                )
            else:
                try:
                    file(key).write_bytes(data)
                    items.append(queue(c, d))
                except OSError:
                    items.append(
                        dict(
                            filename=name,
                            status="rejected",
                            error=dict(
                                code="STORAGE_ERROR",
                                message="Unable to save this file.",
                            ),
                        )
                    )
    return {"items": items}


def page(items, offset, limit):
    return dict(items=items[offset : offset + limit], total=len(items))


Limit = Annotated[int, Query(ge=1, le=1000)]
Offset = Annotated[int, Query(ge=0)]


@api.get("/documents")
async def documents(
    q: str = "", status: str = "", limit: Limit = 100, offset: Offset = 0
):
    with db() as c:
        return page(
            [
                d
                for d in listing(c, "document")
                if (not status or d["status"] == status)
                and q.lower() in (d["title"] + " " + " ".join(d["authors"])).lower()
            ],
            offset,
            limit,
        )


@api.get("/documents/{key}")
async def detail(key: str):
    with db() as c:
        return get(c, "document", key)


class Patch(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    title: str | None = Field(None, min_length=1, max_length=300)


class Metadata(Patch):
    authors: list[str] | None = None
    year: int | None = None


@api.patch("/documents/{key}")
async def edit_doc(key: str, p: Metadata):
    with db() as c:
        d = get(c, "document", key)
        d.update(p.model_dump(exclude_none=True))
        return save(c, "document", d)


def erase(c, key):
    c.execute(
        "DELETE FROM events WHERE id IN (SELECT id FROM entities WHERE owner=? OR id=?)",
        (key, key),
    )
    c.execute("DELETE FROM entities WHERE owner=? OR id=?", (key, key))


@api.delete("/documents/{key}", status_code=204)
async def delete_doc(key: str):
    with db() as c:
        get(c, "document", key)
        if any(
            key in r["document_ids"] and r["status"] in ACTIVE
            for r in listing(c, "run")
        ):
            fail("IN_USE", "Cancel the active run first.", 409)
        for s in listing(c, "session"):
            if key in s["document_ids"]:
                s["document_ids"].remove(key)
                save(c, "session", s)
        erase(c, key)
        file(key).unlink(missing_ok=True)


@api.get("/documents/{key}/file")
async def pdf(key: str):
    d = await detail(key)
    return FileResponse(
        file(key),
        media_type="application/pdf",
        filename=d["filename"],
        content_disposition_type="inline",
    )


@api.post("/documents/{key}/retry", status_code=202)
async def retry(key: str):
    with db() as c:
        d = get(c, "document", key)
        if d["status"] != "failed":
            fail("NOT_FAILED", "Only failed documents can be retried.", 409)
        return queue(c, d)


@api.get("/ingestion-jobs/{key}")
async def job(key: str):
    with db() as c:
        return get(c, "job", key)


class SessionPatch(Patch):
    document_ids: list[str] | None = None
    default_mode: Mode | None = None


def selection(c, keys):
    if len(set(keys)) != len(keys):
        fail("DUPLICATE_ID", "Choose each paper only once.")
    docs = [get(c, "document", k) for k in keys]
    if any(d["status"] != "ready" for d in docs):
        fail("DOCUMENT_NOT_READY", "Select only ready papers.", 409)
    return docs


@api.post("/sessions", status_code=201)
async def create(p: SessionPatch):
    with db() as c:
        selection(c, p.document_ids or [])
        return save(
            c,
            "session",
            dict(
                id=uid("session"),
                title=p.title or "Untitled research",
                document_ids=p.document_ids or [],
                default_mode=p.default_mode or "qa",
                created_at=now(),
                updated_at=now(),
                run_count=0,
            ),
        )


@api.get("/sessions")
async def sessions(q: str = "", limit: Limit = 100, offset: Offset = 0):
    with db() as c:
        return page(
            sorted(
                [s for s in listing(c, "session") if q.lower() in s["title"].lower()],
                key=lambda s: s["updated_at"],
                reverse=True,
            ),
            offset,
            limit,
        )


@api.get("/sessions/{key}")
async def session(key: str):
    with db() as c:
        return get(c, "session", key)


@api.patch("/sessions/{key}")
async def edit_session(key: str, p: SessionPatch):
    with db() as c:
        s = get(c, "session", key)
        selection(c, p.document_ids or [])
        s.update(**p.model_dump(exclude_none=True), updated_at=now())
        return save(c, "session", s)


@api.delete("/sessions/{key}", status_code=204)
async def delete_session(key: str):
    with db() as c:
        get(c, "session", key)
        erase(c, key)


@api.get("/sessions/{key}/messages")
async def messages(key: str):
    with db() as c:
        get(c, "session", key)
        items = []
        for r in listing(c, "run", key):
            items.extend(
                [
                    dict(role="user", content=r["query"], run_id=r["id"]),
                    dict(role="assistant", run_id=r["id"], run=r),
                ]
            )
        return {"items": items}


@api.get("/sessions/{key}/experiments")
async def experiments(key: str):
    with db() as c:
        get(c, "session", key)
        return {
            "items": [
                e
                for r in listing(c, "run", key)
                for e in (r["result"] or {}).get("experiments", [])
            ]
        }


class Toggle(BaseModel):
    completed: bool


@api.patch("/sessions/{key}/experiments/{eid}")
async def toggle(key: str, eid: str, p: Toggle):
    with db() as c:
        get(c, "session", key)
        for r in listing(c, "run", key):
            for e in (r["result"] or {}).get("experiments", []):
                if e["id"] == eid:
                    e["completed"] = p.completed
                    save(c, "run", r)
                    return e
        fail("EXPERIMENT_NOT_FOUND", "Experiment not found.", 404)


def finish(c, r, status, error=None):
    r.update(status=status, finished_at=now(), error=error)
    emit(c, r, "run." + status, error or {"status": status})
    save(c, "run", r)


def verify_refs(data, ids):
    if isinstance(data, dict):
        if not set(data.get("citation_ids", [])) <= ids:
            raise ValueError("Unknown citation")
        for v in data.values():
            verify_refs(v, ids)
    if isinstance(data, list):
        for v in data:
            verify_refs(v, ids)


async def execute(r, req, ctx, speed):
    key = r["id"]
    try:
        with db() as c:
            r = get(c, "run", key, False)
            if not r or r["status"] != "queued":
                return
            r["status"] = "running"
            emit(c, r, "run.started", {"mode": r["mode"]})
            save(c, "run", r)
        async with asyncio.timeout(300):
            async for name, payload in provider.run(req, ctx):
                delay = (
                    0.52
                    if name == "stage.completed"
                    else 0.055
                    if name == "answer.delta"
                    else 0.22
                    if name.endswith("upsert") and name != "citation.upsert"
                    else 0.035
                )
                if speed:
                    await asyncio.sleep(delay * speed)
                with db() as c:
                    if (get(c, "run", key, False) or {}).get("status") != "running":
                        return
                    if name == "stage.started":
                        payload = {**payload, "state": "running"}
                    if name == "citation.upsert":
                        cit = Citation.model_validate(payload)
                        doc = next(
                            d for d in ctx.documents if d["id"] == cit.document_id
                        )
                        if (
                            cit.document_version != doc["version"]
                            or cit.page > doc["page_count"]
                        ):
                            raise ValueError("Invalid citation")
                        payload = cit.model_dump()
                        payload["document_title"] = doc["title"]
                        r["citations"] = [
                            x for x in r["citations"] if x["id"] != cit.id
                        ] + [payload]
                    verify_refs(payload, {x["id"] for x in r["citations"]})
                    if name == "stage.completed":
                        r["stages"].append(payload)
                    if name == "result.ready":
                        if payload["mode"] != r["mode"]:
                            raise ValueError("Wrong mode")
                        r["result"] = payload
                        emit(c, r, name, payload)
                        finish(c, r, "completed")
                        return
                    emit(c, r, name, payload)
                    save(c, "run", r)
            raise ValueError("Missing result")
    except Exception as exc:
        logging.getLogger(__name__).exception("Provider failure")
        error = dict(
            code="INVALID_PROVIDER_OUTPUT",
            message="The provider could not complete this run.",
        )
        if isinstance(exc, NotImplementedError):
            error.update(code="ADAPTER_PENDING", message=str(exc))
        if isinstance(exc, TimeoutError):
            error.update(code="PROVIDER_TIMEOUT", message="The provider timed out.")
        if isinstance(exc, ModelError):
            error.update(code="MODEL_ERROR", message=str(exc))
        with db() as c:
            r = get(c, "run", key, False)
            if r and r["status"] in ACTIVE:
                emit(c, r, "stage.failed", error)
                finish(c, r, "failed", error)


def accepted(r):
    return dict(
        run_id=r["id"],
        session_id=r["session_id"],
        status=r["status"],
        events_url=f"/api/v1/runs/{r['id']}/events",
        created_at=r["created_at"],
    )


async def submit(key, req, token=None, seed_run=False):
    with db() as c:
        s = get(c, "session", key)
        history = listing(c, "run", key)
        if token:
            for old in history:
                if old["token"] == token:
                    if any(old[k] != v for k, v in req.model_dump().items()):
                        fail("KEY_CONFLICT", "Request key already used.", 409)
                    return accepted(old)
        if req.parent_run_id and not any(x["id"] == req.parent_run_id for x in history):
            fail("INVALID_PARENT", "Invalid parent run.")
        if req.options.retrieval_strategy == "graph":
            fail("UNSUPPORTED_STRATEGY", "This retrieval strategy is unavailable.", 422)
        if (
            len(set(req.document_ids))
            < {"qa": 1, "compare": 2, "socratic": 0}[req.mode]
        ):
            fail("INSUFFICIENT_DOCUMENTS", "Select more papers for this mode.", 422)
        if req.mode == "compare" and (
            not req.options.dimensions
            or not all(x.strip() for x in req.options.dimensions)
        ):
            fail("INVALID_DIMENSIONS", "Choose at least one dimension.", 422)
        docs = selection(c, req.document_ids)
        for d in docs:
            d.update(get(c, "content", "text_" + d["id"]) | {"id": d["id"]})
        r = dict(
            **req.model_dump(),
            id=uid("run"),
            session_id=key,
            status="queued",
            token=token,
            created_at=now(),
            seq=0,
            result=None,
            error=None,
            stages=[],
            citations=[],
            document_versions={d["id"]: d["version"] for d in docs},
        )
        save(c, "run", r, key)
        if s["title"] == "Untitled research":
            s["title"] = req.query[:85]
        s.update(
            default_mode=req.mode,
            document_ids=req.document_ids,
            updated_at=now(),
            run_count=len(history) + 1,
        )
        save(c, "session", s)
    coro = execute(
        r, req, ResearchContext(key, r["id"], docs, history), 0 if seed_run else SPEED
    )
    if seed_run:
        await coro
    else:
        launch(coro)
    return accepted(r)


@api.post("/sessions/{key}/runs", status_code=202)
async def run(
    key: str,
    req: ResearchRequest,
    idempotency_key: Annotated[str | None, Header()] = None,
):
    return await submit(key, req, idempotency_key)


@api.get("/runs/{key}")
async def snapshot(key: str):
    with db() as c:
        return get(c, "run", key)


@api.post("/runs/{key}/cancel")
async def cancel(key: str):
    with db() as c:
        r = get(c, "run", key)
        if r["status"] not in ACTIVE:
            fail("RUN_ALREADY_FINISHED", "This run has finished.", 409)
        finish(c, r, "cancelled")
        return r


@api.get("/runs/{key}/citations")
async def citations(key: str) -> dict[str, list[Citation]]:
    return {"items": (await snapshot(key))["citations"]}


@api.get("/runs/{key}/citations/{cid}")
async def citation(key: str, cid: str) -> Citation:
    for item in (await snapshot(key))["citations"]:
        if item["id"] == cid:
            return item
    fail("CITATION_NOT_FOUND", "Citation not found.", 404)


def stream(kind, key, request, after):
    with db() as c:
        get(c, kind, key)
    last = request.headers.get("last-event-id", "0")

    async def generate():
        cursor = max(after, int(last) if re.fullmatch(r"[0-9]{1,12}", last) else 0)
        idle = 0
        while True:
            with db() as c:
                rows = c.execute(
                    "SELECT seq,name,data FROM events WHERE id=? AND seq>? ORDER BY seq",
                    (key, cursor),
                ).fetchall()
                obj = get(c, kind, key, False)
            for cursor, name, data in rows:
                idle = 0
                yield f"id: {cursor}\nevent: {name}\ndata: {data}\n\n"
            if not obj or obj["status"] not in ACTIVE:
                return
            await asyncio.sleep(0.05)
            idle += 1
            if idle >= 300:
                yield ": heartbeat\n\n"
                idle = 0

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@api.get("/runs/{key}/events")
async def events(key: str, request: Request, after: Offset = 0):
    return stream("run", key, request, after)


@api.get("/ingestion-jobs/{key}/events")
async def progress_events(key: str, request: Request, after: Offset = 0):
    return stream("job", key, request, after)


@api.get("/health")
async def health():
    return {"status": "ok", "build": "agent-json-v2",
            "launch_id": os.getenv("COGNIRAG_LAUNCH_ID", "")}


@api.get("/capabilities")
async def capabilities():
    return dict(
        provider=MODE,
        graph=False,
        modes=["qa", "compare", "socratic"],
        demo=MODE != "real",
        sse=True,
    )


@asynccontextmanager
async def lifespan(app):
    init()
    fresh = seed()
    with db() as c:
        for r in listing(c, "run"):
            if r["status"] in ACTIVE:
                finish(
                    c,
                    r,
                    "failed",
                    {
                        "code": "INTERRUPTED",
                        "message": "The local server restarted. Please retry.",
                    },
                )
        for j in listing(c, "job"):
            if j["status"] in ACTIVE:
                launch(ingest(j["id"]))
    if fresh and MODE == "mock":
        for title, mode, q in [
            (
                "Comparing retrieval strategies",
                "compare",
                "Compare the retrieval and feedback mechanisms.",
            ),
            (
                "Evidence reliability in RAG",
                "qa",
                "How do these approaches improve answer reliability?",
            ),
        ]:
            s = await create(SessionPatch(title=title))
            await submit(
                s["id"],
                ResearchRequest(query=q, mode=mode, document_ids=list(PAPERS)),
                seed_run=True,
            )
    yield
    for t in list(tasks):
        t.cancel()


app = FastAPI(
    title="CogniRAG", version="1.0", lifespan=lifespan, max_body_size=260 * 1024**2
)
app.include_router(api)


@app.exception_handler(HTTPException)
async def error_handler(request, e):
    return JSONResponse(
        dict(error=e.detail, request_id=uid("req")), status_code=e.status_code
    )


@app.exception_handler(RequestValidationError)
async def invalid(request, e):
    return JSONResponse(
        dict(
            error=dict(
                code="INVALID_REQUEST",
                message=e.errors()[0]["msg"],
                retryable=False,
                details={},
            ),
            request_id=uid("req"),
        ),
        status_code=422,
    )
