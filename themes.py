"""themes.py — Theme definitions, QSS builder, and apply helpers."""

import re

# ─── Theme palette definitions ────────────────────────────────
THEMES = {
    # KubeDock's signature command-center palette: deep ink surfaces with
    # electric violet and glacier-cyan accents. Kept as a first-class theme
    # so the selected name and the actual rendered palette cannot diverge.
    "Aether Grid": {
        "BG_DARK": "#080D18", "BG_PANEL": "#101A2B", "BG_SIDEBAR": "#0B1322",
        "BG_ITEM": "#16243A", "BG_ITEM_SEL": "#253B61", "BG_HOVER": "#1C2D49",
        "ACCENT": "#8B7CFF", "ACCENT2": "#5DE4D0", "TEXT_PRIMARY": "#F1F5FF",
        "TEXT_DIM": "#B1BED5", "TEXT_MUTED": "#7486A5", "BORDER": "#263854",
        "SUCCESS": "#45D6A2", "DANGER": "#FF6B83", "WARNING": "#F6C66B", "INFO": "#66B9FF",
    },

    "App Default": {
        "BG_DARK": "#1e1e2e", "BG_PANEL": "#252535", "BG_SIDEBAR": "#1a1a28",
        "BG_ITEM": "#2a2a3e", "BG_ITEM_SEL": "#3d3d6b", "BG_HOVER": "#32324a",
        "ACCENT": "#7c6af7", "ACCENT2": "#a78bfa", "TEXT_PRIMARY": "#e2e0f0",
        "TEXT_DIM": "#8884aa", "TEXT_MUTED": "#5c5a7a", "BORDER": "#35354a",
        "SUCCESS": "#4ade80", "DANGER": "#f87171", "WARNING": "#fbbf24", "INFO": "#60a5fa",
    },

    "Apple Dark": {
        "BG_DARK": "#18181b", "BG_PANEL": "#27272a", "BG_SIDEBAR": "#1f1f23",
        "BG_ITEM": "#2f2f35", "BG_ITEM_SEL": "#3b82f6", "BG_HOVER": "#3a3a42",
        "ACCENT": "#0a84ff", "ACCENT2": "#5ac8fa", "TEXT_PRIMARY": "#ffffff",
        "TEXT_DIM": "#d4d4d8", "TEXT_MUTED": "#a1a1aa", "BORDER": "#3f3f46",
        "SUCCESS": "#30d158", "DANGER": "#ff453a", "WARNING": "#ffd60a", "INFO": "#64d2ff",
    },

    "Midnight Gold": {
        "BG_DARK": "#0b0b0f", "BG_PANEL": "#121218", "BG_SIDEBAR": "#09090d",
        "BG_ITEM": "#1a1b22", "BG_ITEM_SEL": "#3a3218", "BG_HOVER": "#24252d",
        "ACCENT": "#eab308", "ACCENT2": "#fcd34d", "TEXT_PRIMARY": "#fafaf9",
        "TEXT_DIM": "#d6d3d1", "TEXT_MUTED": "#a8a29e", "BORDER": "#2f3139",
        "SUCCESS": "#22c55e", "DANGER": "#ef4444", "WARNING": "#f59e0b", "INFO": "#60a5fa",
    },

    "Cyberpunk Neon": {
        "BG_DARK": "#07060d", "BG_PANEL": "#130f26", "BG_SIDEBAR": "#0c0a18",
        "BG_ITEM": "#1c1737", "BG_ITEM_SEL": "#3a2166", "BG_HOVER": "#241e46",
        "ACCENT": "#f0359a", "ACCENT2": "#2fd8ea", "TEXT_PRIMARY": "#eeeaff",
        "TEXT_DIM": "#bdb4e0", "TEXT_MUTED": "#9189b8", "BORDER": "#2b2452",
        "SUCCESS": "#3ddc97", "DANGER": "#ff5c57", "WARNING": "#ffc23d", "INFO": "#6aa8ff",
    },

    "Rose Gold": {
        "BG_DARK": "#110b0c", "BG_PANEL": "#1f1518", "BG_SIDEBAR": "#171012",
        "BG_ITEM": "#2b1c20", "BG_ITEM_SEL": "#5c2b3a", "BG_HOVER": "#38242a",
        "ACCENT": "#dca08e", "ACCENT2": "#e6cba4", "TEXT_PRIMARY": "#f7ece7",
        "TEXT_DIM": "#d3bbb5", "TEXT_MUTED": "#a98e89", "BORDER": "#3b282d",
        "SUCCESS": "#6fcf97", "DANGER": "#e8485a", "WARNING": "#f59e0b", "INFO": "#7fb2e8",
    },

    "Arctic Frost": {
        "BG_DARK": "#090e15", "BG_PANEL": "#121b27", "BG_SIDEBAR": "#0d141d",
        "BG_ITEM": "#1a2636", "BG_ITEM_SEL": "#1f4668", "BG_HOVER": "#233347",
        "ACCENT": "#62b6e8", "ACCENT2": "#b4e1f5", "TEXT_PRIMARY": "#e9f2f9",
        "TEXT_DIM": "#b6c8d8", "TEXT_MUTED": "#8ba2b6", "BORDER": "#263648",
        "SUCCESS": "#4fd1a5", "DANGER": "#f0627a", "WARNING": "#e8b84a", "INFO": "#98a8ff",
    },

    "Toxic Lime": {
        "BG_DARK": "#080b07", "BG_PANEL": "#121910", "BG_SIDEBAR": "#0c110a",
        "BG_ITEM": "#1b2517", "BG_ITEM_SEL": "#2f4d22", "BG_HOVER": "#263422",
        "ACCENT": "#b2e335", "ACCENT2": "#a9e5a0", "TEXT_PRIMARY": "#eef5e6",
        "TEXT_DIM": "#bccbad", "TEXT_MUTED": "#8b9d7c", "BORDER": "#2a3a24",
        "SUCCESS": "#2dd4a7", "DANGER": "#f2606a", "WARNING": "#f5a524", "INFO": "#5eb0f0",
    },

    "Lavender Light": {
        "BG_DARK": "#f6f3fb", "BG_PANEL": "#ffffff", "BG_SIDEBAR": "#ece7f6",
        "BG_ITEM": "#f0ebf9", "BG_ITEM_SEL": "#d6c9f5", "BG_HOVER": "#e6def4",
        "ACCENT": "#6d3fd8", "ACCENT2": "#8b5cf6", "TEXT_PRIMARY": "#1c1630",
        "TEXT_DIM": "#4a4264", "TEXT_MUTED": "#645c80", "BORDER": "#d8cfe9",
        "SUCCESS": "#127638", "DANGER": "#c42a3a", "WARNING": "#9a5700", "INFO": "#0e7490",
    },
}

