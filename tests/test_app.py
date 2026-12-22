"""The web app: request checks, side-street choice, results, jobs, and HTTP."""

from __future__ import annotations

import gzip
import http.client
import json
import threading
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest

from citylab.app import runner
from citylab.app.corridors import (
    Block, Corridor, CorridorError, Frame, SideStreet, crossing_name, load_corridor, proposed_change,
    short_street, side_street_change,
)
from citylab.app.runner import Request, SweepAdapter, TestStore, headline, pack_replay, summarise
from citylab.app.server import make_server
from citylab.scenario import LOADING_RATE_INPUT, Scenario, SimulationResult
from citylab.stress import StressRow
from citylab.sumo_env import find_binary

E70 = SideStreet("e70_0", "E 70 St", 135.0, False)
E64 = SideStreet("e64_0", "E 64 St", 135.0, True)


def corridor():
    """Synthetic five-block street running east; block c has a bus stop."""
    blocks = [Block("a", "E 71 St", "E 70 St", 70.0, 0, E70, ("a",)), Block("b", "E 70 St", "E 69 St", 70.0, 0, None, ("b",)),
              Block("c", "E 69 St", "E 68 St", 70.0, 1, None, ("c",)), Block("d", "E 68 St", "E 67 St", 30.0, 0, None, ("d",)),
              Block("e", "E 67 St", "E 64 St", 70.0, 0, E64, ("e",))]
    centers = {b.edge: [(70.0 * i, 0.0), (70.0 * i + b.length, 0.0)] for i, b in enumerate(blocks)}
    return Corridor("M2_M4_5AV_SB", SimpleNamespace(bus_route_edges=("a", "b", "c", "d", "e")), Frame((0, 0), 1, 0), blocks,
                    {"params": {"background_scale": 0.3}}, None, {}, {}, centers)


def raw(**kw):
    return {"corridor": "M2_M4_5AV_SB", "blocks": ["b", "a"], "level": 36, "minutes": 10, "period": "peak",
            "traffic": 3.33, "precision": "quick", **kw}


# ------------------------------------------------------------ corridors
def test_street_names():
    assert short_street("East 70th Street") == "E 70 St"
    assert short_street("Madison Avenue") == "Madison Av"
    assert crossing_name(["East 58th Street", "West 58th Street"]) == "58 St"
    assert crossing_name(["65th Street Transverse", "East 66th Street"]) == "E 66 St"
    assert crossing_name([]) == ""


def test_frame_puts_travel_right_and_curb_side_positive():
    south = Frame.between((0, 100), (0, 0))
    assert south.to((0, 40)) == pytest.approx((60, 0))
    assert south.to((-5, 100)) == pytest.approx((0, 5))  # west is on the right when heading south
    assert south.heading(180) == pytest.approx(0)
    assert south.heading(270) == pytest.approx(90)


def test_alternative_has_as_many_spots_as_the_proposal():
    c = corridor()
    chosen = [c.blocks[i] for i in (0, 1, 4)]
    change = proposed_change(chosen, 10)
    alt, used = side_street_change(c.blocks, chosen, 10)
    assert len(alt.sites) == len(change.sites) == 3
    assert [u["name"] for u in used] == ["E 70 St", "E 64 St"]
    assert [u["spots"] for u in used] == [[20.0, 32.0], [20.0]]
    assert alt.duration_s == 600


def test_alternative_falls_back_to_the_nearest_side_street():
    c = corridor()
    _, used = side_street_change(c.blocks, [c.blocks[1]], 10)
    assert [u["name"] for u in used] == ["E 70 St"]


def test_alternative_without_any_side_street():
    b = Block("x", "A", "B", 70.0, 0, None)
    with pytest.raises(CorridorError, match="no side street"):
        side_street_change([b], [b], 10)


