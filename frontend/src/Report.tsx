import { useI18n, label, errorMessage, dimensionLabel } from "./i18n";
import { useState, type ReactNode } from "react";
import Markdown from "react-markdown";
import gfm from "remark-gfm";
import math from "remark-math";
import katex from "rehype-katex";
import "katex/dist/katex.min.css";
import {
  Activity,
  ArrowUpRight,
  ChevronDown,
  Check,
  AlertTriangle,
  LoaderCircle,
  RotateCcw,
  ShieldCheck,
  Lightbulb,
  ListChecks,
  Scale,
} from "lucide-react";
import {
  active,
  type Run,
  type Citation,
  type Submit,
  type Experiment,
  type Question,
} from "./api";

function SocraticCard({
  question: q, disabled, answer, citations,
}: {
  question: Question;
  disabled: boolean;
  answer: (text: string) => void;
  citations: ReactNode;
}) {
  const { t } = useI18n();
  const [value, setValue] = useState("");
  return (
    <div className="card">
      <div className="eyebrow">{q.field ? t.researchFields[q.field] : label(t.category, q.category)}</div>
      <h3>{q.question} {citations}</h3>
      <p>{q.purpose}</p>
      <div className="actions">
        {q.options.map((o) => (
          <button className="action" key={o.id} disabled={disabled} onClick={() => answer(o.text)}>
            {o.text} <ArrowUpRight />
          </button>
        ))}
      </div>
      {q.field !== undefined && (
        <form className="socratic-answer" onSubmit={(e) => {
          e.preventDefault();
          if (!disabled && value.trim()) answer(value.trim());
        }}>
          <input aria-label={t.answerField} placeholder={t.answerField} value={value}
            maxLength={2000} onChange={(e) => setValue(e.target.value)} disabled={disabled} />
          <button className="action" disabled={disabled || !value.trim()} type="submit">
            <Check /> {t.confirmAnswer}
          </button>
        </form>
      )}
    </div>
  );
}

