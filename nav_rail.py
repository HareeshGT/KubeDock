"""nav_rail.py — KubeDock's redesigned command-center navigation.

Presentation-only widget: navigation signals are mapped by the main window.
The rail keeps the existing route keys and quick-access file locations intact.
"""
from PyQt5.QtWidgets import QWidget, QVBoxLayout, QPushButton, QLabel, QFrame, QHBoxLayout
from PyQt5.QtCore import Qt, pyqtSignal

from themes import T, rgba
from ui_icons import set_icon

RAIL_WIDTH = 218

NAV_ITEMS = [
    ("dashboard", "Dashboard", "dashboard"),
    ("kubernetes", "Kubernetes", "kubernetes"),
    ("docker", "Docker", "docker"),
    ("files", "File Manager", "folder"),
    ("ec2", "Cloud & Hosts", "server"),
    ("terminal", "SSH Terminal", "terminal"),
    ("ai", "Ops Mind AI", "ai"),
]


class NavRail(QFrame):
    navigate = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("kd_rail")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedWidth(RAIL_WIDTH)
        self._active = None
        self._buttons = {}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 18, 10, 12)
        lay.setSpacing(4)

        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(4, 0, 0, 0)
        brand_row.setSpacing(10)
        self.brand_mark = QLabel("◈")
        self.brand = QLabel("KubeDock")
        brand_row.addWidget(self.brand_mark)
        brand_row.addWidget(self.brand)
        brand_row.addStretch(1)
        lay.addLayout(brand_row)

        self.tagline = QLabel("DEVOPS COMMAND CENTER")
        lay.addWidget(self.tagline)
        lay.addSpacing(22)

        self.nav_heading = QLabel("WORKSPACE")
        self.nav_heading.setObjectName("kd_nav_heading")
        lay.addWidget(self.nav_heading)

        for key, label, icon in NAV_ITEMS:
            button = QPushButton(label)
            button.setCursor(Qt.PointingHandCursor)
            button.setFocusPolicy(Qt.NoFocus)
            button.setMinimumHeight(42)
            button.setProperty("icon_name", icon)
            button.setProperty("nav_key", key)
            button.clicked.connect(lambda _=False, route=key: self.navigate.emit(route))
            lay.addWidget(button)
            self._buttons[key] = button

        separator = QFrame()
        separator.setFrameShape(QFrame.HLine)
        separator.setFixedHeight(1)
        lay.addSpacing(14)
        lay.addWidget(separator)
        self.quick_heading = QLabel("QUICK ACCESS")
        self.quick_heading.setObjectName("kd_nav_heading")
        lay.addWidget(self.quick_heading)

        # Existing Sidebar widget is embedded here by the main window.
        self._slot = QVBoxLayout()
        self._slot.setContentsMargins(0, 0, 0, 0)
        self._slot.setSpacing(0)
        lay.addLayout(self._slot)
        lay.addStretch(1)

        self.footer = QFrame()
        self.footer.setObjectName("kd_rail_footer")
        footer_layout = QVBoxLayout(self.footer)
        footer_layout.setContentsMargins(12, 11, 12, 11)
        footer_layout.setSpacing(5)
        self.footer_status = QLabel("●  READY TO CONNECT")
        self.footer_status.setObjectName("kd_rail_status")
        self.footer_caption = QLabel("Secure infrastructure workspace")
        self.footer_caption.setObjectName("kd_rail_caption")
        footer_layout.addWidget(self.footer_status)
        footer_layout.addWidget(self.footer_caption)
        lay.addWidget(self.footer)
        self.refresh_theme()

    def add_quick_access(self, widget: QWidget):
        self._slot.addWidget(widget)

    def set_active(self, key):
        if key != self._active:
            self._active = key
            self._restyle()

    def _btn_qss(self, selected: bool) -> str:
        if selected:
            bg = rgba(T["ACCENT"], 0.17)
            fg = T["TEXT_PRIMARY"]
            weight = 700
            border = T["ACCENT"]
        else:
            bg = "transparent"
            fg = T["TEXT_DIM"]
            weight = 550
            border = "transparent"
        hover = rgba(T["ACCENT"], 0.12) if not selected else rgba(T["ACCENT"], 0.22)
        return (
            "QPushButton {"
            f"background: {bg}; color: {fg}; border: 1px solid {border};"
            "border-radius: 10px; text-align: left; padding: 8px 12px;"
            f"font-size: 12px; font-weight: {weight};"
            "}"
            f"QPushButton:hover {{ background: {hover}; color: {T['TEXT_PRIMARY']}; }}"
        )

    def _restyle(self):
        for key, button in self._buttons.items():
            selected = key == self._active
            button.setStyleSheet(self._btn_qss(selected))
            set_icon(
                button,
                button.property("icon_name"),
                T["ACCENT2"] if selected else T["TEXT_MUTED"],
                18,
            )

    def refresh_theme(self):
        self.setStyleSheet(
            f"QFrame#kd_rail {{ background: {T['BG_SIDEBAR']}; "
            f"border-right: 1px solid {T['BORDER']}; }}"
            f"QFrame#kd_rail QFrame {{ border-color: {T['BORDER']}; }}"
            f"QFrame#kd_rail_footer {{ background: {rgba(T['ACCENT'], 0.08)}; "
            f"border: 1px solid {rgba(T['ACCENT'], 0.24)}; border-radius: 11px; }}"
        )
        self.brand_mark.setStyleSheet(
            f"color: {T['ACCENT2']}; font-size: 28px; font-weight: 800;"
        )
        self.brand.setStyleSheet(
            f"color: {T['TEXT_PRIMARY']}; font-size: 19px; font-weight: 800;"
        )
        self.tagline.setStyleSheet(
            f"color: {T['TEXT_MUTED']}; font-size: 8px; font-weight: 800; "
            "letter-spacing: 1.35px; padding-left: 4px;"
        )
        for label in (self.nav_heading, self.quick_heading):
            label.setStyleSheet(
                f"color: {T['TEXT_MUTED']}; font-size: 9px; font-weight: 800; "
                "letter-spacing: 1.4px; padding: 0 5px 7px;"
            )
        self.footer_status.setStyleSheet(
            f"color: {T['SUCCESS']}; font-size: 9px; font-weight: 800; letter-spacing: 0.7px;"
        )
        self.footer_caption.setStyleSheet(
            f"color: {T['TEXT_MUTED']}; font-size: 9px;"
        )
        self._restyle()
