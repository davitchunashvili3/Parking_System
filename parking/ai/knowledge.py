"""Knowledge: Horn-clause rules plus forward chaining decide who may enter and which bays they may use."""

# (name, premises, conclusion). A rule fires once every premise is known.
RULES = (
    ("R1", ("blocked",), "deny"),
    ("R2", ("not_blocked",), "use_standard"),
    ("R3", ("not_blocked", "vip_permit"), "use_vip"),
    ("R4", ("not_blocked", "disabled_permit"), "use_disabled"),
    ("R5", ("not_blocked", "electric_car"), "use_ev"),
    ("R6", ("use_standard", "standard_free"), "spot_available"),
    ("R7", ("use_vip", "vip_free"), "spot_available"),
    ("R8", ("use_disabled", "disabled_free"), "spot_available"),
    ("R9", ("use_ev", "ev_free"), "spot_available"),
    ("R10", ("not_blocked", "has_reservation", "reserved_spot_free"), "admit_reserved"),
    ("R11", ("not_blocked", "has_reservation", "reserved_spot_busy"), "needs_spot"),
    ("R12", ("not_blocked", "walk_in"), "needs_spot"),
    ("R13", ("needs_spot", "spot_available"), "admit_assigned"),
)


def infer(facts):
    """Forward chaining: apply rules until nothing new follows. Returns (known facts, rules fired).

    Closed world: whatever cannot be derived is false, so no "admit_*" means no entry.
    """
    known, fired = set(facts), []
    while True:
        new = [r for r in RULES if r[2] not in known and known.issuperset(r[1])]
        if not new:
            return known, fired
        name, premises, conclusion = new[0]
        known.add(conclusion)
        fired.append({"rule": name, "if": premises, "then": conclusion})


def vehicle_facts(vehicle):
    """Translate a vehicle row (or None for an unregistered car) into facts."""
    if vehicle is None:
        return {"not_blocked"}
    facts = {"blocked" if vehicle["blocked"] else "not_blocked"}
    permits = {"vip": "vip_permit", "disabled": "disabled_permit", "electric": "electric_car"}
    return facts | {fact for column, fact in permits.items() if vehicle[column]}


def allowed_categories(known):
    return [c for c in ("vip", "disabled", "ev", "standard") if f"use_{c}" in known]
