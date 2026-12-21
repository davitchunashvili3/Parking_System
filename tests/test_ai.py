import itertools
from datetime import datetime
from io import BytesIO
from pathlib import Path
from random import Random

import numpy as np
import pytest
from PIL import Image

from parking.ai import (
    knowledge,
    learning,
    neural,
    nlp,
    optimization,
    search,
    uncertainty,
)
from parking.lot import BAYS, CELLS, GATE

# --- Search


@pytest.mark.parametrize("bay", BAYS)
def test_astar_is_optimal_and_never_worse_than_bfs(bay):
    goal = BAYS[bay]
    astar, bfs = (search.find_route(goal, strategy=s) for s in ("astar", "bfs"))
    cheapest = {GATE: 0}  # Bellman-Ford as an independent check
    for _ in CELLS:
        for cell, cost in list(cheapest.items()):
            for nxt in search._neighbours(cell, goal):
                new = cost + search.COST.get(CELLS[nxt], 1)
                if cell != goal and new < cheapest.get(nxt, 1e9):
                    cheapest[nxt] = new
    assert astar["cost"] == cheapest[goal] <= bfs["cost"]
    assert astar["path"][0] == GATE and astar["path"][-1] == goal
    assert all(abs(a[0] - b[0]) + abs(a[1] - b[1]) == 1 for a, b in itertools.pairwise(astar["path"]))


def test_astar_avoids_a_crossing_that_bfs_drives_over():
    crossing = next(cell for cell, ch in CELLS.items() if ch == "~")
    worse = [b for b, cell in BAYS.items()
             if search.find_route(cell, strategy="bfs")["cost"] > search.find_route(cell)["cost"]]
    assert "B3" in worse  # the example the AI page opens with
    assert all(crossing not in search.find_route(BAYS[b])["path"] for b in worse)


def test_unreachable_goal():
    assert search.find_route((-5, -5)) is None


# --- Knowledge


@pytest.mark.parametrize(("facts", "conclusion", "expected"), [
    pytest.param({"blocked", "walk_in", "standard_free"}, "deny", True, id="blocked is refused"),
    pytest.param({"blocked", "walk_in", "standard_free"}, "admit_assigned", False, id="blocked gets no bay"),
    pytest.param({"not_blocked", "walk_in", "standard_free"}, "admit_assigned", True, id="walk-in"),
    pytest.param({"not_blocked", "walk_in", "vip_free"}, "admit_assigned", False, id="VIP bay without permit"),
    pytest.param({"not_blocked", "walk_in", "vip_free", "vip_permit"}, "admit_assigned", True, id="VIP permit"),
    pytest.param({"not_blocked", "has_reservation", "reserved_spot_free"}, "admit_reserved", True, id="booking"),
    pytest.param({"not_blocked", "has_reservation", "reserved_spot_busy", "standard_free"}, "admit_assigned", True, id="booked bay taken"),
])
def test_rules(facts, conclusion, expected):
    known, fired = knowledge.infer(facts)
    assert (conclusion in known) is expected
    seen = set(facts)
    for step in fired:  # every step must follow from what was known before it
        assert seen.issuperset(step["if"])
        seen.add(step["then"])


# --- Uncertainty


def test_tables_are_probabilities():
    for variable, table in uncertainty.CPT.items():
        parents = [uncertainty.VALUES[p] for p in uncertainty.PARENTS[variable]]
        assert set(table) == set(itertools.product(*parents))
        assert all(sum(row) == pytest.approx(1) and len(row) == len(uncertainty.VALUES[variable]) for row in table.values())


def test_inference_matches_hand_calculation():
    # P(heavy) = .25*.4*.9 + .25*.6*.45 + .75*.4*.65 + .75*.6*.15
    assert uncertainty.query("traffic", {})["heavy"] == pytest.approx(0.42)
    # Bayes' rule backwards: P(rain | heavy) = (.25*.4*.9 + .25*.6*.45) / .42
    assert uncertainty.query("rain", {"traffic": "heavy"})["yes"] == pytest.approx(0.1575 / 0.42)


def test_unreliable_drivers_are_held_for_less_time():
    hold = {h: uncertainty.hold_minutes(uncertainty.query("arrival", {"history": h})) for h in ("good", "unknown", "poor")}
    assert 10 <= hold["poor"] < hold["unknown"] < hold["good"] <= 60


# --- Optimization


