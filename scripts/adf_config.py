#!/usr/bin/env python3
"""agent-dev-flow 的設定讀取。hook 與 adf 都用這一支,只用 Python 標準函式庫。

每個專案一個設定檔 <專案>/.claude/agent-dev-flow.json。三種狀態:
  missing 沒有設定檔 → 所有檢查放行,開場提醒說「還沒設定」
  broken  讀不懂(不是合法 JSON、型別不對)→ 只有不需要設定的檢查照預設值運作;gate 不放行
  ok      缺的欄位用預設值;需要那個欄位的檢查自動關,並且說得出原因
"""
from __future__ import annotations

import fnmatch
import json
import os
import subprocess

CONFIG_REL = os.path.join(".claude", "agent-dev-flow.json")
OFF_REL = os.path.join(".claude", "agent-dev-flow.off")
STATE_REL = ".adf"
PLUGIN = "agent-dev-flow"
ROLES = ("implementer", "examiner", "reviewer", "acceptance", "researcher")
READONLY_ROLES = ("examiner", "reviewer", "acceptance", "researcher")

SECRET_GLOBS = [".env", ".env.*", "*.pem", "*.key", "*.keystore", "*.jks", "settings.local.json"]
SECRET_EXCEPT = (".env.example", ".env.sample", ".env.template")

# 規格一定要有的章節(「已確認」開工前才補,新建規格時不查)
SPEC_SECTIONS = ["要解的問題", "這版做", "邊界決定", "這版不做", "資料與安全", "環境差異與提示文字",
                 "驗證", "會踩到的 5 種情況", "計畫"]
TIERS = ("輕", "一般", "重")

DEFAULTS: dict = {
    "version": 1,
    "language": "zh-TW",
    "approvers": ["負責人"],
    "deploy_approvers": [],
    "product_paths": [],
    "ui_paths": [],
    "heavy_paths": [],
    "commands": {},
    "gate": {"required": []},
    "stop_check": {"run": [], "paths": [], "timeout": 240},
    "has_ui": False,
    "ui": {"base_url": "", "users": "", "viewports": [390, 320]},
    "second_opinion": {"enabled": False, "command": ""},
    "protected": {"no_read": list(SECRET_GLOBS), "no_commit": list(SECRET_GLOBS), "data": "",
                  "subagent_no_edit": [CONFIG_REL, OFF_REL, ".claude/settings.json", ".claude/settings.local.json"]},
    "outbound_tools": [],
    "blocked_commands": [],
    "models": {},
    "docs": {"specs": "docs/specs", "acceptance": "docs/acceptance", "reviews": "docs/reviews", "research": "docs/research"},
    "hooks": {},
    "notes": {"enabled": False, "memory_dir": "docs/notes", "inbox": ".adf/notes-inbox", "model": "opus"},
}

# 型別:str / bool / int / [str] / {str:str} / {str:bool}
_TYPES = {
    "version": "int", "language": "str", "approvers": "[str]", "deploy_approvers": "[str]",
    "product_paths": "[str]", "ui_paths": "[str]", "heavy_paths": "[str]", "commands": "{str:str}",
    "gate.required": "[str]", "stop_check.run": "[str]", "stop_check.paths": "[str]", "stop_check.timeout": "int", "has_ui": "bool", "ui.base_url": "str", "ui.users": "str", "ui.viewports": "[int]",
    "second_opinion.enabled": "bool", "second_opinion.command": "str",
    "protected.no_read": "[str]", "protected.no_commit": "[str]", "protected.data": "str",
    "protected.subagent_no_edit": "[str]", "outbound_tools": "[str]", "models": "{str:str}",
    "docs.specs": "str", "docs.acceptance": "str", "docs.reviews": "str", "docs.research": "str",
    "hooks": "{str:bool}", "notes.enabled": "bool", "notes.memory_dir": "str", "notes.inbox": "str",
    "notes.model": "str",
}
_GROUPS = ("gate", "stop_check", "ui", "second_opinion", "protected", "docs", "notes")

HOOK_NAMES = {
    "H1": "金鑰檔不進 git、不整包加",
    "H2": "子 agent 禁區(push、tag、部署、讀金鑰檔、改設定)",
    "H3": "唯讀角色不改專案",
    "H4": "主對話不改產品程式",
    "H5": "部署只走 adf deploy、自訂擋下的指令",
    "H6": "派工的模型照設定",
    "H7": "新規格要有範本章節",
    "H8": "等待迴圈不用 pgrep -f",
    "H9": "對外訊息不含金鑰",
    "H10": "回覆用設定的語言",
    "H11": "開關、設定檔、人工放行只能由人動",
    "H12": "檢查沒過不准收工",
}
OPTIONAL_HOOKS = ("H12",)  # 選用:沒開是正常的,開場不提醒,只在 doctor 列
NO_CONFIG_HOOKS = ("H1", "H2", "H3", "H8", "H11")  # 設定檔壞掉時仍照預設值運作的


