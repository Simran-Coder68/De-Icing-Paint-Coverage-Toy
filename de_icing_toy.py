"""
De-Icing Paint Coverage Toy
============================
A standalone Tkinter application that lets you interactively paint de-icing
fluid over a cartoon aircraft wing and track coverage in real time.

Architecture
------------
  WingCanvas    – wing graphic + grid cell painting logic
  CoverageMeter – progress bar & percentage readout
  ControlPanel  – Reset / Fill All / Export buttons
  App           – root window, wires everything together
"""

import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from datetime import datetime
import math

# ---------------------------------------------------------------------------
# Colour palette
# ---------------------------------------------------------------------------
BG_COLOR          = "#1a1f2e"   # dark navy background
WING_BASE_COLOR   = "#c0c8d8"   # unpainted aluminium
WING_OUTLINE      = "#7a8899"   # cell border
WING_HIGHLIGHT    = "#e8eef5"   # wing leading-edge highlight
PAINT_COLOR       = "#00c8a0"   # de-icing fluid green-teal
PAINT_COLORS      = [           # gradient shades for layered look
    "#00c8a0", "#00b08c", "#009878", "#008064",
]
COVERED_BORDER    = "#007a5e"
METER_BG          = "#2b3248"
METER_FG          = "#00c8a0"
METER_WARN        = "#f0a500"
METER_DANGER      = "#e03030"
TEXT_COLOR        = "#e8eef5"
GRID_COLS         = 14
GRID_ROWS         = 6

