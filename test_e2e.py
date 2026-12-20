"""
端到端自动化验证脚本：
搭建与用户截图高度一致的本地模拟“学生总结性评教”网站（含 4 门课程、含分值倒序问卷、>95分 30~100字严格校验、匿名提交二次确认弹窗），
使用真实 Edge CDP 会话运行 AutoEvalEngine.run_full_auto() 并验证全部提交结果。
"""
import http.server
import json
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cdp_engine import AutoEvalEngine, BrowserController, find_browser_executable, find_free_port
from storage import CommentPicker, load_comments

MOCK_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<title>教务管理信息系统 - 学生总结性评教</title>
<style>
  body { font-family: "Microsoft YaHei", sans-serif; margin: 0; background: #f5f7fa; color: #333; }
  .header { background: #0b4a96; color: #fff; padding: 14px 24px; font-size: 18px; font-weight: bold; display: flex; justify-content: space-between; align-items: center; position: relative; }
  .menu-search-wrap { position: relative; }
  .menu-search-input { background: rgba(255,255,255,0.18); border: none; color: #fff; padding: 7px 12px; border-radius: 6px; width: 210px; font-size: 14px; }
  .menu-search-input::placeholder { color: rgba(255,255,255,0.75); }
  .search-dropdown { position: absolute; right: 0; top: 38px; background: #fff; color: #333; border: 1px solid #ddd; border-radius: 6px; width: 220px; box-shadow: 0 6px 18px rgba(0,0,0,0.15); display: none; z-index: 99; list-style: none; margin: 0; padding: 6px 0; }
  .search-dropdown li { padding: 9px 14px; cursor: pointer; font-size: 14px; font-weight: normal; }
  .search-dropdown li:hover { background: #e6f4ff; color: #1677ff; }
  .container { max-width: 1100px; margin: 20px auto; background: #fff; padding: 24px; border-radius: 6px; }
  table { width: 100%; border-collapse: collapse; }
  td, th { padding: 14px 12px; border-bottom: 1px solid #eee; text-align: left; }
  .badge-unfinish { background: #fff1f0; color: #cf1322; border: 1px solid #ffa39e; padding: 2px 8px; border-radius: 4px; font-size: 12px; }
  .badge-done { background: #f6ffed; color: #389e0d; border: 1px solid #b7eb8f; padding: 2px 8px; border-radius: 4px; font-size: 12px; }
  .avatar { display: inline-block; width: 28px; height: 28px; line-height: 28px; text-align: center; border-radius: 50%; background: #4a90e2; color: #fff; margin-right: 6px; font-size: 12px; }
  .teacher-link { color: #1890ff; cursor: pointer; text-decoration: none; }
  .q-block { margin-bottom: 20px; }
  .q-title { font-weight: bold; margin-bottom: 8px; }
  .opt-row { display: block; margin: 6px 0; cursor: pointer; }
  textarea { width: 100%; height: 96px; padding: 8px; box-sizing: border-box; }
  .btn { padding: 8px 18px; border-radius: 4px; border: 1px solid #d9d9d9; cursor: pointer; margin-right: 10px; }
  .btn-primary { background: #1890ff; color: #fff; border-color: #1890ff; }
  .el-message-box__wrapper { position: fixed; inset: 0; background: rgba(0,0,0,0.45); display: none; align-items: center; justify-content: center; }
  .el-message-box { background: #fff; padding: 24px; border-radius: 8px; width: 340px; }
</style>
</head>
<body>
<div class="header">
  <span>教务管理信息系统</span>
  <div class="menu-search-wrap">
    <input class="menu-search-input" id="menuSearch" placeholder="菜单搜索" oninput="onMenuSearch(this.value)" />
    <ul class="search-dropdown" id="searchDropdown"></ul>
  </div>
</div>
<div class="container" id="app"></div>
<div class="el-message-box__wrapper" id="confirmModal" role="dialog">
  <div class="el-message-box">
    <p id="confirmText">确认提交评价？提交后不可修改。</p>
    <button class="btn btn-primary" id="modalOkBtn">确定</button>
    <button class="btn" id="modalCancelBtn">取消</button>
  </div>
</div>
<script>
const courses = [
  { id: 'c1', name: '创新创业基础', code: 'COURSE001.001', type: '教学质量评价', teacher: '张明远', surname: '张', reversed: false, done: false },
  { id: 'c2', name: '形势与政策（三）', code: 'COURSE002.002', type: '思政课程教学质量评价', teacher: '李思齐', surname: '李', reversed: true, done: false },
  { id: 'c3', name: '数据结构', code: 'COURSE003.001', type: '教学质量评价', teacher: '王致远', surname: '王', reversed: false, done: false },
  { id: 'c4', name: '人工智能模型与算法', code: 'COURSE004.001', type: '教学质量评价', teacher: '陈清扬', surname: '陈', reversed: false, done: false },
];

let activeCourse = null;
let pendingSubmitType = '';

function renderList() {
  activeCourse = null;
  const rows = courses.filter(c => !c.done).map(c => `
    <tr>
      <td><span class="badge-unfinish">未完成</span></td>
      <td><div><b>${c.name}</b></div><div style="color:#888;font-size:12px;">${c.code}</div></td>
      <td>${c.type}</td>
      <td><span class="avatar">${c.surname}</span><a class="teacher-link" href="javascript:void(0)" onclick="openCourse('${c.id}')">${c.teacher}</a></td>
      <td style="color:#666;">15天后结束</td>
    </tr>
  `).join('');

  document.getElementById('app').innerHTML = `
    <h3>我的评教</h3>
    <p style="color:#888;font-size:12px;">● 当主讲人数大于4人时，至少评教1人。</p>
    <table>
      <thead><tr><th>状态</th><th>课程</th><th>问卷</th><th>教师</th><th>截止时间</th></tr></thead>
      <tbody>${rows || '<tr><td colspan="5">所有课程已完成评教！</td></tr>'}</tbody>
    </table>
  `;
}

function openCourse(id) {
  activeCourse = courses.find(c => c.id === id);
  const baseOpts = [
    { label: '非常不符合 (-2分)', score: -2 },
    { label: '不符合 (2分)', score: 2 },
    { label: '一般 (6分)', score: 6 },
    { label: '符合 (8分)', score: 8 },
    { label: '非常符合 (10分)', score: 10 },
  ];
  const opts = activeCourse.reversed ? [...baseOpts].reverse() : baseOpts;

  let qHtml = `<h3>${activeCourse.name} - ${activeCourse.teacher}（${activeCourse.type}）</h3>`;
  for (let q = 1; q <= 10; q++) {
    qHtml += `<div class="q-block"><div class="q-title">${q} 评价指标第 ${q} 题 (10分) *</div>`;
    for (const o of opts) {
      qHtml += `<label class="opt-row"><input type="radio" name="q_${q}" value="${o.score}" onchange="onScoreChange()" /> ${o.label}</label>`;
    }
    qHtml += `</div>`;
  }
  qHtml += `
    <div class="q-block" id="reasonBox" style="display:none;">
      <div class="q-title">11 请各位同学务必按实际情况进行评价。如果评价总分高于95分或低于75分，请填写评价理由。</div>
      <textarea id="reasonInput" maxlength="100" placeholder="请输入30~100个字"></textarea>
    </div>
    <div>
      <button class="btn btn-primary" onclick="requestSubmit('normal')">提交</button>
      <button class="btn btn-primary" onclick="requestSubmit('anonymous')">匿名提交</button>
      <button class="btn" onclick="renderList()">取消</button>
    </div>
  `;
  document.getElementById('app').innerHTML = qHtml;
}

function calcScore() {
  let answered = 0;
  let total = 0;
  for (let q = 1; q <= 10; q++) {
    const sel = document.querySelector(`input[name="q_${q}"]:checked`);
    if (sel) { answered++; total += parseFloat(sel.value); }
  }
  return { answered, total };
}

function onScoreChange() {
  const { answered, total } = calcScore();
  const box = document.getElementById('reasonBox');
  if (answered === 10 && (total > 95 || total < 75)) {
    box.style.display = 'block';
  }
}

function requestSubmit(type) {
  const { answered, total } = calcScore();
  if (answered < 10) { alert('还有未作答题目'); return; }
  const reason = (document.getElementById('reasonInput').value || '').trim();
  if ((total > 95 || total < 75) && (reason.length < 30 || reason.length > 100)) {
    alert('高分评价理由必须为30~100个字，当前字数：' + reason.length);
    return;
  }
  pendingSubmitType = type;
  document.getElementById('confirmModal').style.display = 'flex';
}

document.getElementById('modalCancelBtn').onclick = () => {
  document.getElementById('confirmModal').style.display = 'none';
};

document.getElementById('modalOkBtn').onclick = async () => {
  document.getElementById('confirmModal').style.display = 'none';
  const { total } = calcScore();
  const reason = (document.getElementById('reasonInput').value || '').trim();
  await fetch('/api/submit', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      courseId: activeCourse.id,
      courseName: activeCourse.name,
      teacher: activeCourse.teacher,
      totalScore: total,
      submitType: pendingSubmitType,
      comment: reason,
    }),
  });
  activeCourse.done = true;
  renderList();
};

function onMenuSearch(val) {
  const dd = document.getElementById('searchDropdown');
  const q = (val || '').trim();
  const menus = ['我的课表', '成绩查询', '学生总结性评教', '选课中心'];
  const hits = q ? menus.filter(m => m.includes(q)) : [];
  if (!hits.length) { dd.style.display = 'none'; dd.innerHTML = ''; return; }
  dd.innerHTML = hits.map(m => `<li onclick="openMenu('${m}')">${m}</li>`).join('');
  dd.style.display = 'block';
}

function openMenu(name) {
  document.getElementById('searchDropdown').style.display = 'none';
  if (name === '学生总结性评教') {
    renderList();
  }
}

function renderHome() {
  document.getElementById('app').innerHTML = `
    <h2>欢迎登录学生教务系统首页</h2>
    <p>请从右上角菜单搜索或左侧导航栏进入业务模块。</p>
  `;
}

renderHome();
</script>
</body>
</html>
"""


def main() -> None:
    submissions = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(MOCK_HTML.encode("utf-8"))

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length).decode("utf-8")
            submissions.append(json.loads(body))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok":true}')

    http_port = find_free_port(18080)
    httpd = socketserver.TCPServer(("127.0.0.1", http_port), Handler)
    server_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    server_thread.start()

    cdp_port = find_free_port(9322)
    exe = find_browser_executable("msedge")
    assert exe, "Edge not found"

    tmp_profile = tempfile.mkdtemp(prefix="eval_test_profile_")
    proc = subprocess.Popen(
        [
            exe,
            "--headless=new",
            "--disable-gpu",
            f"--remote-debugging-port={cdp_port}",
            f"--user-data-dir={tmp_profile}",
            "--no-first-run",
            f"http://127.0.0.1:{http_port}/",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    try:
        ctrl = BrowserController()
        ctrl.port = cdp_port
        for _ in range(40):
            if ctrl.is_connected():
                break
            time.sleep(0.2)
        assert ctrl.is_connected(), "CDP failed to connect"
        time.sleep(1.0)

        comments = load_comments()
        assert len(comments) == 100
        picker = CommentPicker(comments, mode="random")
        logs = []

        engine = AutoEvalEngine(
            browser=ctrl,
            picker=picker,
            submit_mode="anonymous",
            action_delay=0.5,
            page_timeout=8.0,
            on_log=lambda lvl, msg: logs.append(f"[{lvl}] {msg}"),
        )

        stop_event = threading.Event()
        summary = engine.run_full_auto(stop_event)

        print("SUMMARY:", summary)
        for line in logs:
            print(" ", line)

        assert "全部评教已完成" in summary, f"Unexpected summary: {summary}"
        assert len(submissions) == 4, f"Expected 4 submissions, got {len(submissions)}"
        used_comments = set()
        for sub in submissions:
            print(
                f"  VERIFIED: {sub['courseName']} ({sub['teacher']}) | "
                f"score={sub['totalScore']} | mode={sub['submitType']} | "
                f"comment_len={len(sub['comment'])}"
            )
            assert sub["totalScore"] == 100, f"Expected 100, got {sub['totalScore']}"
            assert sub["submitType"] == "anonymous", f"Expected anonymous, got {sub['submitType']}"
            assert 95 <= len(sub["comment"]) <= 100, f"Invalid comment len: {len(sub['comment'])}"
            assert sub["comment"] in comments, "Comment not from 100-comment bank!"
            used_comments.add(sub["comment"])
        assert len(used_comments) == 4, "Comments repeated!"
        print("ALL E2E ASSERTIONS PASSED!")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        httpd.shutdown()
        shutil.rmtree(tmp_profile, ignore_errors=True)


if __name__ == "__main__":
    main()
