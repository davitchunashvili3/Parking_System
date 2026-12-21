"""Car park operations. Every rule about bays, bookings, visits and money lives here."""

import re
from datetime import datetime, timedelta

from .ai import knowledge, learning, optimization, search, uncertainty
from .db import now as clock
from .db import text, write
from .lot import BAYS, BUILDINGS, CATEGORIES, walk

SOON = timedelta(minutes=60)       # a bay booked within the hour is shown as reserved
VISIT = timedelta(hours=2)         # assumed length of an unannounced visit
EARLY = timedelta(hours=2)         # a booking is recognised at the gate up to two hours ahead
PEAK_HOURS = range(9, 12), range(17, 19)


class Problem(ValueError):
    """A request the car park cannot fulfil. `key` is a translation key."""

    def __init__(self, key):
        super().__init__(key)
        self.key = key


def rows(cursor):
    return [dict(r) for r in cursor]


def clean_plate(value):
    plate = re.sub(r"[^A-Z0-9]", "", str(value or "").upper())
    if not 4 <= len(plate) <= 10:
        raise Problem("err_plate")
    return plate


def clean_time(value):
    try:
        moment = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise Problem("err_time") from None
    if moment.tzinfo:
        raise Problem("err_time")
    return moment.replace(second=0, microsecond=0)


def clean_choice(value, choices, key):
    if value not in choices:
        raise Problem(key)
    return value


# --- Bays -------------------------------------------------------------------

def expire(con):
    """Release bays whose driver did not come within the hold time."""
    con.execute(
        """UPDATE reservation SET status = 'no_show' WHERE status = 'booked'
           AND strftime('%Y-%m-%dT%H:%M', starts, '+' || hold_minutes || ' minutes') < ?""",
        (text(clock()),),
    )


def open_sessions(con):
    return {r["spot_id"]: dict(r) for r in con.execute("SELECT * FROM session WHERE exited IS NULL")}


def upcoming(con):
    return rows(con.execute("SELECT * FROM reservation WHERE status = 'booked' ORDER BY starts, id"))


def bays(con):
    """Every bay with its live status."""
    now = clock()
    parked, booked = open_sessions(con), {}
    for r in upcoming(con):
        if r["starts"] <= text(now + SOON):
            booked.setdefault(r["spot_id"], r)
    result = []
    for r in con.execute("SELECT * FROM spot"):
        spot = {"id": r["id"], "category": r["category"], "cell": BAYS[r["id"]], "status": "free"}
        if visit := parked.get(r["id"]):
            spot |= {"status": "occupied", "plate": visit["plate"], "since": visit["entered"]}
        elif booking := booked.get(r["id"]):
            spot |= {"status": "reserved", "plate": booking["plate"], "since": booking["starts"]}
        result.append(spot)
    return result


def available(con, starts, ends, ignore=None):
    """Bays nobody has parked in or booked for the period, as {bay: category}."""
    taken = {
        r["spot_id"] for r in upcoming(con)
        if r["id"] != ignore and optimization.overlaps(r, {"starts": text(starts), "ends": text(ends)})
    }
    # A parked car has no known leaving time, so its bay only counts as busy for the near future.
    if starts < clock() + VISIT:
        taken |= open_sessions(con).keys()
    return {r["id"]: r["category"] for r in con.execute("SELECT * FROM spot") if r["id"] not in taken}


def nearest(free, category, building):
    return min((b for b, c in free.items() if c == category), key=lambda b: (walk(b, building), b), default=None)


def set_category(con, bay, category):
    clean_choice(category, CATEGORIES, "err_category")
    if con.execute("UPDATE spot SET category = ? WHERE id = ?", (category, bay)).rowcount == 0:
        raise Problem("err_spot")


# --- Vehicles ---------------------------------------------------------------

PERMITS = ("vip", "disabled", "electric", "blocked")


def vehicle(con, plate):
    return con.execute("SELECT * FROM vehicle WHERE plate = ?", (plate,)).fetchone()


