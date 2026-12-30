import { useI18n } from "./i18n";
import { useEffect, useRef, useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  Minus,
  Plus,
  Maximize2,
  Minimize2,
  X,
  MoveHorizontal,
  Copy,
  Check,
  ExternalLink,
} from "lucide-react";
import {
  getDocument,
  GlobalWorkerOptions,
  TextLayer,
  type PDFDocumentProxy,
} from "pdfjs-dist";
import worker from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import "pdfjs-dist/web/pdf_viewer.css";
import { fileUrl, type Viewer, type Citation } from "./api";
GlobalWorkerOptions.workerSrc = worker;

function highlightText(layer: HTMLDivElement, quote: string) {
  const chars: { node: Text; offset: number }[] = [];
  let full = "";
  const walk = document.createTreeWalker(layer, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) {
    const node = walk.currentNode as Text;
    for (let i = 0; i < node.length; i++) {
      if (/\s/.test(node.data[i])) continue;
      chars.push({ node, offset: i });
      full += node.data[i];
    }
  }
  const target = quote.replace(/\s/g, ""),
    start = full.indexOf(target);
  if (start < 0 || !target) return false;
  const a = chars[start],
    b = chars[start + target.length - 1];
  const range = document.createRange();
  range.setStart(a.node, a.offset);
  range.setEnd(b.node, b.offset + 1);
  const ref = layer.getBoundingClientRect();
  for (const r of range.getClientRects()) {
    if (!r.width) continue;
    const mark = document.createElement("mark");
    Object.assign(mark.style, {
      left: r.left - ref.left + "px",
      top: r.top - ref.top + "px",
      width: r.width + "px",
      height: r.height + "px",
    });
    layer.parentElement!.append(mark);
  }
  return true;
}
function PDFViewer({
  id,
  page,
  zoom,
  cite,
}: {
  id: string;
  page: number;
  zoom: number;
  cite?: Citation;
}) {
  const { t } = useI18n();
  const area = useRef<HTMLDivElement>(null),
    sheet = useRef<HTMLDivElement>(null);
  const [pdf, setPDF] = useState<PDFDocumentProxy>(),
    [width, resize] = useState(0),
    [message, note] = useState<
      "opening" | "openError" | "locateError" | "renderError" | ""
    >("opening");
  useEffect(() => {
    const observer = new ResizeObserver((e) =>
      resize(Math.floor(e[0].contentRect.width)),
    );
    observer.observe(area.current!);
    const job = getDocument({
      url: fileUrl(id),
      standardFontDataUrl: "/pdf/standard_fonts/",
      cMapUrl: "/pdf/cmaps/",
      cMapPacked: true,
      wasmUrl: "/pdf/wasm/",
      iccUrl: "/pdf/iccs/",
    });
    let live = true;
    job.promise
      .then((p) => {
        if (live) setPDF(p);
      })
      .catch(() => {
        if (live) note("openError");
      });
    return () => {
      live = false;
      void job.destroy();
      observer.disconnect();
    };
  }, [id]);
  useEffect(() => {
    if (!pdf || width < 80) return;
    let stop = false,
      task:
        | ReturnType<Awaited<ReturnType<typeof pdf.getPage>>["render"]>
        | undefined,
      layer: TextLayer | undefined;
    const root = sheet.current!;
    const draw = async () => {
      const p = await pdf.getPage(page);
      if (stop) return;
      const scale = ((width - 36) * zoom) / p.getViewport({ scale: 1 }).width;
      const viewport = p.getViewport({ scale });
      const canvas = document.createElement("canvas");
      const ratio = Math.min(
        2,
        window.devicePixelRatio,
        Math.sqrt(14000000 / (viewport.width * viewport.height)),
      );
      canvas.width = viewport.width * ratio;
      canvas.height = viewport.height * ratio;
      canvas.style.width = "100%";
      canvas.style.height = "100%";
      root.style.width = viewport.width + "px";
      root.style.height = viewport.height + "px";
      root.style.setProperty("--scale-factor", String(scale));
      root.style.setProperty(
        "--total-scale-factor",
        String(scale * p.userUnit),
      );
      root.replaceChildren(canvas);
      note("");
      task = p.render({
        canvas,
        viewport,
        transform: [ratio, 0, 0, ratio, 0, 0],
      });
      await task.promise;
      if (stop) return;
      const text = document.createElement("div");
      text.className = "textLayer";
      root.append(text);
      for (const b of cite?.bboxes ?? []) {
        const m = document.createElement("mark");
        Object.assign(m.style, {
          left: b.x * 100 + "%",
          top: b.y * 100 + "%",
          width: b.width * 100 + "%",
          height: b.height * 100 + "%",
        });
        root.append(m);
      }
      layer = new TextLayer({
        textContentSource: p.streamTextContent(),
        container: text,
        viewport,
      });
      await layer.render();
      if (stop) return;
      if (cite && !cite.bboxes?.length && !highlightText(text, cite.quote))
        note("locateError");
      const mark = root.querySelector("mark");
      if (mark) mark.scrollIntoView({ block: "center", inline: "nearest" });
      else area.current?.scrollTo(0, 0);
    };
    draw().catch(() => {
      if (!stop) note("renderError");
    });
    return () => {
      stop = true;
      task?.cancel();
      layer?.cancel();
    };
  }, [pdf, page, width, zoom, cite]);
  return (
    <div className="paperArea" ref={area}>
      {message && <div className="readerMessage">{t[message]}</div>}
      <div className="sheet" ref={sheet} />
    </div>
  );
}

