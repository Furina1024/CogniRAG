# CogniRAG

CogniRAG 是一个面向个人学术研究的本地工作台，将文献检索、跨文档问答、文献对比和苏格拉底式探究整合在同一界面中。项目使用 FastAPI、React 和 TypeScript，支持上传 PDF、查看原文引用及保存研究会话。

## 功能

- **推理问答**　检索所选文献，整理带页码引用的回答，并在需要时补查或复核。
- **文献对比**　按方法、数据集、评价指标等维度比较多篇文献，展示证据和缺失信息。
- **苏格拉底式探究**　通过逐轮追问确认研究目标、指标、对照、控制变量与证伪条件，生成可检验的假设和实验清单。
- **文献库**　上传和管理 PDF，在阅读器中查看引用所在页面。
- **本地会话**　研究记录、上传文件和实验清单保存在本机 SQLite 数据目录中。界面支持中文和英文。

## 快速启动

需要 Python 3.11 或更新版本（建议 3.12）、Node.js 22.12+ 和 npm。首次启动需要联网安装 Python 和前端依赖。

### Windows

在项目根目录双击 `Start-CogniRAG.bat`。脚本会安装缺少的依赖，打开 API 和 Web 服务窗口，并在浏览器打开工作台。使用期间保持两个服务窗口开启。

也可以在 PowerShell 中运行

```powershell
.\start.ps1 -OpenBrowser
```

### macOS / Linux

在项目根目录运行

```bash
bash start.sh --open
```

工作台地址为 [http://127.0.0.1:5173/workspace](http://127.0.0.1:5173/workspace)，API 文档位于 [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)。启动前请确保 8000 和 5173 端口空闲。Windows 批处理启动时如果提示端口占用，先关闭之前的服务窗口。

## 模型模式与密钥

默认使用自动模式。没有模型密钥时，应用使用本地离线 Agent。离线模式可完成检索和抽取式回答，研究引导由规则生成。

如需使用 DeepSeek 模型 Agent，可在项目根目录用记事本创建 `deepseek.key`，文件内容仅为一行 API Key。Windows 保存时选择“所有文件”，确认文件名没有 `.txt` 后缀。也支持用户目录下的 `.config/cognirag/deepseek.key`，项目根目录的文件优先。

重启后，自动模式在找到密钥且没有其他模型配置时启用 `deepseek-flash`。模型模式会将问题、相关会话内容和检索到的文献段落发送至配置的服务，可能产生费用。请先确认文献允许发送至该服务。

密钥文件已被 Git 忽略，内容仍以明文保存在本机。请勿分享文件或将其打包上传。

### 自定义模型

也可以使用支持 Chat Completions JSON 模式的服务。在启动前设置以下环境变量，替换模型和地址。密钥可通过 `COGNIRAG_LLM_API_KEY_FILE` 指向本地文件，或通过 `COGNIRAG_LLM_API_KEY` 提供。环境变量中的密钥优先。

```powershell
$env:COGNIRAG_AGENT_MODE = "llm"
$env:COGNIRAG_LLM_MODEL = "your-model-id"
$env:COGNIRAG_LLM_BASE_URL = "http://127.0.0.1:1234/v1"
.\start.ps1
```

设置 `COGNIRAG_AGENT_MODE=offline` 可强制离线。配置变更后需要重启后端。

## 检索与推理

检索核心位于 `backend/academic_rag/`，网页适配位于 `backend/providers/real/`。默认使用 FAISS 哈希向量检索、BM25 和加权倒数排名融合。哈希向量主要反映词形重合，适合离线运行。网页按页保留原文引用，并在内存中缓存索引。

如需语义向量检索或交叉编码器重排序，可安装可选依赖，并配置本地 Sentence Transformers 模型目录。

```powershell
cd backend
.\.venv\Scripts\python.exe -m pip install -r requirements-semantic.txt
$env:COGNIRAG_EMBEDDING_MODEL = "C:\Models\embedding"
$env:COGNIRAG_RERANKER_MODEL = "C:\Models\reranker"
cd ..
.\start.ps1
```

两个模型路径可单独设置。加载失败时会回退至哈希检索或融合排序。默认不会下载模型。

模型 Agent 位于 `backend/cognirag_research_agent/`。它检查引文是否存在于提供的原文中，并可通过模型复核陈述、定向补查或修订。模型复核仍可能出错，请结合原文判断结论。

## 项目结构

```text
integrated-app/
  backend/
    main.py                    # API 路由、文献与会话管理
    academic_rag/              # 检索核心
    cognirag_research_agent/    # 模型 Agent 与提示词
    cognirag_reasoning/         # 本地证据推理
    providers/real/             # 网页与算法适配
    tests/                      # 后端测试
  frontend/src/                 # React 工作台与 PDF 阅读器
  docs/                         # 接口和架构资料
  Start-CogniRAG.bat             # Windows 双击启动
  start.ps1                     # PowerShell 启动
  start.sh                      # macOS / Linux 启动
```

## 测试

在项目根目录运行以下命令。Windows 虚拟环境需先通过启动脚本创建。

```powershell
cd backend
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe smoke_real.py
cd ../frontend
npm run check
npm run build
```

后端测试使用临时数据和模拟模型响应，覆盖检索、引用、多轮状态及接口流程。真实模型服务的可用性、费用与回答质量需要使用自己的配置另行验证。

## 数据与限制

- 默认数据目录为 `backend/data/`，可通过 `COGNIRAG_DATA` 指定其他目录。
- 内置示例论文为教学用虚构材料，示例实验数据不代表真实研究结果。
- 离线检索和模型生成都可能遗漏相关证据。比较结果需结合论文的实验条件核查。

