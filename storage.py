"""
本地配置与 100 条评语库持久化管理。
"""
import json
import os
import random
import sys
from pathlib import Path
from typing import List, Tuple

from comments_data import DEFAULT_COMMENTS


def get_app_data_dir() -> Path:
    """获取数据保存目录：优先使用程序所在目录下的 data 文件夹，若不可写则回退到 %APPDATA%。"""
    if getattr(sys, "frozen", False):
        base_dir = Path(sys.executable).resolve().parent
    else:
        base_dir = Path(__file__).resolve().parent

    candidate = base_dir / "data"
    try:
        candidate.mkdir(parents=True, exist_ok=True)
        test_file = candidate / ".write_test"
        test_file.write_text("ok", encoding="utf-8")
        test_file.unlink(missing_ok=True)
        return candidate
    except OSError:
        appdata = Path(os.environ.get("APPDATA", Path.home())) / "AutoTeachingEval"
        appdata.mkdir(parents=True, exist_ok=True)
        return appdata


DATA_DIR = get_app_data_dir()
COMMENTS_FILE = DATA_DIR / "comments_100.json"
CONFIG_FILE = DATA_DIR / "config.json"
BROWSER_PROFILE_DIR = DATA_DIR / "browser_profile_clean"

DEFAULT_CONFIG = {
    "url": "https://jwgl.squ.edu.cn/student/home",
    "browser": "msedge",  # "msedge" or "chrome"
    "submit_mode": "anonymous",  # "anonymous" | "normal" | "fill_only"
    "pick_mode": "random",  # "random" | "sequential"
    "action_delay": 1.2,
    "page_timeout": 12.0,
}


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_FILE.exists():
        try:
            loaded = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception:
            pass
    return cfg


def save_config(cfg: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def load_comments() -> List[str]:
    """加载评语库；首次运行时自动写入内置的 100 条评语。"""
    if COMMENTS_FILE.exists():
        try:
            data = json.loads(COMMENTS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                cleaned = [str(x).strip() for x in data if str(x).strip()]
                if cleaned:
                    return cleaned
        except Exception:
            pass
    save_comments(DEFAULT_COMMENTS)
    return list(DEFAULT_COMMENTS)


def save_comments(comments: List[str]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    cleaned = [str(x).strip() for x in comments if str(x).strip()]
    COMMENTS_FILE.write_text(
        json.dumps(cleaned, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def reset_default_comments() -> List[str]:
    save_comments(DEFAULT_COMMENTS)
    return list(DEFAULT_COMMENTS)


class CommentPicker:
    """评语抽取器：支持随机不重复与顺序选取，自动用完后重新洗牌。"""

    def __init__(self, comments: List[str], mode: str = "random"):
        self.comments = list(comments) if comments else list(DEFAULT_COMMENTS)
        self.mode = mode
        self._pool: List[int] = []
        self._seq_index = 0
        self._refill()

    def _refill(self) -> None:
        self._pool = list(range(len(self.comments)))
        if self.mode == "random":
            random.shuffle(self._pool)

    def pick(self) -> Tuple[int, str]:
        """返回 (1-based 编号, 评语文本)。"""
        if not self.comments:
            self.comments = list(DEFAULT_COMMENTS)
        if self.mode == "sequential":
            idx = self._seq_index % len(self.comments)
            self._seq_index += 1
            return idx + 1, self.comments[idx]

        if not self._pool:
            self._refill()
        idx = self._pool.pop(0)
        return idx + 1, self.comments[idx]
