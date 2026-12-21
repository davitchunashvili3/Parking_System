import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from conftest import moment

import parking
from parking import i18n, service

TARIFFS = [{"start_hour": 0, "price": 50, "vip_price": 150}, {"start_hour": 8, "price": 200, "vip_price": 400},
           {"start_hour": 20, "price": 100, "vip_price": 200}]


def booking(**changes):
    return {"plate": "ZZ-100-ZZ", "building": "A", "category": "standard", "starts": moment(60), "minutes": 120} | changes


def book(client, **changes):
    return client.post("/api/bookings", json=booking(**changes))


def arrive(client, plate, minutes=0):
    return client.post("/api/arrive", json={"plate": plate, "building": "A", "at": moment(minutes)})


def error(response, key):
    return response.status_code == 400 and response.json["error"] == i18n.table("en")[key]


# --- Fees


@pytest.mark.parametrize(("start", "end", "vip", "expected"), [
    pytest.param("2026-01-01T10:00", "2026-01-01T11:00", False, 200, id="one band"),
    pytest.param("2026-01-01T07:30", "2026-01-01T08:30", False, 125, id="across bands"),
    pytest.param("2026-01-01T19:00", "2026-01-02T09:00", False, 200 + 400 + 400 + 200, id="overnight"),
    pytest.param("2026-01-01T10:00", "2026-01-01T10:30", True, 200, id="vip"),
    pytest.param("2026-01-01T10:00", "2026-01-01T10:00", False, 0, id="no time"),
    pytest.param("2026-01-01T00:00", "2026-01-01T00:01", False, 1, id="rounds up to a tetri"),
])
def test_fee(start, end, vip, expected):
    total, parts = service.fee(TARIFFS, datetime.fromisoformat(start), datetime.fromisoformat(end), vip)
    assert total == expected
    assert sum(p["minutes"] for p in parts) == (datetime.fromisoformat(end) - datetime.fromisoformat(start)) / timedelta(minutes=1)


@pytest.mark.parametrize("bands", [
    None, [], "x", [{"start_hour": 8, "price": 1, "vip_price": 1}],
    [{"start_hour": 0, "price": -1, "vip_price": 1}], [{"start_hour": 0, "price": 1, "vip_price": 1}] * 2,
])
def test_bad_tariffs_are_refused_and_change_nothing(client, bands):
    before = client.get("/api/tariffs").json
    assert error(client.put("/api/tariffs", json={"bands": bands}), "err_tariff")
    assert client.get("/api/tariffs").json == before


def test_tariffs_can_be_changed(client):
    assert client.put("/api/tariffs", json={"bands": TARIFFS}).json == TARIFFS


# --- Bookings


def test_booking_takes_the_nearest_free_bay_and_shows_as_reserved(client):
    r = book(client).json
    spot = next(s for s in client.get("/api/dashboard").json["spots"] if s["id"] == r["spot_id"])
    assert (spot["status"], spot["plate"], spot["category"]) == ("reserved", "ZZ100ZZ", "standard")


@pytest.mark.parametrize(("changes", "key"), [
    ({"plate": "!"}, "err_plate"), ({"building": "Z"}, "err_building"), ({"category": "boat"}, "err_category"),
    ({"starts": "soon"}, "err_time"), ({"starts": None}, "err_time"), ({"starts": moment(-60)}, "err_start"),
    ({"starts": moment(61 * 1440)}, "err_start"), ({"minutes": 5}, "err_duration"), ({"minutes": "x"}, "err_duration"),
    ({"category": "vip"}, "err_permit"), ({"plate": "BL000CK"}, "err_blocked"),
])
def test_bad_bookings(client, changes, key):
    assert error(book(client, **changes), key)


