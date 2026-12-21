"""The chat assistant: NLP finds what is asked, the service layer supplies the live answer."""

import re
from datetime import datetime, timedelta
from urllib.parse import urlencode

from . import service
from .ai import nlp
from .db import now as clock
from .i18n import table
from .lot import BAYS


def answer(con, message):
    now = clock()
    parsed = nlp.parse(message, now)
    say = table("ka" if re.search(r"[ა-ჰ]", message) else "en")  # reply in the language of the question
    key, values, link = _reply(con, parsed["intent"], parsed["entities"], now)
    return parsed | {"reply": say[key].format(**values), "link": link and {"label": say[link[0]], "url": link[1]}}


def _reply(con, intent, entities, now):
    """Return (text key, values for the text, optional (label key, url))."""
    plate = entities.get("plate")
    at = datetime.fromisoformat(entities["at"]) if "at" in entities else None
    match intent:
        case "free_spots":
            free = service.dashboard(con)["free_by_category"]
            return "say_free", {"n": sum(free.values()), **free}, None
        case "price":
            start, minutes = at or now, entities.get("minutes", 60)
            bands = service.tariffs(con)
            fee, vip_fee = (
                f"{service.fee(bands, start, start + timedelta(minutes=minutes), vip)[0] / 100:.2f}" for vip in (False, True))
            return "say_price", {"start": f"{start:%H:%M}", "hours": f"{minutes / 60:g}", "fee": fee, "vip_fee": vip_fee}, None
        case "book":
            form = {k: entities[k] for k in ("plate", "minutes", "category", "building") if k in entities}
            if at:
                form["starts"] = entities["at"]
            return "say_book", {}, ("open_booking", "/bookings?" + urlencode(form))
        case "find_car":
            if not plate:
                return "say_need_plate", {}, None
            for spot in service.bays(con):
                if spot["status"] == "occupied" and spot["plate"] == plate:
                    values = {"plate": plate, "spot": spot["id"], "since": spot["since"].replace("T", " ")}
                    return "say_car", values, ("open_map", f"/?spot={spot['id']}")
            return "say_car_none", {"plate": plate}, None
        case "cancel":
            if not plate:
                return "say_need_plate", {}, None
            if any(r["plate"] == plate for r in service.upcoming(con)):
                return "say_cancel", {"plate": plate}, ("open_list", "/bookings")
            return "say_cancel_none", {"plate": plate}, None
        case "forecast":
            forecast = service.forecast(con)
            if forecast is None:
                return "forecast_none", {}, None
            points = {datetime.fromisoformat(p["at"]): p["occupied"] for p in forecast["points"]}
            if at:
                hour = at.replace(minute=0)
                if hour not in points:
                    return "say_forecast_far", {}, None
                return "say_forecast_at", {"at": f"{hour:%d.%m %H:%M}", "free": len(BAYS) - points[hour]}, None
            daytime = [h for h in points if 8 <= h.hour <= 20]
            quiet, busy = min(daytime, key=points.get), max(daytime, key=points.get)
            return "say_forecast_quiet", {"quiet": f"{quiet:%H:%M}", "busy": f"{busy:%H:%M}"}, None
        case "help":
            return "say_help", {}, None
        case _:
            return "say_unknown", {}, None
