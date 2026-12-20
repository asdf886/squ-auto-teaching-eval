"""
高校全自动教评桌面软件（Windows PyQt5 GUI）。
功能：
1. 调用本机 Edge/Chrome，安全复现校园网登录态；
2. 全自动遍历“未完成”课程，每题自动选中最高分；
3. 触发高分评价理由时，自动从本地存储的 100 条（97~100字）评语库中抽取并填入；
4. 支持匿名提交 / 普通提交 / 仅填写不提交三种模式，支持全自动与单页填写。
"""
import json
import sys
import threading
from datetime import datetime
from typing import List, Optional

from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QTextCursor
from PyQt5.QtWidgets import (
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from cdp_engine import AutoEvalEngine, BrowserController
from storage import (
    COMMENTS_FILE,
    CommentPicker,
    load_comments,
    load_config,
    reset_default_comments,
    save_comments,
    save_config,
)


APP_STYLESHEET = """
QMainWindow {
    background-color: #f3f6fb;
}
QScrollArea#DashboardScroll, QWidget#DashboardContainer {
    background-color: #f3f6fb;
    border: none;
}
QWidget {
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 13px;
    color: #1e293b;
}
QTabWidget::pane {
    border: none;
    background: transparent;
}
QTabBar::tab {
    background: #e2e8f0;
    color: #475569;
    padding: 9px 22px;
    margin-right: 6px;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background: #ffffff;
    color: #1677ff;
    border-bottom: 2px solid #1677ff;
}
QFrame#Card {
    background-color: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 12px;
}
QFrame#StatBox {
    background-color: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 10px;
}
QLabel#SectionTitle {
    font-size: 14px;
    font-weight: 700;
    color: #0f172a;
}
QLabel#HintLabel {
    color: #64748b;
    font-size: 12px;
}
QLabel#StatNumber {
    font-size: 22px;
    font-weight: 700;
    color: #1677ff;
}
QLineEdit, QComboBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 7px;
    padding: 5px 10px;
}
QLineEdit, QComboBox, QDoubleSpinBox {
    min-height: 24px;
}
QComboBox::drop-down {
    width: 24px;
    border: none;
}
QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {
    border: 1px solid #1677ff;
}
QPushButton {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    padding: 7px 16px;
    font-weight: 600;
    color: #1e293b;
}
QPushButton:hover {
    background-color: #f1f5f9;
    border-color: #94a3b8;
}
QPushButton:disabled {
    background-color: #f1f5f9;
    color: #94a3b8;
    border-color: #e2e8f0;
}
QPushButton#PrimaryBtn {
    background-color: #1677ff;
    border: none;
    color: #ffffff;
    padding: 9px 22px;
    font-size: 14px;
}
QPushButton#PrimaryBtn:hover {
    background-color: #0958d9;
}
QPushButton#PrimaryBtn:disabled {
    background-color: #93c5fd;
    color: #ffffff;
}
QPushButton#SuccessBtn {
    background-color: #059669;
    border: none;
    color: #ffffff;
    padding: 8px 18px;
}
QPushButton#SuccessBtn:hover {
    background-color: #047857;
}
QPushButton#SuccessBtn:disabled {
    background-color: #6ee7b7;
    color: #ffffff;
}
QPushButton#DangerBtn {
    background-color: #ef4444;
    border: none;
    color: #ffffff;
    padding: 9px 18px;
}
QPushButton#DangerBtn:hover {
    background-color: #dc2626;
}
QPushButton#DangerBtn:disabled {
    background-color: #fca5a5;
    color: #ffffff;
}
QTableWidget {
    background-color: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    gridline-color: #f1f5f9;
    selection-background-color: #eff6ff;
    selection-color: #0f172a;
}
QHeaderView::section {
    background-color: #f8fafc;
    color: #475569;
    padding: 7px;
    border: none;
    border-bottom: 1px solid #e2e8f0;
    font-weight: 600;
}
"""


class LaunchBrowserThread(QThread):
    """后台异步启动浏览器线程，彻底避免主界面卡死未响应。"""

    done_signal = pyqtSignal(bool, str, int)

    def __init__(self, browser: BrowserController, url: str, preferred: str) -> None:
        super().__init__()
        self.browser = browser
        self.url = url
        self.preferred = preferred

    def run(self) -> None:
        ok, msg = self.browser.launch(url=self.url, preferred_browser=self.preferred)
        self.done_signal.emit(ok, msg, int(self.browser.port or 0))


class BrowserHeartbeatThread(QThread):
    """后台定时检测浏览器连接状态，绝不阻塞主 UI 线程。"""

    status_signal = pyqtSignal(bool, int)

    def __init__(self, browser: BrowserController) -> None:
        super().__init__()
        self.browser = browser
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        while not self._stop_event.is_set():
            connected, port = self.browser.check_or_restore_connection()
            self.status_signal.emit(connected, int(port or 0))
            self._stop_event.wait(2.5)


class EvalWorkerThread(QThread):
    log_signal = pyqtSignal(str, str)
    progress_signal = pyqtSignal(int, int, str)
    comment_used_signal = pyqtSignal(int, str)
    finished_signal = pyqtSignal(str)

    def __init__(
        self,
        browser: BrowserController,
        comments: List[str],
        mode: str,  # "full" or "single"
        submit_mode: str,
        pick_mode: str,
        action_delay: float,
    ) -> None:
        super().__init__()
        self.browser = browser
        self.comments = list(comments)
        self.mode = mode
        self.submit_mode = submit_mode
        self.pick_mode = pick_mode
        self.action_delay = action_delay
        self.stop_event = threading.Event()

    def request_stop(self) -> None:
        self.stop_event.set()

    def run(self) -> None:
        picker = CommentPicker(self.comments, mode=self.pick_mode)
        engine = AutoEvalEngine(
            browser=self.browser,
            picker=picker,
            submit_mode=self.submit_mode,
            action_delay=self.action_delay,
            on_log=lambda lvl, msg: self.log_signal.emit(lvl, msg),
            on_progress=lambda d, r, c: self.progress_signal.emit(d, r, c),
            on_comment_used=lambda idx, txt: self.comment_used_signal.emit(idx, txt),
        )
        try:
            if self.mode == "single":
                ok, res = engine.run_single_page()
                if ok:
                    self.finished_signal.emit("当前问卷处理完成。")
                else:
                    self.log_signal.emit("ERROR", res)
                    self.finished_signal.emit(res)
            else:
                summary = engine.run_full_auto(self.stop_event)
                self.finished_signal.emit(summary)
        except Exception as exc:
            err = f"运行发生未预期错误：{exc}"
            self.log_signal.emit("ERROR", err)
            self.finished_signal.emit(err)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("宿迁学院全自动教评助手 v1.2（自动寻路 + 最高分 + 100条评语库）")
        self.resize(1060, 820)
        self.setMinimumSize(920, 680)

        self.config = load_config()
        self.comments: List[str] = load_comments()
        self.browser = BrowserController()
        self.worker: Optional[EvalWorkerThread] = None
        self.launch_thread: Optional[LaunchBrowserThread] = None
        self._browser_connected: bool = False
        self._browser_port: int = 0
        self.selected_comment_index: int = -1

        self._build_ui()
        self._apply_config_to_ui()
        self._refresh_comments_table()

        # 后台线程检测浏览器连接状态（绝不阻塞主线程）
        self.heartbeat_thread = BrowserHeartbeatThread(self.browser)
        self.heartbeat_thread.status_signal.connect(self._on_browser_status_changed)
        self.heartbeat_thread.start()

        self._append_log("INFO", f"程序已就绪，已加载 {len(self.comments)} 条本地评语（存储路径：{COMMENTS_FILE}）。")

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(16, 14, 16, 14)
        root_layout.setSpacing(12)

        # 顶部标题栏
        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title_lbl = QLabel("宿迁学院全自动教评助手")
        title_lbl.setStyleSheet("font-size: 20px; font-weight: 800; color: #0f4c81;")
        sub_lbl = QLabel("自动选择每题最高分 · 触发高分原因时自动从 100 条约 100 字评语库中随机填入")
        sub_lbl.setObjectName("HintLabel")
        title_box.addWidget(title_lbl)
        title_box.addWidget(sub_lbl)
        header.addLayout(title_box)
        header.addStretch()

        self.browser_badge = QLabel("● 浏览器未连接")
        self.browser_badge.setStyleSheet(
            "background: #f1f5f9; color: #64748b; padding: 6px 14px; border-radius: 14px; font-weight: 600;"
        )
        header.addWidget(self.browser_badge)
        root_layout.addLayout(header)

        # 主选项卡
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_dashboard_tab(), "全自动评教控制台")
        self.tabs.addTab(self._build_comments_tab(), f"100条评语库管理 ({len(self.comments)})")
        self.tabs.addTab(self._build_help_tab(), "使用说明")
        root_layout.addWidget(self.tabs)

    def _build_dashboard_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setObjectName("DashboardScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        tab = QWidget()
        tab.setObjectName("DashboardContainer")
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(6, 12, 10, 10)
        layout.setSpacing(12)

        # 卡片 1：浏览器连接
        card1 = QFrame()
        card1.setObjectName("Card")
        card1.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        c1_lay = QVBoxLayout(card1)
        c1_lay.setContentsMargins(18, 14, 18, 16)
        c1_lay.setSpacing(10)

        t1 = QLabel("第一步：启动浏览器并登录教务系统")
        t1.setObjectName("SectionTitle")
        c1_lay.addWidget(t1)

        row1 = QHBoxLayout()
        row1.setSpacing(10)
        row1.addWidget(QLabel("教务网址："))
        self.url_input = QLineEdit()
        self.url_input.setMinimumHeight(36)
        self.url_input.setPlaceholderText("默认已预填宿迁学院教务首页：https://jwgl.squ.edu.cn/student/home")
        row1.addWidget(self.url_input, 1)

        row1.addWidget(QLabel("浏览器："))
        self.browser_combo = QComboBox()
        self.browser_combo.setMinimumHeight(36)
        self.browser_combo.addItem("Microsoft Edge（推荐）", "msedge")
        self.browser_combo.addItem("Google Chrome", "chrome")
        self.browser_combo.setFixedWidth(195)
        row1.addWidget(self.browser_combo)

        self.launch_btn = QPushButton("启动浏览器并登录")
        self.launch_btn.setObjectName("SuccessBtn")
        self.launch_btn.setMinimumHeight(36)
        self.launch_btn.clicked.connect(self._on_launch_browser)
        row1.addWidget(self.launch_btn)
        c1_lay.addLayout(row1)
        layout.addWidget(card1)

        # 卡片 2：评教规则与启动控制
        card2 = QFrame()
        card2.setObjectName("Card")
        card2.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        c2_lay = QVBoxLayout(card2)
        c2_lay.setContentsMargins(18, 14, 18, 16)
        c2_lay.setSpacing(12)

        t2 = QLabel("第二步：评教规则配置与一键执行")
        t2.setObjectName("SectionTitle")
        c2_lay.addWidget(t2)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(12)
        grid.setColumnStretch(1, 3)
        grid.setColumnStretch(3, 2)

        lbl_rule = QLabel("评分策略：")
        lbl_rule.setMinimumHeight(36)
        grid.addWidget(lbl_rule, 0, 0)
        rule_tag = QLabel("自动从首页搜索「学生总结性评教」→ 每题选最高分 → 总分 > 95 分自动填入 100 字评语")
        rule_tag.setMinimumHeight(36)
        rule_tag.setWordWrap(True)
        rule_tag.setStyleSheet(
            "background: #eff6ff; color: #1d4ed8; padding: 7px 12px; border-radius: 7px; font-weight: 600;"
        )
        grid.addWidget(rule_tag, 0, 1, 1, 3)

        lbl_sub = QLabel("提交方式：")
        lbl_sub.setMinimumHeight(36)
        grid.addWidget(lbl_sub, 1, 0)
        self.submit_combo = QComboBox()
        self.submit_combo.setMinimumHeight(36)
        self.submit_combo.addItem("匿名提交（推荐，无匿名按钮时自动点提交）", "anonymous")
        self.submit_combo.addItem("普通提交（实名提交）", "normal")
        self.submit_combo.addItem("仅自动填写，不自动提交（人工核对）", "fill_only")
        grid.addWidget(self.submit_combo, 1, 1)

        lbl_pick = QLabel("评语抽取：")
        lbl_pick.setMinimumHeight(36)
        grid.addWidget(lbl_pick, 1, 2)
        self.pick_combo = QComboBox()
        self.pick_combo.setMinimumHeight(36)
        self.pick_combo.addItem("随机不重复抽取（推荐）", "random")
        self.pick_combo.addItem("按评语库顺序依次抽取", "sequential")
        grid.addWidget(self.pick_combo, 1, 3)

        lbl_delay = QLabel("课程间隔：")
        lbl_delay.setMinimumHeight(36)
        grid.addWidget(lbl_delay, 2, 0)
        delay_wrap = QHBoxLayout()
        delay_wrap.setSpacing(10)
        self.delay_spin = QDoubleSpinBox()
        self.delay_spin.setMinimumHeight(36)
        self.delay_spin.setRange(0.5, 10.0)
        self.delay_spin.setSingleStep(0.2)
        self.delay_spin.setSuffix(" 秒")
        self.delay_spin.setFixedWidth(120)
        delay_wrap.addWidget(self.delay_spin)
        delay_hint = QLabel("每提交完一门课后的等待时间，防止教务系统请求过快")
        delay_hint.setObjectName("HintLabel")
        delay_wrap.addWidget(delay_hint)
        delay_wrap.addStretch()
        grid.addLayout(delay_wrap, 2, 1, 1, 3)

        c2_lay.addLayout(grid)

        # 操作按钮行
        btn_row = QHBoxLayout()
        btn_row.setSpacing(12)

        self.start_full_btn = QPushButton("▶ 开始全自动评教")
        self.start_full_btn.setObjectName("PrimaryBtn")
        self.start_full_btn.setMinimumHeight(42)
        self.start_full_btn.clicked.connect(lambda: self._start_eval("full"))
        btn_row.addWidget(self.start_full_btn)

        self.single_fill_btn = QPushButton("⚡ 仅填写当前页问卷")
        self.single_fill_btn.setMinimumHeight(42)
        self.single_fill_btn.clicked.connect(lambda: self._start_eval("single"))
        btn_row.addWidget(self.single_fill_btn)

        self.stop_btn = QPushButton("■ 停止运行")
        self.stop_btn.setObjectName("DangerBtn")
        self.stop_btn.setMinimumHeight(42)
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._on_stop_eval)
        btn_row.addWidget(self.stop_btn)

        btn_row.addStretch()
        c2_lay.addLayout(btn_row)
        layout.addWidget(card2)

        # 卡片 3：实时进度与最近选用评语
        card3 = QFrame()
        card3.setObjectName("Card")
        card3.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        c3_lay = QVBoxLayout(card3)
        c3_lay.setContentsMargins(18, 12, 18, 14)
        c3_lay.setSpacing(10)

        stats_row = QHBoxLayout()
        stats_row.setSpacing(12)

        self.done_val_lbl = self._create_stat_box(stats_row, "本次已完成", "0 门")
        self.rem_val_lbl = self._create_stat_box(stats_row, "当前页待评", "- 门")
        self.cur_val_lbl = self._create_stat_box(stats_row, "当前进度状态", "待启动", small_font=True)
        c3_lay.addLayout(stats_row)

        self.last_comment_lbl = QLabel("最近选用评语：尚未抽取（启动后将自动从 100 条评语库中选取）")
        self.last_comment_lbl.setWordWrap(True)
        self.last_comment_lbl.setMinimumHeight(38)
        self.last_comment_lbl.setStyleSheet(
            "background: #f8fafc; border: 1px dashed #cbd5e1; border-radius: 8px; padding: 8px 12px; color: #334155;"
        )
        c3_lay.addWidget(self.last_comment_lbl)
        layout.addWidget(card3)

        # 卡片 4：运行日志
        card4 = QFrame()
        card4.setObjectName("Card")
        card4.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        c4_lay = QVBoxLayout(card4)
        c4_lay.setContentsMargins(18, 12, 18, 14)
        c4_lay.setSpacing(8)

        log_hdr = QHBoxLayout()
        log_title = QLabel("实时运行日志")
        log_title.setObjectName("SectionTitle")
        log_hdr.addWidget(log_title)
        log_hdr.addStretch()
        clear_log_btn = QPushButton("清空日志")
        clear_log_btn.setMinimumHeight(32)
        clear_log_btn.clicked.connect(lambda: self.log_view.clear())
        log_hdr.addWidget(clear_log_btn)
        c4_lay.addLayout(log_hdr)

        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(180)
        self.log_view.setStyleSheet(
            "background: #0f172a; color: #e2e8f0; border-radius: 8px; padding: 8px; font-family: Consolas, 'Microsoft YaHei UI';"
        )
        c4_lay.addWidget(self.log_view, 1)
        layout.addWidget(card4, 1)

        scroll.setWidget(tab)
        return scroll

    def _create_stat_box(
        self, parent_layout: QHBoxLayout, title: str, initial_val: str, small_font: bool = False
    ) -> QLabel:
        box = QFrame()
        box.setObjectName("StatBox")
        box.setMinimumHeight(74)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(4)
        lbl_t = QLabel(title)
        lbl_t.setObjectName("HintLabel")
        lbl_v = QLabel(initial_val)
        if small_font:
            lbl_v.setStyleSheet("font-size: 14px; font-weight: 700; color: #0f172a;")
        else:
            lbl_v.setObjectName("StatNumber")
        lay.addWidget(lbl_t)
        lay.addWidget(lbl_v)
        parent_layout.addWidget(box, 2 if small_font else 1)
        return lbl_v

    def _build_comments_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(6, 12, 6, 6)
        layout.setSpacing(10)

        # 顶部工具栏
        top_card = QFrame()
        top_card.setObjectName("Card")
        top_lay = QHBoxLayout(top_card)
        top_lay.setContentsMargins(14, 10, 14, 10)
        top_lay.setSpacing(10)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("搜索评语关键词...")
        self.search_input.textChanged.connect(self._refresh_comments_table)
        top_lay.addWidget(self.search_input, 1)

        self.comment_stats_lbl = QLabel()
        self.comment_stats_lbl.setStyleSheet("font-weight: 600; color: #059669;")
        top_lay.addWidget(self.comment_stats_lbl)

        add_btn = QPushButton("＋ 新增评语")
        add_btn.clicked.connect(self._on_add_comment)
        top_lay.addWidget(add_btn)

        import_btn = QPushButton("导入 JSON")
        import_btn.clicked.connect(self._on_import_comments)
        top_lay.addWidget(import_btn)

        export_btn = QPushButton("导出 JSON")
        export_btn.clicked.connect(self._on_export_comments)
        top_lay.addWidget(export_btn)

        reset_btn = QPushButton("恢复默认100条")
        reset_btn.clicked.connect(self._on_reset_comments)
        top_lay.addWidget(reset_btn)

        layout.addWidget(top_card)

        # 左右分栏：评语表格 + 编辑器
        splitter = QSplitter(Qt.Horizontal)

        self.comments_table = QTableWidget(0, 3)
        self.comments_table.setHorizontalHeaderLabels(["编号", "字数", "评语内容"])
        self.comments_table.verticalHeader().setVisible(False)
        self.comments_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.comments_table.setSelectionMode(QTableWidget.SingleSelection)
        self.comments_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.comments_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.comments_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Fixed)
        self.comments_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.comments_table.setColumnWidth(0, 62)
        self.comments_table.setColumnWidth(1, 68)
        self.comments_table.itemSelectionChanged.connect(self._on_comment_selected)
        splitter.addWidget(self.comments_table)

        editor_card = QFrame()
        editor_card.setObjectName("Card")
        ed_lay = QVBoxLayout(editor_card)
        ed_lay.setContentsMargins(14, 14, 14, 14)
        ed_lay.setSpacing(10)

        self.editor_title_lbl = QLabel("评语编辑区（请在左侧点击任意一条评语）")
        self.editor_title_lbl.setObjectName("SectionTitle")
        ed_lay.addWidget(self.editor_title_lbl)

        self.comment_editor = QPlainTextEdit()
        self.comment_editor.setPlaceholderText("在此编辑评语，建议严格控制在 30~100 字以内...")
        self.comment_editor.textChanged.connect(self._on_editor_text_changed)
        ed_lay.addWidget(self.comment_editor, 1)

        self.editor_len_lbl = QLabel("当前字数：0 字（系统要求 30~100 字）")
        ed_lay.addWidget(self.editor_len_lbl)

        ed_btns = QHBoxLayout()
        save_ed_btn = QPushButton("保存当前评语")
        save_ed_btn.setObjectName("PrimaryBtn")
        save_ed_btn.clicked.connect(self._on_save_comment_edit)
        ed_btns.addWidget(save_ed_btn)

        del_ed_btn = QPushButton("删除该条")
        del_ed_btn.setObjectName("DangerBtn")
        del_ed_btn.clicked.connect(self._on_delete_comment)
        ed_btns.addWidget(del_ed_btn)
        ed_lay.addLayout(ed_btns)

        splitter.addWidget(editor_card)
        splitter.setSizes([600, 360])
        layout.addWidget(splitter, 1)

        return tab

    def _build_help_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(6, 12, 6, 6)

        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(24, 20, 24, 20)

        help_view = QTextEdit()
        help_view.setReadOnly(True)
        help_view.setStyleSheet("border: none; background: transparent;")
        help_view.setHtml(
            """
            <h2 style="color:#0f4c81;margin-top:0;">三步完成全自动教评</h2>
            <ol style="line-height:2.0;font-size:14px;color:#334155;">
              <li><b>启动并登录浏览器：</b>软件已默认预填宿迁学院教务首页 <code>https://jwgl.squ.edu.cn/student/home</code>，直接点击“启动浏览器并登录”，在弹出的纯净浏览器中完成统一身份认证/扫码登录进入首页即可。</li>
              <li><b>一键开始全自动：</b>无需手动找菜单！直接切回本软件，选择“匿名提交”或“普通提交”，点击<b>“▶ 开始全自动评教”</b>。</li>
              <li><b>全程自动完成：</b>程序会自动：
                <ul>
                  <li>在教务首页右上角<b>“菜单搜索”</b>框自动输入并点击进入<b>“学生总结性评教”</b>；</li>
                  <li>识别带有“未完成”标记的课程并逐个点击对应教师入口；</li>
                  <li>自动解析每道题的选项分值（如 <code>10分</code> / <code>非常符合</code>），全部选中最高分；</li>
                  <li>触发高分理由（&gt;95分）后，自动从本地存储的 <b>100 条 97~100 字评语</b>中随机不重复抽取一条填入；</li>
                  <li>点击提交并自动处理二次确认弹窗，随后继续下一门课程，直至全部完成。</li>
                </ul>
              </li>
            </ol>
            <h3 style="color:#0f4c81;">实用小贴士</h3>
            <ul style="line-height:1.9;font-size:13px;color:#475569;">
              <li><b>先试跑一门更安心：</b>首次使用时，可以先将提交方式设为“仅自动填写，不自动提交”，手动打开一门课点“仅填写当前页问卷”，确认勾选与评语完美无误后再切换为“匿名提交”跑全自动。</li>
              <li><b>评语库可自由定制：</b>在“100条评语库管理”页面可以随时增删改查或导入导出 JSON，所有内置评语均严格控制在 97~100 字，不会触发“超过100字”的报错。</li>
              <li><b>多教师课程规则：</b>若某门课有多个主讲教师，程序会依次识别未完成状态并处理，可随时点击“停止运行”接管操作。</li>
            </ul>
            """
        )
        lay.addWidget(help_view)
        layout.addWidget(card)
        return tab

    def _apply_config_to_ui(self) -> None:
        self.url_input.setText(self.config.get("url", ""))
        b_idx = self.browser_combo.findData(self.config.get("browser", "msedge"))
        if b_idx >= 0:
            self.browser_combo.setCurrentIndex(b_idx)
        s_idx = self.submit_combo.findData(self.config.get("submit_mode", "anonymous"))
        if s_idx >= 0:
            self.submit_combo.setCurrentIndex(s_idx)
        p_idx = self.pick_combo.findData(self.config.get("pick_mode", "random"))
        if p_idx >= 0:
            self.pick_combo.setCurrentIndex(p_idx)
        self.delay_spin.setValue(float(self.config.get("action_delay", 1.2)))

    def _save_ui_config(self) -> None:
        self.config["url"] = self.url_input.text().strip()
        self.config["browser"] = self.browser_combo.currentData()
        self.config["submit_mode"] = self.submit_combo.currentData()
        self.config["pick_mode"] = self.pick_combo.currentData()
        self.config["action_delay"] = round(self.delay_spin.value(), 2)
        save_config(self.config)

    def _on_browser_status_changed(self, connected: bool, port: int) -> None:
        self._browser_connected = connected
        self._browser_port = port
        if connected and port > 0:
            self.browser_badge.setText(f"● 浏览器已连接（端口 {port}）")
            self.browser_badge.setStyleSheet(
                "background: #ecfdf5; color: #047857; padding: 6px 14px; border-radius: 14px; font-weight: 700;"
            )
        else:
            self.browser_badge.setText("● 浏览器未连接")
            self.browser_badge.setStyleSheet(
                "background: #f1f5f9; color: #64748b; padding: 6px 14px; border-radius: 14px; font-weight: 600;"
            )

    def _append_log(self, level: str, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        color_map = {
            "INFO": "#38bdf8",
            "SUCCESS": "#4ade80",
            "WARN": "#fbbf24",
            "ERROR": "#f87171",
        }
        color = color_map.get(level, "#e2e8f0")
        safe_msg = (
            message.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        )
        html = f'<span style="color:#94a3b8;">[{ts}]</span> <span style="color:{color};font-weight:700;">[{level}]</span> <span style="color:#f1f5f9;">{safe_msg}</span>'
        self.log_view.append(html)
        self.log_view.moveCursor(QTextCursor.End)

    def _on_launch_browser(self) -> None:
        if self.launch_thread and self.launch_thread.isRunning():
            return
        self._save_ui_config()
        url = self.url_input.text().strip()
        preferred = self.browser_combo.currentData()

        self.launch_btn.setEnabled(False)
        self.launch_btn.setText("正在启动浏览器...")
        self._append_log("INFO", "正在后台启动浏览器并建立调试连接，请稍候...")

        self.launch_thread = LaunchBrowserThread(self.browser, url=url, preferred=preferred)
        self.launch_thread.done_signal.connect(self._on_launch_browser_done)
        self.launch_thread.start()

    def _on_launch_browser_done(self, ok: bool, msg: str, port: int) -> None:
        self.launch_btn.setEnabled(True)
        self.launch_btn.setText("启动浏览器并登录")
        self._on_browser_status_changed(ok, port)
        self._append_log("SUCCESS" if ok else "ERROR", msg)
        if not ok:
            QMessageBox.warning(self, "启动浏览器失败", msg)

    def _set_running_state(self, running: bool) -> None:
        self.start_full_btn.setEnabled(not running)
        self.single_fill_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)
        self.submit_combo.setEnabled(not running)
        self.pick_combo.setEnabled(not running)
        self.delay_spin.setEnabled(not running)

    def _start_eval(self, mode: str) -> None:
        self._save_ui_config()
        if not self._browser_connected:
            QMessageBox.information(
                self,
                "请先启动浏览器",
                "尚未检测到已连接的受控浏览器。\n请先点击“启动浏览器并登录”，在浏览器中登录教务系统并进入评教页面。",
            )
            return

        if not self.comments:
            QMessageBox.warning(self, "评语库为空", "当前评语库为空，请先在“100条评语库管理”中恢复默认或添加评语。")
            return

        self._set_running_state(True)
        self.cur_val_lbl.setText("正在执行...")

        self.worker = EvalWorkerThread(
            browser=self.browser,
            comments=self.comments,
            mode=mode,
            submit_mode=self.submit_combo.currentData(),
            pick_mode=self.pick_combo.currentData(),
            action_delay=self.delay_spin.value(),
        )
        self.worker.log_signal.connect(self._append_log)
        self.worker.progress_signal.connect(self._on_progress_update)
        self.worker.comment_used_signal.connect(self._on_comment_used)
        self.worker.finished_signal.connect(self._on_worker_finished)
        self.worker.start()

    def _on_stop_eval(self) -> None:
        if self.worker and self.worker.isRunning():
            self.worker.request_stop()
            self._append_log("WARN", "已发送停止指令，等待当前步骤安全结束...")
            self.stop_btn.setEnabled(False)

    def _on_progress_update(self, done: int, rem: int, current: str) -> None:
        self.done_val_lbl.setText(f"{done} 门")
        self.rem_val_lbl.setText(f"{rem} 门")
        self.cur_val_lbl.setText(current)

    def _on_comment_used(self, idx: int, text: str) -> None:
        self.last_comment_lbl.setText(f"最近选用评语（第 #{idx} 条，共 {len(text)} 字）：{text}")

    def _on_worker_finished(self, summary: str) -> None:
        self._set_running_state(False)
        self.cur_val_lbl.setText("已结束")
        self._append_log("INFO", f"任务汇总：{summary}")

    # ---------------- 评语库管理 ----------------
    def _refresh_comments_table(self) -> None:
        keyword = self.search_input.text().strip() if hasattr(self, "search_input") else ""
        self.comments_table.setRowCount(0)
        valid_count = sum(1 for c in self.comments if 30 <= len(c) <= 100)
        self.comment_stats_lbl.setText(f"共 {len(self.comments)} 条（30~100字合规：{valid_count} 条）")
        self.tabs.setTabText(1, f"100条评语库管理 ({len(self.comments)})")

        for idx, text in enumerate(self.comments):
            if keyword and keyword not in text:
                continue
            row = self.comments_table.rowCount()
            self.comments_table.insertRow(row)

            id_item = QTableWidgetItem(f"#{idx + 1}")
            id_item.setData(Qt.UserRole, idx)
            id_item.setTextAlignment(Qt.AlignCenter)

            len_item = QTableWidgetItem(f"{len(text)}字")
            len_item.setTextAlignment(Qt.AlignCenter)
            if 30 <= len(text) <= 100:
                len_item.setForeground(QColor("#059669"))
            else:
                len_item.setForeground(QColor("#dc2626"))

            txt_item = QTableWidgetItem(text)
            self.comments_table.setItem(row, 0, id_item)
            self.comments_table.setItem(row, 1, len_item)
            self.comments_table.setItem(row, 2, txt_item)

    def _on_comment_selected(self) -> None:
        items = self.comments_table.selectedItems()
        if not items:
            return
        row = items[0].row()
        id_item = self.comments_table.item(row, 0)
        if not id_item:
            return
        idx = int(id_item.data(Qt.UserRole))
        self.selected_comment_index = idx
        self.editor_title_lbl.setText(f"正在编辑：第 #{idx + 1} 条评语")
        self.comment_editor.setPlainText(self.comments[idx])

    def _on_editor_text_changed(self) -> None:
        txt = self.comment_editor.toPlainText().strip()
        n = len(txt)
        if 30 <= n <= 100:
            self.editor_len_lbl.setText(f"当前字数：{n} 字（符合 30~100 字要求 ✓）")
            self.editor_len_lbl.setStyleSheet("color: #059669; font-weight: 600;")
        else:
            self.editor_len_lbl.setText(f"当前字数：{n} 字（注意：教务系统要求 30~100 字！）")
            self.editor_len_lbl.setStyleSheet("color: #dc2626; font-weight: 600;")

    def _on_save_comment_edit(self) -> None:
        txt = self.comment_editor.toPlainText().strip()
        if not txt:
            QMessageBox.warning(self, "内容为空", "评语内容不能为空。")
            return
        if len(txt) > 100 or len(txt) < 30:
            reply = QMessageBox.question(
                self,
                "字数提醒",
                f"当前评语为 {len(txt)} 字，不在教务系统常见的 30~100 字范围内。仍要保存吗？",
                QMessageBox.Yes | QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return

        if 0 <= self.selected_comment_index < len(self.comments):
            self.comments[self.selected_comment_index] = txt
        else:
            self.comments.append(txt)
            self.selected_comment_index = len(self.comments) - 1

        save_comments(self.comments)
        self._refresh_comments_table()
        self._append_log("SUCCESS", f"已保存第 #{self.selected_comment_index + 1} 条评语（{len(txt)}字）。")

    def _on_add_comment(self) -> None:
        self.selected_comment_index = -1
        self.comments_table.clearSelection()
        self.editor_title_lbl.setText("正在新增评语（编辑完成后点击“保存当前评语”）")
        self.comment_editor.setPlainText("")
        self.comment_editor.setFocus()

    def _on_delete_comment(self) -> None:
        if not (0 <= self.selected_comment_index < len(self.comments)):
            return
        if len(self.comments) <= 1:
            QMessageBox.warning(self, "无法删除", "至少需要保留 1 条评语。")
            return
        idx = self.selected_comment_index
        del self.comments[idx]
        save_comments(self.comments)
        self.selected_comment_index = -1
        self.comment_editor.clear()
        self.editor_title_lbl.setText("评语编辑区（请在左侧点击任意一条评语）")
        self._refresh_comments_table()
        self._append_log("INFO", f"已删除第 #{idx + 1} 条评语。")

    def _on_import_comments(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "导入评语 JSON 或 TXT", "", "JSON/文本文件 (*.json *.txt);;所有文件 (*.*)"
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = f.read().strip()
            if path.lower().endswith(".json"):
                data = json.loads(raw)
                if not isinstance(data, list):
                    raise ValueError("JSON 顶层必须是字符串数组")
                items = [str(x).strip() for x in data if str(x).strip()]
            else:
                items = [line.strip() for line in raw.splitlines() if line.strip()]
            if not items:
                raise ValueError("文件中未解析到有效评语")
            self.comments = items
            save_comments(self.comments)
            self.selected_comment_index = -1
            self.comment_editor.clear()
            self.editor_title_lbl.setText("评语编辑区（请在左侧点击任意一条评语）")
            self._refresh_comments_table()
            self._append_log("SUCCESS", f"成功导入 {len(items)} 条评语。")
        except Exception as exc:
            QMessageBox.critical(self, "导入失败", f"解析文件失败：{exc}")

    def _on_export_comments(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "导出评语库 JSON", "comments_100.json", "JSON 文件 (*.json)"
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self.comments, f, ensure_ascii=False, indent=2)
            self._append_log("SUCCESS", f"已导出 {len(self.comments)} 条评语至：{path}")
        except Exception as exc:
            QMessageBox.critical(self, "导出失败", f"写入文件失败：{exc}")

    def _on_reset_comments(self) -> None:
        reply = QMessageBox.question(
            self,
            "恢复默认 100 条评语",
            "确定要恢复内置的 100 条 97~100 字高质量评语吗？当前自定义修改将被覆盖。",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self.comments = reset_default_comments()
            self.selected_comment_index = -1
            self.comment_editor.clear()
            self._refresh_comments_table()
            self._append_log("SUCCESS", "已恢复默认 100 条评语库。")

    def closeEvent(self, event) -> None:
        self._save_ui_config()
        if hasattr(self, "heartbeat_thread") and self.heartbeat_thread.isRunning():
            self.heartbeat_thread.stop()
            self.heartbeat_thread.wait(1000)
        if self.launch_thread and self.launch_thread.isRunning():
            self.launch_thread.wait(1000)
        if self.worker and self.worker.isRunning():
            self.worker.request_stop()
            self.worker.wait(1500)
        event.accept()


def main() -> None:
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(APP_STYLESHEET)
    font = QFont("Microsoft YaHei UI", 10)
    app.setFont(font)

    win = MainWindow()
    win.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