def save_vehicle(con, data):
    values = {"plate": clean_plate(data.get("plate")), "owner": str(data.get("owner") or "").strip()[:80]}
    values |= {p: int(bool(data.get(p))) for p in PERMITS}
    con.execute(
        """INSERT INTO vehicle(plate, owner, vip, disabled, electric, blocked)
           VALUES (:plate, :owner, :vip, :disabled, :electric, :blocked)
           ON CONFLICT(plate) DO UPDATE SET owner = excluded.owner, vip = excluded.vip,
               disabled = excluded.disabled, electric = excluded.electric, blocked = excluded.blocked""",
        values,
    )


# --- Bookings ---------------------------------------------------------------

def arrival_risk(con, plate, starts, rain=None):
    """What the Bayesian network says about this booking, and how long to hold its bay."""
    past = [r["status"] for r in con.execute(
        "SELECT status FROM reservation WHERE plate = ? AND status IN ('completed', 'active', 'no_show')", (plate,))]
    missed = past.count("no_show")
    history = "unknown" if len(past) < 2 else "poor" if missed / len(past) >= 0.3 else "good"
    evidence = {"history": history, "peak": "yes" if any(starts.hour in p for p in PEAK_HOURS) else "no"}
    if rain in ("yes", "no"):  # otherwise the network sums over both possibilities
        evidence["rain"] = rain
    arrival = uncertainty.query("arrival", evidence)
    return {
        "evidence": evidence, "arrival": arrival, "hold_minutes": uncertainty.hold_minutes(arrival),
        "traffic": uncertainty.query("traffic", evidence)["heavy"],
    }


def reserve(con, data):
    plate = clean_plate(data.get("plate"))
    building = clean_choice(data.get("building"), BUILDINGS, "err_building")
    category = clean_choice(data.get("category"), CATEGORIES, "err_category")
    starts = clean_time(data.get("starts"))
    try:
        minutes = int(data.get("minutes"))
    except (TypeError, ValueError):
        raise Problem("err_duration") from None
    if not 15 <= minutes <= 24 * 60:
        raise Problem("err_duration")
    if not clock() - timedelta(minutes=5) <= starts <= clock() + timedelta(days=60):
        raise Problem("err_start")
    ends = starts + timedelta(minutes=minutes)

    with write(con):
        known, _ = knowledge.infer(knowledge.vehicle_facts(vehicle(con, plate)))
        if "deny" in known:
            raise Problem("err_blocked")
        if f"use_{category}" not in known:
            raise Problem("err_permit")
        period = {"starts": text(starts), "ends": text(ends)}
        if any(r["plate"] == plate and optimization.overlaps(r, period) for r in upcoming(con)):
            raise Problem("err_double_booking")
        bay = nearest(available(con, starts, ends), category, building)
        if bay is None:
            raise Problem("err_full")
        risk = arrival_risk(con, plate, starts, data.get("rain"))
        booking = period | {
            "plate": plate, "spot_id": bay, "category": category, "building": building,
            "hold_minutes": risk["hold_minutes"], "no_show_risk": risk["arrival"]["no_show"],
        }
        booking["id"] = con.execute(
            """INSERT INTO reservation(plate, spot_id, category, building, starts, ends, hold_minutes, no_show_risk)
               VALUES (:plate, :spot_id, :category, :building, :starts, :ends, :hold_minutes, :no_show_risk)""",
            booking,
        ).lastrowid
    return booking | {"arrival": risk["arrival"]}


def cancel(con, booking_id):
    done = con.execute("UPDATE reservation SET status = 'cancelled' WHERE id = ? AND status = 'booked'", (booking_id,))
    if done.rowcount == 0:
        raise Problem("err_booking")


