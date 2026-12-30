"""Original teaching papers. Facts and simulated measurements are authored here once."""

from pathlib import Path

import pymupdf as fitz
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen.canvas import Canvas

PAPERS = {
    "rag": dict(
        name="RAG",
        title="Retrieval-Augmented Generation for Evidence-Based QA",
        authors=["Mira Chen", "Leon Park"],
        year=2023,
        method="RAG retrieves a fixed set of five passages before drafting an answer and keeps that set unchanged during generation.",
        assumption="The first retrieval pass is assumed to contain enough evidence for every factual claim.",
        question="Can a larger initial context improve evidence coverage without changing the generator?",
        design="We vary the number of passages from one to five while holding the query, decoder and ranking function fixed. The decoder sees each passage once, in descending order of relevance. No subsequent search is permitted.",
        dataset="The evaluation uses 120 simulated single-hop questions about scientific abstracts.",
        metrics="We measure the fraction of answers for which all factual claims have supporting passages.",
        findings="Increasing the retrieval depth from one to five passages raised full support from 60% to 75% in the simulation.",
        limitations="Additional passages cannot correct a ranking error when the relevant document is absent from the candidate pool.",
        future="An adaptive policy could use uncertainty about individual claims to trigger a second search.",
        control="One passage",
        treatment="Five passages",
        scores=[60, 75],
        flow=["Encode query", "Rank passages", "Generate once"],
    ),
    "selfrag": dict(
        name="Self-RAG",
        title="Self-RAG: Adaptive Retrieval and Self-Critique",
        authors=["Elias Morgan", "Nadia Singh"],
        year=2024,
        method="Self-RAG checks each draft claim against its evidence and requests new passages when support is weak.",
        assumption="The critic must distinguish missing evidence from a poorly phrased but supported claim.",
        question="Does a targeted second search improve support for answers that require multiple facts?",
        design="We split the draft into atomic claims. A critic assigns each claim a support label. The weakest claim becomes a new query, after which the generator revises only the affected span. We allow one additional retrieval step.",
        dataset="The evaluation uses 100 simulated two-hop questions with distractor passages.",
        metrics="We measure full answer support after the last revision and record the number of retrieval calls.",
        findings="A targeted second search increased fully supported answers from 62% to 81% on the simulated two-hop set.",
        limitations="A miscalibrated critic may accept an unsupported claim or repeatedly retrieve irrelevant passages.",
        future="A matched-budget comparison could separate the benefit of critique from the value of extra retrieval.",
        control="Single search",
        treatment="Adaptive search",
        scores=[62, 81],
        flow=["Draft claim", "Assess support", "Search and revise"],
    ),
    "reflexion": dict(
        name="Reflexion",
        title="Reflexion: Learning from Verbal Feedback",
        authors=["Avery Patel", "Jon Bell"],
        year=2024,
        method="Reflexion stores verbal feedback from a failed attempt in memory and uses it to guide the next attempt.",
        assumption="Feedback from a previous attempt is assumed to transfer to the next decision.",
        question="Can a short record of earlier mistakes prevent repeated errors across attempts?",
        design="A reviewer identifies a failed decision and writes a short corrective note. On the next attempt the agent receives that note alongside the original task. We keep the evidence pool fixed to isolate the effect of memory.",
        dataset="The evaluation uses 80 simulated evidence selection tasks with two attempts per task.",
        metrics="We report task success on the second attempt using a prespecified evidence selection rubric.",
        findings="Verbal memory improved second-attempt success from 50% to 70% in the simulated tasks.",
        limitations="An inaccurate memory can reinforce the original error even when reliable evidence is available.",
        future="A study with deliberately corrupted notes could measure sensitivity to misleading feedback.",
        control="No memory",
        treatment="Verbal memory",
        scores=[50, 70],
        flow=["Attempt task", "Record feedback", "Retry with memory"],
    ),
}
SECTIONS = [
    ("Abstract", ["question"]),
    ("Methodology", ["method", "assumption"]),
    ("Experiments", ["dataset", "metrics", "findings"]),
    ("Limitations", ["limitations", "future"]),
]
INK = "#18263E"
VIOLET = "#4741BD"
MUTED = "#50637E"


