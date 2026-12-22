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
    Schematic,
    fmt_delta_mmss,
    fmt_mmss,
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
    """sumo-gui from the eclipse-sumo package draws through X11 on macOS.

    If DISPLAY is unset, look for a running X server (XQuartz) and use it.
    """
    if sys.platform != "darwin" or os.environ.get("DISPLAY"):
        return
    from citylab.demo import find_x_display

    display = find_x_display()
    if display:
        os.environ["DISPLAY"] = display
        print(f"using X display {display}", file=sys.stderr)
        return
    raise SystemExit(
        "sumo-gui needs an X11 display on macOS, and none was found.\n"
        "Install XQuartz (brew install --cask xquartz) and start it: open -a XQuartz\n"
        "If it then refuses connections, run once: DISPLAY=:N /opt/X11/bin/xhost +si:localuser:$USER\n"
        "(N from ls /tmp/.X11-unix). Without it, use --video or --still instead.")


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


# Design tokens (dataviz skill reference palette, light mode). Categorical hues
# validated with validate_palette.js --pairs all: blue, orange, aqua pass every
# check; aqua is below 3:1 on the surface, so it is always paired with text.
def _hex(h):
    return tuple(int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))


TOK = {
    "page": _hex("#f4f3f0"), "surface": _hex("#fcfcfb"), "ink": _hex("#0b0b0b"), "ink2": _hex("#52514e"),
    "muted": _hex("#8a8984"), "hairline": _hex("#e4e3df"), "road": _hex("#d9d8d3"), "road_edge": _hex("#c9c8c2"),
    "bus_lane": _hex("#f2d2c9"), "traffic": _hex("#a9a8a2"), "obstruction": _hex("#3d3c39"),
    "bus": _hex("#2a78d6"), "delivery": _hex("#eb6834"), "fix": _hex("#1baf7a"), "critical": _hex("#d03b3b"),
}
SCENARIO = {  # accent per scenario: same colour in its panel label and its chart line
    "before": {"accent": TOK["ink2"], "title": "Before", "desc": "Bus lane as today"},
    "after": {"accent": TOK["delivery"], "title": "After", "desc": "Loading allowed in the curb bus lane on 6 blocks"},
    "fix": {"accent": TOK["fix"], "title": "Fix", "desc": "Same deliveries moved onto E 64 and E 70 St"},
}
FONT = "Helvetica Neue"


