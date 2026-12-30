# CogniRAG

## 本地整合版

本副本已连接混合检索、证据推理、补充检索决策和原有 FastAPI/React 流式界面。默认启用 `real` 本地适配器，无需模型密钥。原始整合包未修改。

Windows PowerShell 中进入本目录运行

```powershell
.\start.ps1
```

需要 Python 3.10+、Node.js 22.12+ 和 npm。首次运行会安装依赖。打开 http://127.0.0.1:5173/workspace 。macOS/Linux 可运行 `bash start.sh`。

后端适配器位于 `backend/providers/real/integrated.py`。上传 PDF 后按页提取文字，检索结果保留页码与原文。上传文献暂用文本定位，示例文献保留原有矩形坐标。流式编排位于 `backend/providers/pipeline.py`。

当前检索使用 FAISS、BM25 和加权倒数排名融合。默认使用离线哈希向量，无需下载模型。哈希向量主要反映词形重合，语义检索需要配置本地模型。中文检索同时使用单字和相邻双字。当前本地推理使用抽取式证据，比较结果按证据状态标记。引导式研究使用通用问题模板。问答默认最多补查一次，尚未接入生成式语言模型。中文查询使用有限的中英词汇扩展。扫描件需要外部 OCR。

### 可选语义检索和重排序