def test_no_bay_is_ever_booked_twice(client, con):
    vip = con.execute("SELECT count(*) FROM spot WHERE category = 'vip'").fetchone()[0]
    con.execute("UPDATE reservation SET status = 'cancelled'")
    later = {"category": "vip", "starts": moment(3000)}
    for i in range(vip):
        client.post("/api/vehicles", json={"plate": f"VV10{i}VV", "vip": True})
        assert book(client, plate=f"VV10{i}VV", **later).status_code == 200
    assert error(book(client, plate="VI777PP", **later), "err_full")
    bays = [r["spot_id"] for r in client.get("/api/bookings").json]
    assert len(bays) == len(set(bays)) == vip


def test_one_car_cannot_book_overlapping_times(client):
    assert book(client).status_code == 200
    assert error(book(client, starts=moment(120)), "err_double_booking")
    assert book(client, starts=moment(180)).status_code == 200


def test_cancel_only_once(client):
    url = f"/api/bookings/{book(client).json['id']}"
    assert client.delete(url).status_code == 200
    assert error(client.delete(url), "err_booking")


def test_optimise_shortens_the_walk_and_keeps_every_rule(client, con):
    r = client.post("/api/optimize", json={}).json
    assert r["after"] < r["before"]
    assert client.post("/api/optimize", json={}).json["before"] == r["after"]
    bookings = client.get("/api/bookings").json
    category = dict(con.execute("SELECT id, category FROM spot").fetchall())
    for i, a in enumerate(bookings):
        assert category[a["spot_id"]] == a["category"]
        assert not any(a["spot_id"] == b["spot_id"] and service.optimization.overlaps(a, b) for b in bookings[:i])


# --- Gate


@pytest.mark.parametrize("delta", [-90, -10, 0, 10])
def test_arrival_is_compared_with_the_booking(client, at, delta):
    r = book(client, starts=moment(110)).json
    at(110 + delta)
    d = arrive(client, "ZZ100ZZ", 110 + delta).json
    assert (d["reason"], d["spot_id"], d["delta_minutes"]) == ("admit_reserved", r["spot_id"], delta)


def test_booking_is_released_after_the_hold_time(client, at):
    r = book(client).json
    at(60 + r["hold_minutes"])
    assert r["id"] in [b["id"] for b in client.get("/api/bookings").json]
    at(61 + r["hold_minutes"])
    assert r["id"] not in [b["id"] for b in client.get("/api/bookings").json]
    assert arrive(client, "ZZ100ZZ", 61 + r["hold_minutes"]).json["reason"] == "admit_assigned"


def test_taken_bay_is_replaced(client, con):
    r = book(client).json
    con.execute("INSERT INTO session(plate, spot_id, entered) VALUES ('OV111ER', ?, ?)", (r["spot_id"], moment(-200)))
    d = arrive(client, "ZZ100ZZ", 60).json
    assert d["admitted"] and d["spot_id"] != r["spot_id"]


@pytest.mark.parametrize(("plate", "category"), [("VI777PP", "vip"), ("AC123SS", "disabled"), ("EV555EV", "ev"), ("AA111AA", "standard")])
def test_permits_decide_the_bay_type(client, con, plate, category):
    con.execute("UPDATE reservation SET status = 'cancelled'")
    con.execute("DELETE FROM session WHERE exited IS NULL")
    assert arrive(client, plate).json["category"] == category


def test_blocked_and_full(client, con):
    d = arrive(client, "BL000CK").json
    assert (d["admitted"], d["reason"]) == (False, "deny")
    for i, (bay, category) in enumerate(service.available(con, datetime.fromisoformat(moment()), datetime.fromisoformat(moment(120))).items()):
        if category == "standard":
            con.execute("INSERT INTO session(plate, spot_id, entered) VALUES (?, ?, ?)", (f"FULL{i}", bay, moment()))
    d = arrive(client, "AA111AA").json
    assert (d["admitted"], d["reason"]) == (False, "no_space")


def test_a_car_from_the_future_does_not_get_a_taken_bay(client, con):
    taken = {r[0] for r in con.execute("SELECT spot_id FROM session WHERE exited IS NULL")}
    assert arrive(client, "AA111AA", 20 * 60).json["spot_id"] not in taken


