"""Chinese descriptions of the teaching examples. Never mutate evidence records."""

PASSAGES = {
    "rag_question": "在不更换生成模型的前提下，扩大初始上下文能否提高证据覆盖率？",
    "rag_method": "RAG 在生成答案前一次性检索五个段落，生成过程中不再更新证据。",
    "rag_assumption": "首次检索得到的材料足以支撑回答中的每一项事实陈述。",
    "rag_dataset": "模拟评测集包含 120 个围绕科研摘要设计的单跳问题。",
    "rag_metrics": "统计所有事实陈述均有段落支撑的回答占比。",
    "rag_findings": "在模拟实验中，检索段落数从 1 个增至 5 个后，得到完整证据支持的回答占比从 60% 升至 75%。",
    "rag_limitations": "如果相关文献没有进入候选集，增加返回段落的数量也无法弥补这一遗漏。",
    "rag_future": "可根据每项陈述的不确定性，决定是否发起第二次检索。",
    "selfrag_question": "对于需要整合多项事实的回答，针对性补充检索能否提高证据支持率？",
    "selfrag_method": "Self-RAG 逐项核对草稿中的陈述和证据，发现依据不足时再检索相关段落。",
    "selfrag_assumption": "评判模型必须能区分缺少证据的陈述与表述欠佳但有依据的陈述。",
    "selfrag_dataset": "模拟评测集包含 100 个带有干扰段落的双跳问题。",
    "selfrag_metrics": "评估最后一次修订后回答的完整证据支持率，同时记录检索调用次数。",
    "selfrag_findings": "在模拟双跳任务中，针对性补充检索使得到完整证据支持的回答占比从 62% 升至 81%。",
    "selfrag_limitations": "校准不佳的评判模型可能接受缺少依据的陈述，也可能反复检索无关段落。",
    "selfrag_future": "在相同检索预算下进行对比，有助于区分自我评判与额外检索各自带来的收益。",
    "reflexion_question": "简短记录先前的错误，能否减少后续尝试中重复犯错的情况？",
    "reflexion_method": "Reflexion 将失败后的文字反馈写入记忆，用它指导下一次尝试。",
    "reflexion_assumption": "上一次尝试获得的反馈可以迁移到下一次决策。",
    "reflexion_dataset": "模拟评测集包含 80 项证据选择任务，每项任务允许尝试两次。",
    "reflexion_metrics": "依据预先设定的证据选择标准，统计第二次尝试的任务成功率。",
    "reflexion_findings": "在模拟任务中，引入文字记忆后，第二次尝试的成功率从 50% 升至 70%。",
    "reflexion_limitations": "即使存在可靠证据，错误的记忆仍可能强化原来的判断偏差。",
    "reflexion_future": "可故意在记忆中加入有误的记录，以评估系统对误导性反馈的敏感程度。",
}

DIMENSIONS = {
    "method": "方法",
    "core method": "核心方法",
    "dataset": "数据集",
    "metrics": "评价指标",
    "findings": "研究发现",
    "main findings": "主要发现",
    "limitations": "局限性",
    "latency": "响应延迟",
    "assumptions": "基本假设",
    "research question": "研究问题",
    "question": "研究问题",
    "future work": "未来工作",
    "future": "未来工作",
    "assumption": "基本假设",
}

TARGETS = {
    "claim support": ("陈述的证据支持率", "证据充分的回答占比"),
    "retrieval coverage": ("检索覆盖率", "前五项召回率（Recall@5）"),
    "response time": ("响应时间", "响应延迟中位数"),
}