def optimize(con):
    """Re-assign the bays of all future bookings to shorten the total walk."""
    with write(con):
        now = clock()
        bookings = [r for r in upcoming(con) if r["starts"] > text(now)]
        categories = {r["id"]: r["category"] for r in con.execute("SELECT * FROM spot")}
        parked = open_sessions(con)
        fixed = [r for r in upcoming(con) if r["starts"] <= text(now)]
        domains = {
            b["id"]: [
                bay for bay, category in categories.items()
                if bay == b["spot_id"] or (
                    category == b["category"]
                    and not (bay in parked and b["starts"] < text(now + VISIT))
                    and not any(f["spot_id"] == bay and optimization.overlaps(f, b) for f in fixed)
                )
            ]
            for b in bookings
        }
        result = optimization.anneal(bookings, domains, walk)
        moved = [b for b in bookings if result["assignment"][b["id"]] != b["spot_id"]]
        con.executemany(
            "UPDATE reservation SET spot_id = ? WHERE id = ?",
            [(result["assignment"][b["id"]], b["id"]) for b in moved],
        )
    return {
        "before": result["before"], "after": result["after"], "history": result["history"],
        "bookings": len(bookings),
        "moved": [{"plate": b["plate"], "from": b["spot_id"], "to": result["assignment"][b["id"]]} for b in moved],
    }


# --- Gate -------------------------------------------------------------------

def arrive(con, data):
    """A car is at the gate: decide with the knowledge base, then give it a bay."""
    plate = clean_plate(data.get("plate"))
    building = clean_choice(data.get("building"), BUILDINGS, "err_building")
    at = clean_time(data.get("at"))
    if abs(at - clock()) > timedelta(days=1):
        raise Problem("err_gate_time")

    with write(con):
        if con.execute("SELECT 1 FROM session WHERE plate = ? AND exited IS NULL", (plate,)).fetchone():
            raise Problem("err_inside")
        booking = next((
            r for r in upcoming(con) if r["plate"] == plate
            and datetime.fromisoformat(r["starts"]) - EARLY <= at
            <= datetime.fromisoformat(r["starts"]) + timedelta(minutes=r["hold_minutes"])
        ), None)
        ends = at + VISIT
        if booking:
            building, ends = booking["building"], max(ends, datetime.fromisoformat(booking["ends"]))
        parked = open_sessions(con)
        free = available(con, at, ends, ignore=booking and booking["id"])
        free = {bay: category for bay, category in free.items() if bay not in parked}

        facts = knowledge.vehicle_facts(vehicle(con, plate))
        facts |= {f"{category}_free" for category in free.values()}
        if booking:
            facts |= {"has_reservation", "reserved_spot_free" if booking["spot_id"] in free else "reserved_spot_busy"}
        else:
            facts.add("walk_in")
        known, fired = knowledge.infer(facts)

        bay = None
        if "admit_reserved" in known:
            bay = booking["spot_id"]
        elif "admit_assigned" in known:  # a permit holder's own bays first, standard ones last
            bay = next(filter(None, (nearest(free, c, building) for c in knowledge.allowed_categories(known))))
        decision = {
            "plate": plate, "admitted": bay is not None, "facts": sorted(facts), "fired": fired, "spot_id": bay,
            "reason": "admit_reserved" if "admit_reserved" in known else "admit_assigned" if bay
            else "deny" if "deny" in known else "no_space",
        }
        if bay is None:
            return decision

        delta = round((at - datetime.fromisoformat(booking["starts"])).total_seconds() / 60) if booking else None
        con.execute(
            "INSERT INTO session(plate, spot_id, reservation_id, entered, delta_minutes) VALUES (?, ?, ?, ?, ?)",
            (plate, bay, booking and booking["id"], text(at), delta),
        )
        if booking:
            con.execute("UPDATE reservation SET status = 'active', spot_id = ? WHERE id = ?", (bay, booking["id"]))
    category = con.execute("SELECT category FROM spot WHERE id = ?", (bay,)).fetchone()["category"]
    return decision | {
        "category": category, "building": building, "walk": walk(bay, building), "delta_minutes": delta,
        "booked_for": booking and booking["starts"], "route": search.find_route(BAYS[bay]),
    }


def tariffs(con):
    return rows(con.execute("SELECT * FROM tariff ORDER BY start_hour"))


