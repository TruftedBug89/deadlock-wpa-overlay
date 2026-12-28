"""Configuration loading, validation, migration and atomic persistence."""

import json
import math
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from models import OverlayConfig
from local_account import normalize_account_id

_ACTIVE_PATH: Optional[Path] = None
_MAX_UINT32 = 2**32
_MAX_UINT64 = 2**64

# Legacy keys that older builds wrote and that still map onto today's fields.
_LEGACY_ALIASES = {
    "refresh_seconds": ("refresh_seconds", "auto_refresh_seconds"),
    "auto_refresh_seconds": ("auto_refresh_seconds", "refresh_seconds"),
    "hud_alpha": ("hud_alpha", "opacity"),
}


def get_config_search_paths() -> List[Path]:
    """Return config locations in priority order (portable first)."""
    paths: List[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).parent
    else:
        exe_dir = Path(__file__).resolve().parent
    paths.append(exe_dir / "overlay_config.json")

    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        paths.append(Path(local_app_data) / "DeadlockWPAOverlay" / "overlay_config.json")
    else:
        paths.append(Path.home() / "AppData" / "Local" / "DeadlockWPAOverlay" / "overlay_config.json")
    return paths


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _first(data: Dict[str, Any], field: str, default: Any) -> Any:
    """Read a field, honouring legacy aliases, without raising on bad input."""
    for key in _LEGACY_ALIASES.get(field, (field,)):
        if key in data and data[key] is not None:
            return data[key]
    return default


