"""Unit test for visual WPA detector."""

import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
from PIL import Image
from wpa_detector import _ensure_template_loaded, is_wpa_items_visible_in_statlocker


class TestWpaDetector(unittest.TestCase):
    """Test template loading and visual detection."""

    def test_template_loaded(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "synthetic.png"
            Image.new("RGB", (40, 20), "white").save(path)
            with patch("wpa_detector._TMPL_ARR", None), patch(
                "wpa_detector._find_template_file", return_value=path
            ):
                self.assertTrue(_ensure_template_loaded())

    def test_detection_runs(self):
        # Should execute cleanly without throwing exceptions
        with patch("wpa_detector.capture_statlocker_frame", return_value=None):
            res = is_wpa_items_visible_in_statlocker()
        self.assertIsInstance(res, bool)

    def test_companion_priority_ignores_ipc_siw_windows(self):
        from wpa_detector import _companion_priority
        # Electron / Tauri single-instance windows must be ignored (prio 2)
        prio = _companion_priority("com.statlocker.companion-siw", "statlocker-companion.exe")
        self.assertEqual(prio, 2)

    def test_companion_priority_accepts_main_companion_window(self):
        from wpa_detector import _companion_priority
        prio = _companion_priority("Statlocker Companion", "statlocker-companion.exe")
        self.assertEqual(prio, 0)
        prio_short = _companion_priority("Statlocker", "statlocker.exe")
        self.assertEqual(prio_short, 0)

    def test_companion_priority_browser_rules(self):
        from wpa_detector import _companion_priority
        # Normal website tab in Chrome is ignored (thumbnails only)
        self.assertEqual(_companion_priority("statlocker.gg - Builds", "chrome.exe"), 2)
        # Explicit Companion title in browser is priority 1
        self.assertEqual(_companion_priority("Statlocker Companion - Live", "chrome.exe"), 1)

    def test_scaled_local_header_recheck_uses_scaled_bounds(self):
        import numpy as np
        import wpa_detector

        rng = np.random.default_rng(13)
        tmpl = rng.integers(10, 240, size=(27, 104), dtype=np.uint8).astype(np.float32)
        scaled = np.asarray(
            Image.fromarray(tmpl.astype(np.uint8), mode="L").resize((166, 43), Image.Resampling.BILINEAR),
            dtype=np.float32,
        )
        frame_rgb = np.full((300, 400, 3), 20, dtype=np.uint8)
        frame_rgb[80:123, 100:266] = scaled[..., None].astype(np.uint8)
        cf = wpa_detector.CapturedFrame(hwnd=1, rgb=frame_rgb, rect=(0, 0, 400, 300))

        with patch.object(wpa_detector, "_ensure_template_loaded", return_value=True), \
             patch.object(wpa_detector, "_TMPL_ARR", tmpl), \
             patch.object(wpa_detector, "_LAST_FOUND_POS", (102, 81)), \
             patch.object(wpa_detector, "_LAST_SCALE", 1.6), \
             patch.object(wpa_detector, "_ordered_scales", side_effect=AssertionError("full scan should not run")):
            hit = wpa_detector.locate_wpa_header(cf)
        self.assertIsNotNone(hit)
        self.assertAlmostEqual(hit.scale, 1.6)
        self.assertLessEqual(abs(hit.x - 100), 2)
        self.assertLessEqual(abs(hit.y - 80), 2)

    def test_browser_cache_yields_to_companion_window(self):
        import wpa_detector

        browser_hwnd = 101
        companion_hwnd = 202

        def fake_enum(cb, _lparam):
            cb(browser_hwnd, 0)
            cb(companion_hwnd, 0)
            return True

        fake_user32 = unittest.mock.MagicMock()
        fake_user32.IsWindow.return_value = True
        fake_user32.IsWindowVisible.return_value = True
        fake_user32.IsIconic.return_value = False
        fake_user32.EnumWindows.side_effect = fake_enum

        titles = {browser_hwnd: "Statlocker Companion - Live", companion_hwnd: "Statlocker Companion"}
        paths = {browser_hwnd: "C:/Program Files/Google/Chrome/chrome.exe", companion_hwnd: "C:/Apps/statlocker-companion.exe"}

        with patch.object(wpa_detector, "user32", fake_user32), \
             patch.object(wpa_detector, "_LAST_HWND", browser_hwnd), \
             patch.object(wpa_detector, "_get_window_rect", return_value=(0, 0, 1280, 720)), \
             patch.object(wpa_detector, "_window_title", side_effect=lambda h: titles[h]), \
             patch.object(wpa_detector, "_window_process_path", side_effect=lambda h: paths[h]):
            self.assertEqual(wpa_detector._find_statlocker_hwnd(), companion_hwnd)


if __name__ == "__main__":
    unittest.main()
