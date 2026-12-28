"""Resize the HUD from either revealed edge; persist only on release."""

from config import save_config
from ui.positioning import is_docked


class WindowResizeHandler:
    def __init__(self, overlay):
        self.overlay = overlay
        self.active = False

    def start(self, event, side):
        self.active = True
        self.side = side
        self.start_x = event.x_root
        self.start_width = max(1, self.overlay.root.winfo_width())
        self.start_scale = self.overlay.config.hud_scale
        self.origin = (self.overlay.root.winfo_x(), self.overlay.root.winfo_y())
        self.right_edge = self.origin[0] + self.start_width
        self.was_docked = is_docked(self.overlay.config)
        self.start_corner = str(getattr(self.overlay.config, "corner", "top_right")).lower()
        try:
            self.overlay.root.grab_set()
        except Exception:
            self.active = False
        return "break"

    def motion(self, event):
        if not self.active:
            return "break"
        delta = (event.x_root - self.start_x) * (-1 if self.side == "left" else 1)
        value = max(.75, min(2., self.start_scale * (self.start_width + delta) / self.start_width))
        current = self.overlay.config.hud_scale
        if value == current or (abs(value - current) < .015 and value not in (.75, 2.)):
            return "break"
        keep_docked = self.was_docked and (
            (self.side == "left" and self.start_corner.endswith("right"))
            or (self.side == "right" and self.start_corner.endswith("left"))
        )
        if keep_docked:
            self.overlay.config.positioned = False
            self.overlay.config.x = 0
            self.overlay.set_scale(value, persist=False, feedback=False)
            return "break"
        self.overlay.config.positioned = True
        self.overlay.config.y = self.origin[1]
        if self.side == "left":
            self.overlay.set_scale(value, persist=False, feedback=False)
            self.overlay.config.x = self.right_edge - self.overlay._metrics.width
            self.overlay._position_window(self.overlay._metrics)
        else:
            self.overlay.config.x = self.origin[0]
            self.overlay.set_scale(value, persist=False, feedback=False)
        return "break"

    def stop(self, event=None):
        if self.active:
            self.active = False
            try:
                self.overlay.root.grab_release()
            except Exception:
                pass
            save_config(self.overlay.config)
        return "break"
