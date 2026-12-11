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
BACKEND_PATHS = ("backend/*.py", "backend/*.sql", "backend/requirements.txt", "backend/tests/*")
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
    account_case("OWN-PDF", ("AUTH-01", "OWN-01"), ("账号", "简历", "SSE"), "双账号 PDF 和退出",
                 "test_vertical_uploaded_pdf_isolation_and_logout", "401 → A 上传与预览 200 → B 404 → A 退出后旧会话 401"),
    account_case("AUTH-LINK", ("AUTH-02",), ("账号",), "并发注册与重复链接",
                 "test_parallel_signup_and_one_time_link", "单个本地账号与一次有效链接消费"),
    account_case("AUTH-RESET", ("AUTH-03",), ("账号",), "密码重置与旧登录竞态",
                 "test_reset_invalidates_concurrent_old_login", "旧密码请求即使晚返回也不能创建会话"),
    account_case("PREF-REVISION", ("PREF-01",), ("账号", "记忆"), "偏好并发、清除与重放",
                 "test_preferences_revision_replay_clear_and_false", "保存 0/false，旧写入被拒绝"),
    account_case("CTX-FIRST", ("CTX-01",), ("工作台", "记忆"), "新对话精确装配",
                 "test_new_context_one_batch_and_explicit_language", "只批查一次，英文覆盖默认值，未绑定旧 JD"),
    account_case("MIG-V7", ("MIG-01",), ("账号", "迁移"), "v7 副本迁移与恢复",
                 "test_v7_copy_and_restore", "旧数据保留、未知归属为空、v7 备份可恢复", "MigrationTest"),
    Case("HTTP-PREVIEW", ("OWN-01", "QA-01"), ("简历", "SSE"), "真实 HTTP 预览与重启续接",
         (PYTHON, "tests/http_smoke.py"), BACKEND, ("backend/tests/http_smoke.py",),
         "真实 HTTP、SSE 重放及 PDF 字节一致", BACKEND_PATHS, "http"),
    Case("BROWSER-ACCOUNT", ("AUTH-01", "OWN-01", "QA-01"), ("账号", "简历", "浏览器"), "浏览器登录门禁、预览与退出",
         (PYTHON, "tests/account_browser.py"), BACKEND, ("backend/tests/account_browser.py",),
         "未登录不发私有请求，过门禁后可预览，退出后旧 Cookie 无效", BACKEND_PATHS+FRONTEND_PATHS,
         "browser", "local_browser", True),
    Case("LIVE-MAIL", ("AUTH-02", "AUTH-03"), ("账号",), "真实收信、验信与找回", (), BACKEND,
         ("docs/Account-Requirements-and-API-Design.md",), "真实邮箱送达且链接一次性", BACKEND_PATHS, "external", "identity_smtp", True),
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
    candidates.append(BACKEND / "requirements.txt")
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