# ─── Live theme state (single source of truth) ───────────────
# Application settings are stored in SQLite via db.py.
from db import get_all_settings, set_settings

T = {}

CURRENT_THEME = "Aether Grid"


def save_settings(**extra):
    """Persist application settings to SQLite atomically.

    Legacy settings.json is a migration-only source; this function never
    writes to it.
    """
    global CURRENT_THEME
    data = load_settings()
    data["theme"] = CURRENT_THEME
    data.update(extra)
    set_settings(data)


def load_settings():
    """Load application settings from SQLite.

    db.py performs a one-time, read-only migration from legacy settings.json
    when the SQLite store is first initialized.
    """
    return get_all_settings()


def apply_theme_vars(theme_name: str):
    """Populate the global T dict from the named theme.

    Falls back to "App Default" if theme_name isn't a known theme — for
    example, when an older installation stored a theme that has since been
    renamed or removed.  This prevents a bad persisted value from stopping
    application startup.
    """
    global CURRENT_THEME
    if theme_name == "Obsidian Purple":
        theme_name = "Aether Grid"
    if theme_name not in THEMES:
        theme_name = "App Default"
    CURRENT_THEME = theme_name
    T.update(THEMES[theme_name])


# Bootstrap from SQLite. db.py migrates settings.json at most once.
_settings = load_settings()
apply_theme_vars(_settings.get("theme", CURRENT_THEME))


# ─── Inline-style re-theming ─────────────────────────────────
# Many widgets bake palette colors into their own setStyleSheet() strings when
# they are built, so a theme switch leaves them on the old theme (dark text on
# a dark background, etc.). retheme_inline_styles() rewrites those strings by
# swapping every color of the old palette for the matching key of the new one.
_PALETTE_PRIORITY = (
    "TEXT_PRIMARY", "TEXT_DIM", "TEXT_MUTED", "BG_DARK", "BG_PANEL",
    "BG_SIDEBAR", "BG_ITEM", "BG_ITEM_SEL", "BG_HOVER", "BORDER",
    "ACCENT", "ACCENT2", "SUCCESS", "DANGER", "WARNING", "INFO",
)
# Pure white/black are routinely hard-coded on purpose (text on an accent
# fill), so they are never remapped even when a theme uses them.
_REMAP_SKIP = {"#ffffff", "#000000"}
_HEX_RE = re.compile(r"#[0-9a-fA-F]{6}\b")
_RGBA_RE = re.compile(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)")


