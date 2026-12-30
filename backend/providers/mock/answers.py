import re

from corpus import PAPERS
from .zh import DIMENSIONS, PASSAGES, TARGETS


def subject(q):
    if re.search(
        "limit|risk|fail|weak|break|error|局限|限制|风险|缺陷|弱点|失效|错误|不足", q
    ):
        return "limitations"
    if re.search("assum|假设|前提", q):
        return "assumption"
    if re.search("metric|measure|指标|度量|衡量", q):
        return "metrics"
    if re.search("future|experiment|combin|ablation|未来|实验|组合|结合|融合|消融", q):
        return "future"
    if re.search(
        "result|find|outcome|gain|improv|effect|compar|perform|结果|发现|成效|效果|改进|提升|比较|性能|对比",
        q,
    ):
        return "findings"
    return "method"


def fields(r):
    if r.mode == "compare":
        return list(
            dict.fromkeys(
                [dimension(x) for x in r.options.dimensions] + ["method", "findings"]
            )
        )
    if r.mode == "socratic":
        return ["method", "limitations"]
    return list(dict.fromkeys([subject(r.query.lower()), "method", "limitations"]))


def dimension(x):
    s = x.strip().lower()
    if "question" in s or "问题" in s:
        return "question"
    if "dataset" in s or "data set" in s or "数据集" in s:
        return "dataset"
    if "method" in s or "approach" in s or "方法" in s:
        return "method"
    k = subject(s)
    return k if k != "method" else None


def description(c, tr):
    return tr(c["quote"], PASSAGES.get(c["chunk_id"], c["quote"]))


def claim(c, tr):
    return dict(text=description(c, tr), citation_ids=[c["id"]])


