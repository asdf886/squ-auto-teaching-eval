"""
基于 Chrome DevTools Protocol (CDP) 的零外部驱动浏览器自动化引擎。
直接调用 Windows 内置 Microsoft Edge 或 Google Chrome，支持多标签页、多 iframe、弹窗自动确认。
"""
import json
import os
import socket
import subprocess
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    import winreg
except ImportError:  # 允许在非 Windows 环境进行静态检查与导入
    winreg = None

import requests
import websocket

from eval_scripts import (
    CLICK_CONFIRM_MODAL_JS,
    CLICK_REFRESH_OR_NEXT_PAGE_JS,
    DETECT_PAGE_JS,
    FILL_QUESTIONNAIRE_JS,
    build_click_menu_search_result_js,
    build_click_submit_js,
    build_fill_reason_js,
    build_open_next_unfinished_js,
    build_type_menu_search_js,
)
from storage import BROWSER_PROFILE_DIR, DATA_DIR, CommentPicker

# 本地 CDP 通信专用 Session：禁用系统/环境变量代理，防止 Clash/VPN/校园网代理导致 127.0.0.1 卡死超时
_LOCAL_HTTP = requests.Session()
_LOCAL_HTTP.trust_env = False
_LOCAL_HTTP.proxies = {"http": None, "https": None}
_LAST_PORT_FILE = DATA_DIR / "last_cdp_port.txt"


