"""測試共用:建暫存專案、跑 hook。"""
import atexit
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
ADF = os.path.join(ROOT, "bin", "adf")
sys.path.insert(0, SCRIPTS)

FULL = {
    "version": 1, "language": "zh-TW", "approvers": ["負責人"], "product_paths": ["src"], "ui_paths": ["src/ui"],
    "heavy_paths": ["src/pay"], "commands": {"test": "python3 -m unittest discover -s tests -q", "deploy": "npm run build && npm run deploy"},
    "gate": {"required": ["test"]}, "has_ui": False, "outbound_tools": ["mcp__chat__send"],
    "blocked_commands": [{"match": "danger --now", "who": "sub", "say": "這個指令只有主對話能跑"}],
    "models": {"implementer": "opus", "acceptance": "opus", "researcher": "fable"},
    "notes": {"enabled": True},
}


_DIRS = []


@atexit.register
def _cleanup():
    for d in _DIRS:
        shutil.rmtree(d, ignore_errors=True)


def clean_env(extra=None):
    e = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE_") and k not in ("ADF_PROJECT", "ADF_NOTES_CHILD", "ADF_IN_RUN")}
    e.update(extra or {})
    return e


def adf(project, *args, env=None, input=None):
    r = subprocess.run([sys.executable, ADF, *args], cwd=project, capture_output=True, text=True, env=clean_env(env), input=input)
    return r.returncode, r.stdout + r.stderr


def sh(cwd, *args, check=True):
    return subprocess.run(list(args), cwd=cwd, capture_output=True, text=True, check=check)


def mkproj(config=FULL, git=True, raw=None):
    """暫存專案;config=None 不寫設定檔;raw 是直接寫進設定檔的文字(用來做壞掉的檔)。"""
    d = os.path.realpath(tempfile.mkdtemp(prefix="adf t "))  # 路徑故意有空白
    if git:
        sh(d, "git", "init", "-q", ".")
        sh(d, "git", "config", "user.email", "t@example.invalid")
        sh(d, "git", "config", "user.name", "t")
    os.makedirs(os.path.join(d, ".claude"))
    _DIRS.append(d)
    if raw is not None:
        write(d, ".claude/agent-dev-flow.json", raw)
    elif config is not None:
        write(d, ".claude/agent-dev-flow.json", json.dumps(config, ensure_ascii=False))
    return d


def write(d, rel, text):
    p = os.path.join(d, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return p


def read(d, rel):
    with open(os.path.join(d, rel), encoding="utf-8") as f:
        return f.read()


def commit(d, msg="c"):
    sh(d, "git", "add", "--all")
    sh(d, "git", "commit", "-q", "-m", msg, "--allow-empty")
    return sh(d, "git", "rev-parse", "HEAD").stdout.strip()


def hook(script, payload, project, env=None, raw=None):
    e = clean_env(env)
    if isinstance(payload, dict):
        payload.setdefault("cwd", project)
    r = subprocess.run([sys.executable, os.path.join(SCRIPTS, script)], input=raw if raw is not None else json.dumps(payload),
                       capture_output=True, text=True, cwd=project, env=e)
    return r.returncode, r.stdout, r.stderr


def guard(project, tool, ti, sub=None, cwd=None):
    p = {"tool_name": tool, "tool_input": ti, "cwd": cwd or project}
    if sub:
        p["agent_id"] = "a1"
        p["agent_type"] = sub
    code, _, err = hook("guard.py", p, project)
    return code, err


def bash(project, cmd, sub=None, cwd=None):
    return guard(project, "Bash", {"command": cmd}, sub, cwd)