# ------------------------------------------------------------ requests
def test_request_puts_blocks_in_street_order_and_adds_its_level():
    q = Request.parse(raw(), corridor())
    assert q.blocks == ("a", "b")
    assert q.levels == (12, 24, 36, 48, 96, 144)
    assert q.n_runs == 4 * 13


@pytest.mark.parametrize("change, message", [
    ({"blocks": []}, "at least one block"), ({"blocks": "a"}, "Choose blocks"), ({"blocks": ["zz"]}, "unknown block"),
    ({"blocks": ["c"]}, "bus stop"), ({"blocks": ["d"]}, "too short"), ({"level": 0}, "1 to 144"),
    ({"level": 2.5}, "whole number"), ({"level": True}, "whole number"), ({"level": float("nan")}, "whole number"),
    ({"level": float("inf")}, "whole number"), ({"minutes": None}, "2 to 30"), ({"period": "night"}, "Time of day"),
    ({"traffic": 9}, "traffic"), ({"precision": "max"}, "Precision"),
])
def test_request_rejects(change, message):
    with pytest.raises(CorridorError, match=message):
        Request.parse(raw(**change), corridor())


# ------------------------------------------------------------ simulation helpers
class FakeAdapter:
    def __init__(self):
        self.calls = []

    def is_available(self):
        return True

    def apply_curb_change(self, change):
        return self

    def run(self, scenario, params):
        self.calls.append((scenario.inputs[LOADING_RATE_INPUT], scenario.seed))
        return SimulationResult(5.0, 1, {})


def test_sweep_adapter_shares_baseline_counts_runs_and_cancels():
    inner, count, cancel = FakeAdapter(), [], threading.Event()
    base = SweepAdapter(inner, lambda: count.append(1), cancel)
    for ch in ("curb", "side"):
        a = base.apply_curb_change(ch)
        for level in (0.0, 12.0):
            a.run(Scenario("c", ch, {LOADING_RATE_INPUT: level}, 0), {})
    assert inner.calls == [(0.0, 0), (12.0, 0), (12.0, 0)]
    assert len(count) == 3
    cancel.set()
    with pytest.raises(runner.Cancelled):
        base.run(Scenario("c", "x", {LOADING_RATE_INPUT: 1.0}, 0), {})


def test_pack_replay():
    # x, y, angle, type, speed, id: a bus crossing the window, and a car outside it
    frames = {t: [(x, 0.0, 90.0, "bus", 5.0, "b1"), (500.0, 0.0, 90.0, "background", 5.0, "far")]
              for t, x in ((0.0, -15.0), (2.0, 10.0), (4.0, 50.0), (6.0, 115.0))}
    out = pack_replay(frames, corridor(), 0.0, 100.0)
    assert out["types"] == [0]
    assert out["frames"][1] == [0, 100, 0, 0]
    assert out["passages"] == [[2.0, 4.0]]


def _rows(speeds, p90s, served, levels=(0, 12, 24, 36)):
    def runs(p90):  # three seeds, a mile per trip
        return tuple(SimulationResult(5.0, 20, {"trip_durations_s": [p90 + k] * 20, "trip_lengths_m": [1609.344] * 20}) for k in range(3))

    return [StressRow(3.33, float(lv), 60, s, p, 0.3, 10.0, 0.05, {}, d, runs(p))
            for lv, s, p, d in zip(levels, speeds, p90s, served)]