class MockAdapters:
    async def retrieve(self, r, ctx, round_no):
        keys = fields(r)
        if r.mode == "qa" and r.options.enable_reflection:
            keys = keys[:1] if round_no == 1 else keys[1:]
        return [
            c
            for k in keys
            for d in ctx.documents
            for c in d["evidence"]
            if c["chunk_id"] == f"{d['id']}_{k}"
        ]

    async def synthesize(self, r, ctx, e):
        tr = r.options.tr
        q = r.query.lower()
        primary = subject(q)
        missing = any(
            x in q
            for x in [
                "latency",
                "cost",
                "flops",
                "memory usage",
                "token budget",
                "energy",
                "throughput",
                "延迟",
                "时延",
                "耗时",
                "成本",
                "开销",
                "显存",
                "吞吐",
                "算力",
            ]
        )
        unavailable = len(set(c["document_id"] for c in e)) < len(r.document_ids)
        partial = missing or unavailable or not e
        blocks = []

        def add(s, ids=None, kind="paragraph"):
            blocks.append(
                dict(
                    id=f"block_{len(blocks)}", type=kind, text=s, citation_ids=ids or []
                )
            )

        if not e:
            add(
                tr(
                    "No sample evidence is available. Uploaded files are readable in the viewer, but this demonstration cannot infer answers from them.",
                    "所选文献中没有可用的示例证据。你可以阅读已上传的 PDF，演示模式暂时无法根据这些文件生成答案。",
                )
            )
        elif missing:
            add(
                tr(
                    "The sample studies do not report comparable resource measurements. A matched evaluation would need per-query latency, token counts and retrieval calls.",
                    "示例研究没有报告可直接比较的资源消耗数据。建议在相同条件下记录每次查询的延迟、词元数量和检索调用次数。",
                )
            )
        else:
            intros = {
                "method": tr(
                    "The key distinction is when the system can correct an error.",
                    "关键区别在于系统何时能发现并纠正错误。",
                ),
                "findings": tr(
                    "Each intervention helped in its own simulation. The studies use different tasks, so the size of each gain cannot establish which method works best.",
                    "各项干预都在各自的模拟实验中带来了改善。由于评测任务不同，无法根据提升幅度判断哪种方法最优。",
                ),
                "limitations": tr(
                    "Each approach depends on a different part of the evidence pipeline. A failure there can survive an otherwise sound generation step.",
                    "各方法依赖的证据处理环节不同。这些环节一旦出错，即使生成过程本身可靠，错误也可能保留在最终答案中。",
                ),
                "future": tr(
                    "A controlled comparison should change one decision at a time while keeping the evidence pool and evaluation set fixed.",
                    "建议固定证据池和评测集，每次只调整一个决策环节，以区分各项改动的影响。",
                ),
                "metrics": tr(
                    "Full support and task success measure different outcomes. Report them separately.",
                    "完整证据支持率和任务成功率衡量的结果不同，应分别报告。",
                ),
                "assumption": tr(
                    "The methods differ in what they require from the retriever, critic and feedback signal.",
                    "不同方法对检索器、评判模型和反馈信号的要求各不相同。",
                ),
            }
            docs = list(dict.fromkeys(c["document_id"] for c in e))
            if len(docs) > 1:
                if primary == "method" and set(docs) == set(PAPERS):
                    add(
                        tr(
                            "The three approaches intervene at different times. RAG fixes the evidence before writing, Self-RAG revisits weak claims during drafting, and Reflexion carries feedback into the next attempt.",
                            "三种方法介入的时机不同。RAG 在生成前固定证据，Self-RAG 在起草过程中复核依据不足的陈述，Reflexion 则将反馈用于下一次尝试。",
                        ),
                        [c["id"] for c in e if c["chunk_id"].endswith("_method")],
                    )
                else:
                    add(intros[primary])
            for key in docs:
                cs = [c for c in e if c["document_id"] == key]
                add(
                    PAPERS.get(key, {}).get("name", cs[0]["document_title"]),
                    kind="heading",
                )
                for c in cs[:2]:
                    add(description(c, tr), [c["id"]])
            if len(docs) > 1 and primary == "future":
                add(
                    tr(
                        "Combine the interventions in a paired study. Use a fixed retrieval baseline, then add claim-level checks and a separate memory condition. Measure both full support and the number of retrieval calls.",
                        "可以设计配对实验。以固定检索为基线，分别增加逐项核查和记忆机制，同时测量完整证据支持率与检索调用次数。",
                    )
                )
            if len(docs) > 1 and primary == "method":
                add(
                    tr(
                        "To isolate the effect of feedback, replay the same failed queries with and without a revision step. Score the final claims against the same source passages.",
                        "要单独评估反馈的作用，可对同一组失败查询分别启用和关闭修订步骤，再依据相同的原文段落为最终陈述评分。",
                    ),
                    [],
                )
        limits = [
            description(c, tr) for c in e if c["chunk_id"].endswith("_limitations")
        ]
        if unavailable:
            limits.append(
                tr(
                    "Uploaded papers were excluded from the simulated analysis.",
                    "本次模拟分析未纳入用户上传的文献。",
                )
            )
        return dict(
            mode="qa",
            blocks=blocks,
            reflection=dict(
                status="partially_supported" if partial else "verified",
                summary=tr(
                    "The selected evidence cannot support a complete answer.",
                    "现有证据仅能支持部分结论，尚不足以完整回答问题。",
                )
                if partial
                else tr(
                    "The cited passages support these descriptions. The simulations do not establish a general performance ranking.",
                    "所引原文支持上述描述。模拟结果不足以确定这些方法在一般场景下的性能排名。",
                ),
                limitations=limits,
                citation_ids=[
                    c["id"] for c in e if c["chunk_id"].endswith("_limitations")
                ],
            ),
            suggested_followups=[
                tr("What are the principal limitations?", "这些方法有哪些主要局限？"),
                tr("How could we combine these methods?", "如何结合这些方法？"),
                tr("Which metrics are comparable?", "哪些指标可以直接比较？"),
            ],
        )

    async def compare(self, r, ctx, e):
        tr = r.options.tr
        cols = [
            dict(
                document_id=d["id"],
                title=PAPERS.get(d["id"], {}).get("name", d["title"]),
            )
            for d in ctx.documents
        ]
        by = {c["chunk_id"]: c for c in e}
        conflicts = []
        if r.options.detect_conflicts:
            for a, b, f, kind, title, why, test in [
                (
                    "rag",
                    "selfrag",
                    "method",
                    "assumption_conflict",
                    tr("Is one retrieval pass sufficient?", "一次检索是否足够？"),
                    tr(
                        "A fixed context assumes adequate initial coverage. A critic can request more evidence, but it also changes the retrieval budget.",
                        "固定上下文的方法假定首次检索已覆盖必要证据。评判模型可以要求补查，但这也改变了检索预算。",
                    ),
                    tr(
                        "Hold the number of passages constant and vary when the passages arrive.",
                        "固定检索段落总数，只改变提供段落的时机。",
                    ),
                ),
                (
                    "selfrag" if "selfrag" in r.document_ids else "rag",
                    "reflexion",
                    "findings",
                    "context_difference",
                    tr(
                        "Do the reported gains measure the same outcome?",
                        "各研究报告的提升幅度衡量的是同一项结果吗？",
                    ),
                    tr(
                        "Answer support and second-attempt task success use different denominators. These gains cannot be ranked directly.",
                        "回答的证据支持率与第二次尝试的任务成功率采用不同的统计口径，不能直接比较提升幅度。",
                    ),
                    tr(
                        "Evaluate both policies on one task with a shared support rubric.",
                        "在同一任务中采用统一的证据支持标准评估两种策略。",
                    ),
                ),
            ]:
                pair = [by.get(k + "_" + f) for k in (a, b)]
                if all(pair):
                    conflicts.append(
                        dict(
                            id=f"conflict_{f}",
                            type=kind,
                            title=title,
                            claims=[
                                dict(document_id=c["document_id"], **claim(c, tr))
                                for c in pair
                            ],
                            comparability="partial",
                            explanation=why,
                            suggested_validation=test,
                        )
                    )
        rows = []
        for i, x in enumerate(r.options.dimensions):
            cells = {}
            for k in r.document_ids:
                c = by.get(f"{k}_{dimension(x)}")
                links = [
                    t["id"]
                    for t in conflicts
                    if any(c and c["id"] in v["citation_ids"] for v in t["claims"])
                ]
                cells[k] = dict(
                    **(
                        claim(c, tr)
                        if c
                        else dict(
                            text=tr("Not reported", "原文未提及"), citation_ids=[]
                        )
                    ),
                    status="conflicting"
                    if links
                    else "supported"
                    if c
                    else "not_reported",
                    conflict_ids=links,
                )
            rows.append(
                dict(
                    id=f"row_{i}",
                    label=tr(x, DIMENSIONS.get(x.strip().lower(), x)),
                    cells=cells,
                )
            )
        return dict(
            mode="compare",
            columns=cols,
            rows=rows,
            conflicts=conflicts,
            summary=tr(
                "Compare the intervention and evaluation protocol before interpreting differences in outcomes.",
                "解读结果差异前，请先对照各研究的干预方式和评测方案。",
            )
            if e
            else tr(
                "No sample evidence is available for this comparison.",
                "本次对比没有可用的示例证据。",
            ),
        )

    async def guide(self, r, ctx, e):
        tr = r.options.tr
        previous = next(
            (
                h
                for h in ctx.history
                if h["id"] == r.parent_run_id and h["mode"] == "socratic"
            ),
            None,
        )
        root = (
            previous["result"].get("topic", previous["query"])
            if previous and previous["result"]
            else r.query
        )
        choice = r.query.lower()
        prior_target = (previous["result"] or {}).get("target") if previous else None
        target = (
            "retrieval coverage"
            if "retriev" in choice or "检索" in choice
            else "response time"
            if "latency" in choice or "延迟" in choice or "耗时" in choice
            else "claim support"
            if "claim support" in choice or "证据支持" in choice
            else prior_target or "claim support"
        )
        measure = {
            "retrieval coverage": "Recall at five",
            "response time": "Median latency",
            "claim support": "Fully supported answers",
        }[target]
        zh_target, zh_measure = TARGETS[target]
        measure = tr(measure, zh_measure)
        qs = [
            (
                "Objective",
                tr(
                    "Which outcome should define success?",
                    "你希望用哪项结果判断研究是否成功？",
                ),
                tr(
                    "A primary endpoint makes the hypothesis falsifiable.",
                    "事先确定主要评价指标，才能明确什么结果会推翻假设。",
                ),
                [
                    tr("Claim support", "提高陈述的证据支持率"),
                    tr("Retrieval coverage", "提高检索覆盖率"),
                    tr("Lower latency", "降低响应延迟"),
                ],
            ),
            (
                "Control",
                tr(
                    "What should stay fixed across conditions?",
                    "各实验组应当保持哪些条件一致？",
                ),
                tr(
                    "A shared constraint separates the intervention from the additional compute it uses.",
                    "统一实验约束，有助于区分方法本身与额外计算带来的收益。",
                ),
                [
                    tr("Retrieval budget", "检索预算"),
                    tr("Total latency", "总延迟"),
                    tr("Generator weights", "生成模型权重"),
                ],
            ),
            (
                "Robustness",
                tr(
                    "Where do you expect the intervention to fail?",
                    "在哪些情况下，这种方法可能失效？",
                ),
                tr(
                    "A challenging test set can expose a brittle improvement.",
                    "使用高难度测试集可以检验改进是否稳定。",
                ),
                [
                    tr("Noisy evidence", "证据含有噪声"),
                    tr("Ambiguous questions", "问题存在歧义"),
                    tr("Missing documents", "缺少关键文献"),
                ],
            ),
        ]
        if previous:
            qs[0] = (
                "Validation",
                tr(
                    f"Which study design would best evaluate {target} given your choice of “{r.query[:80]}”?",
                    f"针对你选择的“{r.query[:80]}”，哪种实验设计最适合评估{zh_target}？",
                ),
                tr(
                    "Choose a comparison that isolates the proposed mechanism.",
                    "选择能够单独检验目标机制的对照方案。",
                ),
                [
                    tr("Paired ablation", "配对消融实验"),
                    tr("Blind human review", "人工盲评"),
                    tr("Out-of-domain test", "域外测试"),
                ],
            )
        if e:
            c = e[-1]
            name = PAPERS.get(c["document_id"], {}).get("name", c["document_title"])
            qs[min(2, r.options.max_questions - 1)] = (
                "Evidence",
                tr(
                    f"How would you address this risk in {name}? " + c["quote"],
                    f"{name} 存在以下风险：{description(c, tr)}你会如何应对？",
                ),
                tr(
                    "Use a documented failure mode to design a stress test.",
                    "以文献记录的失效情形为依据，设计压力测试。",
                ),
                [
                    tr("Add distractors", "加入干扰段落"),
                    tr("Audit failed cases", "复查失败案例"),
                    tr("Vary the feedback quality", "调整反馈质量"),
                ],
            )
        questions = [
            dict(
                id=f"q{i}",
                category=a,
                question=b,
                purpose=d,
                options=[dict(id=f"o{j}", text=t) for j, t in enumerate(opts)],
                citation_ids=[e[-1]["id"]] if a == "Evidence" else [],
            )
            for i, (a, b, d, opts) in enumerate(qs[: r.options.max_questions])
        ]
        benefit = "缩短响应时间" if target == "response time" else "提高" + zh_target
        exp = [
            (
                tr("Establish a baseline", "建立基线"),
                tr(
                    f"Record {target} on a fixed set of held-out questions.",
                    f"在固定的留出问题集上测量{zh_target}。",
                ),
            ),
            (
                tr("Run a paired ablation", "开展配对消融实验"),
                tr(
                    "Enable one revision step on the same inputs. Keep the model and total budget fixed.",
                    "保持输入、模型和总预算不变，加入一次修订步骤并比较结果。",
                ),
            ),
            (
                tr("Audit failure cases", "分析失败案例"),
                tr(
                    "Review disagreements without exposing the treatment labels to the reviewer.",
                    "隐藏实验分组信息，请评审者复核结果不一致的样本。",
                ),
            ),
        ]
        return dict(
            mode="socratic",
            topic=root,
            target=target,
            stage="validation" if previous else "hypothesis",
            idea_summary=tr(
                f"Use {target} as the primary outcome. Research idea: “{root[:260]}”",
                f"围绕“{root[:260]}”开展研究，将{zh_target}作为主要评价指标。",
            )
            + (
                tr(
                    f" Refine the design around “{r.query[:150]}”.",
                    f"结合“{r.query[:150]}”进一步细化实验设计。",
                )
                if previous
                else ""
            ),
            questions=questions,
            hypotheses=[
                dict(
                    id="h1",
                    text=tr(
                        f"With a fixed inference budget, a targeted revision step will improve {target} relative to a single-pass baseline.",
                        f"在推理预算相同的条件下，与单次生成相比，针对性修订将{benefit}。",
                    ),
                    status="proposed",
                )
            ],
            experiments=[
                dict(
                    id=f"{ctx.run_id}_e{i}",
                    title=t,
                    description=d,
                    metrics=[measure],
                    priority=i + 1,
                    completed=False,
                    citation_ids=[],
                )
                for i, (t, d) in enumerate(exp)
            ],
            suggested_followups=[
                tr("How should I design a paired ablation?", "如何设计配对消融实验？")
            ],
        )