def test_full_visit(client):
    d = arrive(client, "AA-111-AA").json
    assert error(arrive(client, "AA111AA"), "err_inside")
    bill = client.get("/api/bill", query_string={"plate": "aa111aa", "at": moment(150)}).json
    assert bill["fee"] == 2 * 200 + 75  # 12:00-14:00 at 2.00, then half an hour at 1.50
    leave = {"plate": "AA111AA", "at": moment(150)}
    assert error(client.post("/api/leave", json=leave | {"paid": 1}), "err_fee_changed")
    assert error(client.post("/api/leave", json=leave), "err_fee_changed")
    assert client.post("/api/leave", json=leave | {"paid": bill["fee"]}).status_code == 200
    assert next(s for s in client.get("/api/dashboard").json["spots"] if s["id"] == d["spot_id"])["status"] == "free"
    assert error(client.post("/api/leave", json=leave | {"paid": bill["fee"]}), "err_not_inside")


@pytest.mark.parametrize(("minutes", "key"), [(-10, "err_exit_time"), (3 * 1440, "err_gate_time")])
def test_impossible_exit_times(client, minutes, key):
    arrive(client, "AA111AA")
    assert error(client.get("/api/bill", query_string={"plate": "AA111AA", "at": moment(minutes)}), key)


# --- Everything else


def test_forecast_beats_last_week(client):
    f = client.get("/api/forecast").json
    assert len(f["points"]) == 24 and f["points"][0]["at"] == moment(60)
    assert f["error"] < f["baseline"]


def test_bay_type_can_be_changed(client):
    assert client.put("/api/spots/B3", json={"category": "vip"}).status_code == 200
    assert next(s for s in client.get("/api/dashboard").json["spots"] if s["id"] == "B3")["category"] == "vip"
    assert error(client.put("/api/spots/X9", json={"category": "vip"}), "err_spot")


def test_assistant_answers_from_live_data(client, con):
    plate, spot = con.execute("SELECT plate, spot_id FROM session WHERE exited IS NULL").fetchone()
    a = client.post("/api/chat", json={"message": f"where is {plate}"}).json
    assert spot in a["reply"] and a["link"]["url"] == f"/?spot={spot}"
    a = client.post("/api/chat", json={"message": "რა ღირს 2 საათი?"}).json
    assert "4.00" in a["reply"] and "საათი" in a["reply"]
    for message in ("", " ", "x" * 301, None, 5):
        assert error(client.post("/api/chat", json={"message": message}), "err_message")


@pytest.mark.parametrize("message", ["free spots", "book tomorrow at 10", "when is it quiet", "will it be busy tomorrow at 10",
                                     "cancel my reservation GO101OD", "cancel my reservation", "help", "qwerty zxcv"])
def test_every_answer_can_be_written(client, message):
    reply = client.post("/api/chat", json={"message": message}).json["reply"]
    assert reply and "{" not in reply


def test_plate_upload(client):
    photo = Path(parking.__file__).parent / "static/samples/KA482TV.jpg"
    assert client.post("/api/plate", data={"photo": photo.open("rb")}).json["plate"] == "KA482TV"
    assert error(client.post("/api/plate"), "err_image")


def test_changes_need_json(client):
    assert client.post("/api/bookings", data=booking()).status_code == 415
    assert client.post("/api/bookings", json=[]).status_code == 400


@pytest.mark.parametrize("lang", i18n.LANGUAGES)
@pytest.mark.parametrize("path", parking.PAGES)
def test_pages(client, path, lang):
    assert client.get(f"/lang/{lang}?back={path}").location == f"/{path}"
    page = client.get(f"/{path}")
    assert page.status_code == 200 and f'<html lang="{lang}">' in page.text


def test_language_link_cannot_redirect_elsewhere(client):
    assert client.get("/lang/en?back=/evil.example").location == "/"
    assert client.get("/nothing").status_code == 404


def test_scripts_only_use_existing_translations():
    for script in (Path(parking.__file__).parent / "static").glob("*.js"):
        used = set(re.findall(r"\bt\.(\w+)", script.read_text(encoding="utf-8")))
        assert used <= i18n.STRINGS.keys(), script.name
