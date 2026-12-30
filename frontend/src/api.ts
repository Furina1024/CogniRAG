import type { Language } from "./i18n";
type Failure = { code?: string; message: string };
export type UploadResult = {
  filename: string;
  status: string;
  error?: Failure;
};
export class RequestError extends Error {
  constructor(public code: string) {
    super(code);
  }
}
export type Mode = "qa" | "compare" | "socratic";
export interface Paper {
  id: string;
  sample: boolean;
  title: string;
  page_count: number;
  authors: string[];
  year: number;
  status: string;
  progress: number;
  size_bytes: number;
  processing_stage: string;
  error?: Failure;
}
export interface Session {
  id: string;
  title: string;
  default_mode: Mode;
  document_ids: string[];
  updated_at: string;
  run_count: number;
}
export type Box = { x: number; y: number; width: number; height: number };
export type Citation = {
  id: string;
  document_id: string;
  document_title: string;
  page: number;
  quote: string;
  section: string;
  bboxes: Box[];
};
export type Viewer = { paper: Paper; cites: Citation[]; active?: Citation };
export type Stage = {
  stage_id: string;
  stage: string;
  round: number;
  state: string;
  summary: string;
  citation_ids?: string[];
};
type Claim = { text: string; citation_ids: string[] };
export type Block = Claim & { id: string; type: string };
type Column = { document_id: string; title: string };
type Row = {
  id: string;
  label: string;
  cells: Record<string, Claim & { status: string }>;
};
type Conflict = {
  id: string;
  title: string;
  claims: (Claim & { document_id: string })[];
  type: string;
  comparability: string;
  explanation: string;
  suggested_validation: string;
};
export type Question = {
  id: string;
  category: string;
  question: string;
  purpose: string;
  options: { id: string; text: string }[];
  citation_ids: string[];
  field?: string;
};
export type Experiment = {
  id: string;
  title: string;
  description: string;
  completed: boolean;
  metrics: string[];
};
export type Result = {
  mode: Mode;
  blocks?: Block[];
  reflection?: {
    status: string;
    summary: string;
    limitations: string[];
    citation_ids: string[];
  };
  suggested_followups?: string[];
  columns?: Column[];
  rows?: Row[];
  conflicts?: Conflict[];
  summary?: string;
  idea_summary?: string;
  questions?: Question[];
  hypotheses?: { id: string; text: string }[];
  experiments?: Experiment[];
  agent_research_state?: { confirmed: Record<string, string>; pending: string[]; next_question: string };
  literature_claims?: Claim[];
  ideas_review?: string;
};
export type Run = {
  id: string;
  mode: Mode;
  query: string;
  status: string;
  citations: Citation[];
  stages: Stage[];
  result: Result | null;
  error?: Failure;
  document_ids: string[];
  seq: number;
  options: { dimensions: string[]; language?: Language | "en-US" };
};
export type Submit = (
  text: string,
  mode?: Mode,
  parent?: Run,
  question?: string,
  scope?: string[],
) => void;
export const base = "/api/v1";
export const fileUrl = (id: string) => base + "/documents/" + id + "/file";
export async function api<T>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  const response = await fetch(base + path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: JSON.stringify(body),
  });
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok || !data)
    throw new RequestError(data?.error?.code ?? "NETWORK");
  return data as T;
}
export function upload(files: File[], progress: (n: number) => void) {
  return new Promise<UploadResult[]>((resolve, reject) => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    const xhr = new XMLHttpRequest();
    xhr.open("POST", base + "/documents");
    xhr.responseType = "json";
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) progress(Math.round((e.loaded / e.total) * 100));
    };
    xhr.onerror = () => reject(new RequestError("UPLOAD"));
    xhr.onload = () =>
      xhr.response?.items
        ? resolve(xhr.response.items)
        : xhr.onerror?.(new ProgressEvent("error"));
    xhr.send(form);
  });
}
export const active = (r: Run) => ["running", "queued"].includes(r.status);
function upsert<T extends { id: string }>(arr: T[] = [], item: T) {
  return arr.some((v) => v.id === item.id)
    ? arr.map((v) => (v.id === item.id ? item : v))
    : [...arr, item];
}
type Payloads = {
  "run.started": { mode: Mode };
  "stage.started": Stage;
  "stage.progress": Stage;
  "stage.completed": Stage;
  "citation.upsert": Citation;
  "answer.delta": { block_id: string; delta: string; type: string };
  "answer.block.completed": Block;
  "comparison.columns": { columns: Column[] };
  "comparison.row.upsert": Row;
  "conflict.upsert": Conflict;
  "socratic.idea": { idea_summary: string };
  "socratic.question.upsert": Question;
  "experiment.upsert": Experiment;
  "result.ready": Result;
  "run.completed": {};
  "run.failed": { message: string };
  "run.cancelled": {};
};
export function subscribe(
  id: string,
  update: (f: (r: Run) => Run) => void,
  done: () => void,
) {
  const es = new EventSource(base + "/runs/" + id + "/events");
  let stopped = false;
  function listen<K extends keyof Payloads>(
    key: K,
    reduce: (r: Run, p: Payloads[K]) => Partial<Run>,
  ) {
    es.addEventListener(key, (event) => {
      const { seq, payload } = JSON.parse((event as MessageEvent).data);
      update((r) => (seq <= r.seq ? r : { ...r, ...reduce(r, payload), seq }));
    });
  }
  listen("run.started", () => ({ status: "running" }));
  listen("stage.started", (r, p) => ({
    stages: [...r.stages, { ...p, state: "running" }],
  }));
  listen("stage.progress", (r, p) => ({
    stages: r.stages.map((s) => (s.stage_id === p.stage_id ? p : s)),
  }));
  listen("stage.completed", (r, p) => ({
    stages: [...r.stages.filter((s) => s.stage_id !== p.stage_id), p],
  }));
  listen("citation.upsert", (r, p) => ({ citations: upsert(r.citations, p) }));
  function result<K extends keyof Payloads>(
    key: K,
    reducer: (draft: Result, p: Payloads[K]) => Partial<Result>,
  ) {
    listen(key, (r, p) => {
      const draft = r.result || { mode: r.mode };
      return { result: { ...draft, ...reducer(draft, p) } };
    });
  }
  result("answer.delta", (d, p) => ({
    blocks: upsert(d.blocks, {
      id: p.block_id,
      type: p.type,
      text: (d.blocks?.find((b) => b.id === p.block_id)?.text || "") + p.delta,
      citation_ids: [],
    }),
  }));
  result("answer.block.completed", (d, p) => ({ blocks: upsert(d.blocks, p) }));
  result("comparison.columns", (_, p) => p);
  result("comparison.row.upsert", (d, p) => ({ rows: upsert(d.rows, p) }));
  result("conflict.upsert", (d, p) => ({ conflicts: upsert(d.conflicts, p) }));
  result("socratic.idea", (_, p) => p);
  result("socratic.question.upsert", (d, p) => ({
    questions: upsert(d.questions, p),
  }));
  result("experiment.upsert", (d, p) => ({
    experiments: upsert(d.experiments, p),
  }));
  listen("result.ready", (_, p) => ({ result: p }));
  for (const status of ["completed", "cancelled", "failed"] as const) {
    es.addEventListener("run." + status, (e) => {
      const { payload } = JSON.parse((e as MessageEvent).data);

      es.close();
      void reconcile(status, payload);
    });
  }
  async function reconcile(status?: string, error?: Failure) {
    try {
      const snap = await api<Run>("/runs/" + id);
      if (!stopped && !active(snap)) {
        es.close();
        update(() => snap);
        done();
      }
    } catch {
      if (status && !stopped) {
        update((r) => ({
          ...r,
          status,
          error: status === "failed" ? error : undefined,
        }));
        done();
      }
    }
  }
  es.onerror = () => void reconcile();
  const poll = setInterval(() => void reconcile(), 5000);
  return () => {
    stopped = true;
    es.close();
    clearInterval(poll);
  };
}