def test_summarise_and_headline():
    c, q = corridor(), Request.parse(raw(), corridor())
    chosen = [c.block(e) for e in q.blocks]
    change = proposed_change(chosen, 10)
    alt, used = side_street_change(c.blocks, chosen, 10)
    rows = {"curb": _rows((5, 4.8, 4.6, 4.4), (800, 900, 940, 1000), (0, 12, 24, 30)),
            "side": _rows((5, 5, 5, 5), (800, 800, 800, 820), (0, 12, 14, 15))}
    s = summarise(c, q, rows, change, alt, used)
    curb = s["options"]["curb"]
    assert curb["breaks_here"] and 24 < curb["limit"] < 36
    assert curb["slow_trip_change_pct"] == 25.0
    assert curb["capacity_per_h"] == 12
    lo, hi = curb["limit_range"]
    assert 0 < lo <= hi <= 36 and curb["share_breaking"] == 1
    assert s["options"]["side"]["limit_range"] == [None, None]
    assert curb["curve"][0]["slow_trip_range"] == [0, 0]
    assert s["options"]["side"]["limit"] is None
    assert "become unreliable" in s["headline"] and f"about {curb['limit']}" in s["headline"]
    assert "15 an hour instead of 30" in s["alternative"]
    json.dumps(s, allow_nan=False)


def test_unfinished_trips_count_as_unreliable():
    c, q = corridor(), Request.parse(raw(), corridor())
    chosen = [c.block(e) for e in q.blocks]
    alt, used = side_street_change(c.blocks, chosen, 10)
    fine = _rows((5, 5, 5, 5), (800,) * 4, (0, 12, 12, 12))
    jammed = fine[:3] + [replace(fine[3], n_trips=50)]
    s = summarise(c, q, {"curb": jammed, "side": fine}, proposed_change(chosen, 10), alt, used)
    assert s["options"]["curb"]["breaks_here"] and not s["options"]["side"]["breaks_here"]
    assert "10 of 60 trips did not finish" in s["headline"]


def test_headline_when_buses_cope():
    q = Request.parse(raw(level=12), corridor())
    opt = {"breaks_here": False, "limit": 22, "served_per_h": 12.0}
    s = {"options": {"curb": opt, "side": {**opt, "limit": None}}, "side_streets": [{"name": "E 70 St"}], "max_level": 144}
    first, second = headline(q, s)
    assert first == "Buses cope with 12 deliveries an hour. They become unreliable at about 22."
    assert second == "Moving the deliveries to E 70 St also keeps buses reliable at this level."
    close = {**opt, "limit_range": [10, 30]}
    assert "likely between 10 and 30" in headline(q, {**s, "options": {"curb": close, "side": opt}})[0]
    assert "10 or more" in headline(q, {**s, "options": {"curb": {**close, "limit_range": [10, None]}, "side": opt}})[0]
    opt["limit"] = None
    assert "every level tested up to 144" in headline(q, s)[0]