# ---------------------------------------------------------------------------
# WingCanvas
# ---------------------------------------------------------------------------
class WingCanvas(tk.Canvas):
    """
    Draws a stylised cartoon swept aircraft wing and overlays a grid of
    paintable cells.  The wing outline is defined by a set of normalised
    (0-1) control points that are scaled to the actual canvas size at
    draw time, so the widget resizes cleanly.
    """

    # Normalised wing outline vertices (x, y) – upper surface then lower
    # Origin: leading edge root at (0.05, 0.50)
    WING_POLY_NORM = [
        # leading-edge sweep to tip
        (0.05, 0.50), (0.30, 0.12), (0.78, 0.08), (0.95, 0.10),
        # tip
        (0.97, 0.18),
        # trailing-edge back to root
        (0.92, 0.55), (0.70, 0.68), (0.42, 0.78), (0.10, 0.82),
        (0.05, 0.78),
    ]

    def __init__(self, parent, on_coverage_change, **kwargs):
        super().__init__(parent, bg=BG_COLOR, highlightthickness=0, **kwargs)
        self._on_coverage_change = on_coverage_change
        self._cells: dict[tuple, dict] = {}   # (col, row) -> cell info
        self._brush_size = 2                  # cells radius
        self._painting = False

        self.bind("<Configure>",        self._on_resize)
        self.bind("<ButtonPress-1>",    self._on_mouse_press)
        self.bind("<B1-Motion>",        self._on_mouse_drag)
        self.bind("<ButtonRelease-1>",  self._on_mouse_release)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def reset(self):
        """Unpaint all cells and redraw."""
        for cell in self._cells.values():
            cell["painted"] = False
        self._redraw_cells()
        self._notify()

    def fill_all(self):
        """Paint every cell and redraw."""
        for cell in self._cells.values():
            cell["painted"] = True
        self._redraw_cells()
        self._notify()

    def coverage_stats(self) -> dict:
        """Return a dict with total, painted, and pct keys."""
        total   = len(self._cells)
        painted = sum(1 for c in self._cells.values() if c["painted"])
        pct     = (painted / total * 100) if total else 0.0
        return {"total": total, "painted": painted, "pct": pct}

    def set_brush_size(self, size: int):
        self._brush_size = max(1, int(size))

    # ------------------------------------------------------------------
    # Drawing helpers
    # ------------------------------------------------------------------

    def _scaled_poly(self):
        """Return the wing polygon scaled to current canvas pixel size."""
        w = self.winfo_width()
        h = self.winfo_height()
        return [(x * w, y * h) for x, y in self.WING_POLY_NORM]

    def _build_grid(self):
        """
        Build the (col, row) cell dictionary.  Each cell is a rectangle
        that lies *inside* the wing polygon.  We sample whether the cell
        centre falls inside the wing; only inside cells are included.
        """
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 10 or h < 10:
            return

        poly = self._scaled_poly()

        # bounding box of the wing polygon
        xs = [p[0] for p in poly]
        ys = [p[1] for p in poly]
        x0, y0 = min(xs), min(ys)
        x1, y1 = max(xs), max(ys)

        cell_w = (x1 - x0) / GRID_COLS
        cell_h = (y1 - y0) / GRID_ROWS

        old_cells = self._cells
        self._cells = {}

        for col in range(GRID_COLS):
            for row in range(GRID_ROWS):
                cx = x0 + col * cell_w + cell_w / 2
                cy = y0 + row * cell_h + cell_h / 2
                if not _point_in_poly(cx, cy, poly):
                    continue
                rx0 = x0 + col * cell_w
                ry0 = y0 + row * cell_h
                rx1 = rx0 + cell_w
                ry1 = ry0 + cell_h
                # preserve painted state across resizes
                prev = old_cells.get((col, row), {})
                self._cells[(col, row)] = {
                    "rect":    (rx0, ry0, rx1, ry1),
                    "painted": prev.get("painted", False),
                    "item_id": None,
                }

    def _draw_wing_background(self):
        """Draw the filled wing silhouette and decorative details."""
        poly = self._scaled_poly()
        flat = [coord for pt in poly for coord in pt]

        # shadow
        shadow = [(x + 4, y + 4) for x, y in poly]
        self.create_polygon(
            [coord for pt in shadow for coord in pt],
            fill="#0d1120", outline="", tags="wing_bg"
        )
        # main wing fill
        self.create_polygon(flat, fill=WING_BASE_COLOR,
                            outline=WING_OUTLINE, width=2, tags="wing_bg")

        # leading-edge highlight stripe (thin polygon along top edge)
        w = self.winfo_width()
        h = self.winfo_height()
        le = [(0.05*w, 0.50*h), (0.30*w, 0.12*h),
              (0.78*w, 0.08*h), (0.95*w, 0.10*h),
              (0.95*w, 0.15*h), (0.78*w, 0.13*h),
              (0.30*w, 0.17*h), (0.07*w, 0.53*h)]
        self.create_polygon([c for pt in le for c in pt],
                            fill=WING_HIGHLIGHT, outline="", tags="wing_bg")

        # aileron / flap panel line
        self.create_line(0.55*w, 0.55*h, 0.88*w, 0.25*h,
                         fill=WING_OUTLINE, width=1,
                         dash=(4, 3), tags="wing_bg")
        self.create_line(0.10*w, 0.75*h, 0.55*w, 0.55*h,
                         fill=WING_OUTLINE, width=1,
                         dash=(4, 3), tags="wing_bg")

        # wing-root label
        self.create_text(0.07*w, 0.62*h, text="ROOT",
                         fill=WING_OUTLINE, font=("Courier", 8, "bold"),
                         tags="wing_bg")
        self.create_text(0.90*w, 0.22*h, text="TIP",
                         fill=WING_OUTLINE, font=("Courier", 8, "bold"),
                         tags="wing_bg")

    def _redraw_cells(self):
        """Re-render all cell rectangles without rebuilding geometry."""
        self.delete("cell")
        for (col, row), cell in self._cells.items():
            rx0, ry0, rx1, ry1 = cell["rect"]
            if cell["painted"]:
                shade_idx = (col + row) % len(PAINT_COLORS)
                fill  = PAINT_COLORS[shade_idx]
                outln = COVERED_BORDER
                stip  = ""
            else:
                fill  = ""
                outln = WING_OUTLINE
                stip  = ""
            iid = self.create_rectangle(
                rx0, ry0, rx1, ry1,
                fill=fill, outline=outln, width=1,
                stipple=stip, tags="cell"
            )
            cell["item_id"] = iid

    def _full_redraw(self):
        self.delete("all")
        self._draw_wing_background()
        self._build_grid()
        self._redraw_cells()
        self._draw_overlay_labels()

    def _draw_overlay_labels(self):
        """Zone labels drawn on top of cells."""
        w = self.winfo_width()
        h = self.winfo_height()
        zones = [
            (0.18*w, 0.55*h, "INBOARD"),
            (0.50*w, 0.45*h, "MID"),
            (0.82*w, 0.28*h, "OUTBOARD"),
        ]
        for x, y, txt in zones:
            self.create_text(x, y, text=txt,
                             fill="#ffffff", font=("Courier", 8),
                             tags="label")

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------

    def _on_resize(self, event):
        self._full_redraw()
        self._notify()

    def _on_mouse_press(self, event):
        self._painting = True
        self._paint_at(event.x, event.y)

    def _on_mouse_drag(self, event):
        if self._painting:
            self._paint_at(event.x, event.y)

    def _on_mouse_release(self, event):
        self._painting = False

    def _paint_at(self, mx: float, my: float):
        """Paint all cells whose centre is within brush_size cells of (mx, my)."""
        changed = False
        for (col, row), cell in self._cells.items():
            rx0, ry0, rx1, ry1 = cell["rect"]
            cx = (rx0 + rx1) / 2
            cy = (ry0 + ry1) / 2
            cw = rx1 - rx0
            ch = ry1 - ry0
            # distance in cell units
            dist = math.hypot((mx - cx) / cw, (my - cy) / ch)
            if dist <= self._brush_size and not cell["painted"]:
                cell["painted"] = True
                changed = True

        if changed:
            self._redraw_cells()
            self._draw_overlay_labels()
            self._notify()

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _notify(self):
        self._on_coverage_change(self.coverage_stats())