class Renderer:
    W, H = 1920, 1080
    PAD = 40
    HEADER_H = 162
    ROW_HEAD = 40  # scenario label and headline number above each strip
    STRIP_H = 150
    ROW_GAP = 12
    EXAG = 2.0  # across-corridor exaggeration of the avenue in the schematic strip
    OUTER = 0.6  # across-corridor scale beyond the avenue (cross streets)
    LEN = {"bus": 12.0, "loading_vehicle": 6.5, "bus_lane_blocker": 6.5}
    COLOR = {"bus": TOK["bus"], "loading_vehicle": TOK["delivery"], "bus_lane_blocker": TOK["obstruction"]}

    def __init__(self, net, view, frames, stress, n_seeds, traffic_factor, level, t0, t1, step):
        import cairocffi as cairo

        self.cairo = cairo
        self.view, self.frames, self.stress = view, frames, stress
        self.n_seeds, self.tf, self.level = n_seeds, traffic_factor, level
        self.t0, self.t1, self.step = t0, t1, step
        h = view.heading_deg
        self.rot = lambda x, y: rotate_to_corridor((x, y), h)
        ch = [self.rot(*p) for p in view.change_points]
        fx = [self.rot(*p) for p in view.fix_points]
        self.change_rot, self.fix_rot = ch, fx
        along = [p[1] for p in ch + fx]
        self.Y0, self.Y1 = min(along) - 45, max(along) + 45
        avenue_x = sum(p[0] for p in ch) / len(ch)  # the curb lane at the change sites
        self.lanes = []
        names = {}
        for eid in view.edges:
            e = net.getEdge(eid)
            for ln in e.getLanes():
                self.lanes.append(([self.rot(x, y) for x, y in ln.getShape()], ln.getWidth(),
                                   ln.allows("bus") and not ln.allows("passenger")))
            if e.getName():
                names.setdefault(e.getName(), []).append([self.rot(x, y) for x, y in e.getShape()])
        # avenue band: lanes running along the corridor near the curb lane
        east = [p[0] + w / 2 for shape, w, _ in self.lanes for p in shape
                if abs(p[0] - avenue_x) < 30 and len(shape) > 1 and abs(shape[-1][1] - shape[0][1]) > abs(shape[-1][0] - shape[0][0])]
        self.X0 = avenue_x - 6
        self.x_break = min(max(east, default=avenue_x + 16), avenue_x + 30) + 1
        self.X1 = max([p[0] for p in fx] + [self.x_break]) + 8
        width_px = self.W - 2 * self.PAD
        scale = Schematic.fit(width_px, self.STRIP_H - 30, self.Y1 - self.Y0, self.x_break - self.X0,
                              self.X1 - self.x_break, self.EXAG, self.OUTER)
        self.strip_w = (self.Y1 - self.Y0) * scale
        self.strip_left = self.PAD + (width_px - self.strip_w) / 2
        self.schematic = lambda top: Schematic(self.strip_left, top, self.Y1, self.X0, scale, self.EXAG,
                                               self.x_break, self.OUTER)
        self.scale = scale
        self.street_labels = []
        for nm, shapes in names.items():
            m = re.match(r"East (\d+)(?:th|st|nd|rd) Street", nm)
            if not m:
                continue
            best = min((p for sh in shapes for p in sh), key=lambda p: abs(p[0] - avenue_x))
            if abs(best[0] - avenue_x) < 60 and self.Y0 <= best[1] <= self.Y1:
                sx = self.strip_left + (self.Y1 - best[1]) * scale
                if all(abs(sx - o) > 50 for _, o in self.street_labels):
                    self.street_labels.append((f"E {m.group(1)} St", sx))
        self.passages = {k: bus_passages(v, self.inside, step) for k, v in frames.items()}
        self.series = None
        if stress:
            self.series = (stress_series(stress, "rows_change", traffic_factor),
                           stress_series(stress, "rows_fix", traffic_factor))

    # ------------------------------------------------------------ primitives
    def inside(self, x, y):
        rx, ry = self.rot(x, y)
        return self.X0 - 20 <= rx <= self.X1 and self.Y0 <= ry <= self.Y1

    def font(self, ctx, size, bold=False):
        c = self.cairo
        ctx.select_font_face(FONT, c.FONT_SLANT_NORMAL, c.FONT_WEIGHT_BOLD if bold else c.FONT_WEIGHT_NORMAL)
        ctx.set_font_size(size)

    def text(self, ctx, x, y, s, size, rgb, bold=False, align="left"):
        self.font(ctx, size, bold)
        w = ctx.text_extents(s)[4]
        if align == "right":
            x -= w
        elif align == "center":
            x -= w / 2
        ctx.set_source_rgb(*rgb)
        ctx.move_to(x, y)
        ctx.show_text(s)
        return w

    def rounded(self, ctx, x, y, w, h, r):
        ctx.new_sub_path()
        ctx.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        ctx.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        ctx.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        ctx.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
        ctx.close_path()

    def card(self, ctx, x, y, w, h):
        ctx.set_source_rgb(*TOK["surface"])
        self.rounded(ctx, x, y, w, h, 10)
        ctx.fill()

    # ------------------------------------------------------------ header
    def draw_header(self, ctx, t):
        P = self.PAD
        self.text(ctx, P, 44, "CITYLAB STRESS TEST  |  HYPOTHETICAL PROPOSAL", 15, TOK["muted"], bold=True)
        tc = self.threshold("thresholds_change")
        tfx = self.threshold("thresholds_fix")
        if tc is not None:
            title = (f"Loading in the 5th Ave bus lane breaks bus reliability above about {tc:.0f} deliveries an hour"
                     + ("; moving it to side streets does not" if tfx is None else ""))
        else:
            title = "Loading in the 5th Ave bus lane at heavy traffic"
        size = 32
        self.font(ctx, size, True)
        while size > 22 and ctx.text_extents(title)[4] > self.W - 2 * P - 300:
            size -= 1
            self.font(ctx, size, True)
        self.text(ctx, P, 88, title, size, TOK["ink"], bold=True)
        self.text(ctx, P, 122, f"Southbound 5th Ave, E 72 to E 61 St (M2, M4 buses). Heavy traffic ({self.tf:g}x calibrated), "
                               f"{self.level:g} deliveries an hour, 10 minutes each. Strip maps are schematic: the avenue is drawn "
                               f"{self.EXAG:g}x wider than true scale.", 17, TOK["ink2"])
        # legend for the map marks
        x = P
        for lbl, col in (("bus", TOK["bus"]), ("delivery vehicle", TOK["delivery"]), ("camera-detected obstruction", TOK["obstruction"]),
                         ("other traffic", TOK["traffic"]), ("bus lane", TOK["bus_lane"])):
            ctx.set_source_rgb(*col)
            self.rounded(ctx, x, 140, 22, 12, 3)
            ctx.fill()
            x += 22 + 8 + self.text(ctx, x + 30, 151, lbl, 15, TOK["ink2"]) + 26
        # simulated clock and progress
        rx = self.W - P
        self.text(ctx, rx, 44, "SIMULATED TIME", 15, TOK["muted"], bold=True, align="right")
        self.text(ctx, rx, 88, fmt_mmss(t).rjust(5), 32, TOK["ink"], bold=True, align="right")
        bw, by = 240, 104
        frac = 0 if self.t1 <= self.t0 else min(1.0, max(0.0, (t - self.t0) / (self.t1 - self.t0)))
        ctx.set_source_rgb(*TOK["hairline"])
        self.rounded(ctx, rx - bw, by, bw, 6, 3)
        ctx.fill()
        ctx.set_source_rgb(*TOK["ink2"])
        self.rounded(ctx, rx - bw, by, max(6, bw * frac), 6, 3)
        ctx.fill()
        self.text(ctx, rx, 132, f"{fmt_mmss(self.t0)} to {fmt_mmss(self.t1)}, one run (seed 0)", 15, TOK["muted"], align="right")

    # ------------------------------------------------------------ panels
    def avg_time(self, key, t):
        done = [b - a for a, b in self.passages[key] if b <= t]
        return (sum(done) / len(done), len(done)) if done else (None, 0)

    def draw_panel(self, ctx, key, top, t, before_avg):
        P = self.PAD
        sc = SCENARIO[key]
        h = self.ROW_HEAD + self.STRIP_H
        self.card(ctx, P - 16, top, self.W - 2 * P + 32, h)
        # label: accent bar + title + description
        ctx.set_source_rgb(*sc["accent"])
        self.rounded(ctx, P, top + 14, 6, 24, 3)
        ctx.fill()
        tw = self.text(ctx, P + 16, top + 34, sc["title"], 22, TOK["ink"], bold=True)
        self.text(ctx, P + 16 + tw + 14, top + 34, sc["desc"], 17, TOK["ink2"])
        # headline number: average time through the stretch so far (this run)
        avg, n = self.avg_time(key, t)
        rx = self.W - P
        if avg is None:
            self.text(ctx, rx, top + 34, "waiting for the first bus to pass", 16, TOK["muted"], align="right")
        else:
            lbl_w = 0
            if key != "before" and before_avg is not None:
                d = avg - before_avg
                lbl = f"{fmt_delta_mmss(d)} vs before"
                lbl_w = self.text(ctx, rx, top + 34, lbl, 18, TOK["ink"] if abs(d) >= 30 else TOK["ink2"],
                                  bold=abs(d) >= 30, align="right") + 18
            cap = f"avg bus time through, {n} bus{'es' if n != 1 else ''} so far"
            cw = self.text(ctx, rx - lbl_w, top + 34, cap, 15, TOK["muted"], align="right")
            self.text(ctx, rx - lbl_w - cw - 12, top + 36, fmt_mmss(avg), 30, TOK["ink"], bold=True, align="right")
        # strip map
        stop = top + self.ROW_HEAD + 8
        S = self.schematic(stop)
        ctx.save()
        ctx.rectangle(P - 16, stop - 6, self.W - 2 * P + 32, self.STRIP_H - 10)
        ctx.clip()
        c = self.cairo
        for pass_ in ("road", "bus_lane"):
            for shape, w, busonly in self.lanes:
                if (pass_ == "bus_lane") != busonly:
                    continue
                ctx.set_source_rgb(*(TOK["bus_lane"] if busonly else TOK["road"]))
                ctx.set_line_cap(c.LINE_CAP_BUTT)
                for p, q in zip(shape, shape[1:]):
                    ctx.set_line_width(max(1.0, S.stroke_width(p, q, w) * 0.94))
                    ctx.move_to(*S.to_px(*p))
                    ctx.line_to(*S.to_px(*q))
                    ctx.stroke()
        if key != "before":
            # each loading site: an outline around 20 m of its lane, under the vehicles
            on_avenue = key == "after"
            for x, y in (self.fix_rot if key == "fix" else self.change_rot):
                if on_avenue:
                    (ax, ay), (bx, by) = S.to_px(x - 1.8, y + 12), S.to_px(x + 1.8, y - 12)
                else:  # cross street: the lane runs across the corridor
                    (ax, ay), (bx, by) = S.to_px(x - 12, y + 3), S.to_px(x + 12, y - 3)
                rx0, ry0, rw, rh = min(ax, bx) - 3, min(ay, by) - 3, abs(bx - ax) + 6, abs(by - ay) + 6
                ctx.set_source_rgba(*sc["accent"], 0.16)
                self.rounded(ctx, rx0, ry0, rw, rh, 4)
                ctx.fill()
                ctx.set_source_rgb(*sc["accent"])
                ctx.set_line_width(1.5)
                self.rounded(ctx, rx0, ry0, rw, rh, 4)
                ctx.stroke()
        rows = sorted(self.frames[key].get(round(t, 2), []), key=lambda r: r[3] == "bus")  # buses drawn last
        for x, y, ang, typ, _spd, _vid in rows:
            rx_, ry_ = self.rot(x, y)
            if not (self.X0 - 30 <= rx_ <= self.X1 + 30 and self.Y0 - 30 <= ry_ <= self.Y1 + 30):
                continue
            px, py = S.to_px(rx_, ry_)
            a = S.direction_px(ang - self.view.heading_deg)
            ln = max(6.0, self.LEN.get(typ, 4.5) * self.scale)
            wd = max(3.0, (2.4 if typ in self.COLOR else 2.0) * self.scale * self.EXAG * 0.85)
            ctx.save()
            ctx.translate(px, py)
            ctx.rotate(a + math.pi)  # body extends behind the front position
            self.rounded(ctx, 0, -wd / 2, ln, wd, min(2.5, wd / 2))
            ctx.set_source_rgb(*self.COLOR.get(typ, TOK["traffic"]))
            ctx.fill()
            ctx.restore()
        ctx.restore()
        for lbl, sx in self.street_labels:  # beside the cross street, clear of site outlines on it
            self.text(ctx, sx + 12, top + h - 10, lbl, 14, TOK["muted"])

    # ------------------------------------------------------------ chart
    def threshold(self, key):
        if not self.stress:
            return None
        th = [x for x in self.stress[key] if abs(x["traffic_factor"] - self.tf) < 1e-6]
        return th[0]["level"] if th and th[0]["level"] is not None else None

    def draw_chart(self, ctx, top):
        P = self.PAD
        h = self.H - top - 24
        self.card(ctx, P - 16, top, self.W - 2 * P + 32, h)
        if not self.series:
            self.text(ctx, P, top + 40, "Stress-test results not found; run scripts/stress_test.py.", 18, TOK["ink2"])
            return
        ch, fx = self.series
        self.text(ctx, P, top + 34, "Average over the stress test", 22, TOK["ink"], bold=True)
        self.text(ctx, P, top + 58, f"Change in slowest-10% bus trip time vs. no loading, {self.n_seeds} runs per point, "
                                    f"traffic {self.tf:g}x", 16, TOK["ink2"])
        x0, x1 = P + 70, P + 1080
        y0, y1 = top + 84, top + h - 46
        vals = [v for _, v in ch + fx]
        ymin = min(-5.0, math.floor(min(vals) / 10) * 10)
        ymax = max(30.0, math.ceil((max(vals) + 2) / 10) * 10)
        lmax = max(lv for lv, _ in ch)
        X = lambda lv: x0 + (x1 - x0) * math.sqrt(lv / lmax)  # noqa: E731
        Y = lambda v: y1 - (y1 - y0) * (v - ymin) / (ymax - ymin)  # noqa: E731
        ctx.set_line_width(1)
        for v in range(int(math.ceil(ymin / 10) * 10), int(ymax) + 1, 10):
            ctx.set_source_rgb(*(TOK["road_edge"] if v == 0 else TOK["hairline"]))
            ctx.move_to(x0, Y(v))
            ctx.line_to(x1, Y(v))
            ctx.stroke()
            self.text(ctx, x0 - 12, Y(v) + 5, f"{v:+d}%" if v else "0%", 14, TOK["muted"], align="right")
        for lv, _ in ch:
            self.text(ctx, X(lv), y1 + 22, f"{lv:g}", 14, TOK["muted"], align="center")
        self.text(ctx, x1, y1 + 40, "deliveries per hour (square-root scale)", 14, TOK["muted"], align="right")
        lim = self.stress["criterion"]["max_p90_time_increase_pct"]
        ctx.set_source_rgb(*TOK["critical"])
        ctx.set_line_width(1.5)
        ctx.move_to(x0, Y(lim))
        ctx.line_to(x1, Y(lim))
        ctx.stroke()
        self.text(ctx, x0 + 6, Y(lim) - 8, f"reliability limit: +{lim:g}%", 14, TOK["critical"], bold=True)
        # level shown in the panels
        ctx.set_source_rgb(*TOK["muted"])
        ctx.set_line_width(1)
        ctx.move_to(X(self.level), y0)
        ctx.line_to(X(self.level), y1)
        ctx.stroke()
        self.text(ctx, X(self.level) + 6, y0 + 14, f"shown above: {self.level:g}/h", 14, TOK["muted"])
        for pts, col, dash in ((fx, TOK["fix"], [8, 5]), (ch, TOK["delivery"], [])):
            ctx.set_source_rgb(*col)
            ctx.set_line_width(2.5)
            ctx.set_dash(dash)
            ctx.move_to(X(pts[0][0]), Y(pts[0][1]))
            for lv, v in pts[1:]:
                ctx.line_to(X(lv), Y(v))
            ctx.stroke()
            ctx.set_dash([])
            for lv, v in pts:
                ctx.set_source_rgb(*TOK["surface"])
                ctx.arc(X(lv), Y(v), 6, 0, 2 * math.pi)
                ctx.fill()
                ctx.set_source_rgb(*col)
                ctx.arc(X(lv), Y(v), 4, 0, 2 * math.pi)
                ctx.fill()
        # direct labels at the line ends (text in ink, swatch carries identity)
        for (pts, col, lbl) in ((ch, TOK["delivery"], "loading in the bus lane"), (fx, TOK["fix"], "loading on side streets")):
            lv, v = pts[-1]
            ctx.set_source_rgb(*col)
            self.rounded(ctx, x1 + 14, Y(v) - 6, 16, 12, 3)
            ctx.fill()
            self.text(ctx, x1 + 38, Y(v) + 5, f"{lbl}  {v:+.0f}%", 15, TOK["ink"])
        # findings
        fx0 = P + 1340
        tc, tfx = self.threshold("thresholds_change"), self.threshold("thresholds_fix")
        ctx.set_source_rgb(*TOK["delivery"])
        self.rounded(ctx, fx0, top + 92, 6, 64, 3)
        ctx.fill()
        self.text(ctx, fx0 + 18, top + 116, "Loading in the bus lane", 17, TOK["ink2"])
        self.text(ctx, fx0 + 18, top + 150, (f"breaks at ~{tc:.0f}/h" if tc is not None else f"no break up to {lmax:g}/h"),
                  28, TOK["ink"], bold=True)
        ctx.set_source_rgb(*TOK["fix"])
        self.rounded(ctx, fx0, top + 176, 6, 64, 3)
        ctx.fill()
        self.text(ctx, fx0 + 18, top + 200, "Loading on side streets", 17, TOK["ink2"])
        maxfx = max(lv for lv, _ in fx)
        self.text(ctx, fx0 + 18, top + 234, (f"breaks at ~{tfx:.0f}/h" if tfx is not None else f"no break up to {maxfx:g}/h"),
                  28, TOK["ink"], bold=True)
        self.text(ctx, self.W - P, top + h - 14, "Model: SUMO, calibrated to MTA M2/M4 segment speeds (2024 to 2025); "
                  "October 2025 peak inputs. Proposal is hypothetical.", 13, TOK["muted"], align="right")

    # ------------------------------------------------------------ frame
    def draw(self, ctx, t):
        ctx.set_source_rgb(*TOK["page"])
        ctx.paint()
        self.draw_header(ctx, t)
        before_avg, _ = self.avg_time("before", t)
        top = self.HEADER_H + 10
        for key in RUN_NAMES:
            self.draw_panel(ctx, key, top, t, before_avg)
            top += self.ROW_HEAD + self.STRIP_H + self.ROW_GAP
        self.draw_chart(ctx, top)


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
                    args.t0, args.t1, args.step)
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
