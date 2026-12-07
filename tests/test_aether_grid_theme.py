"""Regression tests for KubeDock's signature Aether Grid visual theme."""

import themes


def test_aether_grid_is_a_complete_first_class_theme():
    required = {
        "BG_DARK", "BG_PANEL", "BG_SIDEBAR", "BG_ITEM", "BG_ITEM_SEL",
        "BG_HOVER", "ACCENT", "ACCENT2", "TEXT_PRIMARY", "TEXT_DIM",
        "TEXT_MUTED", "BORDER", "SUCCESS", "DANGER", "WARNING", "INFO",
    }
    assert "Aether Grid" in themes.THEMES
    assert required <= set(themes.THEMES["Aether Grid"])


def test_aether_grid_applies_its_actual_palette():
    previous = themes.CURRENT_THEME
    try:
        themes.apply_theme_vars("Aether Grid")
        assert themes.T["BG_DARK"] == "#080D18"
        assert themes.T["ACCENT"] == "#8B7CFF"
        assert themes.T["ACCENT2"] == "#5DE4D0"
        qss = themes.build_qss()
        assert "#080D18" in qss
        assert "#8B7CFF" in qss
        assert "QFrame#dash_overview" in qss
    finally:
        themes.apply_theme_vars(previous)


def test_legacy_obsidian_purple_preference_migrates_to_aether_grid():
    previous = themes.CURRENT_THEME
    try:
        themes.apply_theme_vars("Obsidian Purple")
        assert themes.T == themes.THEMES["Aether Grid"]
    finally:
        themes.apply_theme_vars(previous)