# ---------------------------------------------------------------------------
# Utility: point-in-polygon (ray-casting)
# ---------------------------------------------------------------------------
def _point_in_poly(x: float, y: float, poly: list) -> bool:
    n = len(poly)
    inside = False
    px, py = poly[-1]
    for qx, qy in poly:
        if ((qy > y) != (py > y)) and (x < (px - qx) * (y - qy) / (py - qy) + qx):
            inside = not inside
        px, py = qx, qy
    return inside


# ---------------------------------------------------------------------------
# CoverageMeter
# ---------------------------------------------------------------------------
class CoverageMeter(tk.Frame):
    """
    Displays:
      - A labelled progress bar showing overall coverage percentage
      - Zone breakdown labels (inboard / mid / outboard rough thirds)
    """

    def __init__(self, parent, **kwargs):
        super().__init__(parent, bg=METER_BG, **kwargs)
        self._pct = 0.0
        self._build_ui()

    def _build_ui(self):
        # Title
        tk.Label(self, text="COVERAGE METER", bg=METER_BG, fg=TEXT_COLOR,
                 font=("Courier", 11, "bold")).pack(pady=(10, 2))

        # Percentage readout
        self._pct_var = tk.StringVar(value="0.0 %")
        tk.Label(self, textvariable=self._pct_var, bg=METER_BG, fg=METER_FG,
                 font=("Courier", 28, "bold")).pack()

        # Progress bar frame
        bar_frame = tk.Frame(self, bg=METER_BG)
        bar_frame.pack(fill=tk.X, padx=16, pady=(4, 8))

        self._bar_bg = tk.Canvas(bar_frame, height=22, bg="#0d1120",
                                 highlightthickness=1,
                                 highlightbackground=WING_OUTLINE)
        self._bar_bg.pack(fill=tk.X)
        self._bar_fill = None
        self._bar_bg.bind("<Configure>", lambda e: self._refresh_bar())

        # Status text
        self._status_var = tk.StringVar(value="No cells painted")
        tk.Label(self, textvariable=self._status_var, bg=METER_BG,
                 fg=TEXT_COLOR, font=("Courier", 9)).pack(pady=(0, 6))

        # Separator
        tk.Frame(self, height=1, bg=WING_OUTLINE).pack(fill=tk.X, padx=12)

        # Stats grid
        stats_frame = tk.Frame(self, bg=METER_BG)
        stats_frame.pack(fill=tk.X, padx=16, pady=8)

        for i, label in enumerate(["Painted", "Remaining", "Total"]):
            tk.Label(stats_frame, text=label, bg=METER_BG, fg=WING_OUTLINE,
                     font=("Courier", 8)).grid(row=0, column=i, padx=6)

        self._stat_vars = [tk.StringVar(value="—") for _ in range(3)]
        for i, sv in enumerate(self._stat_vars):
            tk.Label(stats_frame, textvariable=sv, bg=METER_BG, fg=TEXT_COLOR,
                     font=("Courier", 11, "bold")).grid(row=1, column=i, padx=6)

        stats_frame.columnconfigure(0, weight=1)
        stats_frame.columnconfigure(1, weight=1)
        stats_frame.columnconfigure(2, weight=1)

    def update_stats(self, stats: dict):
        pct     = stats["pct"]
        painted = stats["painted"]
        total   = stats["total"]
        remain  = total - painted

        self._pct = pct
        self._pct_var.set(f"{pct:.1f} %")
        self._stat_vars[0].set(str(painted))
        self._stat_vars[1].set(str(remain))
        self._stat_vars[2].set(str(total))

        if pct == 0:
            self._status_var.set("No cells painted")
        elif pct < 50:
            self._status_var.set("⚠  Coverage insufficient — wing at risk")
        elif pct < 100:
            self._status_var.set("◑  Partial coverage — continue painting")
        else:
            self._status_var.set("✔  Full coverage achieved!")

        self._refresh_bar()

    def _refresh_bar(self):
        w = self._bar_bg.winfo_width()
        h = self._bar_bg.winfo_height()
        if w < 2:
            return
        self._bar_bg.delete("all")
        fill_w = int(w * self._pct / 100)

        # choose colour by coverage level
        if self._pct < 50:
            color = METER_DANGER
        elif self._pct < 85:
            color = METER_WARN
        else:
            color = METER_FG

        if fill_w > 0:
            self._bar_bg.create_rectangle(0, 0, fill_w, h,
                                          fill=color, outline="")
        # tick marks every 25 %
        for pct in (25, 50, 75):
            tx = int(w * pct / 100)
            self._bar_bg.create_line(tx, 0, tx, h,
                                     fill="#0d1120", width=1)


