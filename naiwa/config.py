"""配置与条目模型，全部存在 data/config.json，方便直接改。"""

from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

from .paths import CONFIG_FILE, ASSET_STATE, canonical_key, ensure_dirs

# 条目类型
KIND_EXE = "exe"        # 直接运行 exe
KIND_DOC = "doc"        # 文档/资源，交给系统默认程序打开
KIND_FOLDER = "folder"  # 文件夹
KIND_URL = "url"        # 网址

# 检测方式
MATCH_PATH = "path"     # 按完整路径匹配（最准，exe 默认）
MATCH_NAME = "name"     # 只按进程名匹配
MATCH_NONE = "none"     # 不检测（打开即完事，比如文件夹、网址）

EPHEMERAL_KINDS = (KIND_FOLDER, KIND_URL)


@dataclass
class Item:
    """一个可启动项。"""

    id: str
    name: str
    target: str
    kind: str = KIND_EXE
    args: str = ""
    workdir: str = ""
    exe_path: str = ""            # 真正要检测/运行的可执行文件（解析过 .lnk 或默认程序）
    match_by: str = MATCH_PATH
    admin: bool = False           # 以管理员身份运行
    maximize: bool = False        # 最大化启动
    minimize: bool = False        # 最小化启动
    collapse: bool = False        # 启动后自动收起面板
    enabled: bool = True
    note: str = ""

    # ---- 派生信息 ----
    @property
    def exe_name(self) -> str:
        src = self.exe_path or self.target
        return Path(src).name.lower() if src else ""

    @property
    def path_key(self) -> str:
        """比对用的路径。解过联接，所以「C 盘的快捷方式路径」和「D 盘的真身」算同一个。"""
        return canonical_key(self.exe_path)

    @property
    def ephemeral(self) -> bool:
        """打开即完成，压根没有运行状态可跟踪（文件夹、网址）。"""
        return self.kind in EPHEMERAL_KINDS

    @property
    def trackable(self) -> bool:
        """能不能自动打勾：能匹配到进程，或者能靠自己起的句柄。"""
        return not self.ephemeral

    @property
    def detect_label(self) -> str:
        if self.kind == KIND_FOLDER:
            return "打开文件夹 · 不跟踪运行状态"
        if self.kind == KIND_URL:
            return "用浏览器打开 · 不跟踪运行状态"
        if self.match_by == MATCH_NONE:
            return "只记录我们自己启动的状态"
        if self.match_by == MATCH_NAME:
            return f"按进程名检测 · {self.exe_name}"
        return f"按程序检测 · {self.exe_path or self.exe_name}"

    def abs_target(self) -> Path | None:
        if self.kind in (KIND_EXE, KIND_DOC, KIND_FOLDER):
            p = Path(self.target)
            return p if p.is_absolute() else None
        return None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        return d

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Item":
        known = {f for f in Item.__dataclass_fields__}
        data = {k: v for k, v in d.items() if k in known}
        # id 必须是**非空字符串**：写成数字（手改 JSON 常见）时它能构造成功，
        # 但之后和 tracker/status 里的字符串键永远对不上 —— 卡片一直显示"没在运行"，
        # 而且从日志里根本看不出是哪一条坏了。宁可当场拒掉，让外层跳过这一条。
        if not isinstance(data.get("id"), str) or not data["id"]:
            raise ValueError("条目缺 id 或 id 不是字符串")
        for key in ("name", "target"):
            value = data.get(key)
            if not isinstance(value, str):
                data[key] = "" if value is None else str(value)
        return Item(**data)

    @staticmethod
    def new_id() -> str:
        return uuid.uuid4().hex[:12]

    @staticmethod
    def new(name: str, target: str, **kw: Any) -> "Item":
        return Item(id=Item.new_id(), name=name, target=target, **kw)