export default function Reader({
  view,
  close,
  full,
  expand,
}: {
  view: Viewer;
  close: () => void;
  full: boolean;
  expand: () => void;
}) {
  const { t } = useI18n();
  const [copyFailed, failCopy] = useState(false);
  const { paper, cites, active } = view;
  const [page, go] = useState(active?.page || 1),
    [zoom, setZoom] = useState(1),
    [picked, pick] = useState(active),
    [copied, copy] = useState(false);
  useEffect(() => {
    go(active?.page || 1);
    pick(active);
  }, [view, active]);
  function choose(c: Citation) {
    pick(c);
    go(c.page);
  }
  const i = cites.findIndex((c) => c.id === picked?.id);
  return (
    <div className="reader">
      <div className="readerTitle">
        <strong className="truncate" title={paper.title}>
          {paper.title}
        </strong>
        <a
          className="icon ml-auto"
          title={t.original}
          href={fileUrl(paper.id)}
          target="_blank"
          rel="noreferrer"
        >
          <ExternalLink />
        </a>
        <button className="icon" title={t.full} onClick={expand}>
          {full ? <Minimize2 /> : <Maximize2 />}
        </button>
        <button className="icon" title={t.closeViewer} onClick={close}>
          <X />
        </button>
      </div>
      <div className="readerTools">
        <button
          className="icon"
          title={t.prevPage}
          disabled={page <= 1}
          onClick={() => go(page - 1)}
        >
          <ChevronLeft />
        </button>
        <input
          aria-label={t.page}
          key={page}
          type="number"
          min="1"
          max={paper.page_count}
          defaultValue={page}
          onKeyDown={(e) => {
            if (e.key === "Enter") e.currentTarget.blur();
          }}
          onBlur={(e) => {
            const n = Math.max(
              1,
              Math.min(
                paper.page_count,
                Math.floor(Number(e.target.value)) || 1,
              ),
            );
            go(n);
            e.target.value = String(n);
          }}
        />{" "}
        / {paper.page_count}
        <button
          className="icon"
          title={t.nextPage}
          disabled={page >= paper.page_count}
          onClick={() => go(page + 1)}
        >
          <ChevronRight />
        </button>
        <button
          className="icon ml-auto"
          title={t.zoomOut}
          disabled={zoom <= 0.51}
          onClick={() => setZoom(zoom - 0.25)}
        >
          <Minus />
        </button>
        {Math.round(zoom * 100)}%
        <button
          className="icon"
          title={t.zoomIn}
          disabled={zoom >= 3}
          onClick={() => setZoom(zoom + 0.25)}
        >
          <Plus />
        </button>
        <button className="icon" title={t.fit} onClick={() => setZoom(1)}>
          <MoveHorizontal />
        </button>
      </div>
      <PDFViewer
        key={paper.id}
        id={paper.id}
        zoom={zoom}
        page={page}
        cite={picked?.page === page ? picked : undefined}
      />
      {!!cites.length && (
        <div className="quote">
          <div className="flex items-center gap-1">
            <button className="link" onClick={() => choose(picked || cites[0])}>
              {picked
                ? t.evidenceCount(i + 1, cites.length, picked.page)
                : t.showEvidence}
            </button>
            {picked && (
              <button
                className="icon"
                title={t.copy}
                onClick={async () => {
                  try {
                    await navigator.clipboard.writeText(picked.quote);
                    failCopy(false);
                    copy(true);
                    setTimeout(() => copy(false), 1200);
                  } catch {
                    failCopy(true);
                  }
                }}
              >
                {copied ? <Check /> : <Copy />}
              </button>
            )}
            <button
              className="icon ml-auto"
              title={t.prevEvidence}
              onClick={() =>
                choose(cites[(i - 1 + cites.length) % cites.length])
              }
            >
              <ChevronLeft />
            </button>
            <button
              className="icon"
              title={t.nextEvidence}
              onClick={() => choose(cites[(i + 1) % cites.length])}
            >
              <ChevronRight />
            </button>
          </div>
          {copyFailed && <small role="alert">{t.copyFailed}</small>}
          {picked && <p>“{picked.quote}”</p>}
        </div>
      )}
    </div>
  );
}