def _to_int(value: Any, default: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        try:
            parsed = float(value)
        except (TypeError, ValueError, OverflowError):
            return default
        if not math.isfinite(parsed):
            return default
        return int(parsed)


def _to_float(value: Any, default: float) -> float:
    if isinstance(value, bool):
        return default
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return parsed if math.isfinite(parsed) else default


def _to_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        token = value.strip().lower()
        if token in ("1", "true", "yes", "on"):
            return True
        if token in ("0", "false", "no", "off"):
            return False
        return default
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            return default
        return bool(value)
    return default


def _normalize_choice(value: Any, allowed: tuple, default: str) -> str:
    if not isinstance(value, str):
        return default
    normalized = value.strip().lower()
    return normalized if normalized in allowed else default


def _normalize_positive_id(value: Any, upper_bound: int = _MAX_UINT32) -> Optional[int]:
    """Parse a positive integer ID without turning booleans or floats into IDs."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 < value < upper_bound else None
    if isinstance(value, str):
        digits = value.strip()
        if not digits.isascii() or not digits.isdecimal() or len(digits) > 20:
            return None
        number = int(digits)
        return number if 0 < number < upper_bound else None
    return None


def _parse_enemy_hero_ids(raw_enemies: Any) -> List[int]:
    """Extract valid positive hero IDs from a sequence, ignoring malformed input."""
    if not isinstance(raw_enemies, (list, tuple)):
        return []
    ids: List[int] = []
    for raw in raw_enemies:
        hero_id = _normalize_positive_id(raw)
        if hero_id is not None:
            ids.append(hero_id)
    return ids


def _validated_region(region: Any) -> Optional[dict]:
    if not isinstance(region, dict):
        return None
    try:
        json.dumps(region, allow_nan=False)
    except (TypeError, ValueError):
        return None
    return region


def _from_dict(data: Dict[str, Any]) -> OverlayConfig:
    """Build a validated config from a raw JSON dictionary."""
    region = _validated_region(data.get("wpa_region"))

    layout = _normalize_choice(_first(data, "layout", "horizontal"), ("horizontal", "vertical"), "horizontal")
    corner = _normalize_choice(
        data.get("corner", "top_right"),
        ("top_right", "top_left", "bottom_right", "bottom_left"),
        "top_right",
    )
    icons_only = _to_bool(data.get("icons_only"), False)
    source = _normalize_choice(data.get("source"), ("auto", "statlocker", "advisor"), "auto")
    hero_id = _normalize_positive_id(data.get("hero_id"))
    enemy_hero_ids = _parse_enemy_hero_ids(data.get("enemy_hero_ids"))

    # Older configs encoded "dragged somewhere" purely as x != 0; keep that
    # meaning so an existing position survives the upgrade.
    x_value = _to_int(_first(data, "x", 0), 0)
    refresh = _to_float(_first(data, "refresh_seconds", 20.0), 20.0)
    cfg = OverlayConfig(
        x=x_value,
        y=_to_int(_first(data, "y", 120), 120),
        corner=corner,
        positioned=_to_bool(data.get("positioned"), x_value != 0),
        opacity=_clamp(_to_float(data.get("opacity"), 0.80), 0.30, 1.0),
        clickthrough=_to_bool(data.get("clickthrough"), True),
        hover_controls=_to_bool(data.get("hover_controls"), True),
        only_in_game=_to_bool(data.get("only_in_game"), False),
        only_when_focused=_to_bool(data.get("only_when_focused"), False),
        layout=layout,
        view_mode=_normalize_choice(data.get("view_mode"), ("minimal", "full"), "minimal"),
        refresh_seconds=_clamp(refresh, 5.0, 300.0),
        queue_seconds=_clamp(_to_float(data.get("queue_seconds"), 150.0), 60.0, 600.0),
        auto_refresh_seconds=_clamp(refresh, 5.0, 300.0),
        max_items=int(_clamp(_to_int(_first(data, "max_items", 5), 5), 1, 5)),
        font_size=int(_clamp(_to_int(data.get("font_size"), 8), 6, 14)),
        icon_size=int(_clamp(_to_int(data.get("icon_size"), 32), 20, 64)),
        hud_alpha=_clamp(_to_float(_first(data, "hud_alpha", 0.80), 0.80), 0.30, 1.0),
        hud_scale=_clamp(_to_float(data.get("hud_scale"), 1.0), 0.75, 2.0),
        tray_promote=_to_bool(data.get("tray_promote"), False),
        tray_notify=_to_bool(data.get("tray_notify"), False),
        allow_db_fallback=_to_bool(data.get("allow_db_fallback"), False),
        show_timer=_to_bool(data.get("show_timer"), False),
        standby_badge=_to_bool(data.get("standby_badge"), False),
        source=source,
        hero_id=hero_id,
        read_match_id=_to_bool(data.get("read_match_id"), True),
        account_id=normalize_account_id(data.get("account_id")),
        match_id=_normalize_positive_id(data.get("match_id"), _MAX_UINT64),
        enemy_hero_ids=enemy_hero_ids,
        icons_only=icons_only,
        show_counters=_to_bool(data.get("show_counters"), True),
        max_counters=int(_clamp(_to_int(data.get("max_counters"), 3), 1, 5)),
        wpa_region=region,
    )
    cfg.opacity = cfg.hud_alpha
    return cfg


def load_config(path: Optional[Path] = None) -> OverlayConfig:
    """Load the first readable config, falling back to defaults."""
    global _ACTIVE_PATH
    explicit_path = Path(path) if path is not None else None
    search_paths = [explicit_path] if explicit_path is not None else get_config_search_paths()

    for candidate in search_paths:
        if not candidate or not candidate.exists():
            continue
        try:
            with open(candidate, "r", encoding="utf-8-sig") as handle:
                raw = json.load(handle)
            if not isinstance(raw, dict):
                raise ValueError("config root is not an object")
            _ACTIVE_PATH = candidate
            return _from_dict(raw)
        except Exception as err:  # pragma: no cover - depends on host state
            print(f"[Config] Ignoring unreadable config ({type(err).__name__})")

    _ACTIVE_PATH = explicit_path
    return OverlayConfig()


def _to_dict(config: OverlayConfig) -> Dict[str, Any]:
    refresh = _clamp(_to_float(config.refresh_seconds, 20.0), 5.0, 300.0)
    queue = _clamp(_to_float(config.queue_seconds, 150.0), 60.0, 600.0)
    opacity = _clamp(_to_float(config.opacity, 0.80), 0.30, 1.0)
    hud_alpha = _clamp(_to_float(config.hud_alpha, 0.80), 0.30, 1.0)
    hud_scale = _clamp(_to_float(config.hud_scale, 1.0), 0.75, 2.0)
    return {
        "x": _to_int(config.x, 0),
        "y": _to_int(config.y, 120),
        "corner": _normalize_choice(
            config.corner,
            ("top_right", "top_left", "bottom_right", "bottom_left"),
            "top_right",
        ),
        "positioned": bool(config.positioned),
        "opacity": round(opacity, 3),
        "clickthrough": bool(config.clickthrough),
        "hover_controls": bool(config.hover_controls),
        "only_in_game": bool(config.only_in_game),
        "only_when_focused": bool(config.only_when_focused),
        "layout": _normalize_choice(config.layout, ("horizontal", "vertical"), "horizontal"),
        "view_mode": _normalize_choice(config.view_mode, ("minimal", "full"), "minimal"),
        "refresh_seconds": round(refresh, 2),
        "queue_seconds": round(queue, 2),
        "auto_refresh_seconds": round(refresh, 2),
        "max_items": int(_clamp(_to_int(config.max_items, 5), 1, 5)),
        "font_size": int(_clamp(_to_int(config.font_size, 8), 6, 14)),
        "icon_size": int(_clamp(_to_int(config.icon_size, 32), 20, 64)),
        "hud_alpha": round(hud_alpha, 3),
        "hud_scale": round(hud_scale, 3),
        "tray_promote": bool(config.tray_promote),
        "tray_notify": bool(config.tray_notify),
        "allow_db_fallback": bool(config.allow_db_fallback),
        "show_timer": bool(config.show_timer),
        "standby_badge": bool(config.standby_badge),
        "source": _normalize_choice(config.source, ("auto", "statlocker", "advisor"), "auto"),
        "hero_id": _normalize_positive_id(config.hero_id),
        "read_match_id": bool(config.read_match_id),
        "account_id": normalize_account_id(config.account_id),
        "match_id": _normalize_positive_id(config.match_id, _MAX_UINT64),
        "enemy_hero_ids": _parse_enemy_hero_ids(config.enemy_hero_ids),
        "icons_only": bool(config.icons_only),
        "show_counters": bool(config.show_counters),
        "max_counters": int(_clamp(_to_int(config.max_counters, 3), 1, 5)),
        "wpa_region": _validated_region(config.wpa_region),
    }


def config_path() -> Optional[Path]:
    """Path of the config file currently in use (if any)."""
    return _ACTIVE_PATH


def save_config(config: OverlayConfig, path: Optional[Path] = None) -> Optional[Path]:
    """Atomically persist config, preferring the file that was loaded."""
    global _ACTIVE_PATH
    config.refresh_seconds = _clamp(_to_float(config.refresh_seconds, 20.0), 5.0, 300.0)
    config.auto_refresh_seconds = config.refresh_seconds
    config.queue_seconds = _clamp(_to_float(getattr(config, "queue_seconds", 150.0), 150.0), 60.0, 600.0)
    config.hud_alpha = _clamp(_to_float(config.hud_alpha, 0.80), 0.30, 1.0)
    config.opacity = config.hud_alpha
    raw_scale = getattr(config, "hud_scale", 1.0)
    config.hud_scale = _clamp(_to_float(1.0 if raw_scale is None else raw_scale, 1.0), 0.75, 2.0)
    config.hero_id = _normalize_positive_id(getattr(config, "hero_id", None))
    config.account_id = normalize_account_id(getattr(config, "account_id", None))
    config.match_id = _normalize_positive_id(getattr(config, "match_id", None), _MAX_UINT64)
    config.enemy_hero_ids = _parse_enemy_hero_ids(getattr(config, "enemy_hero_ids", None))

    if path is not None:
        targets = [Path(path)]
    elif _ACTIVE_PATH is not None:
        targets = [_ACTIVE_PATH]
    else:
        targets = get_config_search_paths()

    payload = json.dumps(_to_dict(config), indent=2, allow_nan=False)
    for target in targets:
        tmp = None
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=target.parent, suffix=".tmp", delete=False
            ) as handle:
                tmp = Path(handle.name)
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, target)
            _ACTIVE_PATH = target
            return target
        except OSError:
            try:
                if tmp is not None:
                    tmp.unlink(missing_ok=True)
            except OSError:
                pass
            continue
    return None
