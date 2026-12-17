"""配色与字体。"""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QFontDatabase


class T:
    # 底色 / 卡片
    milk = "#FFFBF7"
    card = "#FFFFFF"
    card_hover = "#FFF6F8"
    card_press = "#FFEFF3"
    # 文字
    ink = "#2F2A2D"
    ink2 = "#8C7D83"
    ink3 = "#BCAFB4"
    # 线条
    line = "#F2E7EA"
    line2 = "#E9D8DE"
    # 主色（奶瓶粉）
    pink = "#FF90A9"
    pink_deep = "#F4708E"
    pink_soft = "#FFE9EE"
    pink_dim = "#FFD3DD"
    # 辅色
    blue = "#8AB6F0"
    green = "#3FC08A"
    green_soft = "#E6F7EF"
    amber = "#F0A93C"
    red = "#E86A6A"


def color(hex_str: str, alpha: int | None = None) -> QColor:
    c = QColor(hex_str)
    if alpha is not None:
        c.setAlpha(alpha)
    return c


_UI_FAMILIES = (
    "Microsoft YaHei UI",
    "微软雅黑",
    "Microsoft YaHei",
    "PingFang SC",
    "Segoe UI",
)


def ui_font(size: float = 9.0, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    families = set(QFontDatabase.families())
    family = next((f for f in _UI_FAMILIES if f in families), "Microsoft YaHei UI")
    f = QFont(family)
    f.setPointSizeF(size)
    f.setWeight(weight)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f


QSS = f"""
QWidget {{ color: {T.ink}; }}
QLineEdit {{
    background: #FFFFFF;
    border: 1px solid {T.line2};
    border-radius: 10px;
    padding: 7px 10px;
    selection-background-color: {T.pink_dim};
    selection-color: {T.ink};
}}
QLineEdit:focus {{ border: 1px solid {T.pink}; }}
QLineEdit:disabled {{ background: #FAF7F8; color: {T.ink3}; }}
QPushButton {{
    background: #FFFFFF;
    border: 1px solid {T.line2};
    border-radius: 10px;
    padding: 8px 16px;
    color: {T.ink};
}}
QPushButton:hover {{ background: {T.card_hover}; border-color: {T.pink_dim}; }}
QPushButton:pressed {{ background: {T.card_press}; }}
QPushButton#primary {{
    background: {T.pink_deep};
    border: 1px solid {T.pink_deep};
    color: #FFFFFF;
    font-weight: 600;
    padding: 8px 20px;
}}
QPushButton#primary:hover {{ background: #F98BA4; border-color: #F98BA4; }}
QPushButton#primary:pressed {{ background: #E85D7C; }}
QPushButton#link {{
    background: transparent;
    border: none;
    color: {T.pink_deep};
    padding: 2px 4px;
}}
QPushButton#link:hover {{ color: {T.pink}; }}
QComboBox {{
    background: #FFFFFF;
    border: 1px solid {T.line2};
    border-radius: 10px;
    padding: 6px 10px;
    min-width: 90px;
}}
QComboBox:hover {{ border-color: {T.pink_dim}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{
    border: 1px solid {T.line2};
    border-radius: 8px;
    background: #FFFFFF;
    selection-background-color: {T.pink_soft};
    selection-color: {T.ink};
    outline: none;
    padding: 4px;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 2px 0 2px 0;
}}
QScrollBar::handle:vertical {{
    background: {T.line2};
    border-radius: 4px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{ background: {T.pink_dim}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QMenu {{
    background: {T.card};
    border: 1px solid {T.line2};
    border-radius: 12px;
    padding: 6px;
}}
QMenu::item {{
    padding: 7px 26px 7px 14px;
    border-radius: 8px;
    color: {T.ink};
}}
QMenu::item:selected {{ background: {T.pink_soft}; }}
QMenu::separator {{ height: 1px; background: {T.line}; margin: 5px 10px; }}
QToolTip {{
    background: {T.ink};
    color: #FFFFFF;
    border: none;
    border-radius: 6px;
    padding: 5px 8px;
}}
"""
