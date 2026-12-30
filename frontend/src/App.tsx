import { useEffect, useState, useRef, lazy, Suspense } from "react";
import {
  LanguageProvider,
  LanguageSwitch,
  useI18n,
  label,
  errorMessage,
  sessionTitle,
  dimensionLabel,
  untitled,
} from "./i18n";
import { RequestError, type UploadResult } from "./api";
import { createRoot } from "react-dom/client";
import {
  ArrowUpRight,
  ArrowUp,
  LayoutDashboard,
  History,
  Library,
  FlaskConical,
  CircleHelp,
  PanelLeft,
  PanelRight,
  Pencil,
  Files,
  Plus,
  Layers3,
  ShieldCheck,
  Lightbulb,
  X,
  Square,
  Paperclip,
  MoveRight,
} from "lucide-react";
import "@fontsource-variable/inter/index.css";
import "@fontsource-variable/source-serif-4/index.css";
import {
  api,
  active,
  upload,
  subscribe,
  type Run,
  type Session,
  type Paper,
  type Citation,
  type Viewer,
  type Mode,
  type Submit,
  type Experiment,
} from "./api";
import { Catalog, Sidebar, labels, modes } from "./Sources";
import { Illustration } from "./Art";
import "./style.css";

const Reader = lazy(() => import("./Reader"));
const Report = lazy(() => import("./Report"));
const routes = [
  ["workspace", LayoutDashboard],
  ["library", Library],
  ["history", History],
] as const;
const minimum = { qa: 1, compare: 2, socratic: 0 };
const defaultDims = [
  "Method",
  "Dataset",
  "Metrics",
  "Findings",
  "Limitations",
  "Latency",
];
function path() {
  return location.pathname.slice(1);
}
type Notice = { code: string } | { uploads: UploadResult[] };
function App() {
  const { language, t } = useI18n();
  const [route, navigate] = useState(path),
    [papers, docs] = useState<Paper[]>([]),
    [sessions, historyList] = useState<Session[]>([]);
  const [session, setSession] = useState<Session>(),
    [runs, setRuns] = useState<Run[]>([]),
    [ids, select] = useState<string[]>([]),
    [mode, setMode] = useState<Mode>("qa");
  const [view, show] = useState<Viewer>(),
    [full, expand] = useState(false),
    [width, size] = useState(42),
    [sidebar, side] = useState(innerWidth > 850),
    [narrow, small] = useState(innerWidth <= 1200);
  const [title, rename] = useState(untitled),
    [editing, edit] = useState(false),
    [text, write] = useState(""),
    [dims, dimensions] = useState(defaultDims),
    [dim, dimension] = useState("");
  const [issue, inform] = useState<Notice>(),
    [progress, setProgress] = useState<number | null>(null),
    [help, guide] = useState(false),
    [provider, model] = useState("mock"),
    [loading, load] = useState(false);
  const area = useRef<HTMLDivElement>(null),
    picker = useRef<HTMLInputElement>(null),
    input = useRef<HTMLTextAreaElement>(null),
    stick = useRef(true),
    epoch = useRef(0);
  const live = runs.find(active),
    busy = !!live || loading,
    isWork = route === "workspace",
    visible = sidebar && (!view || !narrow);
  const selected = papers.filter((p) => ids.includes(p.id));
  const general = mode === "socratic" && !ids.length;
  const invalid =
    ids.length < minimum[mode]
      ? t.minimum(minimum[mode])
      : mode === "compare" && !dims.length
        ? t.requiredDimension
        : "";
  function alertError(e: unknown) {
    inform({
      code:
        e instanceof RequestError
          ? e.code
          : e instanceof TypeError
            ? "NETWORK"
            : "REQUEST",
    });
  }
  async function refresh() {
    try {
      const [d, s] = await Promise.all([
        api<{ items: Paper[] }>("/documents?limit=1000"),
        api<{ items: Session[] }>("/sessions?limit=1000"),
      ]);
      docs(d.items);
      historyList(s.items);
      return d.items;
    } catch (e) {
      alertError(e);
      return [];
    }
  }
  function close() {
    show(undefined);
    expand(false);
  }
  function go(page: string, id = session?.id) {
    const dest =
      "/" + page + (page === "workspace" && id ? "?session=" + id : "");
    if (location.pathname + location.search !== dest)
      history.pushState(null, "", dest);
    navigate(page);
    close();
    if (innerWidth <= 850) side(false);
  }
  function reset(scope: string[]) {
    ++epoch.current;
    load(false);
    setSession(undefined);
    rename(untitled);
    setMode("qa");
    select(scope);
    setRuns([]);
    write("");
    edit(false);
    dimensions(defaultDims);
    dimension("");
    stick.current = true;
  }
  function start(scope?: string[]) {
    reset(scope ?? papers.filter((d) => d.sample).map((p) => p.id));
    go("workspace", "");
  }
  async function restore(s: Session) {
    reset(s.document_ids);
    go("workspace", s.id);
    load(true);
    const ticket = epoch.current;
    try {
      const v = await api<{ items: { run?: Run }[] }>(
        "/sessions/" + s.id + "/messages",
      );
      if (epoch.current !== ticket) return;
      const all = v.items.flatMap((m) => (m.run ? [m.run] : []));
      setSession(s);
      rename(s.title);
      setMode(s.default_mode);
      dimensions(all.at(-1)?.options.dimensions || defaultDims);
      setRuns(
        all.map((r) =>
          active(r)
            ? { ...r, seq: 0, citations: [], stages: [], result: null }
            : r,
        ),
      );
    } catch (e) {
      alertError(e);
    } finally {
      if (epoch.current === ticket) load(false);
    }
  }
  useEffect(() => {
    if (!routes.some((r) => r[0] === path())) {
      history.replaceState(null, "", "/workspace");
      navigate("workspace");
    }
    async function init() {
      const page = path(),
        sid = new URLSearchParams(location.search).get("session");
      navigate(page);
      close();
      const list = await refresh();
      if (sid && page === "workspace") {
        try {
          await restore(await api<Session>("/sessions/" + sid));
          return;
        } catch (e) {
          alertError(e);
        }
      }
      if (page === "workspace" || !sid)
        reset(list.filter((p) => p.sample).map((p) => p.id));
    }
    void init();
    api<{ provider: string }>("/capabilities")
      .then((v) => model(v.provider))
      .catch(alertError);
    let mobile = innerWidth <= 850;
    function resize() {
      small(innerWidth <= 1200);
      const next = innerWidth <= 850;
      if (next !== mobile) side(!next);
      mobile = next;
    }
    function key(e: KeyboardEvent) {
      if (e.key === "Escape") {
        close();
        guide(false);
        if (innerWidth <= 850) side(false);
      }
    }
    window.addEventListener("popstate", init);
    window.addEventListener("resize", resize);
    window.addEventListener("keydown", key);
    return () => {
      window.removeEventListener("popstate", init);
      window.removeEventListener("resize", resize);
      window.removeEventListener("keydown", key);
    };
  }, []);
  useEffect(() => {
    if (issue) {
      const t = setTimeout(() => inform(undefined), 6000);
      return () => clearTimeout(t);
    }
  }, [issue]);
  const indexing = papers.some((d) =>
    ["queued", "processing"].includes(d.status),
  );
  useEffect(() => {
    if (indexing) {
      const t = setInterval(refresh, 300);
      return () => clearInterval(t);
    }
  }, [indexing]);
  useEffect(() => {
    if (!live) return;
    return subscribe(
      live.id,
      (f) => setRuns((old) => old.map((r) => (r.id === live.id ? f(r) : r))),
      () => void refresh(),
    );
  }, [live?.id]);
  useEffect(() => {
    const el = area.current;
    if (!el || !runs.length) return;
    const scroll = () => {
      if (live) {
        if (stick.current) el.scrollTop = el.scrollHeight;
        return;
      }
      const last = el.querySelector<HTMLElement>(".report:last-child");
      if (last) {
        if (stick.current) el.scrollTop = last.offsetTop;
        watch.disconnect();
      }
    };
    const watch = new ResizeObserver(scroll);
    if (el.firstElementChild) watch.observe(el.firstElementChild);
    scroll();
    return () => watch.disconnect();
  }, [runs.length, route, live?.id]);
  useEffect(() => {
    const el = input.current;
    if (el) {
      el.style.height = "auto";
      el.style.height = el.scrollHeight + "px";
    }
  }, [text, route]);
  const send: Submit = async (
    question,
    next = mode,
    parent = runs.at(-1),
    response,
    scope = ids,
  ) => {
    const query = question.trim();
    if (!query || busy) return;
    if (scope.length < minimum[next] || (next === "compare" && !dims.length)) {
      inform({
        code:
          scope.length < minimum[next]
            ? "INSUFFICIENT_DOCUMENTS"
            : "INVALID_DIMENSIONS",
      });
      return;
    }
    load(true);
    const ticket = epoch.current;
    try {
      const s =
        session ||
        (await api<Session>("/sessions", "POST", {
          title,
          document_ids: scope,
          default_mode: next,
        }));
      if (ticket !== epoch.current) return;
      setSession(s);
      const data = {
        query,
        mode: next,
        document_ids: scope,
        parent_run_id: parent?.id,
        options: {
          language,
          dimensions: dims,
          response_to_question_id: response,
        },
      };
      const { run_id } = await api<{ run_id: string }>(
        "/sessions/" + s.id + "/runs",
        "POST",
        data,
      );
      if (ticket !== epoch.current) return;
      if (path() === "workspace")
        history.replaceState(null, "", "/workspace?session=" + s.id);
      if (title === untitled) rename(query.slice(0, 85));
      stick.current = true;
      setMode(next);
      select(scope);
      write("");
      setRuns((old) => [
        ...old,
        {
          ...data,
          id: run_id,
          status: "queued",
          citations: [],
          result: null,
          stages: [],
          seq: 0,
        },
      ]);
      void refresh();
    } catch (e) {
      alertError(e);
    } finally {
      if (ticket === epoch.current) load(false);
    }
  };
  async function check(e: Experiment) {
    try {
      const saved = await api<Experiment>(
        "/sessions/" + session!.id + "/experiments/" + e.id,
        "PATCH",
        { completed: !e.completed },
      );
      setRuns((old) =>
        old.map((r) =>
          r.result?.experiments
            ? {
                ...r,
                result: {
                  ...r.result,
                  experiments: r.result.experiments.map((x) =>
                    x.id === e.id ? saved : x,
                  ),
                },
              }
            : r,
        ),
      );
    } catch (e) {
      alertError(e);
    }
  }
  function open(d?: Paper, active?: Citation, r = runs.at(-1)) {
    if (live) stick.current = false;
    if (!d) {
      inform({ code: "DOCUMENT_NOT_FOUND" });
      return;
    }
    show({
      paper: d,
      active,
      cites: r?.citations.filter((c) => c.document_id === d.id) || [],
    });
    if (innerWidth <= 850) side(false);
  }
  async function remove(item: Paper | Session) {
    const doc = "page_count" in item;
    if (!confirm(doc ? t.removeDoc : t.removeSession)) return;
    try {
      await api((doc ? "/documents/" : "/sessions/") + item.id, "DELETE");
      if (doc) {
        select(ids.filter((id) => id !== item.id));
        if (view?.paper.id === item.id) close();
      } else if (session?.id === item.id) reset(ids);
      await refresh();
    } catch (e) {
      alertError(e);
    }
  }
  async function drop(files: File[]) {
    if (!files.length) return;
    setProgress(0);
    try {
      const results = await upload(files, setProgress);
      inform({ uploads: results });
      await refresh();
    } catch (e) {
      alertError(e);
    } finally {
      setProgress(null);
    }
  }
  async function updateTitle(v: string) {
    edit(false);
    if (!v.trim()) return;
    rename(v.trim());
    if (session)
      try {
        await api("/sessions/" + session.id, "PATCH", { title: v.trim() });
        await refresh();
      } catch (e) {
        alertError(e);
      }
  }
  function addDim() {
    const v = dim.trim();
    if (
      v &&
      !dims.some(
        (x) =>
          dimensionLabel(t, x).toLowerCase() ===
          dimensionLabel(t, v).toLowerCase(),
      ) &&
      dims.length < 16
    )
      dimensions([...dims, v]);
    dimension("");
  }
  const shared = {
    papers,
    sessions,
    open,
    restore,
    start,
    add: () => picker.current?.click(),
  };
  return (
    <>
      <header>
        <button className="brand" onClick={() => go("workspace")}>
          <img src="/mark.svg" alt="" />
          CogniRAG
        </button>
        <nav>
          {routes.map(([p, Icon]) => (
            <button
              key={p}
              onClick={() => go(p)}
              className={route === p ? "current" : ""}
            >
              <Icon />
              {t[p]}
            </button>
          ))}
        </nav>
        <button className="demo" onClick={() => guide(true)}>
          <FlaskConical />
          {provider === "mock"
            ? t.mock
            : provider === "hybrid"
              ? t.hybrid
              : t.real}
        </button>
        <LanguageSwitch />
        <button
          className="icon help"
          title={t.help}
          onClick={() => guide(true)}
        >
          <CircleHelp />
        </button>
      </header>
      <input
        hidden
        type="file"
        multiple
        accept="application/pdf,.pdf"
        ref={picker}
        onChange={(e) => {
          void drop(Array.from(e.target.files || []));
          e.target.value = "";
        }}
      />
      <div className={"body " + (isWork ? "" : "listing")}>
        {isWork ? (
          <>
            {visible && (
              <>
                <button
                  className="shade"
                  aria-label={t.hide}
                  onClick={() => side(false)}
                />
                <Sidebar
                  {...shared}
                  ids={ids}
                  select={select}
                  hide={() => side(false)}
                  history={() => go("history")}
                />
              </>
            )}
            <main className="work">
              <div className="workbar">
                <button
                  className="icon"
                  title={t.toggle}
                  onClick={() => {
                    if (narrow) close();
                    side(!visible);
                  }}
                >
                  <PanelLeft />
                </button>
                <div className="divider" />
                {editing ? (
                  <input
                    className="name"
                    autoFocus
                    maxLength={300}
                    aria-label={t.rename}
                    defaultValue={sessionTitle(t, title)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && !e.nativeEvent.isComposing)
                        e.currentTarget.blur();
                      if (e.key === "Escape") edit(false);
                    }}
                    onBlur={(e) =>
                      e.target.value === sessionTitle(t, title)
                        ? edit(false)
                        : updateTitle(e.target.value)
                    }
                  />
                ) : (
                  <button
                    className="title"
                    title={t.rename}
                    onClick={() => edit(true)}
                  >
                    <span className="truncate">{sessionTitle(t, title)}</span>
                    <Pencil />
                  </button>
                )}
                <button
                  className="evidence ml-auto"
                  disabled={!papers.some((p) => p.status === "ready")}
                  onClick={() =>
                    view
                      ? close()
                      : open(
                          selected[0] ||
                            papers.find((d) => d.status === "ready"),
                        )
                  }
                >
                  <PanelRight />
                  {t.evidence}
                </button>
              </div>
              <div className="modes">
                {labels.map((k) => {
                  const Icon = modes[k];
                  return (
                    <button
                      key={k}
                      className={mode === k ? "selected" : ""}
                      onClick={() => setMode(k)}
                    >
                      <Icon />
                      {t.mode[k]}
                    </button>
                  );
                })}
              </div>
              {mode === "compare" && (
                <div className="dimensions">
                  <b>{t.dimensions}</b>
                  {dims.map((x) => (
                    <button
                      key={x}
                      onClick={() => dimensions(dims.filter((v) => v !== x))}
                    >
                      {dimensionLabel(t, x)}
                      <X />
                    </button>
                  ))}
                  <label>
                    <Plus />
                    <input
                      placeholder={t.addDimension}
                      value={dim}
                      maxLength={45}
                      onChange={(e) => dimension(e.target.value)}
                      onBlur={addDim}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && !e.nativeEvent.isComposing)
                          addDim();
                      }}
                    />
                  </label>
                </div>
              )}
              <div
                ref={area}
                className="scroll"
                onScroll={(e) => {
                  const el = e.currentTarget;
                  if (live)
                    stick.current =
                      el.scrollHeight - el.clientHeight - el.scrollTop < 60;
                }}
              >
                {runs.length ? (
                  <div className="transcript">
                    <Suspense fallback={<p>{t.loading}</p>}>
                      {runs.map((r) => (
                        <Report
                          key={r.id}
                          run={r}
                          open={(c) =>
                            open(
                              papers.find((d) => d.id === c.document_id),
                              c,
                              r,
                            )
                          }
                          send={send}
                          check={check}
                          disabled={busy}
                        />
                      ))}
                    </Suspense>
                  </div>
                ) : (
                  <div className="welcome">
                    <Illustration />
                    <h1>{t.heading[mode]}</h1>
                    <p>{general ? t.general : t.intro[mode]}</p>
                    <div className="suggestions">
                      {t.examples[mode].map((q, i) => {
                        const Icon = [Layers3, ShieldCheck, Lightbulb][i];
                        return (
                          <button
                            key={q}
                            disabled={!!invalid || busy}
                            onClick={() => send(q)}
                          >
                            <span>
                              <Icon />
                            </span>
                            {q}
                            <ArrowUpRight className="ml-auto" />
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>
              <div className="composerArea">
                {selected.some((p) => !p.sample) && provider !== "real" && (
                  <small className="scope">{t.scope}</small>
                )}
                <div className="composer">
                  <textarea
                    ref={input}
                    rows={1}
                    aria-label={t.question}
                    placeholder={
                      runs.length && mode === runs.at(-1)?.mode
                        ? t.follow
                        : t.placeholder[mode]
                    }
                    value={text}
                    maxLength={6000}
                    onChange={(e) => write(e.target.value)}
                    onKeyDown={(e) => {
                      if (
                        e.key === "Enter" &&
                        !e.shiftKey &&
                        !e.nativeEvent.isComposing
                      ) {
                        e.preventDefault();
                        send(text);
                      }
                    }}
                  />
                  <div className="composeTools">
                    <button
                      className="icon"
                      title={t.upload}
                      onClick={shared.add}
                    >
                      <Paperclip />
                    </button>
                    <div className="divider" />
                    <button
                      className="selection"
                      onClick={() => {
                        if (narrow) close();
                        side(!visible);
                      }}
                    >
                      <Files />
                      {general ? t.openInquiry : t.sourceCount(ids.length)}
                    </button>
                    <small className="ml-auto">
                      {invalid || (live ? t.generating : t.enter)}
                    </small>
                    {live ? (
                      <button
                        className="send"
                        title={t.stop}
                        onClick={() =>
                          api("/runs/" + live.id + "/cancel", "POST").catch(
                            alertError,
                          )
                        }
                      >
                        <Square fill="currentColor" />
                      </button>
                    ) : (
                      <button
                        className="send"
                        title={t.send}
                        disabled={busy || !!invalid || !text.trim()}
                        onClick={() => send(text)}
                      >
                        <ArrowUp />
                      </button>
                    )}
                  </div>
                </div>
                <div className="footnote">
                  {provider === "mock" ? t.demoFoot : t.foot}
                </div>
              </div>
            </main>
          </>
        ) : (
          <Catalog
            key={route}
            {...shared}
            library={route === "library"}
            refresh={refresh}
            progress={progress}
            drop={drop}
            remove={remove}
            onError={alertError}
          />
        )}
        {view && (
          <div
            className={"readerWrap " + (full ? "full" : "")}
            style={{ width: width + "%" }}
          >
            <div
              className="split"
              onPointerDown={(e) =>
                e.currentTarget.setPointerCapture(e.pointerId)
              }
              onPointerMove={(e) => {
                if (e.currentTarget.hasPointerCapture(e.pointerId))
                  size(
                    Math.min(
                      62,
                      Math.max(
                        30,
                        ((innerWidth - e.clientX) * 100) / innerWidth,
                      ),
                    ),
                  );
              }}
            />
            <Suspense fallback={<p className="p-6">{t.loadPDF}</p>}>
              <Reader
                view={view}
                close={close}
                full={full}
                expand={() => expand(!full)}
              />
            </Suspense>
          </div>
        )}
      </div>
      {(progress !== null || issue) && (
        <button
          className="toast"
          role="status"
          onClick={() => inform(undefined)}
        >
          {progress !== null
            ? t.uploading + " · " + progress + "%"
            : issue &&
              ("code" in issue
                ? errorMessage(t, issue.code)
                : issue.uploads
                    .map(
                      (x) =>
                        x.filename +
                        " — " +
                        (x.error
                          ? errorMessage(t, x.error.code)
                          : label(t.status, x.status)),
                    )
                    .join(" · "))}
          <X />
        </button>
      )}
      {help && (
        <div className="modal" onClick={() => guide(false)}>
          <section onClick={(e) => e.stopPropagation()}>
            <button
              className="icon float-right"
              aria-label={t.close}
              onClick={() => guide(false)}
            >
              <X />
            </button>
            <h2>{t.helpTitle}</h2>
            <p>{t.help1}</p>
            <p>{t.help2}</p>
            <p>{t.help3}</p>
            <p>{t.help4}</p>
            <button className="primary" onClick={() => guide(false)}>
              {t.back} <MoveRight />
            </button>
          </section>
        </div>
      )}
    </>
  );
}
createRoot(document.getElementById("root")!).render(
  <LanguageProvider>
    <App />
  </LanguageProvider>,
);