def typeset(path: Path, key: str):
    p = PAPERS[key]
    c = Canvas(str(path), pagesize=(560, 744), invariant=True)
    c.setTitle(p["title"])
    c.setAuthor(", ".join(p["authors"]))

    def text(y, s, size=13, font="Times-Roman", x=50, color=INK, width=460):
        c.setFillColor(HexColor(color))
        c.setFont(font, size)
        for line in simpleSplit(s, font, size, width):
            c.drawString(x, 744 - y, line)
            y += size * 1.44
        return y

    def label(y, s):
        return text(y, s.upper(), 9, "Helvetica-Bold", color=VIOLET)

    def rect(x, y, w, h, color):
        c.setFillColor(HexColor(color))
        c.rect(x, 744 - y - h, w, h, stroke=0, fill=1)

    for i, (section, _) in enumerate(SECTIONS, 1):
        label(
            36,
            "CogniRAG    /    Research notes                                      "
            + p["name"],
        )
        rect(50, 48, 460, 1, "#D6D9EC")
        rect(50, 690, 460, 1, "#D6D9EC")
        text(
            711,
            f"Teaching paper    /    Simulated data    /    {p['year']}",
            9,
            "Helvetica",
            color=MUTED,
        )
        text(711, f"0{i}   /   04", 9, "Helvetica-Bold", x=469)
        if i == 1:
            y = text(105, p["title"], 27, "Times-Bold")
            text(y + 4, "   and   ".join(p["authors"]), 13, "Times-Italic")
            label(230, "Abstract")
            y = text(258, p["question"] + " " + p["design"])
            y = text(
                y + 12,
                p["findings"]
                + " We interpret this contrast as a diagnostic of the intervention within the specified task setting.",
            )
            label(y + 30, "1    /    Motivation")
            text(
                y + 58,
                "A fluent response may conceal a failure to locate or interpret evidence. We study a controlled change to the decision process and ask which errors remain after that intervention. The comparison uses paired inputs so that differences in question difficulty do not drive the observed pattern.",
            )
            rect(50, 588, 460, 65, "#F1F2FC")
            text(613, "Scope of this study", 11, "Helvetica-Bold", 65, VIOLET)
            text(
                635,
                "This fictional study illustrates a research design. All results are simulated.",
                11,
                "Times-Roman",
                65,
            )
        else:
            text(105, f"{i}    {section}", 25, "Times-Bold")
            if i == 2:
                label(155, "2.1    /    Intervention")
                y = text(184, p["method"])
                text(y + 8, p["design"])
                for j, s in enumerate(p["flow"]):
                    x = 50 + 158 * j
                    rect(x, 342, 144, 62, "#EEF0FF")
                    text(363, "0" + str(j + 1), 9, "Helvetica-Bold", x + 12, VIOLET)
                    text(386, s, 11, "Helvetica-Bold", x + 12)
                text(
                    429,
                    "Figure 1.    Decision sequence for the intervention condition.",
                    11,
                    "Times-Italic",
                )
                label(480, "2.2    /    Working assumption")
                y = text(509, p["assumption"])
                text(
                    y + 12,
                    "We log the input, the selected passages and the final decision for each case. A paired control receives the same initial information. Separating the two records allows a reviewer to trace each change to a specific step in the procedure.",
                )
            if i == 3:
                label(155, "3.1    /    Evaluation protocol")
                y = text(184, p["dataset"])
                y = text(y + 8, p["metrics"])
                text(
                    y + 8,
                    "Each case enters both conditions. A reviewer scores the final output without seeing the condition label. We aggregate binary decisions over the full set.",
                )
                for j, s in enumerate(p["scores"]):
                    y = 354 + 40 * j
                    text(y, p[["control", "treatment"][j]], 11, "Helvetica")
                    rect(180, y - 12, 275, 15, "#F1F2FA")
                    rect(180, y - 12, 2.75 * s, 15, [MUTED, VIOLET][j])
                    text(y, str(s) + "%", 11, "Helvetica-Bold", 470)
                text(
                    434,
                    "Figure 2.    Simulated success rates by condition, on a scale from 0 to 100%.",
                    11,
                    "Times-Italic",
                )
                label(485, "3.2    /    Findings")
                y = text(514, p["findings"])
                text(
                    y + 12,
                    "The aggregate difference does not reveal how often individual cases switch in opposite directions. A replication should report paired outcomes and uncertainty intervals before attributing the difference to a general mechanism.",
                )
            if i == 4:
                label(155, "4.1    /    Failure modes")
                y = text(184, p["limitations"])
                text(
                    y + 12,
                    "The evaluation isolates a single change under a fixed task distribution. In an open collection, the frequency of ambiguous queries and the density of plausible distractors may change together. An average across the collection can therefore obscure failures on difficult items.",
                )
                label(360, "4.2    /    External validity")
                text(
                    389,
                    "The measurements come from a teaching simulation. They cannot establish a ranking across models, corpora or task definitions. For a direct comparison, use identical inputs, a common annotation protocol and a fixed inference budget. Report latency and the cost of each additional step separately.",
                )
                label(530, "4.3    /    Future work")
                y = text(559, p["future"])
                text(
                    y + 12,
                    "A preregistered analysis should specify the primary endpoint and define how to score abstentions before data collection begins.",
                )
        c.showPage()
    c.save()


def extract(path: Path, key: str):
    with fitz.open(path) as pdf:
        if pdf.needs_pass or not pdf.is_pdf or not 0 < len(pdf) <= 1500:
            raise ValueError("Unsupported document")
        pages = [page.get_text() for page in pdf]
        citations = []
        if key in PAPERS:
            for n, (section, fields) in enumerate(SECTIONS):
                page = pdf[n]
                for field in fields:
                    quote = PAPERS[key][field]
                    boxes = [
                        dict(
                            x=r.x0 / page.rect.width,
                            y=r.y0 / page.rect.height,
                            width=r.width / page.rect.width,
                            height=r.height / page.rect.height,
                        )
                        for r in page.search_for(quote)
                    ]
                    assert boxes and quote in " ".join(pages[n].split()), quote
                    citations.append(
                        dict(
                            id=f"{key}_{field}",
                            document_id=key,
                            document_version=1,
                            document_title=PAPERS[key]["title"],
                            chunk_id=f"{key}_{field}",
                            page=n + 1,
                            page_label=str(n + 1),
                            section=section,
                            quote=quote,
                            bboxes=boxes,
                            extensions={"graph": None},
                        )
                    )
        return pages, citations