# ---------------------------------------------------------------------------
# ControlPanel
# ---------------------------------------------------------------------------
class ControlPanel(tk.Frame):
    """Reset / Fill All / brush size slider / Export buttons."""

    def __init__(self, parent, on_reset, on_fill_all, on_export,
                 on_brush_change, **kwargs):
        super().__init__(parent, bg=BG_COLOR, **kwargs)
        self._build_ui(on_reset, on_fill_all, on_export, on_brush_change)

    def _build_ui(self, on_reset, on_fill_all, on_export, on_brush_change):
        btn_cfg = dict(
            font=("Courier", 10, "bold"),
            relief=tk.FLAT,
            cursor="hand2",
            padx=14, pady=6,
        )

        # ---- Brush size ----
        brush_frame = tk.Frame(self, bg=BG_COLOR)
        brush_frame.pack(side=tk.LEFT, padx=(12, 6))

        tk.Label(brush_frame, text="BRUSH", bg=BG_COLOR, fg=TEXT_COLOR,
                 font=("Courier", 8)).pack()

        self._brush_var = tk.IntVar(value=2)
        brush_slider = tk.Scale(
            brush_frame, from_=1, to=4, orient=tk.HORIZONTAL,
            variable=self._brush_var, command=lambda v: on_brush_change(int(v)),
            bg=BG_COLOR, fg=TEXT_COLOR, troughcolor=METER_BG,
            highlightthickness=0, length=90, showvalue=True,
            font=("Courier", 8),
        )
        brush_slider.pack()

        # ---- Action buttons ----
        tk.Button(self, text="↺  RESET", bg="#2e3650", fg=TEXT_COLOR,
                  activebackground="#3d4a6a", activeforeground=TEXT_COLOR,
                  command=on_reset, **btn_cfg).pack(side=tk.LEFT, padx=6)

        tk.Button(self, text="▣  FILL ALL", bg="#1d4a3e", fg=METER_FG,
                  activebackground="#265c4d", activeforeground=METER_FG,
                  command=on_fill_all, **btn_cfg).pack(side=tk.LEFT, padx=6)

        tk.Button(self, text="⤓  EXPORT", bg="#2e2650", fg="#a08cf0",
                  activebackground="#3d3368", activeforeground="#c0aff8",
                  command=on_export, **btn_cfg).pack(side=tk.LEFT, padx=6)


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------
class App(tk.Tk):
    """Root window — wires WingCanvas, CoverageMeter, and ControlPanel."""

    APP_TITLE   = "De-Icing Paint Coverage Toy"
    MIN_W, MIN_H = 860, 560

    def __init__(self):
        super().__init__()
        self.title(self.APP_TITLE)
        self.minsize(self.MIN_W, self.MIN_H)
        self.configure(bg=BG_COLOR)

        self._build_ui()
        self._center_window(960, 620)

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------

    def _build_ui(self):
        # ---- Title bar ----
        title_bar = tk.Frame(self, bg="#0d1120", height=40)
        title_bar.pack(fill=tk.X)
        title_bar.pack_propagate(False)

        tk.Label(title_bar, text="✈  DE-ICING PAINT COVERAGE TOY",
                 bg="#0d1120", fg=TEXT_COLOR,
                 font=("Courier", 13, "bold")).pack(side=tk.LEFT, padx=16)
        tk.Label(title_bar, text="AVIATION GROUND OPERATIONS SIMULATOR",
                 bg="#0d1120", fg=WING_OUTLINE,
                 font=("Courier", 8)).pack(side=tk.RIGHT, padx=16)

        # ---- Main content ----
        content = tk.Frame(self, bg=BG_COLOR)
        content.pack(fill=tk.BOTH, expand=True, padx=8, pady=4)

        # Wing canvas (left, expands)
        canvas_frame = tk.Frame(content, bg=BG_COLOR)
        canvas_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self._wing = WingCanvas(
            canvas_frame,
            on_coverage_change=self._on_coverage_change,
        )
        self._wing.pack(fill=tk.BOTH, expand=True, padx=(4, 4), pady=4)

        # Coverage meter (right, fixed width)
        meter_frame = tk.Frame(content, bg=METER_BG, width=220)
        meter_frame.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, 4), pady=4)
        meter_frame.pack_propagate(False)

        self._meter = CoverageMeter(meter_frame)
        self._meter.pack(fill=tk.BOTH, expand=True)

        # ---- Control panel (bottom) ----
        ctrl_frame = tk.Frame(self, bg=BG_COLOR, height=52)
        ctrl_frame.pack(fill=tk.X, side=tk.BOTTOM)
        ctrl_frame.pack_propagate(False)

        tk.Frame(ctrl_frame, height=1, bg=WING_OUTLINE).pack(fill=tk.X)

        self._controls = ControlPanel(
            ctrl_frame,
            on_reset=self._on_reset,
            on_fill_all=self._on_fill_all,
            on_export=self._on_export,
            on_brush_change=self._on_brush_change,
        )
        self._controls.pack(fill=tk.X, padx=8, pady=4)

    # ------------------------------------------------------------------
    # Callbacks
    # ------------------------------------------------------------------

    def _on_coverage_change(self, stats: dict):
        self._meter.update_stats(stats)

    def _on_reset(self):
        self._wing.reset()

    def _on_fill_all(self):
        self._wing.fill_all()

    def _on_brush_change(self, size: int):
        self._wing.set_brush_size(size)

    def _on_export(self):
        stats = self._wing.coverage_stats()
        now   = datetime.now()
        lines = [
            "=" * 52,
            "  DE-ICING PAINT COVERAGE REPORT",
            f"  Generated : {now.strftime('%Y-%m-%d  %H:%M:%S')}",
            "=" * 52,
            "",
            f"  Wing cells total    : {stats['total']:>6}",
            f"  Cells painted       : {stats['painted']:>6}",
            f"  Cells remaining     : {stats['total'] - stats['painted']:>6}",
            f"  Coverage            : {stats['pct']:>6.1f} %",
            "",
        ]
        if stats["pct"] == 100:
            lines.append("  STATUS  : ✔  FULL COVERAGE — CLEARED FOR DE-ICING")
        elif stats["pct"] >= 85:
            lines.append("  STATUS  : ◑  NEAR COMPLETE — MINOR GAPS REMAIN")
        elif stats["pct"] >= 50:
            lines.append("  STATUS  : ⚠  PARTIAL COVERAGE — CONTINUE TREATMENT")
        else:
            lines.append("  STATUS  : ✘  INSUFFICIENT — DO NOT DISPATCH")
        lines += ["", "=" * 52, "  [END OF REPORT]", "=" * 52]

        report = "\n".join(lines)

        # Ask user where to save
        default_name = f"coverage_report_{now.strftime('%Y%m%d_%H%M%S')}.txt"
        path = filedialog.asksaveasfilename(
            defaultextension=".txt",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
            initialfile=default_name,
            title="Export Coverage Report",
        )
        if path:
            try:
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(report)
                messagebox.showinfo(
                    "Export Successful",
                    f"Report saved to:\n{path}",
                    parent=self,
                )
            except OSError as exc:
                messagebox.showerror(
                    "Export Failed",
                    f"Could not write file:\n{exc}",
                    parent=self,
                )
        else:
            # Show preview in a popup if user cancelled
            self._show_report_popup(report)

    def _show_report_popup(self, report: str):
        win = tk.Toplevel(self)
        win.title("Coverage Report Preview")
        win.configure(bg=BG_COLOR)
        win.resizable(False, False)

        txt = tk.Text(win, width=56, height=20, bg="#0d1120", fg=TEXT_COLOR,
                      font=("Courier", 10), relief=tk.FLAT, padx=10, pady=10)
        txt.pack(padx=12, pady=12)
        txt.insert("1.0", report)
        txt.configure(state=tk.DISABLED)

        tk.Button(win, text="Close", command=win.destroy,
                  bg="#2e3650", fg=TEXT_COLOR,
                  font=("Courier", 10), relief=tk.FLAT,
                  padx=16, pady=4).pack(pady=(0, 12))

    # ------------------------------------------------------------------
    # Window helpers
    # ------------------------------------------------------------------

    def _center_window(self, w: int, h: int):
        self.update_idletasks()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        x  = (sw - w) // 2
        y  = (sh - h) // 2
        self.geometry(f"{w}x{h}+{x}+{y}")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    app = App()
    app.mainloop()