WELCOME_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <title>全自动教评助手 - 登录引导</title>
  <style>
    body {
      font-family: "Microsoft YaHei", "Segoe UI", sans-serif;
      background: linear-gradient(135deg, #eef4ff 0%, #f8fafc 100%);
      color: #1e293b;
      display: flex;
      justify-content: center;
      align-items: center;
      min-height: 100vh;
      margin: 0;
    }
    .card {
      background: #ffffff;
      border-radius: 16px;
      padding: 36px 42px;
      max-width: 620px;
      box-shadow: 0 12px 32px rgba(15, 23, 42, 0.08);
      border: 1px solid #e2e8f0;
    }
    h1 { margin: 0 0 12px; font-size: 24px; color: #0f4c81; }
    p { line-height: 1.8; color: #475569; margin: 8px 0; }
    .steps { margin-top: 20px; padding-left: 20px; line-height: 2; color: #334155; }
    .tip {
      margin-top: 20px;
      background: #f0f9ff;
      border-left: 4px solid #0284c7;
      padding: 12px 16px;
      border-radius: 6px;
      font-size: 14px;
      color: #0369a1;
    }
  </style>
</head>
<body>
  <div class="card">
    <h1>全自动教评浏览器已就绪</h1>
    <p>请在当前浏览器窗口中完成以下操作，随后回到桌面软件点击 <b>“开始全自动评教”</b>：</p>
    <ol class="steps">
      <li>在上方地址栏输入并打开你所在学校的<b>教务管理信息系统</b>网址。</li>
      <li>使用你的学号密码或扫码完成登录（支持统一身份认证与验证码）。</li>
      <li>进入<b>“学生总结性评教”</b>列表页（或直接打开任意一门问卷页）。</li>
      <li>切回桌面软件，点击<b>“开始全自动评教”</b>，程序将自动选最高分并从 100 条评语库中随机填入约 100 字高分理由。</li>
    </ol>
    <div class="tip">提示：本窗口使用独立配置文件，不会影响你平时打开的浏览器标签页与登录状态。</div>
  </div>
</body>
</html>
"""


def find_browser_executable(preferred: str = "msedge") -> Optional[str]:
    """查找本机 Microsoft Edge 或 Google Chrome 可执行文件路径。"""
    order = ["msedge", "chrome"] if preferred == "msedge" else ["chrome", "msedge"]

    reg_names = {
        "msedge": "msedge.exe",
        "chrome": "chrome.exe",
    }
    common_paths = {
        "msedge": [
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
        ],
        "chrome": [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        ],
    }

    for name in order:
        exe_name = reg_names[name]
        if winreg is not None:
            for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    key_path = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}"
                    with winreg.OpenKey(root, key_path) as key:
                        val, _ = winreg.QueryValueEx(key, "")
                        if val and os.path.isfile(val):
                            return val
                except OSError:
                    pass
        for path in common_paths[name]:
            if os.path.isfile(path):
                return path
    return None


def find_free_port(start_port: int = 9222) -> int:
    for port in range(start_port, start_port + 50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class CDPTabSession:
    """单个浏览器标签页的 CDP WebSocket 会话，支持跨 iframe 执行 JS 和自动处理弹窗。"""

    def __init__(self, ws_url: str, timeout: float = 8.0, auto_accept_dialogs: bool = True):
        self.ws_url = ws_url
        self.timeout = timeout
        self.auto_accept_dialogs = auto_accept_dialogs
        self._ws: Optional[websocket.WebSocket] = None
        self._msg_id = 0
        self._frame_contexts: Dict[str, int] = {}
        self._dialog_messages: List[str] = []

    def __enter__(self) -> "CDPTabSession":
        self._ws = websocket.create_connection(
            self.ws_url,
            timeout=self.timeout,
            suppress_origin=True,
            http_no_proxy=["127.0.0.1", "localhost"],
        )
        self.send("Page.enable")
        self.send("Runtime.enable")
        # 收集 Runtime.enable 期间返回的全部 frame executionContextCreated 事件
        self._drain_events(0.15)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if self._ws:
            try:
                self._ws.close()
            except Exception:
                pass
            self._ws = None

    def _handle_event(self, msg: dict) -> None:
        method = msg.get("method")
        params = msg.get("params", {})
        if method == "Runtime.executionContextCreated":
            ctx = params.get("context", {})
            aux = ctx.get("auxData", {})
            if aux.get("isDefault") and aux.get("frameId"):
                self._frame_contexts[aux["frameId"]] = ctx["id"]
        elif method == "Runtime.executionContextDestroyed":
            ctx_id = params.get("executionContextId")
            for fid, cid in list(self._frame_contexts.items()):
                if cid == ctx_id:
                    del self._frame_contexts[fid]
        elif method == "Page.javascriptDialogOpening":
            dlg_msg = params.get("message", "")
            self._dialog_messages.append(dlg_msg)
            if self.auto_accept_dialogs:
                try:
                    self._send_no_wait("Page.handleJavaScriptDialog", {"accept": True})
                except Exception:
                    pass

    def _send_no_wait(self, method: str, params: Optional[dict] = None) -> int:
        assert self._ws is not None
        self._msg_id += 1
        payload = {"id": self._msg_id, "method": method, "params": params or {}}
        self._ws.send(json.dumps(payload))
        return self._msg_id

    def _drain_events(self, duration: float = 0.1) -> None:
        assert self._ws is not None
        end = time.time() + duration
        old_timeout = self._ws.gettimeout()
        try:
            self._ws.settimeout(0.05)
            while time.time() < end:
                try:
                    raw = self._ws.recv()
                except websocket.WebSocketTimeoutException:
                    break
                except Exception:
                    break
                data = json.loads(raw)
                if "method" in data:
                    self._handle_event(data)
        finally:
            self._ws.settimeout(old_timeout)

    def send(self, method: str, params: Optional[dict] = None) -> dict:
        assert self._ws is not None
        req_id = self._send_no_wait(method, params)
        deadline = time.time() + self.timeout
        while time.time() < deadline:
            raw = self._ws.recv()
            if not raw:
                raise ConnectionError(f"CDP 连接已关闭: {method}")
            data = json.loads(raw)
            if "method" in data:
                self._handle_event(data)
                continue
            if data.get("id") == req_id:
                return data
        raise TimeoutError(f"CDP 命令超时: {method}")

    def get_context_ids(self) -> List[Optional[int]]:
        """返回页面中所有 frame 的默认执行上下文 ID（无上下文时返回 [None] 表示顶层默认）。"""
        self._drain_events(0.05)
        ids: List[Optional[int]] = list(self._frame_contexts.values())
        if not ids:
            return [None]
        return ids

    def evaluate(self, expression: str, context_id: Optional[int] = None) -> Any:
        params: Dict[str, Any] = {
            "expression": expression,
            "returnByValue": True,
            "awaitPromise": True,
        }
        if context_id is not None:
            params["contextId"] = context_id
        resp = self.send("Runtime.evaluate", params)
        result = resp.get("result", {})
        if "exceptionDetails" in result:
            return None
        val_obj = result.get("result", {})
        return val_obj.get("value")

    def consume_dialog_messages(self) -> List[str]:
        self._drain_events(0.15)
        msgs = list(self._dialog_messages)
        self._dialog_messages.clear()
        return msgs


class BrowserController:
    """管理浏览器进程与 CDP 端口连接（全本地直连，绕过系统代理）。"""

    def __init__(self) -> None:
        self.port: Optional[int] = None
        self.process: Optional[subprocess.Popen] = None
        self.browser_path: Optional[str] = None

    def check_or_restore_connection(self) -> Tuple[bool, Optional[int]]:
        """供后台心跳线程调用：检查连接状态，若未连接则尝试恢复上次受控浏览器端口。"""
        if self.port and self._check_port(self.port, timeout=0.35):
            return True, self.port
        self._try_restore_last_port()
        if self.port and self._check_port(self.port, timeout=0.35):
            return True, self.port
        return False, None

    def _check_port(self, port: int, timeout: float = 0.4) -> bool:
        try:
            r = _LOCAL_HTTP.get(f"http://127.0.0.1:{port}/json/version", timeout=timeout)
            return r.status_code == 200
        except Exception:
            return False

    def _try_restore_last_port(self) -> None:
        try:
            if _LAST_PORT_FILE.exists():
                p = int(_LAST_PORT_FILE.read_text(encoding="utf-8").strip())
                if self._check_port(p, timeout=0.25):
                    self.port = p
        except Exception:
            pass

    def _save_last_port(self, port: int) -> None:
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            _LAST_PORT_FILE.write_text(str(port), encoding="utf-8")
        except Exception:
            pass

    def is_connected(self) -> bool:
        if not self.port:
            return False
        return self._check_port(self.port, timeout=0.45)

    def _spawn_browser(self, exe: str, port: int, profile_dir: Path, target_url: str) -> subprocess.Popen:
        profile_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            exe,
            f"--remote-debugging-port={port}",
            f"--user-data-dir={str(profile_dir)}",
            "--disable-extensions",
            "--disable-component-extensions-with-background-pages",
            "--disable-default-apps",
            "--disable-sync",
            "--disable-features=msEdgeAccountConsistency,msImplicitSignIn,msEdgeSidebarV2,msHubApps,msEdgeShoppingAssistant",
            "--no-service-autorun",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-session-crashed-bubble",
            "--disable-popup-blocking",
            "--disable-background-mode",
            target_url,
        ]
        creationflags = getattr(subprocess, "DETACHED_PROCESS", 0)
        return subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )

    def launch(self, url: str = "", preferred_browser: str = "msedge") -> Tuple[bool, str]:
        target_url = url.strip()
        if not target_url:
            welcome_path = DATA_DIR / "welcome.html"
            welcome_path.write_text(WELCOME_HTML, encoding="utf-8")
            target_url = welcome_path.as_uri()
        elif not target_url.startswith(("http://", "https://", "file://")):
            target_url = "https://" + target_url

        # 优先检测并复用已打开的受控浏览器
        if not self.is_connected():
            self._try_restore_last_port()
        if self.is_connected():
            self.open_new_tab(target_url)
            return True, f"已连接到运行中的受控浏览器（端口 {self.port}），并已打开目标网址。"

        exe = find_browser_executable(preferred_browser)
        if not exe:
            return False, "未在本机找到 Microsoft Edge 或 Google Chrome，请先安装其中之一。"

        self.browser_path = exe
        browser_name = "Microsoft Edge" if "edge" in exe.lower() else "Google Chrome"

        # 最多尝试两次：第一次使用默认独立配置目录；若该目录被旧进程占用导致未开调试端口，则自动切换新配置目录
        profile_candidates = [
            BROWSER_PROFILE_DIR,
            DATA_DIR / f"browser_profile_{int(time.time()) % 10000}",
        ]

        for attempt_idx, profile_dir in enumerate(profile_candidates):
            self.port = find_free_port(9222)
            try:
                self.process = self._spawn_browser(exe, self.port, profile_dir, target_url)
            except Exception as exc:
                return False, f"启动浏览器失败：{exc}"

            # 等待 CDP 接口就绪（快速轮询，且检测进程是否提前退出/移交给旧窗口）
            for tick in range(36):
                if self._check_port(self.port, timeout=0.35):
                    self._save_last_port(self.port)
                    return True, f"已启动 {browser_name}（端口 {self.port}），请在浏览器中登录教务系统。"
                # 若新进程立刻退出且端口未开启，说明 profile_dir 被已有无调试端口的浏览器进程锁住了
                if tick >= 4 and self.process.poll() is not None:
                    break
                time.sleep(0.25)

            if attempt_idx == 0:
                continue

        self.port = None
        return False, "浏览器窗口已打开，但未能建立调试连接。请关闭之前通过本软件打开的浏览器窗口后再点击重试。"

    def list_page_targets(self) -> List[dict]:
        if not self.port:
            return []
        try:
            r = _LOCAL_HTTP.get(f"http://127.0.0.1:{self.port}/json/list", timeout=1.5)
            targets = r.json()
        except Exception:
            return []
        pages = []
        for t in targets:
            if t.get("type") != "page":
                continue
            u = t.get("url", "")
            if u.startswith(("devtools://", "edge://", "chrome://", "chrome-extension://", "extension://")):
                continue
            if t.get("webSocketDebuggerUrl"):
                pages.append(t)
        return pages

    def activate_target(self, target_id: str) -> None:
        if not self.port:
            return
        try:
            _LOCAL_HTTP.get(f"http://127.0.0.1:{self.port}/json/activate/{target_id}", timeout=1.0)
        except Exception:
            pass

    def close_target(self, target_id: str) -> None:
        if not self.port:
            return
        try:
            _LOCAL_HTTP.get(f"http://127.0.0.1:{self.port}/json/close/{target_id}", timeout=1.0)
        except Exception:
            pass

    def open_new_tab(self, url: str) -> None:
        if not self.port:
            return
        encoded = urllib.parse.quote(url, safe=":/?&=%#-._~")
        try:
            _LOCAL_HTTP.put(f"http://127.0.0.1:{self.port}/json/new?{encoded}", timeout=1.5)
        except Exception:
            try:
                _LOCAL_HTTP.get(f"http://127.0.0.1:{self.port}/json/new?{encoded}", timeout=1.5)
            except Exception:
                pass


class AutoEvalEngine:
    """全自动教评核心调度引擎。"""

    def __init__(
        self,
        browser: BrowserController,
        picker: CommentPicker,
        submit_mode: str = "anonymous",
        action_delay: float = 1.2,
        page_timeout: float = 12.0,
        on_log: Optional[Callable[[str, str], None]] = None,
        on_progress: Optional[Callable[[int, int, str], None]] = None,
        on_comment_used: Optional[Callable[[int, str], None]] = None,
    ) -> None:
        self.browser = browser
        self.picker = picker
        self.submit_mode = submit_mode
        self.action_delay = max(0.3, float(action_delay))
        self.page_timeout = max(5.0, float(page_timeout))
        self.on_log = on_log or (lambda lvl, msg: None)
        self.on_progress = on_progress or (lambda done, rem, cur: None)
        self.on_comment_used = on_comment_used or (lambda idx, txt: None)

    def _log(self, level: str, msg: str) -> None:
        self.on_log(level, msg)

    def scan_targets(self) -> Tuple[Optional[dict], Optional[dict], Optional[dict]]:
        """
        扫描所有打开的页面和 iframe，返回 (questionnaire_hit, list_hit, home_hit)。
        每个 hit 结构为: {"target": target_dict, "context_id": int|None, "info": detect_dict}
        """
        targets = self.browser.list_page_targets()
        q_hit = None
        list_hit = None
        home_hit = None

        for target in targets:
            ws_url = target["webSocketDebuggerUrl"]
            try:
                with CDPTabSession(ws_url, timeout=4.0, auto_accept_dialogs=False) as sess:
                    for ctx_id in sess.get_context_ids():
                        info = sess.evaluate(DETECT_PAGE_JS, context_id=ctx_id)
                        if not isinstance(info, dict):
                            continue
                        if info.get("isQuestionnaire"):
                            if q_hit is None or info.get("radioGroupCount", 0) > q_hit["info"].get("radioGroupCount", 0):
                                q_hit = {"target": target, "context_id": ctx_id, "info": info}
                        elif info.get("isListPage"):
                            if list_hit is None or info.get("unfinishedCount", 0) > list_hit["info"].get("unfinishedCount", 0):
                                list_hit = {"target": target, "context_id": ctx_id, "info": info}
                        elif info.get("isPortalHome"):
                            if home_hit is None:
                                home_hit = {"target": target, "context_id": ctx_id, "info": info}
            except Exception:
                continue

        return q_hit, list_hit, home_hit

    def navigate_from_portal_home(self, home_hit: dict, stop_event: threading.Event) -> bool:
        """从教务首页右上角“菜单搜索”自动搜索并进入“学生总结性评教”。"""
        target = home_hit["target"]
        ctx_id = home_hit["context_id"]
        ws_url = target["webSocketDebuggerUrl"]
        self.browser.activate_target(target["id"])
        prev_tab_ids = {t["id"] for t in self.browser.list_page_targets()}

        self._log("INFO", "检测到教务系统首页，正在通过右上角「菜单搜索」自动搜索「学生总结性评教」...")
        try:
            with CDPTabSession(ws_url, timeout=8.0, auto_accept_dialogs=True) as sess:
                type_res = sess.evaluate(build_type_menu_search_js("学生总结性评教"), context_id=ctx_id)
                if not isinstance(type_res, dict) or not type_res.get("ok"):
                    self._log("WARN", f"未能输入菜单搜索框：{type_res}")
                    return False

                # 等待下拉搜索联想列表渲染并点击“学生总结性评教”
                clicked = False
                for _ in range(6):
                    if stop_event.is_set():
                        return False
                    time.sleep(0.5)
                    click_res = sess.evaluate(build_click_menu_search_result_js("学生总结性评教"), context_id=ctx_id)
                    if isinstance(click_res, dict) and click_res.get("clicked"):
                        self._log("SUCCESS", f"已自动点击菜单搜索结果「{click_res.get('text')}」，正在进入评教列表页...")
                        clicked = True
                        break

                if not clicked:
                    self._log("WARN", "已输入「学生总结性评教」，但未检测到下拉搜索结果，正在尝试按回车或等待跳转...")
                    try:
                        sess.send("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13})
                        sess.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13})
                    except Exception:
                        pass
        except Exception as exc:
            self._log("WARN", f"自动搜索菜单过程异常：{exc}")
            return False

        # 等待“学生总结性评教”页面加载完成（当前页跳转、iframe 加载或新标签页打开）
        deadline = time.time() + self.page_timeout
        while time.time() < deadline and not stop_event.is_set():
            time.sleep(0.5)
            new_tabs = [t for t in self.browser.list_page_targets() if t["id"] not in prev_tab_ids]
            if new_tabs:
                self.browser.activate_target(new_tabs[-1]["id"])
            q_check, list_check, _ = self.scan_targets()
            if list_check is not None or q_check is not None:
                self._log("SUCCESS", "已成功进入「学生总结性评教」页面！")
                return True
        return False

    def fill_questionnaire(self, q_hit: dict, course_label: str = "") -> Tuple[bool, str]:
        """对指定的问卷标签页与 frame 执行：全部选最高分 -> 等待理由框 -> 填100字评语 -> 提交并确认。"""
        target = q_hit["target"]
        ctx_id = q_hit["context_id"]
        ws_url = target["webSocketDebuggerUrl"]
        self.browser.activate_target(target["id"])

        try:
            with CDPTabSession(ws_url, timeout=8.0, auto_accept_dialogs=True) as sess:
                # 1. 自动选择每一题最高分
                fill_res = sess.evaluate(FILL_QUESTIONNAIRE_JS, context_id=ctx_id)
                if not isinstance(fill_res, dict):
                    return False, "问卷脚本执行返回异常，请检查页面是否仍在加载。"

                q_count = fill_res.get("questionCount", 0)
                sel_count = fill_res.get("selectedCount", 0)
                total_score = fill_res.get("totalScore", 0)
                scored_q = fill_res.get("scoredQuestions", 0)

                score_desc = f"（预估总分 {total_score:g} 分）" if scored_q > 0 else ""
                label = course_label or q_hit["info"].get("pageHeading") or target.get("title") or "当前问卷"
                self._log("INFO", f"【{label}】已自动为 {sel_count}/{q_count} 道单选题选中最高分{score_desc}")

                # 2. 等待高分理由文本框渲染或变为必填（总分 > 95 分触发）
                time.sleep(0.45)

                # 3. 从 100 条评语库抽取一条并写入所有可见评价文本框
                comment_idx, comment_text = self.picker.pick()
                reason_res = sess.evaluate(build_fill_reason_js(comment_text), context_id=ctx_id)
                if isinstance(reason_res, dict) and reason_res.get("filledCount", 0) > 0:
                    char_cnt = reason_res.get("charCount", len(comment_text))
                    self.on_comment_used(comment_idx, comment_text)
                    self._log(
                        "INFO",
                        f"已触发高分评价理由：自动选用第 #{comment_idx} 条评语（{char_cnt}字）→「{comment_text[:28]}...」",
                    )
                else:
                    self._log("WARN", "当前问卷未检测到可见的评价理由输入框（可能本问卷无需填写文字理由）。")

                # 4. 仅填写模式直接返回，让用户人工核对提交
                if self.submit_mode == "fill_only":
                    self._log("SUCCESS", f"【{label}】已完成自动填写（当前为“仅填写不提交”模式，请人工核对后手动提交）。")
                    return True, "fill_only_done"

                # 5. 自动提交
                time.sleep(0.4)
                submit_res = sess.evaluate(build_click_submit_js(self.submit_mode), context_id=ctx_id)
                if not isinstance(submit_res, dict) or not submit_res.get("clicked"):
                    return False, f"未找到可点击的提交按钮：{submit_res}"

                btn_text = submit_res.get("buttonText", "提交")
                self._log("INFO", f"已点击「{btn_text}」按钮，正在等待确认与提交结果...")

                # 6. 处理可能的二次确认弹窗（DOM 弹窗 + 原生 JS confirm/alert）
                for _ in range(5):
                    time.sleep(0.35)
                    dlgs = sess.consume_dialog_messages()
                    for dm in dlgs:
                        self._log("INFO", f"已自动确认浏览器提示框：{dm}")
                    modal_res = sess.evaluate(CLICK_CONFIRM_MODAL_JS, context_id=ctx_id)
                    if isinstance(modal_res, dict) and modal_res.get("clicked"):
                        self._log("INFO", f"已自动点击页面确认弹窗按钮「{modal_res.get('buttonText')}」")
                        break

                return True, "submitted"
        except Exception as exc:
            return False, f"填写问卷过程出错：{exc}"

    def run_single_page(self) -> Tuple[bool, str]:
        """仅处理当前已打开的问卷页面。"""
        if not self.browser.is_connected():
            return False, "浏览器未连接，请先点击“启动浏览器并登录”。"
        q_hit, _, _ = self.scan_targets()
        if not q_hit:
            return False, "未在浏览器中检测到已打开的评教问卷页面，请先打开一门课程的评教问卷。"
        return self.fill_questionnaire(q_hit)

    def run_full_auto(self, stop_event: threading.Event) -> str:
        """全自动批量遍历“未完成”课程并完成所有评教（支持从首页自动搜索进入评教页）。"""
        if not self.browser.is_connected():
            msg = "浏览器未连接，请先点击“启动浏览器并登录”。"
            self._log("ERROR", msg)
            return msg

        done_count = 0
        skip_keys: List[str] = []
        fail_counter: Dict[str, int] = {}
        current_course_label = ""
        current_item_key = ""
        list_tab_id: Optional[str] = None
        empty_retry = 0
        home_nav_attempts = 0
        entered_list_once = False

        self._log("INFO", "开始全自动教评任务，正在扫描浏览器中的教务/评教页面...")

        while not stop_event.is_set():
            q_hit, list_hit, home_hit = self.scan_targets()

            # 情况 A：当前已有打开的问卷页 -> 填写并提交
            if q_hit is not None:
                empty_retry = 0
                q_tab_id = q_hit["target"]["id"]
                is_extra_tab = list_tab_id is not None and q_tab_id != list_tab_id
                rem_count = list_hit["info"].get("unfinishedCount", 0) if list_hit else 0
                self.on_progress(done_count, rem_count, current_course_label or "正在填写问卷")

                ok, status = self.fill_questionnaire(q_hit, course_label=current_course_label)
                if not ok:
                    self._log("ERROR", status)
                    if current_item_key:
                        skip_keys.append(current_item_key)
                    elif current_course_label:
                        skip_keys.append(current_course_label)
                    current_course_label = ""
                    current_item_key = ""
                    time.sleep(1.0)
                    continue

                if status == "fill_only_done":
                    done_count += 1
                    self.on_progress(done_count, max(0, rem_count - 1), "等待人工提交")
                    return "已自动填完 1 门问卷（仅填写模式）。如需连续自动提交，请切换为“匿名提交”或“普通提交”。"

                # 等待提交生效：页面跳转回列表、或新标签页关闭、或出现“提交成功”
                wait_deadline = time.time() + self.page_timeout
                left_questionnaire = False
                while time.time() < wait_deadline and not stop_event.is_set():
                    time.sleep(0.5)
                    tabs_now = self.browser.list_page_targets()
                    tab_ids_now = [t["id"] for t in tabs_now]
                    if q_tab_id not in tab_ids_now:
                        left_questionnaire = True
                        break
                    cur_q, cur_list, _ = self.scan_targets()
                    if cur_q is None and cur_list is not None:
                        left_questionnaire = True
                        break
                    if is_extra_tab and cur_q and cur_q["info"].get("hasSuccessHint"):
                        self.browser.close_target(q_tab_id)
                        left_questionnaire = True
                        break
                    if cur_q and cur_q["info"].get("hasVisibleDialog"):
                        try:
                            with CDPTabSession(q_hit["target"]["webSocketDebuggerUrl"], timeout=3.0) as s:
                                s.evaluate(CLICK_CONFIRM_MODAL_JS, context_id=cur_q["context_id"])
                        except Exception:
                            pass

                if not left_questionnaire and is_extra_tab:
                    self._log("INFO", "提交已完成，正在关闭问卷标签页并返回课程列表...")
                    self.browser.close_target(q_tab_id)
                    if list_tab_id:
                        self.browser.activate_target(list_tab_id)

                done_count += 1
                self._log("SUCCESS", f"已完成第 {done_count} 门评教：{current_course_label or '当前课程'}")
                current_course_label = ""
                current_item_key = ""
                time.sleep(self.action_delay)
                continue

            # 情况 B：处于课程列表页 -> 查找下一个“未完成”并点击打开问卷
            if list_hit is not None:
                empty_retry = 0
                entered_list_once = True
                list_tab_id = list_hit["target"]["id"]
                self.browser.activate_target(list_tab_id)
                rem_total = list_hit["info"].get("unfinishedCount", 0)
                self.on_progress(done_count, rem_total, "正在检索下一门未完成课程")

                if rem_total == 0:
                    try:
                        with CDPTabSession(list_hit["target"]["webSocketDebuggerUrl"], timeout=4.0) as sess:
                            nav = sess.evaluate(CLICK_REFRESH_OR_NEXT_PAGE_JS, context_id=list_hit["context_id"])
                            if isinstance(nav, dict) and nav.get("action") == "next_page":
                                self._log("INFO", "当前页已全部评完，正在自动翻到下一页...")
                                time.sleep(1.5)
                                continue
                    except Exception:
                        pass
                    summary = f"全部评教已完成！本次共自动完成 {done_count} 门课程评价。"
                    self._log("SUCCESS", summary)
                    self.on_progress(done_count, 0, "全部已完成")
                    return summary

                prev_tab_ids = {t["id"] for t in self.browser.list_page_targets()}
                try:
                    with CDPTabSession(list_hit["target"]["webSocketDebuggerUrl"], timeout=5.0) as sess:
                        open_res = sess.evaluate(
                            build_open_next_unfinished_js(skip_keys),
                            context_id=list_hit["context_id"],
                        )
                except Exception as exc:
                    self._log("WARN", f"读取评教列表失败，正在重试：{exc}")
                    time.sleep(1.0)
                    continue

                if not isinstance(open_res, dict) or not open_res.get("found"):
                    reason = (open_res or {}).get("reason", "没有更多可自动打开的未完成项")
                    summary = f"自动评教结束（{reason}）。本次共完成 {done_count} 门课程评价。"
                    self._log("WARN" if rem_total > 0 else "SUCCESS", summary)
                    self.on_progress(done_count, rem_total, "已结束")
                    return summary

                item_key = open_res["key"]
                current_item_key = item_key
                course_name = open_res.get("courseName", "")
                teacher_name = open_res.get("targetText", "")
                current_course_label = f"{course_name} - {teacher_name}".strip(" -")
                self._log("INFO", f"正在打开未完成课程：【{current_course_label}】（当前页剩余约 {rem_total} 门）")
                self.on_progress(done_count, rem_total, current_course_label)

                opened_ok = False
                wait_deadline = time.time() + self.page_timeout
                while time.time() < wait_deadline and not stop_event.is_set():
                    time.sleep(0.45)
                    new_tabs = [t for t in self.browser.list_page_targets() if t["id"] not in prev_tab_ids]
                    if new_tabs:
                        self.browser.activate_target(new_tabs[-1]["id"])
                    q_check, _, _ = self.scan_targets()
                    if q_check is not None:
                        opened_ok = True
                        break

                if not opened_ok:
                    fail_counter[item_key] = fail_counter.get(item_key, 0) + 1
                    self._log("WARN", f"等待【{current_course_label}】问卷加载超时（第 {fail_counter[item_key]} 次）。")
                    if fail_counter[item_key] >= 2:
                        skip_keys.append(item_key)
                        self._log("WARN", f"已跳过多次无法打开的条目：{current_course_label}")
                    current_course_label = ""
                    current_item_key = ""
                continue

            # 情况 C：处于教务首页（有右上角“菜单搜索”）-> 自动搜索“学生总结性评教”进入
            if home_hit is not None and not entered_list_once and home_nav_attempts < 3:
                empty_retry = 0
                home_nav_attempts += 1
                self.on_progress(done_count, 0, "正在搜索进入「学生总结性评教」")
                if self.navigate_from_portal_home(home_hit, stop_event):
                    continue
                self._log("WARN", f"第 {home_nav_attempts} 次自动通过菜单搜索进入评教页未成功，稍后重试...")
                time.sleep(1.0)
                continue

            # 情况 D：未检测到首页/列表页/问卷页
            empty_retry += 1
            if empty_retry >= 6:
                summary = "未检测到教务系统首页或“学生总结性评教”页面。请确认已在浏览器中登录教务系统后再点击开始。"
                self._log("WARN", summary)
                return summary
            time.sleep(0.8)

        summary = f"任务已手动停止。本次共完成 {done_count} 门课程评价。"
        self._log("WARN", summary)
        return summary
