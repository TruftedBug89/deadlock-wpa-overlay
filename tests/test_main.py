"""Startup CLI and single-instance checks for main.py."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import main as app_main


def _run_startup(tmp_path, argv):
    cfg_path = tmp_path / "overlay_config.json"
    captured = {}

    class _FakeOverlay:
        def __init__(self, config, data_source, enable_tray=True, enable_dpi=True):
            captured["config"] = config
            captured["data_source"] = data_source
            captured["enable_tray"] = enable_tray
            captured["enable_dpi"] = enable_dpi

        def start(self):
            captured["started"] = True

    with patch("app_logging.setup_logging"), patch("config._ACTIVE_PATH", None), \
            patch.object(app_main, "_acquire_single_instance", return_value=1), \
            patch("win32_overlay.attach_to_default_desktop"), \
            patch("win32_overlay.get_monitor_bounds", return_value=(0, 0, 1920, 1080)), \
            patch("ui.main_window.OverlayWindow", _FakeOverlay), \
            patch("advisor_source.AdvisorDataSource", lambda **kw: SimpleNamespace(**kw, is_advisor=True)):
        rc = app_main.main(["--config", str(cfg_path), "--no-tray", *argv])

    return rc, captured


def test_corner_flag_sets_corner_and_resets_positioned(tmp_path):
    rc, first = _run_startup(tmp_path, ["--corner", "bottom_left"])
    assert rc == 0
    assert first["started"] is True
    cfg = first["config"]
    assert cfg.corner == "bottom_left"
    assert cfg.positioned is False
    assert cfg.x == 0
    assert cfg.y == 120

    rc2, second = _run_startup(tmp_path, ["--corner", "top_left"])
    assert rc2 == 0
    assert second["config"].corner == "top_left"
    assert second["config"].y == 120


def test_corner_with_explicit_y_keeps_y(tmp_path):
    rc, captured = _run_startup(tmp_path, ["--corner", "bottom_right", "--y", "420"])
    assert rc == 0
    cfg = captured["config"]
    assert cfg.corner == "bottom_right"
    assert cfg.positioned is False
    assert cfg.x == 0
    assert cfg.y == 420


def test_duplicate_instance_closes_handle_and_exits_zero():
    fake_kernel32 = MagicMock()
    fake_kernel32.CreateMutexW.return_value = 999
    with patch("main.ctypes.WinDLL", return_value=fake_kernel32), \
            patch("main.ctypes.get_last_error", return_value=183):
        assert app_main._acquire_single_instance() is None
    fake_kernel32.CloseHandle.assert_called_once_with(999)
