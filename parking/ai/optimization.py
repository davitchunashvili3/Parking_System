"""Optimization: simulated annealing re-assigns booked bays to minimise the total walking distance."""

from math import exp
from random import Random


def overlaps(a, b):
    return a["starts"] < b["ends"] and b["starts"] < a["ends"]


def anneal(bookings, domains, distance, steps=6000, hot=4.0, cold=0.05, seed=0):
    """Improve a valid assignment without ever breaking a constraint.

    bookings: dicts with id, spot_id, building, starts, ends
    domains:  booking id -> bays it may use (right category, not blocked by a parked car)
    Constraint: bookings that overlap in time never share a bay.
    """
    rng = Random(seed)
    place = {b["id"]: b["spot_id"] for b in bookings}
    cost = sum(distance(place[b["id"]], b["building"]) for b in bookings)
    best, best_cost, history = dict(place), cost, [cost]

    def rivals(booking, bay):
        return [o for o in bookings if o is not booking and place[o["id"]] == bay and overlaps(o, booking)]

    for step in range(steps if bookings else 0):
        b = rng.choice(bookings)
        old, new = place[b["id"]], rng.choice(domains[b["id"]])
        if new == old:
            continue
        change = distance(new, b["building"]) - distance(old, b["building"])
        blockers = rivals(b, new)
        if blockers:  # taken: try swapping the two drivers
            other = blockers[0]
            if len(blockers) > 1 or old not in domains[other["id"]] or any(r is not b for r in rivals(other, old)):
                continue
            change += distance(old, other["building"]) - distance(new, other["building"])
        temperature = hot * (cold / hot) ** (step / steps)
        if change <= 0 or rng.random() < exp(-change / temperature):
            place[b["id"]] = new
            if blockers:
                place[other["id"]] = old
            cost += change
            if cost < best_cost:
                best, best_cost = dict(place), cost
        if step % (steps // 60) == 0:
            history.append(cost)
    return {"assignment": best, "before": history[0], "after": best_cost, "history": [*history, best_cost]}
