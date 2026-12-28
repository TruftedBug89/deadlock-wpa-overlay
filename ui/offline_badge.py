"""Compact vector offline indicator shared by all HUD views."""

import tkinter as tk

from ui import theme

OFFLINE_COLOR = theme.SAVING
SLASH_COLOR = "#ef4444"


class OfflineBadge(tk.Frame):
    """Crisp slashed-signal icon, optionally paired with an OFFLINE label."""

    def __init__(self, parent: tk.Widget, scale: float = 1.0, show_text: bool = True,
                 bg: str = theme.RAISED, **kwargs):
        self._scale = max(0.75, min(3.0, float(scale or 1.0)))
        super().__init__(
            parent, bg=bg, bd=0, highlightthickness=1,
            highlightbackground=OFFLINE_COLOR, **kwargs,
        )
        icon_size = max(10, int(round(12 * self._scale)))
        pad_x = max(1, int(round((4 if show_text else 1) * self._scale)))
        pad_y = max(0, int(round(1 * self._scale)))
        canvas = tk.Canvas(
            self, width=icon_size, height=icon_size, bg=bg,
            bd=0, highlightthickness=0,
        )
        canvas.pack(side="left", padx=(pad_x, max(1, pad_x // 2) if show_text else pad_x), pady=pad_y)
        self._draw_icon(canvas, icon_size)
        if show_text:
            font_px = max(7, int(round(8 * self._scale)))
            tk.Label(
                self, text="OFFLINE", bg=bg, fg=OFFLINE_COLOR,
                font=(theme.FONT, -font_px, "bold"), bd=0, padx=0, pady=0,
            ).pack(side="left", padx=(0, pad_x), pady=pad_y)

    @staticmethod
    def _draw_icon(canvas: tk.Canvas, size: int) -> None:
        s = size / 12.0
        stroke = max(1, round(1.3 * s))
        canvas.create_arc(
            1 * s, 2 * s, 11 * s, 12 * s, start=35, extent=110,
            style="arc", outline=OFFLINE_COLOR, width=stroke,
        )
        canvas.create_arc(
            3.2 * s, 4.6 * s, 8.8 * s, 10.2 * s, start=35, extent=110,
            style="arc", outline=OFFLINE_COLOR, width=stroke,
        )
        dot_r = max(1.0, 1.1 * s)
        cx, cy = 6 * s, 9.2 * s
        canvas.create_oval(cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r,
                           fill=OFFLINE_COLOR, outline="")
        canvas.create_line(1.5 * s, 1.5 * s, 10.5 * s, 10.5 * s,
                           fill=SLASH_COLOR, width=stroke)
