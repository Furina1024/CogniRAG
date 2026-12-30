import {
  useI18n,
  type Dictionary,
  sessionTitle,
  label,
  errorMessage,
} from "./i18n";
import { useState } from "react";
import {
  Plus,
  Search,
  FileText,
  ArrowUpRight,
  ArrowRight,
  Trash2,
  UploadCloud,
  RotateCcw,
  PanelLeftClose,
  MessagesSquare,
  Columns3,
  Lightbulb,
  Network,
  HardDrive,
  ChevronRight,
} from "lucide-react";
import { api, type Session, type Paper, type Mode } from "./api";
export const modes = {
  qa: Network,
  compare: Columns3,
  socratic: Lightbulb,
} as const;
export const labels = Object.keys(modes) as Mode[];
export function matches(d: Paper, q: string) {
  return (d.title + " " + d.authors.join(" "))
    .toLowerCase()
    .includes(q.toLowerCase());
}
export function SearchBox({
  q,
  set,
  placeholder,
}: {
  q: string;
  set: (s: string) => void;
  placeholder: string;
}) {
  return (
    <label className="search">
      <Search />
      <input
        type="search"
        value={q}
        placeholder={placeholder}
        onChange={(e) => set(e.target.value)}
      />
    </label>
  );
}
type Data = {
  papers: Paper[];
  sessions: Session[];
  open: (d: Paper) => void;
  restore: (s: Session) => void;
  start: (ids?: string[]) => void;
  add: () => void;
};
type Selection = { ids: string[]; select: (v: string[]) => void };
function entry(t: Dictionary, d: Paper, { ids, select }: Selection) {
  return (
    <input
      type="checkbox"
      aria-label={t.select + d.title}
      disabled={d.status !== "ready"}
      checked={ids.includes(d.id)}
      onChange={(e) =>
        select(
          e.target.checked ? [...ids, d.id] : ids.filter((id) => id !== d.id),
        )
      }
    />
  );
}
function title(t: Dictionary, d: Paper, open: Data["open"]) {
  return (
    <button
      className="paper"
      disabled={d.status !== "ready"}
      title={t.preview + d.title}
      onClick={() => open(d)}
    >
      <span className={"file " + d.id}>
        <FileText />
      </span>
      <span className="min-w-0 flex-1">
        <strong>{d.title}</strong>
        <small>
          {d.authors.length
            ? d.authors[0].split(" ").at(-1) +
              (d.authors.length > 1 ? t.etAl : "") +
              " · " +
              (d.year ?? "")
            : t.pages(d.page_count)}{" "}
          <span className={"state " + d.status}>
            {label(t.status, d.status)}
          </span>
        </small>
      </span>
    </button>
  );
}
export function Sidebar({
  papers,
  sessions,
  ids,
  select,
  start,
  open,
  restore,
  add,
  hide,
  history,
}: Data & Selection & { hide: () => void; history: () => void }) {
  const { t } = useI18n();
  const [q, set] = useState("");
  const list = papers.filter((p) => matches(p, q)),
    ready = list.filter((p) => p.status === "ready").map((p) => p.id);
  const all = ready.length > 0 && ready.every((id) => ids.includes(id));
  return (
    <aside className="sources">
      <div className="flex gap-2">
        <button className="primary flex-1" onClick={() => start()}>
          <Plus />
          {t.newResearch}
        </button>
        <button className="icon mobile" title={t.hide} onClick={hide}>
          <PanelLeftClose />
        </button>
      </div>
      <div className="sectionTitle">
        <h3>{t.sources}</h3>
        <span className="count">{papers.length}</span>
        <button className="icon ml-auto" title={t.add} onClick={add}>
          <Plus />
        </button>
      </div>
      <SearchBox q={q} set={set} placeholder={t.search} />
      <div className="selectLine">
        <span>{t.selected(ids.length)}</span>
        <button
          disabled={!ready.length}
          onClick={() =>
            select(
              all
                ? ids.filter((i) => !ready.includes(i))
                : [...new Set([...ids, ...ready])],
            )
          }
        >
          {all ? t.clear : t.all}
        </button>
      </div>
      <div>
        {list.map((d) => (
          <div className="sourceRow" key={d.id}>
            {title(t, d, open)}
            {entry(t, d, { ids, select })}
          </div>
        ))}
        {!list.length && <p className="muted my-4">{t.noPapers}</p>}
      </div>
      <button className="add" onClick={add}>
        <Plus />
        {t.add}
      </button>
      <div className="sectionTitle recent">
        <h3>{t.recent}</h3>
        <button
          className="icon ml-auto"
          title={t.viewHistory}
          onClick={history}
        >
          <ChevronRight />
        </button>
      </div>
      {sessions.slice(0, 4).map((s) => {
        const Icon =
          s.default_mode === "qa" ? MessagesSquare : modes[s.default_mode];
        return (
          <button key={s.id} className="recentItem" onClick={() => restore(s)}>
            <Icon />
            <span className="truncate">{sessionTitle(t, s.title)}</span>
          </button>
        );
      })}
      {!sessions.length && <small>{t.newSessions}</small>}
      <div className="local">
        <HardDrive />
        {t.local}
      </div>
    </aside>
  );
}
export function Catalog({
  papers,
  sessions,
  open,
  restore,
  start,
  add,
  library,
  refresh,
  remove,
  drop,
  progress,
  onError,
}: Data & {
  library: boolean;
  onError: (e: unknown) => void;
  refresh: () => void;
  remove: (s: Paper | Session) => void;
  drop: (f: File[]) => void;
  progress: number | null;
}) {
  const { t, language } = useI18n();
  const [q, set] = useState(""),
    [status, filter] = useState(""),
    [ids, select] = useState<string[]>([]),
    [drag, over] = useState(false);
  const chosen = ids.filter((id) => papers.some((d) => d.id === id));
  const docs = papers.filter(
    (d) => matches(d, q) && (!status || d.status === status),
  );
  const list = sessions.filter((s) =>
    sessionTitle(t, s.title).toLowerCase().includes(q.toLowerCase()),
  );
  return (
    <main className="catalog">
      <div>
        <div className="flex flex-wrap items-center gap-3 justify-between">
          <h1>{library ? t.library : t.history}</h1>
          <button
            className="primary"
            disabled={library && !chosen.length}
            onClick={() => start(library ? chosen : undefined)}
          >
            {library
              ? t.start + (chosen.length ? " (" + chosen.length + ")" : "")
              : t.newResearch}
            <ArrowRight />
          </button>
        </div>
        {library && (
          <button
            className={"drop " + (drag ? "drag" : "")}
            onClick={add}
            onDragOver={(e) => {
              e.preventDefault();
              over(true);
            }}
            onDragLeave={() => over(false)}
            onDrop={(e) => {
              e.preventDefault();
              over(false);
              drop(Array.from(e.dataTransfer.files));
            }}
          >
            <UploadCloud />
            <strong>
              {t.drop}
              <span>{t.browse}</span>
            </strong>
            <small>{t.limit}</small>
            {progress !== null && <progress max="100" value={progress} />}
          </button>
        )}
        <div className="tools">
          <SearchBox
            q={q}
            set={set}
            placeholder={library ? t.search : t.searchSessions}
          />
          {library && (
            <select
              value={status}
              aria-label={t.statusLabel}
              onChange={(e) => filter(e.target.value)}
            >
              <option value="">{t.statuses}</option>
              {["ready", "queued", "processing", "failed"].map((s) => (
                <option key={s} value={s}>
                  {label(t.status, s)}
                </option>
              ))}
            </select>
          )}
          <small className="ml-auto">
            {library ? t.papers(docs.length) : t.sessions(list.length)}
          </small>
        </div>
        <section>
          {library
            ? docs.map((d) => (
                <div className="record" key={d.id}>
                  {entry(t, d, { ids, select })}
                  {title(t, d, open)}
                  {d.error && (
                    <small>
                      {errorMessage(
                        t,
                        d.error.code === "INVALID_PDF" ? "PARSE" : d.error.code,
                      )}
                    </small>
                  )}
                  {d.status === "ready" ? (
                    <small>
                      {d.sample ? t.sample + " · " : ""}
                      {t.pages(d.page_count)} · {Math.ceil(d.size_bytes / 1024)}{" "}
                      KB
                    </small>
                  ) : d.status === "failed" ? (
                    <button
                      className="link"
                      onClick={async () => {
                        try {
                          await api("/documents/" + d.id + "/retry", "POST");
                          refresh();
                        } catch (e) {
                          onError(e);
                        }
                      }}
                    >
                      <RotateCcw />
                      {t.retry}
                    </button>
                  ) : (
                    <small>
                      {label(t.status, d.processing_stage)} · {d.progress}%
                      <progress max="100" value={d.progress} />
                    </small>
                  )}
                  <button
                    className="icon"
                    title={t.deletePaper}
                    onClick={() => remove(d)}
                  >
                    <Trash2 />
                  </button>
                </div>
              ))
            : list.map((s) => {
                const Icon = modes[s.default_mode];
                return (
                  <div className="record" key={s.id}>
                    <button className="paper" onClick={() => restore(s)}>
                      <span className="file">
                        <Icon />
                      </span>
                      <span>
                        <strong>{sessionTitle(t, s.title)}</strong>
                        <small>
                          {t.mode[s.default_mode]} · {t.turns(s.run_count)} ·{" "}
                          {new Date(s.updated_at).toLocaleString(language, {
                            dateStyle: "medium",
                            timeStyle: "short",
                          })}
                        </small>
                      </span>
                      <ArrowUpRight className="ml-auto" />
                    </button>
                    <button
                      className="icon"
                      title={t.deleteSession}
                      onClick={() => remove(s)}
                    >
                      <Trash2 />
                    </button>
                  </div>
                );
              })}
          {!(library ? docs : list).length && (
            <p className="p-8 text-center muted">
              {library ? t.noPapers : t.noSessions}
            </p>
          )}
        </section>
      </div>
    </main>
  );
}