def _is(v, t: str) -> bool:
    if t == "str":
        return isinstance(v, str)
    if t == "bool":
        return isinstance(v, bool)
    if t == "int":
        return isinstance(v, int) and not isinstance(v, bool)
    if t == "[str]":
        return isinstance(v, list) and all(isinstance(x, str) for x in v)
    if t == "[int]":
        return isinstance(v, list) and all(isinstance(x, int) and not isinstance(x, bool) for x in v)
    if t == "{str:str}":
        return isinstance(v, dict) and all(isinstance(k, str) and isinstance(x, str) for k, x in v.items())
    if t == "{str:bool}":
        return isinstance(v, dict) and all(isinstance(k, str) and isinstance(x, bool) for k, x in v.items())
    return False


_TYPE_WORDS = {"str": "文字", "bool": "true 或 false", "int": "整數", "[str]": "文字的清單", "[int]": "整數的清單",
               "{str:str}": "「名稱: 文字」的對照表", "{str:bool}": "「名稱: true 或 false」的對照表"}


def find_project(cwd: str | None = None) -> str:
    """專案根目錄:CLAUDE_PROJECT_DIR → 往上找設定檔 → 往上找 .git → cwd。"""
    env = os.environ.get("ADF_PROJECT") or os.environ.get("CLAUDE_PROJECT_DIR")
    if env and os.path.isdir(env):
        return os.path.abspath(env)
    start = os.path.abspath(cwd or os.getcwd())
    for marker in (CONFIG_REL, ".git"):
        d = start
        while True:
            if os.path.exists(os.path.join(d, marker)):
                return d
            up = os.path.dirname(d)
            if up == d:
                break
            d = up
    return start


class Config:
    def __init__(self, project: str):
        self.project = os.path.abspath(project)
        self.path = os.path.join(self.project, CONFIG_REL)
        self.status = "missing"
        self.error = ""
        self.raw: dict = {}
        self.data: dict = json.loads(json.dumps(DEFAULTS))
        self._load()

    # ---- 讀檔
    def _load(self) -> None:
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, encoding="utf-8") as f:
                text = f.read()
            raw = json.loads(text)
        except json.JSONDecodeError as e:
            self.status, self.error = "broken", f"第 {e.lineno} 行第 {e.colno} 個字附近不是合法的 JSON({e.msg})"
            return
        except (OSError, UnicodeDecodeError) as e:
            self.status, self.error = "broken", f"讀不到檔案({type(e).__name__})"
            return
        if not isinstance(raw, dict):
            self.status, self.error = "broken", "最外層要是 { } 包起來的物件"
            return
        err = self._validate(raw)
        if err:
            self.status, self.error = "broken", err
            return
        self.raw = raw
        self.status = "ok"
        for k, v in raw.items():
            if k in _GROUPS and isinstance(v, dict):
                self.data[k].update(v)
            else:
                self.data[k] = v

    @staticmethod
    def _validate(raw: dict) -> str:
        for g in _GROUPS:
            if g in raw and not isinstance(raw[g], dict):
                return f"欄位 {g} 要是 {{ }} 包起來的物件"
        for key, t in _TYPES.items():
            if "." in key:
                g, k = key.split(".", 1)
                if g not in raw or k not in raw[g]:
                    continue
                v = raw[g][k]
            else:
                if key not in raw:
                    continue
                v = raw[key]
            if not _is(v, t):
                return f"欄位 {key} 的型別不對,要是{_TYPE_WORDS[t]}"
        bc = raw.get("blocked_commands", [])
        if not isinstance(bc, list):
            return "欄位 blocked_commands 的型別不對,要是清單"
        for i, b in enumerate(bc):
            if not (isinstance(b, dict) and isinstance(b.get("match"), str) and b["match"].strip()
                    and b.get("who", "all") in ("all", "main", "sub") and isinstance(b.get("say", ""), str)):
                return f"欄位 blocked_commands 第 {i + 1} 項要有 match(文字),who 只能是 all、main、sub,say 是文字"
        return ""

    # ---- 取值
    def get(self, key: str, default=None):
        d = self.data
        for part in key.split("."):
            if not isinstance(d, dict) or part not in d:
                return default
            d = d[part]
        return d

    def has(self, key: str) -> bool:
        """使用者有沒有填這個欄位(空字串、空清單算沒填)。"""
        d = self.raw
        for part in key.split("."):
            if not isinstance(d, dict) or part not in d:
                return False
            d = d[part]
        return d not in ("", [], {}, None)

    def abs(self, rel: str) -> str:
        return os.path.normpath(os.path.join(self.project, rel))

    @property
    def state_dir(self) -> str:
        return os.path.join(self.project, STATE_REL)

    @property
    def off(self) -> bool:
        return os.path.exists(os.path.join(self.project, OFF_REL))

    def deploy_approvers(self) -> list[str]:
        return self.get("deploy_approvers") or self.get("approvers") or ["負責人"]

    def model_for(self, role: str) -> str:
        return (self.get("models") or {}).get(role, "inherit") or "inherit"

    def language_is_cjk(self) -> bool:
        return str(self.get("language", "")).lower().split("-")[0] in ("zh", "ja", "ko")

    # ---- 每條 hook 開或關、為什麼
    def hooks(self) -> dict[str, tuple[bool, str]]:
        out: dict[str, tuple[bool, str]] = {}
        for h in HOOK_NAMES:
            if self.off:
                out[h] = (False, "開關檔存在(全部關閉)")
            elif self.status == "missing":
                out[h] = (False, "這個專案還沒設定")
            elif self.status == "broken":
                out[h] = (True, "設定檔壞掉,用預設值") if h in NO_CONFIG_HOOKS else (False, "設定檔壞掉")
            elif self.data.get("hooks", {}).get(h) is False:
                out[h] = (False, "設定檔 hooks 把它關了")
            else:
                out[h] = self._need(h)
        return out

    def _need(self, h: str) -> tuple[bool, str]:
        if h == "H4" and not self.has("product_paths"):
            return False, "缺 product_paths"
        if h == "H5" and not (self.has("commands.deploy") or self.has("blocked_commands")):
            return False, "缺 commands.deploy,也沒有 blocked_commands"
        if h == "H6" and not any(self.model_for(r) != "inherit" for r in ROLES):
            return False, "models 沒有指定任何角色的模型"
        if h == "H9" and not self.has("outbound_tools"):
            return False, "缺 outbound_tools"
        if h == "H10" and not self.language_is_cjk():
            return False, f"語言 {self.get('language')} 不是中日韓語系,這條檢查只認得中日韓文字"
        if h == "H12" and not self.has("stop_check.run"):
            return False, "選用,要開就在 stop_check.run 列指令名"
        return True, ""

    def hook_on(self, h: str) -> bool:
        return self.hooks()[h][0]

    def unprotected(self) -> list[str]:
        """沒有保護的層:設定上缺了哪幾層檢查(doctor 與 gate 通過訊息會列出來)。"""
        out = []
        cmds = self.get("commands") or {}
        if not cmds.get("e2e"):
            out.append("沒有設定 e2e:使用者實際操作這一層沒有自動保護,靠審查員與人工確認。")
        if not (self.get("gate.required") or []):
            out.append("沒有設定測試指令:gate 不會重跑任何測試。")
        if not cmds.get("deploy"):
            out.append("沒有設定部署指令:部署這一層沒有保護,沒過 gate 的版本也能被手動上線。")
        return out


