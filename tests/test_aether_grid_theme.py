"""Regression tests for KubeDock's signature Aether Grid visual theme."""

from themes import THEMES, T, apply_theme_vars, build_qss


def test_aether_grid_is_a_complete_first_class_theme():
    required = {
        "BG_DARK", "BG_PANEL", "BG_SIDEBAR", "BG_ITEM", "BG_ITEM_SEL",
        "BG_HOVER", "ACCENT", "ACCENT2", "TEXT_PRIMARY", "TEXT_DIM",
        "TEXT_MUTED", "BORDER", "SUCCESS", "DANGER", "WARNING", "INFO",
    }
    assert "Aether Grid" in THEMES
    assert required <= set(THEMES["Aether Grid"])


def test_aether_grid_applies_its_actual_palette():
    previous = next((name for name, palette in THEMES.items() if palette == T), "App Default")
    try:
        apply_theme_vars("Aether Grid")
        assert T["BG_DARK"] == "#080D18"
        assert T["ACCENT"] == "#8B7CFF"
        assert T["ACCENT2"] == "#5DE4D0"
        qss = build_qss()
        assert "#080D18" in qss
        assert "#8B7CFF" in qss
    finally:
        apply_theme_vars(previous)


def test_legacy_obsidian_purple_preference_migrates_to_aether_grid():
    apply_theme_vars("Obsidian Purple")
    try:
        assert T == THEMES["Aether Grid"]
    finally:
        apply_theme_vars("App Default")