def test_annealing_finds_the_best_assignment_and_keeps_constraints():
    rng = Random(3)
    bays = list(range(5))
    cost = {(bay, who): rng.randrange(1, 20) for bay in bays for who in range(4)}
    bookings = [{"id": i, "spot_id": i, "building": i, "starts": "10", "ends": "12"} for i in range(4)]
    result = optimization.anneal(bookings, {i: bays for i in range(4)}, lambda bay, who: cost[bay, who])
    best = min(sum(cost[bay, who] for who, bay in enumerate(p)) for p in itertools.permutations(bays, 4))
    assert result["after"] == best <= result["before"]
    assert len(set(result["assignment"].values())) == 4


def test_annealing_with_nothing_to_do():
    assert optimization.anneal([], {}, None)["after"] == 0


# --- Machine learning


def test_occupancy_counts_cars_at_each_full_hour():
    sessions = [{"entered": "2026-01-01T09:30", "exited": "2026-01-01T11:00"}, {"entered": "2026-01-01T10:00", "exited": None}]
    _, counts = learning.hourly_occupancy(sessions, datetime(2026, 1, 1, 12, 30))
    assert counts.tolist()[9:] == [0, 2, 1, 1]


def test_forecast_needs_history():
    assert learning.forecast([], datetime(2026, 1, 1), 10) is None
    assert learning.forecast([{"entered": "2026-01-01T09:30", "exited": None}], datetime(2026, 1, 2), 10) is None


# --- Neural network


@pytest.mark.parametrize("plate", ["VI777PP", "GO101OD", "BL000CK", "KA482TV"])
def test_reads_sample_plates(plate):
    photo = Path(neural.__file__).parents[1] / f"static/samples/{plate}.jpg"
    assert neural.read_plate(photo.read_bytes())["plate"] == plate


@pytest.mark.parametrize("seed", range(16))
def test_no_plate_in_noise(seed):
    out = BytesIO()
    Image.fromarray(np.random.default_rng(seed).integers(0, 255, (300, 400), np.uint8)).save(out, "PNG")
    assert neural.read_plate(out.getvalue()) is None


def test_not_a_picture():
    with pytest.raises(ValueError):
        neural.read_plate(b"not a picture")


def test_a_very_tall_photo_is_not_enlarged(monkeypatch):
    # Widening a 1x1600 strip to 800 px would take 4 GB. This one stays small even if the check is lost.
    monkeypatch.setattr(neural.ndimage, "uniform_filter", lambda *_: pytest.fail("the strip was processed"))
    out = BytesIO()
    Image.new("L", (20, 1600)).save(out, "PNG")
    assert neural.read_plate(out.getvalue()) is None


# --- NLP: none of these phrases are in the training examples

NOW = datetime(2026, 12, 22, 12, 0)


@pytest.mark.parametrize(("message", "intent"), [
    ("რამდენი ადგილია თავისუფალი ახლა?", "free_spots"), ("is there anywhere to park", "free_spots"),
    ("ორი საათი რამდენი ღირს", "price"), ("how much would 4 hours be", "price"),
    ("დაჯავშნა ხვალისთვის 9:30", "book"), ("reserve me something for tomorrow morning", "book"),
    ("სად დგას GO-101-OD", "find_car"), ("მანქანა სად მიდგას", "find_car"), ("has my car been parked", "find_car"),
    ("როდის ჯობს მისვლა", "forecast"), ("როგორი დატვირთვა იქნება საღამოს", "forecast"),
    ("გაუქმება მინდა ჯავშნის NO404SH", "cancel"), ("გამარჯობა როგორ ხარ", "help"),
    ("what's the weather in Paris", "unknown"), ("კარტოფილი და ხახვი", "unknown"), ("რა ამინდია ბათუმში", "unknown"), ("", "unknown"),
])
def test_intents(message, intent):
    assert nlp.parse(message, NOW)["intent"] == intent


@pytest.mark.parametrize(("message", "entities"), [
    ("დამიჯავშნე ვიპ ადგილი ხვალ 10 საათზე 2 საათით ბიბლიოთეკასთან", {"at": "2026-12-23T10:00", "minutes": 120, "category": "vip", "building": "B"}),
    ("book aa-123-bb tomorrow at 3 pm for two hours", {"plate": "AA123BB", "at": "2026-12-23T15:00", "minutes": 120}),
    ("ორშაბათს 9:30", {"at": "2026-12-28T09:30"}), ("შაბათს", {"at": "2026-12-26T10:00"}),
    ("day after tomorrow at 12 am", {"at": "2026-12-24T00:00"}), ("ზეგ ორ საათზე", {"at": "2026-12-24T14:00"}),
    ("at 9", {"at": "2026-12-23T09:00"}), ("half an hour", {"minutes": 30}), ("parking for 45 min", {"minutes": 45}),
])
def test_entities(message, entities):
    assert nlp.parse(message, NOW)["entities"] == entities