def load(cwd: str | None = None) -> Config:
    return Config(find_project(cwd))


# ---- 路徑比對
def rel_to(path: str, base: str) -> str | None:
    p, b = os.path.normpath(path), os.path.normpath(base)
    if p == b:
        return ""
    if p.startswith(b.rstrip(os.sep) + os.sep):
        return p[len(b.rstrip(os.sep)) + 1:]
    return None


def under_any(path_abs: str, project: str, dirs: list[str]) -> bool:
    """path 在 dirs(相對專案的目錄或檔案)任何一個底下。"""
    for d in dirs:
        d = d.strip()
        if not d:
            continue
        base = d if os.path.isabs(d) else os.path.join(project, d)
        if rel_to(path_abs, base) is not None:
            return True
    return False


def match_globs(path: str, globs: list[str]) -> bool:
    """檔名或相對路徑符合任何一個樣式;.env.example 這類範例檔不算。"""
    p = path.replace("\\", "/")
    name = p.rstrip("/").split("/")[-1]
    if name in SECRET_EXCEPT:
        return False
    for g in globs:
        g = g.strip()
        if not g:
            continue
        if "/" in g:
            g2 = g.rstrip("/")
            if fnmatch.fnmatch(p, g2) or fnmatch.fnmatch(p, "*/" + g2) or p.endswith("/" + g2) or ("/" + g2 + "/") in ("/" + p):
                return True
        elif fnmatch.fnmatch(name, g):
            return True
    return False


# ---- git 小工具(adf 與 hook 共用)
def git(project: str, *args: str) -> tuple[int, str]:
    try:
        r = subprocess.run(["git", "-C", project, *args], capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout
    except (OSError, subprocess.SubprocessError):
        return 1, ""


def is_git_repo(project: str) -> bool:
    code, out = git(project, "rev-parse", "--is-inside-work-tree")
    return code == 0 and out.strip() == "true"


def head(project: str) -> str:
    code, out = git(project, "rev-parse", "HEAD")
    return out.strip() if code == 0 else ""