# ------------------------------------------------------------ jobs and server
def wait_for(fn, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if fn():
            return
        time.sleep(0.01)
    raise AssertionError("timed out")


def fake_run(c, req, update, cancel):
    update(stage="replay", replay={"frames": []})
    update(stage="sweep", done=1)
    return {"headline": "ok"}, {}


def test_store_saves_finished_tests(tmp_path):
    store = TestStore(tmp_path, lambda cid: corridor(), fake_run)
    tid = store.submit(raw())
    wait_for(lambda: store.get(tid)["status"] == "done")
    store.shutdown()
    again = TestStore(tmp_path, lambda cid: corridor(), fake_run)
    assert again.get(tid)["result"] == {"headline": "ok"}
    assert json.loads(gzip.decompress(again.replay(tid))) == {"frames": []}
    assert [t["headline"] for t in again.list()] == ["ok"]
    assert again.get("../../etc/passwd") is None and again.replay("..") is None
    again.shutdown()


def test_store_cancel_and_failure(tmp_path, capsys):
    started = threading.Event()

    def slow(c, req, update, cancel):
        if req.level == 1:
            raise RuntimeError("SUMO failed: boom")
        started.set()
        assert cancel.wait(5)
        raise runner.Cancelled

    store = TestStore(tmp_path, lambda cid: corridor(), slow)
    first, queued, bad = store.submit(raw()), store.submit(raw()), store.submit(raw(level=1))
    assert started.wait(5)
    assert store.get(queued)["status"] == "queued"
    assert store.cancel(queued) and store.cancel(first)
    wait_for(lambda: store.get(bad)["status"] == "failed")
    assert store.get(first)["status"] == store.get(queued)["status"] == "cancelled"
    assert "boom" in store.get(bad)["error"]
    assert not store.cancel(first)
    assert store.list() == []
    store.shutdown()


@pytest.fixture
def call(tmp_path):
    server = make_server(0, tmp_path, lambda cid: corridor(), fake_run)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def request(method, path, body=None, **headers):
        con = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        con.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
        res = con.getresponse()
        data = res.read()
        con.close()
        return res.status, res.headers, data

    yield request
    server.shutdown()
    server.store.shutdown()
    server.server_close()


def test_server_runs_a_test(call):
    status, _, data = call("POST", "/api/tests", json.dumps(raw()), Content_Type="application/json")
    assert status == 201
    tid = json.loads(data)["id"]
    wait_for(lambda: json.loads(call("GET", f"/api/tests/{tid}")[2])["status"] == "done")
    status, headers, data = call("GET", f"/api/tests/{tid}/replay")
    assert status == 200 and headers["Content-Encoding"] == "gzip" and json.loads(gzip.decompress(data)) == {"frames": []}
    assert len(json.loads(call("GET", "/api/tests")[2])) == 1


def test_server_serves_the_page(call):
    for path, kind in (("/", "text/html"), ("/app.js", "text/javascript"), ("/app.css", "text/css"), ("/overpass.woff2", "font/woff2")):
        status, headers, data = call("GET", path)
        assert status == 200 and headers["Content-Type"].startswith(kind) and data


def test_server_rejects_bad_requests(call):
    post = {"Content_Type": "application/json"}
    assert call("POST", "/api/tests", json.dumps(raw(level=999)), **post)[0] == 400
    assert call("POST", "/api/tests", "{", **post)[0] == 400
    assert call("POST", "/api/tests", "[]", **post)[0] == 400
    assert call("POST", "/api/tests", json.dumps(raw()), Content_Type="text/plain")[0] == 415
    assert call("GET", "/../server.py")[0] == 404
    assert call("GET", "/api/tests/nope")[0] == 404
    assert call("GET", "/", Host="evil.example")[0] == 403
    assert call("POST", "/api/tests", json.dumps(raw()), Origin="http://evil.example", **post)[0] == 403


# ------------------------------------------------------------ real corridor and SUMO
def real(cid):
    pytest.importorskip("sumolib")
    try:
        return load_corridor(cid)
    except CorridorError as exc:  # networks and calibrations are built locally, not committed
        pytest.skip(str(exc))


@pytest.mark.parametrize("cid", ["M2_M4_5AV_SB", "M2_M4_MADISON_NB"])
def test_real_corridor_blocks(cid):
    c = real(cid)
    labels = [b.label for b in c.blocks]
    assert len(labels) == len(set(labels))
    assert [e for b in c.blocks for e in b.parts] == list(c.spec.bus_route_edges)
    assert sum(not b.blocked_reason for b in c.blocks) >= 10
    json.dumps(c.payload(), allow_nan=False)


@pytest.mark.skipif(find_binary("sumo") is None, reason="SUMO not installed")
def test_real_run(monkeypatch):
    c = real("M2_M4_5AV_SB")
    monkeypatch.setitem(runner.PRECISION, "quick", {"levels": (), "seeds": 2})
    free = [b.edge for b in c.blocks if not b.blocked_reason]
    q = Request.parse(raw(blocks=free[:2], level=12), c)
    seen = []
    result, rep = runner.run_test(c, q, lambda **kw: seen.append(kw), threading.Event())
    assert seen[-1]["done"] == q.n_runs == 6
    assert result["options"]["curb"]["served_per_h"] > 0
    assert set(rep["runs"]) == {"today", "curb", "side"}
    assert all(len(r["frames"]) == 901 and r["passages"] for r in rep["runs"].values())
    json.dumps([result, rep], allow_nan=False)
