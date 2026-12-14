"""Single test catalogue for CLI, CI and the local acceptance panel."""
import fnmatch
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "xinglv-frontend"
PYTHON = sys.executable
BACKEND_PATHS = ("backend/*.py", "backend/*.sql", "backend/requirements*.txt", "backend/tests/*")
FRONTEND_PATHS = ("xinglv-frontend/src/*", "xinglv-frontend/tests/*", "xinglv-frontend/package*.json",
                  "xinglv-frontend/*config*")


@dataclass(frozen=True)
class Case:
    id: str
    specs: tuple
    modules: tuple
    title: str
    command: tuple
    cwd: Path
    files: tuple
    expected: str
    paths: tuple
    group: str
    environment: str = "isolated_local"
    manual: bool = False

    def public(self):
        return {"id": self.id, "specs": self.specs, "modules": self.modules, "title": self.title,
                "files": self.files, "expected": self.expected, "paths": self.paths, "group": self.group,
                "environment": self.environment, "manual": self.manual}


def npm_case(id_, script, title, group, manual=False):
    return Case(id_, ("QA-01",), ("前端",), title, ("npm", "run", script), FRONTEND,
                ("xinglv-frontend/package.json",), "退出码 0", FRONTEND_PATHS, group, manual=manual)


def account_case(id_, specs, modules, title, method, expected, cls="AccountTest"):
    return Case(id_, specs, modules, title,
                (PYTHON, "-m", "unittest", "discover", "-s", "tests", "-p", "test_accounts.py", "-k", cls + "." + method, "-v"),
                BACKEND, ("backend/tests/test_accounts.py",), expected, BACKEND_PATHS, "accounts")


