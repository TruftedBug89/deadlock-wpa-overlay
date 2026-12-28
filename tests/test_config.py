"""Config loading, validation and persistence tests."""

import json
import math

import pytest

import config
from config import _from_dict, _to_dict, config_path, load_config, save_config
from models import OverlayConfig


@pytest.fixture(autouse=True)
def _reset_active_config_path(monkeypatch):
    monkeypatch.setattr(config, "_ACTIVE_PATH", None)


def test_missing_file_returns_defaults(tmp_path):
    cfg = load_config(tmp_path / "nope.json")
    assert cfg.layout == "horizontal"
    assert cfg.refresh_seconds == 20.0
    assert cfg.show_timer is False
    assert cfg.allow_db_fallback is False
    assert cfg.read_match_id is True
    assert _from_dict({}).read_match_id is True
    assert _from_dict({"read_match_id": False}).read_match_id is False


def test_invalid_values_are_clamped_or_defaulted():
    cfg = _from_dict(
        {
            "layout": "diagonal",
            "opacity": 9.0,
            "hud_alpha": 0.1,
            "refresh_seconds": 0.1,
            "max_items": 99,
            "font_size": 99,
            "icon_size": 0,
            "wpa_region": "not-a-dict",
        }
    )
    assert cfg.layout == "horizontal"
    assert cfg.opacity == cfg.hud_alpha == 0.30
    assert cfg.refresh_seconds == 5.0
    assert cfg.max_items == 5
    assert cfg.font_size == 14
    assert cfg.icon_size == 20
    assert cfg.wpa_region is None


def test_legacy_auto_refresh_alias_is_honoured():
    cfg = _from_dict({"auto_refresh_seconds": 45})
    assert cfg.refresh_seconds == 45.0


def test_corner_is_normalised_to_a_known_value():
    assert _from_dict({"corner": "Bottom_Left"}).corner == "bottom_left"
    assert _from_dict({"corner": "center"}).corner == "top_right"
    assert _from_dict({}).corner == "top_right"


def test_icons_only_survives_a_save_load_round_trip(tmp_path):
    target = tmp_path / "overlay_config.json"
    original = OverlayConfig(icons_only=True)
    assert save_config(original, target) == target
    assert load_config(target).icons_only is True
    assert load_config(tmp_path / "missing.json").icons_only is False


def test_standby_badge_survives_a_save_load_round_trip(tmp_path):
    target = tmp_path / "overlay_config.json"
    original = OverlayConfig(standby_badge=True, corner="bottom_left")
    assert save_config(original, target) == target
    reloaded = load_config(target)
    assert reloaded.standby_badge is True
    assert reloaded.corner == "bottom_left"


def test_positioned_survives_a_save_load_round_trip(tmp_path):
    target = tmp_path / "overlay_config.json"
    original = OverlayConfig(x=0, y=640, positioned=True)
    assert save_config(original, target) == target
    reloaded = load_config(target)
    assert reloaded.positioned is True
    assert (reloaded.x, reloaded.y) == (0, 640)


def test_legacy_config_with_free_x_counts_as_dragged():
    assert _from_dict({"x": 700, "y": 260}).positioned is True
    assert _from_dict({"x": 0, "y": 120}).positioned is False
    assert _from_dict({"x": 0, "positioned": True}).positioned is True


def test_round_trip_writes_valid_json(tmp_path):
    target = tmp_path / "overlay_config.json"
    original = OverlayConfig(
        layout="vertical",
        refresh_seconds=30.0,
        max_items=3,
        show_timer=True,
        wpa_region={"x": 10, "y": 20, "w": 300, "h": 200},
    )
    saved = save_config(original, target)
    assert saved == target
    assert target.exists()

    raw = json.loads(target.read_text(encoding="utf-8"))
    assert raw["layout"] == "vertical"
    assert raw["refresh_seconds"] == 30.0
    assert raw["auto_refresh_seconds"] == 30.0
    assert raw["show_timer"] is True

    reloaded = load_config(target)
    assert reloaded.layout == "vertical"
    assert reloaded.max_items == 3
    assert reloaded.show_timer is True
    assert reloaded.wpa_region == {"x": 10, "y": 20, "w": 300, "h": 200}


@pytest.mark.parametrize("bad_enemies", [15, True, False, 3.14, "15", "1, 2, 3", "abc", {"1": 2}, None])
def test_malformed_enemy_hero_ids_never_discard_config_or_split_strings(tmp_path, bad_enemies):
    target = tmp_path / "overlay_config.json"
    target.write_text(
        json.dumps(
            {
                "layout": "vertical",
                "account_id": 1001,
                "hero_id": 17,
                "enemy_hero_ids": bad_enemies,
            }
        ),
        encoding="utf-8",
    )
    loaded = load_config(target)
    assert loaded.layout == "vertical"
    assert loaded.account_id == 1001
    assert loaded.hero_id == 17
    assert loaded.enemy_hero_ids == []


def test_enemy_hero_ids_filters_bad_elements_and_preserves_valid_round_trip(tmp_path):
    target = tmp_path / "overlay_config.json"
    target.write_text(
        json.dumps(
            {
                "enemy_hero_ids": [2, "bad", -1, 0, True, False, 1.5, "3.5", None, {}, "17", 4],
            }
        ),
        encoding="utf-8",
    )
    loaded = load_config(target)
    assert loaded.enemy_hero_ids == [2, 17, 4]
    assert save_config(loaded) == target
    assert load_config(target).enemy_hero_ids == [2, 17, 4]