interface Props {
  run: Run;
  open: (c: Citation) => void;
  send: Submit;
  check: (e: Experiment) => void;
  disabled: boolean;
}
export default function Report({ run: r, open, send, check, disabled }: Props) {
  const { t } = useI18n();
  const [expanded, toggle] = useState<boolean>();
  const busy = active(r),
    show = expanded ?? busy,
    d = r.result;
  const order = Array.from(
    new Set([
      ...(d?.blocks ?? []).flatMap((b) => b.citation_ids),
      ...(d?.rows ?? []).flatMap((row) =>
        Object.values(row.cells).flatMap((v) => v.citation_ids),
      ),
      ...(d?.questions ?? []).flatMap((q) => q.citation_ids),
      ...(d?.literature_claims ?? []).flatMap((c) => c.citation_ids),
      ...r.citations.map((c) => c.id),
    ]),
  );
  const cite = (ids: string[] = []) =>
    ids.map((id) => {
      const i = order.indexOf(id),
        c = r.citations.find((item) => item.id === id);
      return (
        c && (
          <button
            className="cite"
            key={id}
            title={c.document_title + " · " + t.ref(c.page) + " — " + c.quote}
            onClick={() => open(c)}
          >
            [{i + 1}]
          </button>
        )
      );
    });
  const follow = (q: string) => send(q, r.mode, r);
  return (
    <article className="report">
      <div className="eyebrow">
        {t.mode[r.mode]} <span>·</span>{" "}
        {r.document_ids.length
          ? t.sourceCount(r.document_ids.length)
          : t.noSources}
      </div>
      <h2>{r.query}</h2>
      <section className="timeline">
        <button
          className="flex w-full items-center gap-2"
          onClick={() => toggle(!show)}
          aria-expanded={show}
          title={show ? t.collapse : t.expand}
        >
          {busy ? (
            <LoaderCircle className="animate-spin text-indigo-600" />
          ) : (
            <Activity className="text-indigo-600" />
          )}
          {t.timeline}
          <small className="ml-auto">
            {busy ? t.inProgress : t.steps(r.stages.length)}
          </small>
          <ChevronDown className={show ? "rotate-180" : ""} />
        </button>
        {show && (
          <div className="steps">
            {r.stages.map((s) => (
              <details
                key={s.stage_id}
                open={s.state === "running" || s.state === "gap"}
              >
                <summary>
                  <span className={"step " + s.state}>
                    {s.state === "running" ? (
                      <LoaderCircle className="animate-spin" />
                    ) : s.state === "gap" ? (
                      "!"
                    ) : (
                      <Check />
                    )}
                  </span>
                  <b className="capitalize">{label(t.stage, s.stage)}</b>
                  {["reflect", "retrieve"].includes(s.stage) && (
                    <small>{t.round(s.round)}</small>
                  )}
                  {s.state === "gap" && (
                    <span className="tag warn">{t.gap}</span>
                  )}
                  {s.state === "verified" && (
                    <span className="tag good">{t.verified}</span>
                  )}
                  {s.state === "partially_supported" && (
                    <span className="tag warn">{t.partial}</span>
                  )}
                  <ChevronDown className="ml-auto" />
                </summary>
                <p>
                  {s.summary} {cite(s.citation_ids)}
                </p>
              </details>
            ))}
          </div>
        )}
      </section>
      {r.error && (
        <div className="note warn">{errorMessage(t, r.error.code)}</div>
      )}
      {r.status === "cancelled" && <p>{t.stopped}</p>}
      {d?.blocks?.map((b) =>
        b.type === "heading" ? (
          <h3 key={b.id}>{b.text}</h3>
        ) : (
          <div className="prose" key={b.id}>
            <Markdown
              remarkPlugins={[gfm, math]}
              rehypePlugins={[katex]}
              disallowedElements={["img"]}
            >
              {b.text}
            </Markdown>{" "}
            {cite(b.citation_ids)}
          </div>
        ),
      )}
      {d?.reflection && (
        <div
          className={
            "note " + (d.reflection.status === "verified" ? "good" : "warn")
          }
        >
          <h4>
            <ShieldCheck />
            {t.check} ·{" "}
            {d.reflection.status === "verified" ? t.verified : t.partial}
          </h4>
          {d.reflection.summary}
          {!!d.reflection.limitations.length && (
            <details>
              <summary>{t.dims.Limitations}</summary>
              {d.reflection.limitations.map((x, i) => (
                <p key={x}>
                  {x} {cite(d.reflection!.citation_ids.slice(i, i + 1))}
                </p>
              ))}
            </details>
          )}
        </div>
      )}
      {d?.columns && (
        <>
          <h3>{t.matrix}</h3>
          <div className="matrix">
            <table>
              <thead>
                <tr>
                  <th>{t.dimension}</th>
                  {d.columns.map((c) => (
                    <th key={c.document_id}>{c.title}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {d.rows?.map((row) => (
                  <tr key={row.id}>
                    <th>{dimensionLabel(t, row.label)}</th>
                    {d.columns!.map(({ document_id: id }) => {
                      const cell = row.cells[id];
                      return (
                        <td key={id} className={cell.status}>
                          {cell.status === "not_reported"
                            ? t.cell.not_reported
                            : cell.text}{" "}
                          {cite(cell.citation_ids)}
                          {cell.status !== "not_reported" && (
                            <div>
                              <span
                                className={
                                  "tag " +
                                  (cell.status === "supported"
                                    ? "good"
                                    : "warn")
                                }
                              >
                                {label(t.cell, cell.status)}
                              </span>
                            </div>
                          )}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p>{d.summary}</p>
          {d.conflicts?.map((c) => (
            <section className="card conflict" key={c.id}>
              <span className={"tag " + c.type}>
                <AlertTriangle />
                {label(t.conflict, c.type)}
              </span>
              <h3>{c.title}</h3>
              {c.claims.map((v, i) => (
                <div className="claim" key={v.document_id}>
                  <b>
                    {
                      d.columns?.find((x) => x.document_id === v.document_id)
                        ?.title
                    }
                  </b>{" "}
                  · {v.text} {cite(v.citation_ids)}
                  <button
                    className="link"
                    onClick={() =>
                      open(r.citations.find((x) => x.id === v.citation_ids[0])!)
                    }
                  >
                    {t.evidence} {i ? "B" : "A"} <ArrowUpRight />
                  </button>
                </div>
              ))}
              <p>
                <b className="capitalize">
                  {label(t.comparability, c.comparability)}{" "}
                </b>
                {c.explanation}
              </p>
              <p>{c.suggested_validation}</p>
              <button
                className="action"
                disabled={disabled}
                onClick={() =>
                  send(
                    c.title + t.investigatePrompt,
                    "qa",
                    r,
                    undefined,
                    c.claims.map((v) => v.document_id),
                  )
                }
              >
                {t.investigate} <ArrowUpRight />
              </button>
            </section>
          ))}
        </>
      )}
      {d?.idea_summary && (
        <>
          <h3>{t.direction}</h3>
          <p>{d.idea_summary}</p>
          {d.agent_research_state && (
            <section className="card">
              <h4>{t.researchState}</h4>
              {Object.keys(d.agent_research_state.confirmed).length ? (
                <ul>
                  {Object.entries(d.agent_research_state.confirmed).map(([key, value]) => (
                    <li key={key}><b>{t.researchFields[key] || key}</b> {value}</li>
                  ))}
                </ul>
              ) : <p>{t.noConfirmed}</p>}
              {!!d.agent_research_state.pending.length && (
                <p><small>{t.pendingState} · {d.agent_research_state.pending.map(
                  (key) => t.researchFields[key] || key,
                ).join(" / ")}</small></p>
              )}
            </section>
          )}
          {d.questions?.map((q) => (
            <SocraticCard key={q.id} question={q} disabled={disabled}
              citations={cite(q.citation_ids)} answer={(text) => send(text, "socratic", r, q.id)} />
          ))}
          {!!d.literature_claims?.length && (
            <section className="card">
              <h4>{t.literatureEvidence}</h4>
              {d.ideas_review === "unreviewed" && <p><small>{t.evidenceUnreviewed}</small></p>}
              {d.literature_claims.map((c, i) => (
                <p className="claim" key={i}>{c.text} {cite(c.citation_ids)}</p>
              ))}
            </section>
          )}
          {d.hypotheses?.map((h) => (
            <div className="note lavender" key={h.id}>
              <h4>
                <Lightbulb />
                {t.hypothesis}
              </h4>
              {h.text}
            </div>
          ))}
          {d.experiments && (
            <div className="card">
              <h4>
                <ListChecks />
                {t.checklist}{" "}
                <small className="ml-auto">
                  {d.experiments.filter((e) => e.completed).length} /{" "}
                  {d.experiments.length}
                </small>
              </h4>
              {d.experiments.map((e) => (
                <label className="experiment" key={e.id}>
                  <input
                    type="checkbox"
                    disabled={busy}
                    checked={e.completed}
                    onChange={() => check(e)}
                  />
                  <span>
                    <b
                      className={
                        e.completed ? "line-through text-slate-400" : ""
                      }
                    >
                      {e.title}
                    </b>
                    <br />
                    {e.description}
                    <br />
                    <small>{e.metrics.join(" · ")}</small>
                  </span>
                </label>
              ))}
            </div>
          )}
        </>
      )}
      {!busy && (
        <div className="actions">
          {d?.suggested_followups?.map((q) => (
            <button
              className="action"
              disabled={disabled}
              key={q}
              onClick={() => follow(q)}
            >
              {q}
              <ArrowUpRight />
            </button>
          ))}
          {r.mode === "qa" && r.document_ids.length > 1 && (
            <button
              className="action"
              disabled={disabled}
              onClick={() =>
                send(r.query, "compare", r, undefined, r.document_ids)
              }
            >
              <Scale />
              {t.compareMethods}
            </button>
          )}
          <button
            className="link"
            disabled={disabled}
            onClick={() => send(r.query, r.mode, r, undefined, r.document_ids)}
          >
            <RotateCcw />
            {t.regenerate}
          </button>
        </div>
      )}
    </article>
  );
}