def _hex_rgb(h):
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def snapshot_palette():
    """Copy of the live palette, to hand to retheme_inline_styles() later."""
    return dict(T)


def retheme_inline_styles(root, old, new=None):
    """Rewrite stale palette colors in ``root``'s descendants' stylesheets.

    ``old`` is the palette the widgets were last styled with (a
    snapshot_palette() copy); ``new`` defaults to the live palette T. Returns
    the number of widgets whose stylesheet changed. Run this *before* any
    explicit restyling so freshly baked new-theme colors are never remapped.
    """
    from PyQt5.QtWidgets import QWidget

    new = T if new is None else new
    hex_map, rgb_map = {}, {}
    for key in _PALETTE_PRIORITY:
        o = str(old.get(key) or "").lower()
        n = str(new.get(key) or "")
        if len(o) != 7 or not o.startswith("#") or len(n) != 7 or o in _REMAP_SKIP:
            continue
        hex_map.setdefault(o, n)
        rgb_map.setdefault(_hex_rgb(o), _hex_rgb(n))

    if not hex_map or all(o == n.lower() for o, n in hex_map.items()):
        return 0

    def _sub_hex(m):
        return hex_map.get(m.group(0).lower(), m.group(0))

    def _sub_rgba(m):
        rgb = tuple(int(g) for g in m.groups())
        new_rgb = rgb_map.get(rgb)
        if new_rgb is None:
            return m.group(0)
        return m.group(0).split("(")[0] + "({}, {}, {}".format(*new_rgb)

    changed = 0
    for w in root.findChildren(QWidget):
        qss = w.styleSheet()
        if not qss:
            continue
        out = _RGBA_RE.sub(_sub_rgba, _HEX_RE.sub(_sub_hex, qss))
        if out != qss:
            w.setStyleSheet(out)
            changed += 1
    return changed


# ─── Color helpers (derive tints/contrast from the active theme) ──
def rgba(hex_color: str, alpha: float) -> str:
    """'#7c6af7', 0.15 -> 'rgba(124, 106, 247, 0.15)' for tinted fills."""
    h = (hex_color or "#888888").lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    try:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        r, g, b = 136, 136, 136
    return f"rgba({r}, {g}, {b}, {alpha})"


def on_color(hex_color: str) -> str:
    """Readable text color (dark/white) for a solid fill such as ACCENT.
    Keeps primary buttons legible on light accents (Toxic Lime, Arctic Frost)."""
    h = (hex_color or "#000000").lstrip("#")
    try:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        return "#ffffff"
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    return "#0b0b0f" if lum > 150 else "#ffffff"