@pytest.mark.parametrize(
    "bad_match_id",
    [None, 0, -1, "-5", True, False, 1.5, "12.5", "1e5", "abc", "²", "", "  ", 2**64, [], {}],
)
def test_invalid_match_id_recovers_to_none_for_auto_discovery(bad_match_id):
    cfg = _from_dict({"match_id": bad_match_id, "hero_id": bad_match_id})
    assert cfg.match_id is None
    assert cfg.hero_id is None


def test_valid_match_id_and_hero_id_round_trip(tmp_path):
    target = tmp_path / "overlay_config.json"
    target.write_text(
        json.dumps({"match_id": " 136997713 ", "hero_id": "17"}),
        encoding="utf-8",
    )
    loaded = load_config(target)
    assert loaded.match_id == 136997713
    assert loaded.hero_id == 17

    max_valid = 2**64 - 1
    assert _from_dict({"match_id": max_valid}).match_id == max_valid

    loaded.match_id = -9
    loaded.hero_id = 0
    assert save_config(loaded) == target
    reloaded = load_config(target)
    assert reloaded.match_id is None
    assert reloaded.hero_id is None


def test_explicit_missing_config_path_keeps_destination_on_later_saves(monkeypatch, tmp_path):
    fallback = tmp_path / "fallback" / "overlay_config.json"
    monkeypatch.setattr(config, "get_config_search_paths", lambda: [fallback])

    explicit = tmp_path / "custom" / "my_overlay.json"
    cfg = load_config(explicit)
    assert cfg == OverlayConfig()
    assert config_path() == explicit
    assert not fallback.exists()

    cfg.layout = "vertical"
    saved = save_config(cfg)
    assert saved == explicit
    assert explicit.exists()
    assert not fallback.exists()
    assert load_config(explicit).layout == "vertical"


@pytest.mark.parametrize("raw_content", ["{corrupt json", "[1, 2, 3]"])
def test_explicit_unreadable_config_path_keeps_destination_on_later_saves(
    monkeypatch, tmp_path, raw_content
):
    fallback = tmp_path / "fallback" / "overlay_config.json"
    monkeypatch.setattr(config, "get_config_search_paths", lambda: [fallback])

    explicit = tmp_path / "custom" / "broken.json"
    explicit.parent.mkdir(parents=True, exist_ok=True)
    explicit.write_text(raw_content, encoding="utf-8")

    cfg = load_config(explicit)
    assert cfg == OverlayConfig()
    assert config_path() == explicit

    cfg.show_timer = True
    assert save_config(cfg) == explicit
    assert not fallback.exists()
    assert load_config(explicit).show_timer is True


def test_default_search_resets_active_path_when_no_file_exists(monkeypatch, tmp_path):
    explicit = tmp_path / "explicit.json"
    fallback = tmp_path / "default" / "overlay_config.json"
    monkeypatch.setattr(config, "get_config_search_paths", lambda: [fallback])

    load_config(explicit)
    assert config_path() == explicit

    load_config(None)
    assert config_path() is None
    assert save_config(OverlayConfig(max_items=2)) == fallback
    assert load_config(None).max_items == 2


def test_non_finite_booleans_and_utf8_bom_recover_cleanly(tmp_path):
    cfg = _from_dict(
        {
            "x": True,
            "y": False,
            "max_items": True,
            "refresh_seconds": "nan",
            "queue_seconds": "inf",
            "hud_alpha": "-inf",
            "hud_scale": True,
            "clickthrough": "maybe",
            "icons_only": "YES",
            "show_counters": "off",
        }
    )
    assert cfg.x == 0
    assert cfg.y == 120
    assert cfg.positioned is False
    assert cfg.max_items == 5
    assert cfg.refresh_seconds == 20.0
    assert cfg.queue_seconds == 150.0
    assert cfg.hud_alpha == cfg.opacity == 0.80
    assert cfg.hud_scale == 1.0
    assert cfg.clickthrough is True
    assert cfg.icons_only is True
    assert cfg.show_counters is False

    cfg.hud_scale = float("nan")
    cfg.hud_alpha = float("inf")
    dumped = _to_dict(cfg)
    assert math.isfinite(dumped["hud_scale"]) and dumped["hud_scale"] == 1.0
    assert math.isfinite(dumped["hud_alpha"]) and dumped["hud_alpha"] == 0.80

    bom_path = tmp_path / "bom_config.json"
    bom_path.write_bytes(b"\xef\xbb\xbf" + json.dumps({"layout": "vertical", "hero_id": 25}).encode("utf-8"))
    bom_cfg = load_config(bom_path)
    assert bom_cfg.layout == "vertical"
    assert bom_cfg.hero_id == 25


def test_invalid_capture_region_does_not_block_startup_save(tmp_path):
    target = tmp_path / "settings.json"
    target.write_text('{"layout":"vertical","wpa_region":{"x":1e999}}', encoding="utf-8")
    cfg = load_config(target)
    assert cfg.wpa_region is None
    assert save_config(cfg) == target
    assert load_config(target).layout == "vertical"


def test_failed_replace_preserves_previous_settings_and_unrelated_files(tmp_path, monkeypatch):
    target = tmp_path / "settings.json"
    target.write_text("{}", encoding="utf-8")
    existing = tmp_path / "settings.json.tmp"
    existing.write_text("untouched", encoding="utf-8")

    def fail_replace(*args):
        raise PermissionError

    monkeypatch.setattr(config.os, "replace", fail_replace)
    assert save_config(OverlayConfig(), target) is None
    assert target.read_text() == "{}"
    assert existing.read_text() == "untouched"
    assert set(tmp_path.iterdir()) == {target, existing}
