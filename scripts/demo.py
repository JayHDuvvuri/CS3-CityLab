#!/usr/bin/env python3
"""Demo of a stress-test proposal: before, after, and fix runs side by side.

Usage:
    .venv/bin/python scripts/demo.py --gui
    .venv/bin/python scripts/demo.py --video results/demo.mp4
    .venv/bin/python scripts/demo.py --still 1800 results/demo_frame.png

Defaults: the hypothetical curb-lane-to-loading proposal
(config/proposals/m2_m4_5av_sb_curb_lane_to_loading_example.json) on
southbound 5 Av, heavy traffic (3.33 x the calibrated background_scale),
36 deliveries per hour, seed 0.

--gui writes the three runs and opens one sumo-gui window per run, stacked
and zoomed to 5 Av between E 72 and E 61 St (north on the left). Press play
in each window. On macOS, sumo-gui from the eclipse-sumo package needs
XQuartz (an X11 display); the script stops with instructions if DISPLAY is
not set. --snapshot-at T runs each window to T, saves snapshot.png in its
run directory, and closes it, which is how the framing was checked.

--video runs the three simulations headless with FCD output limited to that
stretch and renders a side-by-side video with the stress-test chart
(results/stress_<proposal>.json) underneath. The per-panel counter is from
one seed; the chart is the averaged stress-test result.

Needs SUMO (eclipse-sumo) and the optional demo extra
(`pip install -e '.[demo]'`: sumolib, cairocffi); --video also needs ffmpeg
on PATH and the cairo library (for example `brew install cairo`).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from citylab.adapters import SumoAdapter, SumoCorridorSpec
from citylab.calibration import params_for
from citylab.data import load_corridor_dataset
from citylab.demo import (
    EDGES_FILE,
    RUN_NAMES,
    choose_view,
    bus_passages,
    demo_params,
    fcd_command,
    gui_command,
    gui_viewport,
    load_fcd,
    rotate_to_corridor,
    stress_series,
    write_demo_runs,
    write_gui_settings,
    write_view,
)
from citylab.stress import CurbChange
from citylab.sumo_env import find_binary

DEFAULT_PROPOSAL = Path("config/proposals/m2_m4_5av_sb_curb_lane_to_loading_example.json")
TITLES = {
    "before": ("Before", "bus lane as today"),
    "after": ("After: curb lane to loading", "loading allowed in the bus lane on 6 blocks"),
    "fix": ("Fix: loading on cross streets", "same deliveries moved to E 64 and E 70 St"),
}


def setup(args):
    """Load the proposal and corridor, write the three runs, and choose the view."""
    import sumolib

    prop = json.loads(args.proposal.read_text())
    ds = load_corridor_dataset(prop["data_dir"], prop["corridor_id"])
    cal = json.loads(Path(prop["calibration_results"]).read_text())["calibration"]
    period = prop["base"]["period"]
    params = demo_params(params_for(cal["params"], period), args.traffic_factor)
    inputs = ds.inputs_for(prop["base"]["month"], period)
    base = SumoAdapter(spec=SumoCorridorSpec.from_json(ds.corridor.sumo_config))
    change, fix = CurbChange.from_dict(prop["change"]), CurbChange.from_dict(prop["fix"])

    net = sumolib.net.readNet(str(base.spec.net_file))

    def site_point(site):
        return tuple(sumolib.geomhelper.positionAtShapeOffset(net.getLane(site.location).getShape(), site.pos))

    edge_shapes = {e.getID(): e.getShape() for e in net.getEdges() if e.getFunction() != "internal"}
    view = choose_view([site_point(s) for s in change.sites], [site_point(s) for s in fix.sites], edge_shapes)
    out = args.out_dir
    runs = write_demo_runs(base, inputs, params, change, fix, args.level, args.seed, out, prop["corridor_id"])
    write_view(view, out, {"traffic_factor": args.traffic_factor, "level": args.level, "seed": args.seed,
                           "proposal": str(args.proposal)})
    return prop, net, view, runs


# ---------------------------------------------------------------- --gui
def check_display() -> None:
    """sumo-gui from the eclipse-sumo package draws through X11 on macOS."""
    if sys.platform == "darwin" and not os.environ.get("DISPLAY"):
        raise SystemExit(
            "sumo-gui needs an X11 display on macOS, and DISPLAY is not set.\n"
            "Install XQuartz (brew install --cask xquartz). Then either log out and back in, or start it\n"
            "for this shell: open -a XQuartz; DISPLAY=:0 .venv/bin/python scripts/demo.py --gui\n"
            "Without it, use --video or --still instead.")


def run_gui(args) -> int:
    binary = find_binary("sumo-gui")
    if binary is None:
        raise SystemExit("sumo-gui not found (pip install eclipse-sumo)")
    check_display()
    prop, net, view, runs = setup(args)
    xmin, ymin, xmax, ymax = net.getBoundary()
    window = (args.window_width, args.window_height)
    vp = gui_viewport(view, (xmin, ymin, xmax, ymax), window)
    procs = []
    for i, run in enumerate(runs):
        snap = (args.snapshot_at, run.run_dir / "snapshot.png") if args.snapshot_at is not None else None
        settings = write_gui_settings((run.run_dir / "gui.xml").absolute(), vp, args.gui_delay, snap)
        cmd = gui_command(binary, run, settings, args.seed, i, window)
        if args.snapshot_at is not None:
            cmd += ["--start", "--quit-on-end", "--end", f"{args.snapshot_at + 1:g}"]
        print(f"{run.name}: {' '.join(cmd)}", file=sys.stderr)
        procs.append(subprocess.Popen(cmd))
    print("Opened three sumo-gui windows (before, after, fix). Press play in each.", file=sys.stderr)
    if args.snapshot_at is not None:
        for p in procs:
            p.wait()
    return 0


# ---------------------------------------------------------------- --video
def run_sims(runs, out_dir: Path, seed: int) -> None:
    procs = [(r.name, subprocess.Popen(fcd_command(r, out_dir / EDGES_FILE, seed), stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, text=True)) for r in runs]
    failed = []
    for name, p in procs:
        _, err = p.communicate()
        if p.returncode != 0:
            failed.append(f"{name}: {err.strip()[-500:]}")
    if failed:
        raise SystemExit("SUMO failed:\n" + "\n".join(failed))


class Renderer:
    W, H = 1920, 1080
    HEAD, GAP, CHART_H, PANEL_TOP = 128, 8, 290, 34
    COL = {"bus": (0.13, 0.42, 0.86), "loading_vehicle": (0.93, 0.45, 0.10), "bus_lane_blocker": (0.75, 0.15, 0.15)}
    LEN = {"bus": 12.0, "loading_vehicle": 6.5, "bus_lane_blocker": 6.5}
    FIX_COL = (0.2, 0.6, 0.35)

    def __init__(self, net, view, frames, stress, n_seeds, traffic_factor, level, t0, step):
        import cairocffi as cairo

        self.cairo = cairo
        self.view, self.frames, self.stress = view, frames, stress
        self.n_seeds, self.tf, self.level, self.t0, self.step = n_seeds, traffic_factor, level, t0, step
        h = view.heading_deg
        self.rot = lambda x, y: rotate_to_corridor((x, y), h)
        ch = [self.rot(*p) for p in view.change_points]
        fx = [self.rot(*p) for p in view.fix_points]
        self.change_rot, self.fix_rot = ch, fx
        along = [p[1] for p in ch + fx]
        across = [p[0] for p in ch + fx]
        self.Y0, self.Y1 = min(along) - 40, max(along) + 40   # along the corridor (north larger)
        self.X0, self.X1 = min(across) - 16, max(across) + 26  # across the corridor
        # three panels share the height left above the chart; fit the stretch both ways
        self.panel_h = (self.H - self.HEAD - self.CHART_H - 3 * self.GAP) // 3
        fit_along = (self.W - 60) / (self.Y1 - self.Y0)
        fit_across = (self.panel_h - self.PANEL_TOP - 22) / (self.X1 - self.X0)
        self.scale = min(fit_along, fit_across)
        self.left = 30 + ((self.W - 60) - (self.Y1 - self.Y0) * self.scale) / 2
        self.lanes = []
        names = {}
        for eid in view.edges:
            e = net.getEdge(eid)
            for ln in e.getLanes():
                self.lanes.append(([self.rot(x, y) for x, y in ln.getShape()], ln.getWidth(),
                                   ln.allows("bus") and not ln.allows("passenger")))
            if e.getName():
                names.setdefault(e.getName(), []).append([self.rot(x, y) for x, y in e.getShape()])
        cx = sum(p[0] for p in ch) / len(ch)
        self.street_labels = []
        for nm, shapes in names.items():
            m = re.match(r"East (\d+)(?:th|st|nd|rd) Street", nm)
            if not m:
                continue
            best = min((p for sh in shapes for p in sh), key=lambda p: abs(p[0] - cx))
            if abs(best[0] - cx) < 60 and self.Y0 <= best[1] <= self.Y1:
                sx = self.left + (self.Y1 - best[1]) * self.scale
                if all(abs(sx - o) > 40 for _, o in self.street_labels):
                    self.street_labels.append((f"E {m.group(1)} St", sx))
        self.passages = {k: bus_passages(v, self.inside, step) for k, v in frames.items()}

    def inside(self, x, y):
        rx, ry = self.rot(x, y)
        return self.X0 <= rx <= self.X1 and self.Y0 <= ry <= self.Y1

    def px(self, py0, x, y):
        """Rotated coordinates to pixels: north to the left, east down."""
        return self.left + (self.Y1 - y) * self.scale, py0 + self.PANEL_TOP + (x - self.X0) * self.scale

    def text(self, ctx, x, y, s, size, rgb, bold=False):
        cairo = self.cairo
        ctx.select_font_face("Helvetica", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
        ctx.set_font_size(size)
        ctx.set_source_rgb(*rgb)
        ctx.move_to(x, y)
        ctx.show_text(s)
        return ctx.text_extents(s)[4]

    def draw(self, ctx, t):
        cairo = self.cairo
        ctx.set_source_rgb(0.97, 0.97, 0.96)
        ctx.paint()
        self.text(ctx, 30, 48, "CityLab stress test: 5th Ave southbound (M2/M4), E 72 to E 61 St", 30, (0.1, 0.1, 0.12), True)
        self.text(ctx, 30, 78, f"Hypothetical proposal. Heavy traffic ({self.tf:g}x calibrated), {self.level:g} deliveries/h. "
                               f"Panels: one simulation seed. Sim time {int(t // 60):02d}:{int(t % 60):02d}",
                  19, (0.35, 0.35, 0.38))
        for i, key in enumerate(RUN_NAMES):
            py0 = self.HEAD + i * (self.panel_h + self.GAP)
            ctx.set_source_rgb(1, 1, 1)
            ctx.rectangle(10, py0, self.W - 20, self.panel_h)
            ctx.fill()
            ctx.save()
            ctx.rectangle(10, py0 + 30, self.W - 20, self.panel_h - 30)
            ctx.clip()
            for shape, w, busonly in self.lanes:
                ctx.set_source_rgb(*((0.86, 0.55, 0.52) if busonly else (0.80, 0.80, 0.80)))
                ctx.set_line_width(max(1.0, w * self.scale * 0.92))
                ctx.set_line_cap(cairo.LINE_CAP_BUTT)
                ctx.move_to(*self.px(py0, *shape[0]))
                for p in shape[1:]:
                    ctx.line_to(*self.px(py0, *p))
                ctx.stroke()
            if key != "before":
                for x, y in (self.fix_rot if key == "fix" else self.change_rot):
                    ctx.set_source_rgba(0.93, 0.45, 0.10, 0.25)
                    ctx.arc(*self.px(py0, x, y), 14, 0, 2 * math.pi)
                    ctx.fill()
            for x, y, ang, typ, _spd, _vid in self.frames[key].get(round(t, 2), []):
                rx, ry = self.rot(x, y)
                if not (self.X0 - 20 <= rx <= self.X1 + 20 and self.Y0 - 20 <= ry <= self.Y1 + 20):
                    continue
                sx, sy = self.px(py0, rx, ry)
                ln = self.LEN.get(typ, 4.5) * self.scale
                wd = 2.6 * self.scale
                ctx.save()
                ctx.translate(sx, sy)
                ctx.rotate(math.radians(ang - self.view.heading_deg - 90))
                ctx.rectangle(-wd / 2, 0, wd, ln)  # FCD position is the vehicle front
                ctx.set_source_rgb(*self.COL.get(typ, (0.45, 0.45, 0.48)))
                ctx.fill()
                ctx.restore()
            ctx.restore()
            for lbl, sx in self.street_labels:
                ctx.set_font_size(13)
                self.text(ctx, sx - ctx.text_extents(lbl)[4] / 2, py0 + self.panel_h - 8, lbl, 13, (0.5, 0.5, 0.52))
            title, sub = TITLES[key]
            tw = self.text(ctx, 24, py0 + 24, title, 23, (0.1, 0.1, 0.12), True)
            self.text(ctx, 24 + tw + 16, py0 + 24, sub, 16, (0.35, 0.35, 0.38))
            done = [b - a for a, b in self.passages[key] if b <= t]
            if done:
                avg = sum(done) / len(done)
                msg = (f"this seed: {len(done)} buses through, avg {int(avg // 60)} min {int(avg % 60):02d} s "
                       "in the window")
            else:
                msg = "this seed: 0 buses through so far"
            self.text(ctx, self.W - 700, py0 + 24, msg, 18, self.COL["bus"])
        items = [("bus", self.COL["bus"]), ("delivery vehicle", self.COL["loading_vehicle"]),
                 ("ACE obstruction", self.COL["bus_lane_blocker"]), ("other traffic", (0.45, 0.45, 0.48)),
                 ("bus lane", (0.86, 0.55, 0.52)), ("proposed loading site", (0.97, 0.78, 0.62))]
        x = 30
        for lbl, col in items:
            ctx.set_source_rgb(*col)
            ctx.rectangle(x, 98, 22, 12)
            ctx.fill()
            x += 60 + self.text(ctx, x + 30, 110, lbl, 17, (0.25, 0.25, 0.28))
        self.draw_chart(ctx)

    def draw_chart(self, ctx):
        if not self.stress:
            return
        ch = stress_series(self.stress, "rows_change", self.tf)
        fx = stress_series(self.stress, "rows_fix", self.tf)
        top = self.H - self.CHART_H
        x0, x1, y0, y1 = 110, 1080, top + 44, self.H - 50
        ctx.set_source_rgb(1, 1, 1)
        ctx.rectangle(10, top, self.W - 20, self.H - top - 10)
        ctx.fill()
        vals = [v for _, v in ch + fx]
        ymax, ymin = max(30.0, max(vals) + 5), min(-5.0, min(vals) - 2)
        lmax = max(lv for lv, _ in ch)
        X = lambda lv: x0 + (x1 - x0) * math.sqrt(lv / lmax)  # noqa: E731
        Y = lambda v: y1 - (y1 - y0) * (v - ymin) / (ymax - ymin)  # noqa: E731
        self.text(ctx, 24, top + 22, "Stress-test result (averaged over "
                  f"{self.n_seeds} seeds per point): slowest-10% bus trip time vs. deliveries per hour, "
                  f"traffic {self.tf:g}x", 18, (0.1, 0.1, 0.12), True)
        for v in range(int(math.ceil(ymin / 10) * 10), int(ymax) + 1, 10):
            self.text(ctx, x0 - 44, Y(v) + 4, f"{v:+d}%", 13, (0.5, 0.5, 0.52))
            ctx.set_source_rgb(0.92, 0.92, 0.92)
            ctx.set_line_width(1)
            ctx.move_to(x0, Y(v))
            ctx.line_to(x1, Y(v))
            ctx.stroke()
        for lv, _ in ch:
            self.text(ctx, X(lv) - 8, y1 + 18, f"{lv:g}", 13, (0.5, 0.5, 0.52))
        lim = self.stress["criterion"]["max_p90_time_increase_pct"]
        ctx.set_source_rgb(0.75, 0.15, 0.15)
        ctx.set_dash([6, 4])
        ctx.move_to(x0, Y(lim))
        ctx.line_to(x1, Y(lim))
        ctx.stroke()
        ctx.set_dash([])
        self.text(ctx, x1 + 10, Y(lim) + 4, f"reliability limit (+{lim:g}%)", 13, (0.75, 0.15, 0.15))
        for pts, col in ((ch, self.COL["loading_vehicle"]), (fx, self.FIX_COL)):
            ctx.set_source_rgb(*col)
            ctx.set_line_width(3)
            ctx.move_to(X(pts[0][0]), Y(pts[0][1]))
            for lv, v in pts[1:]:
                ctx.line_to(X(lv), Y(v))
            ctx.stroke()
            for lv, v in pts:
                ctx.arc(X(lv), Y(v), 4, 0, 2 * math.pi)
                ctx.fill()
        ctx.set_source_rgba(0.1, 0.1, 0.12, 0.5)
        ctx.set_line_width(1)
        ctx.move_to(X(self.level), y0)
        ctx.line_to(X(self.level), y1)
        ctx.stroke()

        def threshold(key):
            th = [t for t in self.stress[key] if abs(t["traffic_factor"] - self.tf) < 1e-6]
            return th[0]["level"] if th and th[0]["level"] is not None else None

        tc, tfx = threshold("thresholds_change"), threshold("thresholds_fix")
        maxlv = max(lv for lv, _ in fx)
        lines = [(self.COL["loading_vehicle"], "Curb lane to loading: " +
                  (f"breaks at about {tc:.0f} deliveries/h" if tc is not None else f"no break up to {lmax:g}/h")),
                 (self.FIX_COL, "Loading on cross streets: " +
                  (f"breaks at about {tfx:.0f}/h" if tfx is not None else f"no break up to {maxlv:g}/h")),
                 ((0.4, 0.4, 0.42), f"Grey line: {self.level:g}/h, the level shown above"),
                 ((0.4, 0.4, 0.42), "Other traffic levels: see docs/results_stress_test.md")]
        for j, (col, txt) in enumerate(lines):
            self.text(ctx, 1330, top + 70 + j * 30, txt, 17, col)
        self.text(ctx, x1 + 30, y1 + 18, "deliveries per hour (square-root scale)", 13, (0.5, 0.5, 0.52))


def run_video(args) -> int:
    if shutil.which("ffmpeg") is None and args.still is None:
        raise SystemExit("ffmpeg not found on PATH (needed for --video)")
    import sumolib  # noqa: F401  (checked early: demo extra)
    import cairocffi as cairo

    prop, net, view, runs = setup(args)
    run_sims(runs, args.out_dir, args.seed)
    frames = {r.name: load_fcd(r.run_dir / "fcd.xml", args.t0, args.t1, args.step) for r in runs}
    stress_path = args.stress or Path("results") / f"stress_{args.proposal.stem}.json"
    stress = json.loads(stress_path.read_text()) if stress_path.exists() else None
    if stress is None:
        print(f"warning: {stress_path} not found; the chart is left out", file=sys.stderr)
    rend = Renderer(net, view, frames, stress, len(prop.get("seeds", [])), args.traffic_factor, args.level,
                    args.t0, args.step)
    print("bus passages (this seed):", {k: len(v) for k, v in rend.passages.items()}, file=sys.stderr)
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, Renderer.W, Renderer.H)
    ctx = cairo.Context(surf)
    if args.still is not None:
        t, png = args.still
        rend.draw(ctx, float(t))
        png.parent.mkdir(parents=True, exist_ok=True)
        surf.write_to_png(str(png))
        print(f"wrote {png}", file=sys.stderr)
        return 0
    args.video.parent.mkdir(parents=True, exist_ok=True)
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra",
                           "-s", f"{Renderer.W}x{Renderer.H}", "-r", str(args.fps), "-i", "-", "-c:v", "libx264",
                           "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p", str(args.video)],
                          stdin=subprocess.PIPE)
    t, n = args.t0, 0
    while t <= args.t1 + 1e-6:
        rend.draw(ctx, t)
        surf.flush()
        ff.stdin.write(bytes(surf.get_data()))
        t += args.step
        n += 1
    ff.stdin.close()
    if ff.wait() != 0:
        raise SystemExit("ffmpeg failed")
    print(f"wrote {args.video} ({n} frames)", file=sys.stderr)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--gui", action="store_true", help="open the three runs in sumo-gui")
    mode.add_argument("--video", type=Path, metavar="OUT.mp4", help="render a side-by-side video")
    mode.add_argument("--still", nargs=2, metavar=("TIME", "OUT.png"), default=None,
                      help="render one frame at simulation TIME as a PNG (for checking the layout)")
    ap.add_argument("--proposal", type=Path, default=DEFAULT_PROPOSAL)
    ap.add_argument("--out-dir", type=Path, default=Path("results/demo"))
    ap.add_argument("--traffic-factor", type=float, default=3.33)
    ap.add_argument("--level", type=float, default=36.0, help="deliveries per hour for the after and fix runs")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--stress", type=Path, default=None, help="stress-test results JSON for the chart")
    ap.add_argument("--t0", type=float, default=900.0, help="video start, simulation seconds")
    ap.add_argument("--t1", type=float, default=2700.0, help="video end, simulation seconds")
    ap.add_argument("--step", type=float, default=2.0, help="simulation seconds per video frame")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--gui-delay", type=float, default=50.0, help="sumo-gui delay between steps, ms")
    ap.add_argument("--window-width", type=int, default=1500, help="sumo-gui window width (default fits a 1512-wide screen)")
    ap.add_argument("--window-height", type=int, default=310, help="sumo-gui window height (three stacked windows)")
    ap.add_argument("--snapshot-at", type=float, default=None,
                    help="with --gui: run each window to this time, save snapshot.png, and close (for checking the framing)")
    args = ap.parse_args(argv)
    if args.still is not None:
        args.still = (float(args.still[0]), Path(args.still[1]))
    if args.gui:
        return run_gui(args)
    return run_video(args)


if __name__ == "__main__":
    raise SystemExit(main())