CASES = {c.id: c for c in (
    npm_case("FRONTEND-FAST", "typecheck", "前端类型检查", "quick"),
    npm_case("FRONTEND-REGRESSION", "check", "前端构建与单测", "frontend"),
    Case("BACKEND-REGRESSION", ("QA-01",), ("后端", "简历"), "后端单测与改写回归",
         (PYTHON, "-m", "unittest", "discover", "-s", "tests", "-v"), BACKEND, ("backend/tests/",),
         "所有单元和集成测试通过", BACKEND_PATHS, "backend"),
    Case("RES-STRUCTURED-01", ("RES-STRUCTURED-01",), ("简历","文档渲染"), "结构化 HTML 简历模型",
         (PYTHON, "-m", "unittest", "discover", "-s", "tests", "-p", "test_structured_resume.py", "-v"),
         BACKEND, ("backend/tests/test_structured_resume.py","backend/structured_resume.py"),
         "结构化列表、完整原文归属、HTML 转义、原锚点及版本隔离", BACKEND_PATHS, "backend"),
    Case("RES-CONCISE-01", ("RES-CONCISE-01",), ("简历", "Agent Runtime"), "逻辑折行与精简目标",
         (PYTHON, "-m", "unittest", "discover", "-s", "tests", "-p", "test_rewrite*.py", "-v"),
         BACKEND, ("backend/tests/test_rewrite.py", "backend/tests/test_rewrite_goals.py"),
         "命名条目折行合并；纯精简跳过策划；非缩短候选有界反馈；事实门禁不变", BACKEND_PATHS, "backend"),
    Case("RES-PDF-STYLE-01", ("RES-PDF-STYLE-01",), ("简历", "PDF"), "原样式保留与扩容分页",
         (PYTHON, "-m", "unittest", "discover", "-s", "tests", "-p", "test_pdf_layout_isolation.py", "-v"),
         BACKEND, ("backend/tests/test_pdf_layout_isolation.py", "backend/rewrite_pdf.py"),
         "原头部像素一致、图片和相邻字体保留、正文颜色字号及完整性、页码重映射", BACKEND_PATHS, "backend"),
    Case("RES-PARSER-01", ("RES-PARSER-01",), ("简历", "文档识别"), "MinerU 本地解析对照协议",
         (PYTHON, "-m", "unittest", "discover", "-s", "tests", "-p", "test_mineru_layout_lab.py", "-v"),
         BACKEND, ("backend/tests/test_mineru_layout_lab.py", "backend/eval/mineru_layout_lab.py"),
         "完整页码、文本覆盖、坐标与缺失内容检查；夹具非真实模型质量验收", BACKEND_PATHS, "backend"),
    account_case("OWN-PDF", ("AUTH-01", "OWN-01"), ("账号", "简历", "SSE"), "双账号 PDF 和退出",
                 "test_vertical_uploaded_pdf_isolation_and_logout", "401 → A 上传与预览 200 → B 404 → A 退出后旧会话 401"),
    account_case("AUTH-USERNAME", ("AUTH-02",), ("账号",), "并发注册与用户名去重",
                 "test_parallel_registration_normalizes_username", "一条账号记录，一个请求返回 201，另一个返回 409"),
    account_case("AUTH-PASSWORD", ("AUTH-03",), ("账号",), "本地密码登录",
                 "test_local_password_login_and_no_email_recovery", "正确密码登入，错误密码 401，邮箱与找回入口 404"),
    account_case("PREF-REVISION", ("PREF-01",), ("账号", "记忆"), "偏好并发、清除与重放",
                 "test_preferences_revision_replay_clear_and_false", "保存 0/false，旧写入被拒绝"),
    account_case("CTX-FIRST", ("CTX-01",), ("工作台", "记忆"), "新对话精确装配",
                 "test_new_context_one_batch_and_explicit_language", "只批查一次，英文覆盖默认值，未绑定旧 JD"),
    account_case("MIG-V7", ("MIG-01",), ("账号", "迁移"), "v7 副本迁移与恢复",
                 "test_v7_copy_and_restore", "旧数据保留、未知归属为空、v7 备份可恢复", "MigrationTest"),
    Case("HTTP-PREVIEW", ("OWN-01", "QA-01"), ("简历", "SSE"), "真实 HTTP 预览与重启续接",
         (PYTHON, "tests/http_smoke.py"), BACKEND, ("backend/tests/http_smoke.py",),
         "真实 HTTP、SSE 重放及 PDF 字节一致", BACKEND_PATHS, "http"),
    Case("RES-PDF-PREVIEW-RESTORE", ("RES-PDF-PREVIEW-RESTORE",), ("简历", "PDF", "浏览器"), "原 PDF 单一预览与选区 Tag 回归",
         (PYTHON, "tests/pdf_preview_restore_browser.py"), BACKEND, ("backend/tests/pdf_preview_restore_browser.py",),
         "原 Canvas、原浮层 Tag、提交不切换模板、原件不变、撤销像素一致", BACKEND_PATHS+FRONTEND_PATHS,
         "browser", "local_browser", True),
    Case("BROWSER-ACCOUNT", ("AUTH-01", "OWN-01", "QA-01", "QA-UI-02"), ("账号", "简历", "浏览器"), "浏览器登录门禁、预览与退出",
         (PYTHON, "tests/account_browser.py"), BACKEND, ("backend/tests/account_browser.py",),
         "未登录不发私有请求，过门禁后可预览，退出后旧 Cookie 无效", BACKEND_PATHS+FRONTEND_PATHS,
         "browser", "local_browser", True),
    Case("MEM-STORAGE-01", ("MEM-STORAGE-01","MEM-CACHE-01","MEM-SUMMARY-01","MEM-SNAPSHOT-01"), ("记忆","Agent Runtime"),
         "历史游标、LRU/TTL、增量摘要及安全快照", (PYTHON,"-m","unittest","discover","-s","tests","-p","test_memory_storage.py","-v"), BACKEND,
         ("backend/tests/test_memory_storage.py","backend/memory/","backend/context/"), "不删历史、缓存失效、摘要水位及暂停任务防压缩", BACKEND_PATHS,"backend"),
    Case("MEM-STATE-01", ("MEM-STATE-01","MEM-CTX-02","MEM-SEM-03"), ("记忆","Agent Runtime"),
         "偏好顺序合并、历史窗口与语义提取", (PYTHON,"-m","unittest","discover","-s","tests","-p","test_memory_engine.py","-v"), BACKEND,
         ("backend/tests/test_memory_engine.py","backend/memory_engine.py","backend/profiles.py"), "乱序追加不丢，清除防复活，精确证据与完整轮次预算", BACKEND_PATHS,"backend"),
    Case("RES-GOAL-12", ("RES-GOAL-12","RES-QUESTION-12","RES-PREVIEW-12"), ("简历","Agent Runtime"),
         "条目目标覆盖与局部重试", (PYTHON,"-m","unittest","discover","-s","tests","-p","test_rewrite_goals.py","-v"), BACKEND,
         ("backend/tests/test_rewrite_goals.py","backend/rewrite_goals.py","backend/rewrite_policy.py"), "多选目标逐条评价、换个说法不得照抄、仅稳定锚点保留通过条目", BACKEND_PATHS,"backend"),
    Case("RES-DELIVERY-11", ("RES-DELIVERY-11","CTX-STAGE-04"), ("简历","Agent Runtime"),
         "先交付、可选补证与逐阶段上下文预算", (PYTHON,"-m","unittest","discover","-s","tests","-p","test_rewrite.py","-v"), BACKEND,
         ("backend/tests/test_rewrite.py","backend/context_engine.py","backend/rewrite.py"), "候选可独立替换，补充事实仅在关联选区继承，生成与评价各自预算及超限拦截", BACKEND_PATHS,"backend"),
    Case("RES-DIFF-10", ("RES-DIFF-10","RES-CHAIN-09"), ("简历","Agent Runtime"),
         "格式变化与事实缺口分离", (PYTHON,"-m","unittest","discover","-s","tests","-p","test_rewrite.py","-v"), BACKEND,
         ("backend/tests/test_rewrite.py","backend/rewrite_policy.py","backend/rewrite.py"), "原始资料缺口非新增事实；空白变化非正文优化；真实风险仍拦截",
         BACKEND_PATHS,"backend"),
    Case("RES-CHAIN-09", ("RES-CHAIN-09","CTX-TASK-03","PDF-ADAPT-03"), ("简历","Agent Runtime"),
         "多轮关联、语义评价反馈、模型参数及 PDF 适配", (PYTHON,"-m","unittest","discover","-s","tests","-p","test_rewrite.py","-v"), BACKEND,
         ("backend/tests/test_rewrite.py","backend/rewrite_policy.py","backend/agent_runtime.py"), "独立评价触发一次优化，新指令继承候选和反馈，生成/审核温度分离，备用字体实际渲染",
         BACKEND_PATHS,"backend"),
    Case("RES-EVALUATE-08", ("RES-EVALUATE-08", "CTX-REWRITE-02"), ("简历", "Agent Runtime"),
         "自由成稿、覆盖信号、事实风险与上下文预算", (PYTHON, "-m", "unittest", "discover", "-s", "tests", "-p", "test_rewrite.py", "-v"), BACKEND,
         ("backend/tests/test_rewrite.py", "backend/context_engine.py", "backend/rewrite.py"), "重组段落不拒绝，事实风险不可替换，原文完整，超预算移除可选旧稿",
         BACKEND_PATHS, "backend"),
    Case("RES-UNIT-04", ("RES-UNIT-04",), ("简历", "Agent Runtime"),
         "按条目 ID 组装、缺失保留原文及防重复", (PYTHON, "-m", "unittest", "discover", "-s", "tests", "-p", "test_rewrite.py", "-k", "keyed_eight", "-v"), BACKEND,
         ("backend/tests/test_rewrite.py", "backend/rewrite.py"), "缺一条仍精确定位原文；完整 ID 重排还原；重复与未知 ID 拒绝",
         BACKEND_PATHS, "backend"),
    Case("RES-EVIDENCE-03", ("RES-EVIDENCE-03",), ("简历", "Agent Runtime"),
         "原文证据 ID 解析及失败诊断", (PYTHON, "-m", "unittest", "discover", "-s", "tests", "-p", "test_rewrite.py", "-k", "evidence", "-v"), BACKEND,
         ("backend/tests/test_rewrite.py", "backend/rewrite.py"), "有效 ID 还原逐字原文，跨选区引用拒绝，失败两次可诊断且原版本不变",
         BACKEND_PATHS, "backend"),
    Case("RT-SCENE-01", ("ARCH-RT-01", "RT-001", "RT-004", "RT-006", "RT-009", "RES-STRUCT-01", "RES-BOUNDARY-02"), ("Agent Runtime", "简历"),
         "简历列表保真、审核恢复、确认和撤销",
         (PYTHON, "-m", "unittest", "discover", "-s", "tests", "-p", "test_rewrite.py", "-v"), BACKEND,
         ("backend/tests/test_rewrite.py", "backend/agent_runtime.py", "backend/rewrite.py"),
         "实际 LangGraph、混合列表保真、候选重启不重复生成、幂等确认与撤销，原 PDF 保留，跨页项目边界、无日期标题和矢量圆点",
         BACKEND_PATHS, "backend"),
    Case("RT-SCENE-BROWSER", ("ARCH-RT-01", "RES-STRUCT-01"), ("Agent Runtime", "简历", "浏览器"),
         "简历原文与改写列表显示、确认及撤销",
         (PYTHON, "tests/runtime_scene_browser.py"), BACKEND,
         ("backend/tests/runtime_scene_browser.py",), "真实 Chromium 候选生成与核对期间同一加载状态且无草稿泄露；两侧列表符号相同，确认 v1，撤销 v2 原 PDF 字节一致",
         BACKEND_PATHS+FRONTEND_PATHS, "browser", "local_browser", True),
    Case("HOME-FIRST-HOP", ("HOME-TAG-04", "HOME-ROUTE-01", "HOME-API-01", "HOME-CONFLICT-01", "HOME-GATE-01"), ("工作台", "SSE"),
         "首页入口、冲突确认和请求重放",
         (PYTHON, "-m", "unittest", "discover", "-s", "tests", "-p", "test_chat_runtime.py", "-v"),
         BACKEND, ("backend/tests/test_chat_runtime.py",), "双指针阈值、入口快照、冲突确认、历史失效、幂等及运行命令通过",
         BACKEND_PATHS, "backend"),
    Case("HOME-ROUTE-PREVIEW", ("HOME-TAG-04", "HOME-ROUTE-01", "HOME-CONFLICT-01"), ("工作台", "分流"),
         "语义路由独立试跑", (PYTHON, "tests/route_preview_acceptance.py"), BACKEND,
         ("backend/tests/route_preview_acceptance.py", "backend/workspace_route_preview.py"),
         "输出首页入口、候选分数和是否建议切换；无聊天生成", BACKEND_PATHS, "backend"),
    Case("UPLOAD-CHECKPOINT", ("HOME-UPLOAD-02",), ("简历", "后端"),
         "PDF分页断点、重启、停止及幂等", (PYTHON, "-m", "unittest", "discover", "-s", "tests", "-p", "test_upload.py", "-v"), BACKEND,
         ("backend/tests/test_upload.py", "backend/010.sql"), "重启保留已完成页、旧代拒写、续跑跳过已提交页、清理和旧格式回归",
         BACKEND_PATHS, "backend"),
    Case("HOME-UPLOAD-BROWSER", ("HOME-UPLOAD-02",), ("工作台", "简历", "浏览器"),
         "附件同行、PDF分页断点和跨模块恢复", (PYTHON, "tests/workspace_browser.py", "--upload-only"), BACKEND,
         ("backend/tests/workspace_browser.py",), "真实PDF第1页只解析一次；暂停保留页数，切换模块/刷新恢复卡片，完成后可发送",
         BACKEND_PATHS+FRONTEND_PATHS, "browser", "local_browser", True),
    Case("HOME-COMPOSER-BROWSER", ("HOME-COMPOSER-02",), ("工作台", "浏览器"),
         "输入区状态去重与附件停止", (PYTHON, "tests/workspace_browser.py", "--composer-only"), BACKEND,
         ("backend/tests/workspace_browser.py",), "生成暂停继续同位反馈、普通状态无额外文案、取消附件无错误、真实失败保留提示",
         BACKEND_PATHS+FRONTEND_PATHS, "browser", "local_browser", True),
    Case("HOME-PANEL-RUN-BROWSER", ("QA-UI-02", "HOME-TAG-04", "HOME-PANEL-01", "HOME-RUN-01", "HOME-FILTER-01", "HOME-ANCHOR-01", "HOME-VISUAL-02", "HOME-GEO-03", "UI-008", "HOME-GEO-04", "HOME-GEO-05"), ("工作台", "浏览器"),
         "工作台确认面板、筛选和导航", (PYTHON, "tests/workspace_browser.py"), BACKEND,
         ("backend/tests/workspace_browser.py",), "模式切换、暂停继续、内嵌筛选、岗位可选通勤条件、附件悬停、窄屏与消息定位",
         BACKEND_PATHS+FRONTEND_PATHS, "browser", "local_browser", True),
    Case("AGENT-COMPONENTS-17", ("AGENT-COMPONENTS-17",), ("简历","Agent Runtime"), "LangGraph 公共节点缓存与运行内检查点", (PYTHON,"-m","unittest","discover","-s","tests","-p","test_agent_cache.py","-v"), BACKEND, ("backend/tests/test_agent_cache.py","backend/agent_runtime.py"), "公开静态目标缓存键不含私人数据、图已接入检查点", BACKEND_PATHS,"backend"),
    Case("RES-FACT-19", ("RES-FACT-19",), ("简历","Agent Runtime"), "事实驱动写作子图", (PYTHON,"-m","unittest","discover","-s","tests","-p","test_fact_workflow.py","-v"), BACKEND, ("backend/tests/test_fact_workflow.py","backend/fact_workflow.py","backend/rewrite.py"), "证据限定、Send/Reducer、原文保底、取消、正式API接线", BACKEND_PATHS,"backend"),
    Case("RUN-RECOVERY-18", ("RUN-RECOVERY-18",), ("Agent Runtime","恢复"), "重启恢复已存在检查点", (PYTHON,"-m","unittest","discover","-s","tests","-p","test_restart_recovery.py","-v"), BACKEND, ("backend/tests/test_restart_recovery.py","backend/app.py"), "现有检查点按真实代次幂等更新、连续启动不重复历史记录", BACKEND_PATHS,"backend"),
    Case("MODEL-HARNESS-16", ("MODEL-HARNESS-16",), ("简历","模型适配"), "模型输出预算与 LangChain 结构化解析", (PYTHON,"-m","unittest","discover","-s","tests","-p","test_model*.py","-v"), BACKEND, ("backend/tests/test_model_service.py","backend/tests/test_model_structured.py","backend/model_service.py","backend/model_structured.py"), "思考模式适配、截断分类、完整 JSON 和类型校验、有限重试", BACKEND_PATHS,"backend"),
    Case("RES-LAB-15", ("RES-LAB-15",), ("简历","模型评测"), "隔离提示词实验策略", (PYTHON,"-m","unittest","discover","-s","tests","-p","test_prompt_lab.py","-v"), BACKEND, ("backend/tests/test_prompt_lab.py","backend/eval/prompt_lab.py"), "四种策略调用及上下文隔离；真实效果另由 Actions 验证", BACKEND_PATHS,"backend"),
    Case("RES-PLAN-14", ("RES-PLAN-14",), ("简历","Agent Runtime"), "独立写作策略与事实边界", (PYTHON,"-m","unittest","discover","-s","tests","-p","test_rewrite_planning.py","-v"), BACKEND, ("backend/tests/test_rewrite_planning.py","backend/rewrite_planning.py","backend/agent_runtime.py"), "逐条有依据的策略、缺模型不伪造规划", BACKEND_PATHS,"backend"),
    Case("RES-PATCH-13", ("RES-PATCH-13",), ("简历","Agent Runtime"), "事实增量 Patch 与保真", (PYTHON,"-m","unittest","discover","-s","tests","-p","test_rewrite_patch.py","-v"), BACKEND, ("backend/tests/test_rewrite_patch.py","backend/rewrite_patch.py"), "指定条目合并、数字遗漏拦截、非目标原样继承", BACKEND_PATHS,"backend"),
    Case("LIVE-QUALITY", ("RES-QUALITY-13",), ("简历",), "真实模型质量评测（单场景10次）", (PYTHON,"eval/rewrite_quality.py","--case","EVAL-02","--repeats","10","--output","quality/local.json"), BACKEND, ("backend/eval/rewrite_quality.py",), "独立评分、事实核验、交付及记录，真实模型密钥必需", BACKEND_PATHS,"external","model",True),
    Case("LIVE-MODEL", ("QA-01",), ("简历",), "真实模型改写", (PYTHON, "tests/model_acceptance.py"), BACKEND,
         ("backend/tests/model_acceptance.py",), "真实模型完成改写与证据校验", BACKEND_PATHS, "external", "model", True),
    Case("LIVE-CHROME", ("QA-01",), ("Chrome 插件",), "Chrome 扩展实机", (), BACKEND,
         ("backend/tests/browser_smoke.py",), "扩展实际装载且侧栏可用", BACKEND_PATHS+FRONTEND_PATHS, "external", "chrome_extension", True),
)}
GROUPS = ("quick", "frontend", "backend", "accounts", "http", "browser", "external", "all")


