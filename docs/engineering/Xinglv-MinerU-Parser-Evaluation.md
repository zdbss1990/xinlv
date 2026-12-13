# RES-PARSER-01 · MinerU 解析选型与隔离验收

## 决策

优先采用 MinerU 4.4.6 Standard 档进行文档解析候选验证。Flash 作为速度基线，Advanced 仅在复杂版式确需更强能力且资源允许时对照。当前正式上传流程仍使用已有 PyMuPDF；未通过真实坐标/章节/替换验收不自动切换。

MinerU 负责 OCR、语义块、阅读顺序、列表和表格；业务层负责工作经历、公司、项目的归属及用户选取。PyMuPDF 保留原始 PDF、字体/行级锚点与替换验证；PDF.js 保留渲染。不得将原文件变成仅有 Markdown 的无坐标文本。不得将私有简历发送到第三方在线服务。

## 本地实验（Windows PowerShell）

在仓库根目录，以现有 Python 3.12 为例，安装独立环境，不污染 FastAPI 的 .venv：

```powershell
py -3.12 -m venv .venv-mineru
.\.venv-mineru\Scripts\python.exe -m pip install mineru==4.4.6
$env:MINERU_TELEMETRY_DISABLED="1"
.\.venv-mineru\Scripts\mineru-kit.exe models download --tier standard
.\.venv\Scripts\python.exe backend/eval/mineru_layout_lab.py "F:\private\resume.pdf" --mineru-kit ".\.venv-mineru\Scripts\mineru-kit.exe"
```

支持传入已有本地全量 middle JSON（`--middle-json`）；默认 Standard，也支持 `--tier flash` 或 `--tier advanced`。实验入口不读业务库、不调用 DeepSeek、不传 remote 参数、不把解析内容保存到仓库。普通 CI 只运行确定性合约单测。

## 验收门禁

1. 完整页码和 docvortex.middle 2.0 schema；坐标合法，按原页尺寸和方向映射；禁止把归一化坐标直接当 PDF point。
2. 逐行文字覆盖、原始字符覆盖与文本+坐标定位对照；这些是诊断指标，不能证明语义准确性。
3. 人工标注真实匿名样本的章节、项目、公司归属、跨页续句；单栏、多栏、扫描、表格、照片、旋转、英文、自由排版等。标题识别错误不能靠任意猜测强行合并。
4. 预览高亮必须和真实来源对应；未知区域允许手动选择；扫描件需要独立人工转写基准。
5. 替换后先验证文档内容及布局，必要时重排并生成新版本，而不是因旧坐标容量不足阻断用户。
6. 原文与候选的事实核对和 Tag 写作质量继续单独测试。解析优劣不能用改写模型分数代替。

官方文档：https://opendatalab.github.io/MinerU/reference/output_files/ ；https://opendatalab.github.io/MinerU/usage/cli_tools/ 。

## 真实本地解析记录（2026-12-13）

独立 Python 3.12 环境安装 MinerU 4.4.6；模型经公开权重下载，CPU 本地推理。两份用户提供的 PDF 仅在本地读取，未上传、未入库、未提交原文。样本 A 两页，样本 B 三页；每档每样本一次。标准档实际 parse_mode=txt。以下不是人工标注正确率。

| 档位 | 样本 | 原生行数 | 原生行逐字命中 | 同时坐标命中 | 识别标题块 | 合法坐标块 | 推理耗时 |
|---|---|---:|---:|---:|---:|---:|---:|
| Flash | A | 105 | 99 | 98 | 1 | 57 | 0.57 s |
| Basic | A | 105 | 103 | 96 | 13 | 87 | 3.60 s |
| Standard | A | 105 | 103 | 96 | 13 | 87 | 3.30 s |
| Flash | B | 138 | 126 | 119 | 0 | 77 | 0.95 s |
| Basic | B | 138 | 127 | 120 | 16 | 96 | 5.03 s |
| Standard | B | 138 | 127 | 120 | 16 | 96 | 5.14 s |

Basic 与 Standard 两份样本的 pages JSON 完全相同；没有证据宣称 Standard 在这两个文本 PDF 更准确。选择 Standard 作为统一候选是为了覆盖更复杂的 OCR/VLM 场景，非已证实的全场景最优。Flash 标题不足，不能作为唯一分区依据。人工抽查：A 部分公司标题被标记为普通块或 header；B 存在把职位行、技能子标题标成标题的情况。必须保留原生文本定位并区分文档标题与业务实体边界。扫描件、复杂跨页、选区预览和替换尚未完整验收，正式业务路径没有切换。

复现单测：RES-PARSER-01 3 项通过；现有 PDF 布局/项目边界 12 项通过。测试不涉及 LLM、付费接口或云解析。