在 `backend` 目录安装可选依赖，并准备可供 Sentence Transformers 加载的本地模型目录。建议使用支持中英文的向量模型和重排序模型。以下路径需要替换成实际目录。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-semantic.txt
$env:COGNIRAG_EMBEDDING_MODEL = 'C:\Models\embedding'
$env:COGNIRAG_RERANKER_MODEL = 'C:\Models\reranker'
```

在同一个 PowerShell 窗口返回 `integrated-app` 后运行 `.\start.ps1`。模型路径可单独设置。模型加载失败时，后端记录警告并回退到哈希检索或融合排序。重启后端后设置才会作用于新进程。未配置模型时不会下载模型。

适配代码位于 `backend/providers/real/hybrid_search.py`，检索核心位于 `backend/academic_rag/`。当前使用按页切分的原文引用，按所选文档分别取候选，索引缓存在内存中。上传、版本变化后按引用内容重新建立索引。独立项目的持久化索引和章节切分接口保留在检索包中，网页目前未启用。`dense` 仅使用向量排名，`auto` 和 `hybrid` 使用混合排名。

### 可选模型 Agent

默认自动选择模式。启动脚本先查找项目根目录的 deepseek.key，再查找用户目录的 .config\cognirag\deepseek.key。找到密钥且没有其他模型配置时启用 DeepSeek Flash。缺少密钥文件时使用离线 Agent。新版模型 Agent 已接入问答、文献对比和研究引导，支持原文引用校验、模型复核、一次额外检索或改写，以及同一文献版本下的追问。核心代码位于 backend/cognirag_research_agent/，网页适配位于 backend/providers/real/model_agent.py。

在 Windows 上保存一次密钥后，可直接双击 Start-CogniRAG.bat。显式设置 COGNIRAG_AGENT_MODE 为 offline 可强制离线。已有其他模型环境变量时自动模式保留离线，避免误发文献。

要启用模型模式，在启动前设置支持 Chat Completions JSON 模式的模型服务。外部服务会收到问题、相关历史和选中文献段落，可能产生费用。请先确认文献允许发送至该服务，并通过安全方式设置 `COGNIRAG_LLM_API_KEY`。本机服务可按需省略密钥。

以下 PowerShell 示例中的模型和地址需要替换为实际配置。

```powershell
$env:COGNIRAG_AGENT_MODE = 'llm'
$env:COGNIRAG_LLM_MODEL = 'your-model-id'
$env:COGNIRAG_LLM_BASE_URL = 'http://127.0.0.1:1234/v1'
.\start.ps1
```

省略地址时默认使用 OpenAI API 地址，须配置密钥。切回离线模式时设置 `COGNIRAG_AGENT_MODE=offline` 并重启。模型错误会显示为运行失败，证据不足会作为正常结果返回。关闭反思选项会禁止额外一轮处理，首次引用核查仍会执行。

### 苏格拉底式探究

在工作台选择苏格拉底式探究，输入初步想法。每轮可选择建议答案或输入自己的答案，确认后继续讨论研究目标、指标、对照方法、控制变量和证伪条件。页面会显示已确认和待确认的条件。选择文献时可点击引用查看原文。离线模式提供规则生成的研究建议，模型模式可生成并复核研究假设。修改研究目标会清除此前确认的条件。旧会话中的结果保持原样。

DeepSeek 密钥文件只写一行密钥。可用记事本创建文件，保存时选择“所有文件”，避免自动加上 .txt。项目根目录与用户目录的密钥仅用于 DeepSeek 官方接口。项目内密钥已加入 Git 忽略列表，打包时仍需手动排除。

其他服务可通过 COGNIRAG_LLM_API_KEY_FILE 指定密钥文件的完整路径。若同时设置了 COGNIRAG_LLM_API_KEY，环境变量优先。密钥文件应限制为当前用户可读，勿放入项目目录或同步到公共云盘。

原 Agent 的离线验收通过 46 项测试和 105 条请求回放。其虚构材料实验中，调试集正确数从 7/12 增至 9/12，留出集均为 5/8，故默认保留离线模式。整合测试使用模拟模型响应，尚未用真实服务验证本项目上的准确率或费用。

验证后端和前端

```powershell
cd backend
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe smoke_real.py
cd ../frontend
npm run check
npm run build
```

以下保留整合包原有的架构及演示说明。需要切回模拟模式时，在启动前设置 `COGNIRAG_PROVIDER=mock`。

## 组长整合说明

解压后进入 `CogniRAG` 目录，在 macOS 或 Linux 上用 `bash start.sh --open` 启动。需准备 Python 3.12、Node.js 22.12+、npm 和 curl。首次运行需联网安装依赖，后端会自动生成三篇演示论文和示例会话。

- [前后端功能与架构介绍](docs/前后端部分.pdf) 和 [接口文档](docs/api-contract.md)
- 前端请求与类型在 `frontend/src/api.ts`，后端路由在 `backend/main.py`。
- 默认使用模拟算法。接入真实算法时，先看 [算法接入说明](docs/algorithm-integration.md)，按 `backend/adapters/__init__.py` 的接口实现，在 `backend/providers/real/__init__.py` 的 `adapters()` 中注册。可用 hybrid 模式逐个替换。

A local, single-user research workspace with streamed reasoning, source comparison, guided ideation and a PDF evidence viewer. The default provider runs offline after installation. No credentials are needed.

## Start

Use macOS or Linux with Bash, curl, Python 3.12, Node.js 22.12+ and npm. The launcher prefers python3.12 when present. Run these commands in the project directory.

```bash
cd CogniRAG
bash start.sh --open
```

The script creates a virtual environment and installs missing dependencies on first use. It waits for the API, then starts Vite. Use `./start.sh` to skip opening the browser. Visit [Workspace](http://127.0.0.1:5173/workspace) or [API documentation](http://127.0.0.1:8000/docs). Press Ctrl+C in the launcher terminal to stop both processes. The ports are fixed to 5173 and 8000. Stop an earlier instance before launching another.

## Language

Select **EN** or **中文** beside the mode badge. The interface changes immediately and saves the preference in this browser. English is the default. Switch before asking a question or use **Regenerate** to get a new response in the selected language. Existing responses keep their original language. The PDF viewer always highlights and copies the source quotation.

## Three-minute demo

1. Click the first question in **Reasoning QA**. Watch the evidence gap trigger another retrieval. Reopen **Reasoning process** for the stage summaries. Click a numbered citation, change evidence, zoom and drag the divider. Press Escape to close the viewer.
2. Start **New research**, choose **Compare** and adjust the dimension chips. Try the first suggestion. Scroll the matrix to Latency and inspect the missing measurements. Below the table, open **Evidence A**, **Evidence B** or **Investigate**.
3. Choose **New research → Socratic → Clear selection**. Enter a rough idea, select a proposed answer, and mark an experiment complete. Add a sample paper for the next turn to see a source-grounded prompt. Reload or open **History** to restore the checklist.
4. In **Library**, drop PDFs, check their processing status, click a title to read the PDF or select papers and press **Start research**. You can add files directly from the workspace. Checkboxes select context for the next run.

## What is simulated

The three four-page teaching papers are authored examples with fictional authors and simulated results. They are generated locally by `backend/corpus.py`. They are not reproductions of the published RAG, Self-RAG or Reflexion papers. The sample database also contains two complete example sessions in mock mode. All 24 source passages and their rectangles come from the generated files. The mock selects prepared passages and responses by mode, scope and query cues. It is intended for interaction demonstrations, not research conclusions or arbitrary question answering.

Uploaded PDFs are saved byte for byte. The server extracts text by page and the reader renders the actual file. Mock synthesis covers the sample corpus only. Scans have no OCR. No external model, embedding service or graph store is required. The real adapters are integration points and report ADAPTER_PENDING until implemented.

## Storage and settings

The default local directory is `backend/data/`. It holds research.sqlite, the original PDFs and generated samples. SQLite stores extracted text, document state, sessions, run snapshots, experiments and replayable events. Use one server worker. Back up the whole directory while the server is stopped. Deleting a source removes the file and extraction. Historical result quotations remain until the referring sessions are deleted.

Use an empty data directory for a fresh demonstration without altering existing work.

```bash
COGNIRAG_DATA="$(mktemp -d)" COGNIRAG_SPEED=0.5 ./start.sh
```

| Variable | Default | Meaning |
| --- | --- | --- |
| COGNIRAG_PROVIDER | real | mock, hybrid or real |
| COGNIRAG_DATA | backend/data | Use an absolute path to keep workspaces separate |
| COGNIRAG_SPEED | 1 for mock/hybrid, 0 for real | Delay multiplier. Use 0 for API tests. |
| PYTHON | python3.12 or python3 | Interpreter used to create the virtual environment |

## Manual setup and verification

From the repository root, install and run the API in one terminal.

```bash
cd backend
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Use a second terminal for the client.

```bash
cd frontend
npm ci
npm run check
npm run build
npm run dev
```

The backend tests create temporary data. The optional browser test creates sessions and a disposable upload. Run it against a fresh, isolated mock instance started with the temporary-directory command above. In another terminal, run `cd frontend && npx playwright install chromium && node smoke.mjs`. Alternatively, set `CHROME` to a local Chromium executable. Screenshots go to `/tmp/cog-*.png`.

To check both languages against a disposable mock instance with the default sample papers, run `COGNIRAG_TEST_URL=http://127.0.0.1:5173 node i18n.smoke.mjs` from frontend. Set the URL to the isolated instance you want to test. The script does not start a server.

See [REST and SSE](docs/api-contract.md) for wire formats and [Algorithm integration](docs/algorithm-integration.md) for adapter boundaries and team assignments.