def select(target):
    if target in CASES:
        return [CASES[target]]
    if target not in GROUPS:
        raise ValueError("未登记测试入口")
    if target == "all":
        # Keep sensitive/manual checks visible but never execute them implicitly.
        return list(CASES.values())
    return [case for case in CASES.values() if case.group == target]


def fingerprints(cases):
    """Hash only checked-in source boundaries plus new files under those boundaries."""
    candidates = list((ROOT / "backend").glob("*.py")) + list((ROOT / "backend").glob("*.sql"))
    candidates += [p for p in (BACKEND / "tests").glob("*") if p.is_file()]
    candidates += list(BACKEND.glob("requirements*.txt"))
    candidates += [p for p in (FRONTEND / "src").rglob("*") if p.is_file()]
    candidates += [p for p in (FRONTEND / "tests").rglob("*") if p.is_file()]
    candidates += list(FRONTEND.glob("package*.json")) + list(FRONTEND.glob("*config*"))
    contents = {}
    for p in sorted(set(candidates)):
        if p.is_file() and not p.is_symlink():
            try:
                contents[p.relative_to(ROOT).as_posix()] = hashlib.sha256(p.read_bytes()).digest()
            except FileNotFoundError:
                continue
    registry = hashlib.sha256(Path(__file__).read_bytes()).digest()
    results = {}
    for case in cases:
        digest = hashlib.sha256(registry)
        for filename, value in contents.items():
            if any(fnmatch.fnmatchcase(filename, match) for match in case.paths):
                digest.update(filename.encode())
                digest.update(value)
        results[case.id] = digest.hexdigest()
    return results