def fee(bands, entered, exited, vip):
    """Charge each minute at the price of its time of day. Returns (total in tetri, breakdown)."""
    parts, start = [], entered
    while start < exited:
        i = max(i for i, b in enumerate(bands) if b["start_hour"] <= start.hour)
        midnight = start.replace(hour=0, minute=0)
        band_end = midnight + timedelta(hours=bands[i + 1]["start_hour"] if i + 1 < len(bands) else 24)
        stop = min(exited, band_end)
        minutes = int((stop - start).total_seconds() // 60)
        parts.append({
            "from": text(start), "to": text(stop), "minutes": minutes,
            "price": bands[i]["vip_price" if vip else "price"],
        })
        start = stop
    return -(-sum(p["minutes"] * p["price"] for p in parts) // 60), parts


def quote(con, plate, at):
    """What a parked car owes if it leaves at the given time."""
    visit = con.execute(
        """SELECT session.*, category FROM session JOIN spot ON spot.id = spot_id
           WHERE plate = ? AND exited IS NULL""", (clean_plate(plate),)).fetchone()
    if visit is None:
        raise Problem("err_not_inside")
    entered, at = datetime.fromisoformat(visit["entered"]), clean_time(at)
    if at < entered:
        raise Problem("err_exit_time")
    if at - max(entered, clock()) > timedelta(days=1):
        raise Problem("err_gate_time")
    total, parts = fee(tariffs(con), entered, at, visit["category"] == "vip")
    return {
        "session_id": visit["id"], "plate": visit["plate"], "spot_id": visit["spot_id"],
        "reservation_id": visit["reservation_id"], "entered": visit["entered"], "exited": text(at),
        "fee": total, "parts": parts,
    }


def leave(con, data):
    """The (simulated) payment went through: record the exit and free the bay."""
    with write(con):
        bill = quote(con, data.get("plate"), data.get("at"))
        if bill["fee"] != data.get("paid"):  # a tariff changed between the bill and the payment
            raise Problem("err_fee_changed")
        con.execute("UPDATE session SET exited = ?, fee = ? WHERE id = ?", (bill["exited"], bill["fee"], bill["session_id"]))
        con.execute("UPDATE reservation SET status = 'completed' WHERE id = ?", (bill["reservation_id"],))
    return bill


def set_tariffs(con, bands):
    try:
        values = [(int(b["start_hour"]), int(b["price"]), int(b["vip_price"])) for b in bands]
    except (TypeError, ValueError, KeyError):
        raise Problem("err_tariff") from None
    hours = [v[0] for v in values]
    if 0 not in hours or len(set(hours)) != len(hours) or not all(
        0 <= h <= 23 and 0 <= p <= 100_000 and 0 <= v <= 100_000 for h, p, v in values
    ):
        raise Problem("err_tariff")
    with write(con):
        con.execute("DELETE FROM tariff")
        con.executemany("INSERT INTO tariff VALUES (?, ?, ?)", values)


# --- Overview ---------------------------------------------------------------

def dashboard(con):
    now = clock()
    spots = bays(con)
    today = text(now)[:10]
    return {
        "now": text(now),
        "spots": spots,
        "counts": {s: sum(b["status"] == s for b in spots) for s in ("free", "reserved", "occupied")},
        "free_by_category": {c: sum(b["status"] == "free" and b["category"] == c for b in spots) for c in CATEGORIES},
        "revenue": con.execute("SELECT coalesce(sum(fee), 0) FROM session WHERE exited LIKE ?", (today + "%",)).fetchone()[0],
        "visits": con.execute("SELECT count(*) FROM session WHERE entered LIKE ?", (today + "%",)).fetchone()[0],
        "movements": rows(con.execute(
            """SELECT plate, spot_id, entered AS at, 'in' AS kind, delta_minutes, NULL AS fee, simulated FROM session
               WHERE entered <= :now
               UNION ALL
               SELECT plate, spot_id, exited, 'out', NULL, fee, simulated FROM session WHERE exited <= :now
               ORDER BY at DESC LIMIT 10""", {"now": text(now + timedelta(days=1))})),
        "waiting": [
            r | {"minutes_late": int((now - datetime.fromisoformat(r["starts"])).total_seconds() // 60)}
            for r in upcoming(con) if r["starts"] < text(now)
        ],
    }


def forecast(con):
    return learning.forecast(rows(con.execute("SELECT entered, exited FROM session")), clock(), len(BAYS))