@dataclass
class Settings:
    poll_ms: int = 1500           # 自动检测间隔
    graceful_close: bool = True   # 先礼后兵：先请求窗口关闭，再强制结束
    close_confirm: bool = False   # 关闭程序前是否询问
    pet_scale: float = 1.0        # 奶蛙大小
    panel_side: str = "auto"      # auto / left / right
    bubble: bool = True           # 奶蛙说话气泡
    game_pause: bool = True       # 有全屏应用在前台时，暂停动画和检测（给游戏让路）
    autostart: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Settings":
        known = {f for f in Settings.__dataclass_fields__}
        data = {k: v for k, v in d.items() if k in known}
        base = Settings()
        # 手改过的 config.json 里常出现 "1500" / "false" 这种字符串。
        # 尤其 game_pause 拿到字符串 "false" 是**真值**，守卫会一直以为开了游戏暂停；
        # poll_ms 是字符串时设置对话框里也选不中正确那一项。这里统一纠回来。
        try:
            data["poll_ms"] = max(400, min(60000, int(data.get("poll_ms", base.poll_ms))))
        except (TypeError, ValueError):
            data["poll_ms"] = base.poll_ms
        try:
            data["pet_scale"] = min(1.8, max(0.6, float(data.get("pet_scale", base.pet_scale))))
        except (TypeError, ValueError):
            data["pet_scale"] = base.pet_scale
        for flag in ("graceful_close", "close_confirm", "bubble", "game_pause", "autostart"):
            data[flag] = _as_bool(data.get(flag, getattr(base, flag)))
        if data.get("panel_side") not in ("auto", "left", "right"):
            data["panel_side"] = base.panel_side
        return Settings(**data)


_FALSE_WORDS = ("false", "0", "off", "no", "")


def _as_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in _FALSE_WORDS
    return bool(value)


class Store:
    """配置读写（原子写，避免断电写出半个文件）。"""

    def __init__(self) -> None:
        ensure_dirs()
        self.items: list[Item] = []
        self.settings = Settings()
        self.ui: dict[str, Any] = {}
        self.load()

    # ---- 条目 ----
    def get(self, item_id: str) -> Item | None:
        return next((i for i in self.items if i.id == item_id), None)

    def add(self, item: Item) -> Item:
        self.items.append(item)
        self.save()
        return item

    def remove(self, item_id: str) -> None:
        self.items = [i for i in self.items if i.id != item_id]
        self.save()

    def move(self, item_id: str, delta: int) -> None:
        idx = next((n for n, i in enumerate(self.items) if i.id == item_id), None)
        if idx is None:
            return
        dst = max(0, min(len(self.items) - 1, idx + delta))
        if dst == idx:
            return
        self.items.insert(dst, self.items.pop(idx))
        self.save()

    # ---- 持久化 ----
    def load(self) -> None:
        raw = _read_json(CONFIG_FILE)
        if raw:
            # 一条坏条目不该拖垮整个程序：手改 config.json 少个逗号、把 id 写成
            # 数字，以前 Item.from_dict 会直接抛 TypeError，NaiwaApp 构造失败，
            # 桌面上就再也见不到奶蛙。坏的跳过，好的照常加载。
            items: list[Item] = []
            for d in raw.get("items") or []:
                if not isinstance(d, dict):
                    continue
                try:
                    items.append(Item.from_dict(d))
                except (TypeError, ValueError):
                    continue
            self.items = items
            if isinstance(raw.get("settings"), dict):
                self.settings = Settings.from_dict(raw["settings"])
        state = _read_json(ASSET_STATE)
        self.ui = state.get("ui", {}) if state else {}

    def save(self) -> None:
        _write_json(
            CONFIG_FILE,
            {
                "version": 1,
                "updatedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
                "items": [i.to_dict() for i in self.items],
                "settings": self.settings.to_dict(),
            },
        )

    def save_ui(self) -> None:
        _write_json(ASSET_STATE, {"ui": self.ui})

    # 面板/奶蛙位置等界面状态
    @property
    def pet_pos(self) -> tuple[int, int] | None:
        pos = self.ui.get("petPos")
        return (int(pos[0]), int(pos[1])) if isinstance(pos, (list, tuple)) and len(pos) == 2 else None

    @pet_pos.setter
    def pet_pos(self, value: object) -> None:
        # 传进来的经常是 QPoint（Qt 直接给的），它不能下标取值 —— 这里不兼容一下，
        # 槽函数里的 TypeError 在 windowed exe 里没有 stderr，会静默丢掉，位置就永远存不下来。
        if hasattr(value, "x") and hasattr(value, "y"):
            x, y = value.x(), value.y()
        else:
            x, y = value[0], value[1]          # type: ignore[index]
        self.ui["petPos"] = [int(x), int(y)]
        self.save_ui()


def _read_json(path: Path) -> dict[str, Any]:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:  # 坏文件不要拖垮启动
        _backup_broken(path)
        print(f"[config] 读取 {path.name} 失败: {exc}")
        return {}


def _backup_broken(path: Path) -> None:
    try:
        path.rename(path.with_suffix(path.suffix + f".broken-{int(time.time())}"))
    except OSError:
        pass


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
