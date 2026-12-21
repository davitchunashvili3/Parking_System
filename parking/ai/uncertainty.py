"""Uncertainty: a Bayesian network estimates whether a booked driver arrives early, on time, late or never.

    rain ──┐
           ├─▶ traffic ──┐
    peak ──┘             ├─▶ arrival
              history ───┘
"""

from itertools import product
from math import log

VALUES = {
    "rain": ("yes", "no"),
    "peak": ("yes", "no"),
    "history": ("good", "unknown", "poor"),
    "traffic": ("heavy", "light"),
    "arrival": ("early", "on_time", "late", "no_show"),
}
PARENTS = {"rain": (), "peak": (), "history": (), "traffic": ("rain", "peak"), "arrival": ("traffic", "history")}

# Conditional probability tables. These are expert estimates, not measured frequencies.
CPT = {
    "rain": {(): (0.25, 0.75)},
    "peak": {(): (0.40, 0.60)},
    "history": {(): (0.40, 0.50, 0.10)},
    "traffic": {
        ("yes", "yes"): (0.90, 0.10),
        ("yes", "no"): (0.45, 0.55),
        ("no", "yes"): (0.65, 0.35),
        ("no", "no"): (0.15, 0.85),
    },
    "arrival": {
        ("heavy", "good"): (0.10, 0.45, 0.42, 0.03),
        ("heavy", "unknown"): (0.08, 0.37, 0.43, 0.12),
        ("heavy", "poor"): (0.04, 0.18, 0.33, 0.45),
        ("light", "good"): (0.30, 0.58, 0.10, 0.02),
        ("light", "unknown"): (0.22, 0.54, 0.16, 0.08),
        ("light", "poor"): (0.10, 0.30, 0.22, 0.38),
    },
}


def query(target, evidence):
    """P(target | evidence) by enumeration: sum the joint distribution over every hidden variable."""
    totals = dict.fromkeys(VALUES[target], 0.0)
    choices = [(evidence[v],) if v in evidence else VALUES[v] for v in VALUES]
    for combination in product(*choices):
        world = dict(zip(VALUES, combination, strict=True))
        p = 1.0
        for variable, parents in PARENTS.items():
            row = CPT[variable][tuple(world[parent] for parent in parents)]
            p *= row[VALUES[variable].index(world[variable])]
        totals[world[target]] += p
    evidence_probability = sum(totals.values())
    return {value: p / evidence_probability for value, p in totals.items()}


def hold_minutes(arrival, keep_above=0.3, mean_delay=15):
    """How long to keep a bay for an absent driver.

    Lateness is modelled as exponential, so after m minutes
    P(still coming) = L*exp(-m/15) / (L*exp(-m/15) + N). Hold until that drops below 30%.
    """
    odds = arrival["late"] * (1 - keep_above) / (arrival["no_show"] * keep_above)
    return round(min(60, max(10, mean_delay * log(odds))))
