"""The M2/M4 corridor template parses under the corridors.csv schema.

Only the corridor row exists. Route speeds and scenario inputs for this
corridor are TODO and are deliberately not present.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from citylab.data import Phase
from citylab.data.loader import _load_corridors

TEMPLATE = Path(__file__).parent / "fixtures" / "ace_m2_m4_template.csv"


def test_template_row_parses():
    (c,) = _load_corridors(TEMPLATE)
    assert c.corridor_id == "M2_M4_5AV_MADISON"
    assert c.route_ids == ("M2", "M4")
    assert c.camera_start == date(2025, 5, 19)
    assert c.enforcement_start == date(2025, 7, 18)
    assert c.sumo_config is None
    assert "ki2b-sg5y" in c.source
    assert "https://www.mta.info/press-release/automated-camera-enforcement-fines-begin-july-18-two-manhattan-bus-routes" in c.source


def test_template_phases():
    (c,) = _load_corridors(TEMPLATE)
    assert c.phase_of("2025-04") is Phase.PRE
    # cameras from 2025-05-19 and fines from 2025-07-18 leave May to July as transition
    for m in ("2025-05", "2025-06", "2025-07"):
        assert c.phase_of(m) is Phase.TRANSITION
    assert c.phase_of("2025-08") is Phase.POST
