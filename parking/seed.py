"""Simulated demo data: eight weeks of visits, some parked cars and some bookings.

Every generated row has simulated = 1, and the interface says so.
"""

from datetime import timedelta
from heapq import heappop, heappush
from random import Random

from . import service
from .db import now as clock
from .db import text, write
from .lot import BAYS, INITIAL_CATEGORY

TARIFFS = [(0, 50, 150), (8, 200, 400), (14, 150, 300), (20, 100, 200)]
VEHICLES = [  # plate, owner, vip, disabled, electric, blocked
    ("VI777PP", "Demo VIP", 1, 0, 0, 0),
    ("AC123SS", "Demo accessible", 0, 1, 0, 0),
    ("EV555EV", "Demo electric", 0, 0, 1, 0),
    ("BL000CK", "Demo blocked", 0, 0, 0, 1),
    ("GO101OD", "Demo reliable", 0, 0, 0, 0),
    ("NO404SH", "Demo no-show", 0, 0, 0, 0),
]
# Average arrivals per hour, from 07:00 to 21:00.
WEEKDAY = dict(zip(range(7, 22), (6, 18, 30, 26, 18, 16, 18, 16, 12, 9, 12, 14, 8, 4, 2)))
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def _plate(rng):
    return "".join([*rng.choices(LETTERS, k=2), *rng.choices("0123456789", k=3), *rng.choices(LETTERS, k=2)])


def _visits(rng, start, now):
    """Yield (plate, bay, entered, exited) in time order; a bay is reused only after its car has left."""
    free, leaving = set(BAYS), []
    hour = start
    while hour <= now:
        rate = WEEKDAY.get(hour.hour, 0) * {5: 0.35, 6: 0.08}.get(hour.weekday(), 1) * rng.uniform(0.8, 1.2)
        for minute in sorted(rng.randrange(60) for _ in range(round(rate))):
            entered = hour + timedelta(minutes=minute)
            while leaving and leaving[0][0] <= entered:
                free.add(heappop(leaving)[1])
            if not free or entered > now:
                continue
            bay = rng.choice(sorted(free))
            free.remove(bay)
            exited = entered + timedelta(minutes=max(15, round(rng.gammavariate(3, 45))))
            heappush(leaving, (exited, bay))
            yield _plate(rng), bay, entered, exited
        hour += timedelta(hours=1)


def fill(con, now=None, seed=7):
    """Insert the demo data into an empty database."""
    now, rng = now or clock(), Random(seed)
    with write(con):
        con.executemany("INSERT INTO spot VALUES (?, ?)", INITIAL_CATEGORY.items())
        con.executemany("INSERT INTO tariff VALUES (?, ?, ?)", TARIFFS)
        con.executemany("INSERT INTO vehicle VALUES (?, ?, ?, ?, ?, ?)", VEHICLES)
        bands = service.tariffs(con)

        first_day = (now - timedelta(days=56)).replace(hour=0, minute=0)
        parked = {}
        visits = []
        for plate, bay, entered, exited in _visits(rng, first_day, now):
            if exited > now:
                parked[bay] = plate
                visits.append((plate, bay, text(entered), None, None))
            else:
                paid, _ = service.fee(bands, entered, exited, INITIAL_CATEGORY[bay] == "vip")
                visits.append((plate, bay, text(entered), text(exited), paid))
        # At night the campus is empty, which makes a poor demo: keep at least 30 cars parked.
        for bay in rng.sample(sorted(set(BAYS) - parked.keys()), max(0, 30 - len(parked))):
            parked[bay] = _plate(rng)
            visits.append((parked[bay], bay, text(now - timedelta(minutes=rng.randrange(10, 150))), None, None))
        con.executemany(
            "INSERT INTO session(plate, spot_id, entered, exited, fee, simulated) VALUES (?, ?, ?, ?, ?, 1)", visits)

        def book(plate, bay, building, starts, minutes, status="booked"):
            risk = service.arrival_risk(con, plate, starts)
            con.execute(
                """INSERT INTO reservation(plate, spot_id, category, building, starts, ends, hold_minutes, no_show_risk,
                                           status, simulated) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)""",
                (plate, bay, INITIAL_CATEGORY[bay], building, text(starts), text(starts + timedelta(minutes=minutes)),
                 risk["hold_minutes"], risk["arrival"]["no_show"], status))

        for days in (7, 14, 21):  # past behaviour the Bayesian network can use
            past = (now - timedelta(days=days)).replace(hour=10, minute=0)
            book("GO101OD", "C1", "A", past, 120, "completed")
            book("NO404SH", "C2", "A", past, 120, "no_show")

        # Bookings get random bays, so the optimiser has something to improve.
        empty = [b for b in BAYS if b not in parked]
        standard = [b for b in empty if INITIAL_CATEGORY[b] == "standard"]
        vip = [b for b in empty if INITIAL_CATEGORY[b] == "vip"]
        book("GO101OD", standard.pop(), "A", now - timedelta(minutes=8), 120)   # late right now
        book("NO404SH", standard.pop(), "B", now + timedelta(minutes=40), 90)   # would be early
        if vip:
            book("VI777PP", vip[0], "A", now + timedelta(minutes=50), 180)
        tomorrow = (now + timedelta(days=1)).replace(hour=9, minute=0)
        for i, bay in enumerate(rng.sample(standard, min(18, len(standard)))):
            book(_plate(rng), bay, "ABC"[i % 3], tomorrow + timedelta(minutes=15 * rng.randrange(12)), rng.choice((60, 90, 120, 180)))