# ─── QSS builder ─────────────────────────────────────────────
def build_qss() -> str:
    c = T
    on_acc = on_color(c['ACCENT'])
    return f"""
    QMainWindow, QWidget {{
        background: {c['BG_DARK']};
        color: {c['TEXT_PRIMARY']};
        font-family: 'Segoe UI', 'SF Pro Display', 'Inter', Arial, sans-serif;
        font-size: 13px;
    }}
    /* QLabel is a QWidget subclass, so without this override every label that
    doesn't set its own background inherits BG_DARK from the rule above —
    which shows up as a mismatched box wherever the label sits on a panel,
    toolbar, sidebar, or dialog styled with a different shade (BG_PANEL,
    BG_ITEM, BG_SIDEBAR, etc). Labels that intentionally want a painted
    background (badges, preview headers, …) set it explicitly via their own
    setStyleSheet() call, which takes precedence over this default. */
    QLabel {{
        background: transparent;
    }}
    QTabWidget::pane {{ border: none; background: {c['BG_DARK']}; }}
    QTabBar::tab {{
        background: {c['BG_PANEL']}; color: {c['TEXT_DIM']};
        border: none; border-bottom: 2px solid transparent;
        padding: 10px 18px; font-size: 12px; font-weight: 650; margin-right: 3px;
    }}
    QTabBar::tab:selected {{ color: {c['TEXT_PRIMARY']}; border-bottom: 2px solid {c['ACCENT']}; background: {c['BG_DARK']}; }}
    QTabBar::tab:hover:!selected {{ color: {c['TEXT_PRIMARY']}; background: {c['BG_HOVER']}; }}
    QToolBar {{ background: {c['BG_PANEL']}; border-bottom: 1px solid {c['BORDER']}; padding: 4px 8px; spacing: 6px; }}
    QToolBar QToolButton {{
        background: transparent; color: {c['TEXT_PRIMARY']};
        border: none; border-radius: 6px; padding: 5px 9px; font-size: 12px;
    }}
    QToolBar QToolButton:hover   {{ background: {c['BG_HOVER']}; }}
    QToolBar QToolButton:pressed {{ background: {c['BG_ITEM_SEL']}; }}
    QToolBar QToolButton:disabled{{ color: {c['TEXT_MUTED']}; }}
    QLineEdit {{
        background: {c['BG_ITEM']}; color: {c['TEXT_PRIMARY']};
        border: 1px solid {c['BORDER']}; border-radius: 9px; padding: 8px 12px;
        selection-background-color: {c['ACCENT']};
    }}
    QLineEdit:focus {{ border-color: {c['ACCENT']}; }}
    /* Pill-shaped combo box — matches the rounded strip look ThemePicker
    already established, instead of the old flat square box, so every
    dropdown in the app (namespace picker, sort, config type, …) reads as
    one consistent control language. */
    QComboBox {{
        background: {c['BG_ITEM']}; color: {c['TEXT_PRIMARY']};
        border: 1px solid {c['BORDER']}; border-radius: 9px; padding: 8px 12px; min-width: 110px;
    }}
    QComboBox:hover {{ border-color: {c['TEXT_MUTED']}; background: {c['BG_HOVER']}; }}
    QComboBox:focus {{ border: 1px solid {c['ACCENT']}; }}
    QComboBox::drop-down {{
        border: none; width: 28px; margin-right: 3px;
    }}
    QComboBox::down-arrow {{
        width: 9px; height: 9px;
    }}
    /* Popup list shown when any QComboBox is opened (namespace picker, sort,
    exec mode, interpreter, config type, …) — styled once here so every
    dropdown in the app gets the same polished look.
    NOTE: no border-radius on the container itself — Qt draws this rounded
    panel inside a plain rectangular top-level popup window, so rounding
    the container leaves its square window showing through behind the
    corners. Rounding is applied to each row instead, which stays safely
    inside the container's bounds. */
    QComboBox QAbstractItemView {{
        background: {c['BG_PANEL']};
        color: {c['TEXT_PRIMARY']};
        border: 1px solid {c['BORDER']};
        padding: 6px;
        outline: none;
        selection-background-color: {c['BG_ITEM_SEL']};
        selection-color: {c['TEXT_PRIMARY']};
    }}
    QComboBox QAbstractItemView::item {{
        min-height: 28px;
        padding: 4px 10px;
        margin: 1px 2px;
        border-radius: 6px;
    }}
    QComboBox QAbstractItemView::item:hover {{
        background: {c['BG_HOVER']};
    }}
    QSpinBox {{
        background: {c['BG_ITEM']}; color: {c['TEXT_PRIMARY']};
        border: 1px solid {c['BORDER']}; border-radius: 6px; padding: 4px 8px;
    }}
    QSpinBox:focus {{ border-color: {c['ACCENT']}; }}
    QListWidget {{ background: {c['BG_DARK']}; border: none; outline: none; }}
    QListWidget::item {{ border-radius: 6px; padding: 0px; margin: 0px; color: {c['TEXT_PRIMARY']}; }}
    QListWidget::item:hover    {{ background: {c['BG_HOVER']}; }}
    QListWidget::item:selected {{ background: {c['BG_ITEM_SEL']}; color: {c['TEXT_PRIMARY']}; }}
    QTreeWidget {{
        background: {c['BG_DARK']}; color: {c['TEXT_PRIMARY']};
        border: none; outline: none; alternate-background-color: {c['BG_PANEL']};
    }}
    QTreeWidget::item {{ padding: 4px 2px; border-radius: 4px; }}
    QTreeWidget::item:hover    {{ background: {c['BG_HOVER']}; }}
    QTreeWidget::item:selected {{ background: {c['BG_ITEM_SEL']}; color: {c['TEXT_PRIMARY']}; }}
    QTreeWidget::branch {{ background: {c['BG_DARK']}; }}
    QHeaderView::section {{
        background: {c['BG_PANEL']}; color: {c['TEXT_MUTED']};
        border: none; border-bottom: 1px solid {c['BORDER']};
        padding: 5px 8px; font-size: 11px; font-weight: 700; letter-spacing: 0.6px;
    }}
    QTableWidget {{
        background: {c['BG_DARK']}; color: {c['TEXT_PRIMARY']};
        border: none; outline: none; gridline-color: transparent;
        alternate-background-color: transparent;
    }}
    QTableWidget::item {{ padding: 3px 8px; border-bottom: 1px solid {c['BORDER']}; }}
    QTableWidget::item:hover {{ background: {c['BG_HOVER']}; }}
    QTableWidget::item:selected {{ background: {c['BG_ITEM_SEL']}; color: {c['TEXT_PRIMARY']}; }}
    QTextEdit {{
        background: {c['BG_PANEL']}; color: {c['TEXT_PRIMARY']}; border: none;
        font-family: 'Cascadia Code','SF Mono','Menlo','Consolas','Fira Code','DejaVu Sans Mono',monospace;
        font-size: 12px; padding: 8px;
    }}
    QSplitter::handle {{ background: {c['BORDER']}; width: 1px; height: 1px; }}
    QScrollBar:vertical {{ background: transparent; width: 8px; margin: 0; }}
    QScrollBar::handle:vertical {{ background: {c['BORDER']}; border-radius: 4px; min-height: 24px; }}
    QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {{ background: {c['TEXT_MUTED']}; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar:horizontal {{ background: transparent; height: 8px; }}
    QScrollBar::handle:horizontal {{ background: {c['BORDER']}; border-radius: 4px; min-width: 24px; }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
    QStatusBar {{
        background: {c['BG_PANEL']}; color: {c['TEXT_DIM']};
        border-top: 1px solid {c['BORDER']}; font-size: 13px; padding: 0 8px;
    }}
    QMenu {{
        background: {c['BG_PANEL']}; color: {c['TEXT_PRIMARY']};
        border: 1px solid {c['BORDER']}; border-radius: 8px; padding: 4px;
    }}
    QMenu::item {{ padding: 7px 20px 7px 12px; border-radius: 4px; }}
    QMenu::item:selected {{ background: {c['BG_ITEM_SEL']}; }}
    QMenu::separator {{ background: {c['BORDER']}; height: 1px; margin: 4px 8px; }}
    QProgressBar {{
        border: none; background: {c['BG_ITEM']}; border-radius: 3px;
        height: 4px; text-align: center; color: transparent;
    }}
    QProgressBar::chunk {{ background: {c['ACCENT']}; border-radius: 3px; }}
    QPushButton {{
        background: {c['BG_ITEM']}; color: {c['TEXT_PRIMARY']};
        border: 1px solid {c['BORDER']}; border-radius: 9px; padding: 7px 14px; font-size: 12px;
    }}
    QPushButton:hover   {{ background: {c['BG_HOVER']}; border-color: {c['ACCENT']}; }}
    QPushButton:pressed {{ background: {c['BG_ITEM_SEL']}; }}
    QPushButton:disabled {{ color: {c['TEXT_MUTED']}; border-color: {c['BORDER']}; background: transparent; }}
    QPushButton#primary {{ background: {c['ACCENT']}; border-color: {c['ACCENT']}; color: {on_acc}; font-weight: 600; }}
    QPushButton#primary:hover {{ background: {c['ACCENT2']}; border-color: {c['ACCENT2']}; }}
    QPushButton#secondary {{ background: {c['BG_ITEM']}; border-color: {c['BORDER']}; color: {c['TEXT_PRIMARY']}; }}
    QPushButton#ghost {{ background: transparent; border-color: transparent; color: {c['TEXT_DIM']}; }}
    QPushButton#ghost:hover {{ background: {c['BG_HOVER']}; color: {c['TEXT_PRIMARY']}; }}
    QPushButton#danger  {{ background: transparent; border-color: {c['DANGER']}; color: {c['DANGER']}; }}
    QPushButton#danger:hover  {{ background: {rgba(c['DANGER'], 0.14)}; }}
    QPushButton#success {{ background: transparent; border-color: {c['SUCCESS']}; color: {c['SUCCESS']}; }}
    QPushButton#success:hover {{ background: {rgba(c['SUCCESS'], 0.14)}; }}
    QPushButton#warning {{ background: transparent; border-color: {c['WARNING']}; color: {c['WARNING']}; }}
    QPushButton#warning:hover {{ background: {rgba(c['WARNING'], 0.14)}; }}
    QPushButton:checked {{ background: {c['ACCENT']}; border-color: {c['ACCENT']}; color: {on_acc}; }}
    QCheckBox {{ spacing: 6px; background: transparent; }}
    QCheckBox::indicator {{
        width: 14px; height: 14px; border-radius: 4px;
        border: 1px solid {c['TEXT_MUTED']}; background: {c['BG_ITEM']};
    }}
    QCheckBox::indicator:hover {{ border-color: {c['ACCENT']}; }}
    QCheckBox::indicator:checked {{ background: {c['ACCENT']}; border-color: {c['ACCENT']}; }}
    QToolTip {{
        background: {c['BG_PANEL']}; color: {c['TEXT_PRIMARY']};
        border: 1px solid {c['BORDER']}; padding: 4px 8px;
    }}
    QDialog {{ background: {c['BG_PANEL']}; }}
    QDialogButtonBox QPushButton {{ min-width: 80px; }}
    QGroupBox {{
        color: {c['TEXT_DIM']}; border: 1px solid {c['BORDER']}; border-radius: 8px;
        margin-top: 12px; padding-top: 8px; font-size: 11px; font-weight: 700; letter-spacing: 0.8px;
    }}
    QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 6px; color: {c['TEXT_MUTED']}; }}
    QLabel#breadcrumb {{ color: {c['TEXT_DIM']}; font-size: 12px; padding: 0 4px; }}
    QLabel#section_title {{
        color: {c['TEXT_MUTED']}; font-size: 10px; font-weight: 700;
        letter-spacing: 1px; padding: 12px 12px 4px 12px; text-transform: uppercase;
    }}
    QLabel#badge_running {{
        background: {rgba(c['SUCCESS'], 0.14)}; color: {c['SUCCESS']};
        border: 1px solid {rgba(c['SUCCESS'], 0.35)}; border-radius: 9px;
        padding: 1px 8px; font-size: 11px; font-weight: 600;
    }}
    QLabel#badge_pending {{
        background: {rgba(c['WARNING'], 0.14)}; color: {c['WARNING']};
        border: 1px solid {rgba(c['WARNING'], 0.35)}; border-radius: 9px;
        padding: 1px 8px; font-size: 11px; font-weight: 600;
    }}
    QLabel#badge_failed {{
        background: {rgba(c['DANGER'], 0.14)}; color: {c['DANGER']};
        border: 1px solid {rgba(c['DANGER'], 0.35)}; border-radius: 9px;
        padding: 1px 8px; font-size: 11px; font-weight: 600;
    }}
    QLabel#page_title {{ color: {c['TEXT_PRIMARY']}; font-size: 22px; font-weight: 700; }}
    QLabel#section_header {{ color: {c['TEXT_PRIMARY']}; font-size: 15px; font-weight: 700; }}
    QLabel#secondary_text {{ color: {c['TEXT_DIM']}; font-size: 11px; }}
    /* Aether Grid dashboard surfaces: a luminous cluster summary above
       quiet, consistent cards. Object names are shared by every theme. */
    QFrame#dash_overview {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
            stop:0 {c['BG_PANEL']}, stop:1 {rgba(c['ACCENT'], 0.12)});
        border: 1px solid {rgba(c['ACCENT'], 0.42)};
        border-radius: 14px;
    }}
    QFrame#dash_card {{
        background: {c['BG_PANEL']};
        border: 1px solid {c['BORDER']};
        border-radius: 12px;
    }}
    QFrame#process_metric_tile, QFrame#ftp_metric_tile,
    QFrame#k8s_summary_tile, QFrame#app_connection_tile {{
        background: {c['BG_ITEM']};
        border: 1px solid {c['BORDER']};
        border-radius: 10px;
    }}
    QWidget#dashboard_view_bar {{
        background: {c['BG_DARK']};
        border-bottom: 1px solid {c['BORDER']};
    }}
    QWidget#context_group {{
        background: {c['BG_ITEM']};
        border: 1px solid {c['BORDER']};
        border-radius: 10px;
    }}
    QFrame#dash_card:hover, QFrame#process_metric_tile:hover,
    QFrame#ftp_metric_tile:hover, QFrame#k8s_summary_tile:hover,
    QFrame#app_connection_tile:hover {{
        border-color: {rgba(c['ACCENT'], 0.62)};
    }}
    QScrollArea#recent_scroll {{
        background: transparent; border: none;
    }}
"""


def get_qss() -> str:
    return build_qss()


def apply_qss_to(widget):
    widget.setStyleSheet(get_qss())