def test_environment(database):
    values = {k: v for k, v in os.environ.items()
              if not k.startswith(("XINGLV_", "DEEPSEEK_", "SUPABASE_", "OPENAI_"))
              and k not in {"NODE_OPTIONS", "PYTHONPATH", "PYTHONSTARTUP", "AUTH_TOKEN", "GITHUB_TOKEN", "GH_TOKEN"}}
    values.update(XINGLV_DB=str(database), XINGLV_ENV="test", PYTHONUTF8="1")
    return values


def execute(case, *, allow_manual=False):
    if not case.command or case.manual and not allow_manual:
        return {"status": "unverified", "actual": f"需要单独验收：{case.environment}。", "log": ""}
    live_model = case.environment == "model"
    if live_model and not all(os.getenv(key) for key in ("XINGLV_MODEL_API_KEY", "XINGLV_MODEL_NAME")):
        return {"status": "unverified", "actual": "未配置真实模型凭据或模型名。", "log": ""}
    started = time.monotonic()
    args = list(case.command)
    if args[0] == "npm":
        executable = shutil.which("npm")
        if not executable:
            return {"status": "unverified", "actual": "未安装 npm。", "log": ""}
        if os.name == "nt":
            # Use node and npm-cli directly. No cmd.exe or arbitrary command input.
            cli = Path(executable).parent / "node_modules" / "npm" / "bin" / "npm-cli.js"
            if not cli.is_file() or not shutil.which("node"):
                return {"status": "unverified", "actual": "找不到 Node.js 脚本入口。", "log": ""}
            args[:1] = [shutil.which("node"), str(cli)]
        else:
            args[0] = executable
    with tempfile.TemporaryDirectory(prefix="xinglv-qa-") as work:
        output = Path(work) / "log.txt"
        env = test_environment(Path(work) / "test.sqlite3")
        if live_model:
            for key in ("XINGLV_MODEL_API_KEY", "XINGLV_MODEL_NAME", "XINGLV_MODEL_BASE_URL", "XINGLV_MODEL_INPUT_BYTES"):
                if key in os.environ:
                    env[key] = os.environ[key]
        try:
            with output.open("wb") as log:
                result = subprocess.run(args, cwd=case.cwd, env=env,
                                        stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, timeout=120)
            code, actual = result.returncode, f"退出码 {result.returncode}"
        except subprocess.TimeoutExpired:
            code, actual = -1, "测试超时（120 秒）"
        except OSError:
            code, actual = -1, "无法启动测试进程，请检查依赖"
        with output.open("rb") as log:
            log.seek(max(0, output.stat().st_size - 50000))
            evidence = log.read().decode("utf-8", errors="replace")
    status = "passed" if code == 0 else "unverified" if code == 77 else "failed"
    return {"status": status, "actual": actual, "log": evidence, "duration_ms": int((time.monotonic()-started)*1000)}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("target", choices=[*GROUPS, *CASES])
    opts = parser.parse_args()
    failed = False
    for item in select(opts.target):
        result = execute(item, allow_manual=opts.target == item.id or opts.target == "browser")
        print(f"[{result['status']}] {item.id} {item.title}\n{result['log']}", flush=True)
        failed |= result["status"] == "failed"
    raise SystemExit(1 if failed else 0)
