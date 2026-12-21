"""Caucasus University parking management system."""

import json
import mimetypes
from contextlib import closing
from pathlib import Path

import click
from flask import (
    Flask,
    abort,
    current_app,
    g,
    jsonify,
    redirect,
    render_template,
    request,
)
from jinja2 import StrictUndefined

from . import assistant, db, i18n, lot, seed, service
from .ai import knowledge, neural, search, uncertainty

PAGES = {"": "dashboard", "gate": "gate", "bookings": "bookings", "settings": "settings", "assistant": "assistant", "ai": "ai"}


def con():
    if "con" not in g:
        g.con = db.connect(current_app.config["DATABASE"])
        service.expire(g.con)
    return g.con


def language():
    chosen = request.cookies.get("lang")
    return chosen if chosen in i18n.LANGUAGES else "ka"


def body():
    data = request.get_json()  # rejects anything that is not JSON, which also stops cross-site form posts
    if not isinstance(data, dict):
        abort(400)
    return data


def create_app(config=None):
    mimetypes.add_type("text/javascript", ".js")  # some Windows machines register .js as text/plain
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(DATABASE=Path(app.instance_path) / "parking.db", MAX_CONTENT_LENGTH=10 * 1024 * 1024)
    app.config.from_mapping(config or {})
    app.json.ensure_ascii = False
    app.json.sort_keys = False  # early, on time, late, no-show is a meaningful order
    app.jinja_env.undefined = StrictUndefined  # a missing translation is an error, not a blank
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    with closing(db.connect(app.config["DATABASE"])) as first:
        if not first.execute("SELECT 1 FROM spot").fetchone():
            seed.fill(first)

    @app.cli.command()
    @click.confirmation_option(prompt="This deletes every visit, booking and vehicle. Continue?")
    def reset():
        """Replace all data with fresh demo data dated around the current time."""
        with closing(db.connect(app.config["DATABASE"])) as c:
            with db.write(c):
                for name in ("session", "reservation", "vehicle", "tariff", "spot"):
                    c.execute(f"DELETE FROM {name}")
            seed.fill(c)
        click.echo("Fresh demo data is ready.")

    @app.teardown_appcontext
    def close(_):
        if "con" in g:
            g.con.close()

    @app.errorhandler(service.Problem)
    def problem(error):
        return jsonify(error=i18n.table(language())[error.key]), 400

    @app.errorhandler(413)
    def too_big(_):
        return jsonify(error=i18n.table(language())["err_too_big"]), 413

    # --- Pages

    def page(name=""):
        if name not in PAGES:
            abort(404)
        t = i18n.table(language())
        extra = {}
        if name == "ai":
            net = json.loads(neural.WEIGHTS.with_suffix(".json").read_text())
            extra = {
                "neural_how": t["ai_neural_how"].format(
                    layers=" → ".join(map(str, net["layers"])), n=net["trained_on"], p=f"{net['accuracy'] * 100:.1f}"),
                "rules": knowledge.RULES,
                "given_facts": dict.fromkeys(
                    p for _, premises, _ in knowledge.RULES for p in premises
                    if p not in {conclusion for *_, conclusion in knowledge.RULES}),
            }
        return render_template(
            f"{PAGES[name]}.html", t=t, lang=language(), page=PAGES[name], pages=PAGES, lot=lot, now=db.text(db.now()), **extra)

    app.add_url_rule("/", view_func=page)
    app.add_url_rule("/<name>", view_func=page)

    @app.get("/lang/<code>")
    def set_language(code):
        if code not in i18n.LANGUAGES:
            abort(404)
        back = request.args.get("back", "")
        response = redirect("/" + back if back in PAGES else "/")
        response.set_cookie("lang", code, max_age=365 * 86400, samesite="Lax")
        return response

    # --- API

    @app.get("/api/dashboard")
    def api_dashboard():
        return service.dashboard(con())

    @app.get("/api/forecast")
    def api_forecast():
        return jsonify(service.forecast(con()))

    @app.get("/api/route/<spot>")
    def api_route(spot):
        if spot not in lot.BAYS:
            raise service.Problem("err_spot")
        return {name: search.find_route(lot.BAYS[spot], strategy=name) for name in ("astar", "bfs")}

    @app.put("/api/spots/<spot>")
    def api_spot(spot):
        service.set_category(con(), spot, body().get("category"))
        return {}

    @app.post("/api/plate")
    def api_plate():
        try:
            return jsonify(neural.read_plate(request.files["photo"].read()))
        except (KeyError, ValueError):
            raise service.Problem("err_image") from None

    @app.post("/api/arrive")
    def api_arrive():
        return service.arrive(con(), body())

    @app.get("/api/bill")
    def api_bill():
        return service.quote(con(), request.args.get("plate"), request.args.get("at"))

    @app.post("/api/leave")
    def api_leave():
        return service.leave(con(), body())

    @app.get("/api/bookings")
    def api_bookings():
        return service.upcoming(con())

    @app.post("/api/bookings")
    def api_reserve():
        return service.reserve(con(), body())

    @app.delete("/api/bookings/<int:booking>")
    def api_cancel(booking):
        service.cancel(con(), booking)
        return {}

    @app.post("/api/optimize")
    def api_optimize():
        body()
        return service.optimize(con())

    @app.get("/api/tariffs")
    def api_tariffs():
        return service.tariffs(con())

    @app.put("/api/tariffs")
    def api_set_tariffs():
        service.set_tariffs(con(), body().get("bands"))
        return service.tariffs(con())

    @app.get("/api/vehicles")
    def api_vehicles():
        return service.rows(con().execute("SELECT * FROM vehicle ORDER BY plate"))

    @app.post("/api/vehicles")
    def api_save_vehicle():
        service.save_vehicle(con(), body())
        return {}

    @app.post("/api/chat")
    def api_chat():
        message = body().get("message")
        if not isinstance(message, str) or not 0 < len(message.strip()) <= 300:
            raise service.Problem("err_message")
        return assistant.answer(con(), message)

    @app.get("/api/infer")
    def api_infer():
        _, fired = knowledge.infer(request.args.getlist("fact"))
        return {"fired": fired}

    @app.get("/api/arrival")
    def api_arrival():
        evidence = {k: v for k, v in request.args.items() if v in uncertainty.VALUES.get(k, ()) and k != "arrival"}
        arrival = uncertainty.query("arrival", evidence)
        return {"arrival": arrival, "hold_minutes": uncertainty.hold_minutes(arrival),
                "traffic": uncertainty.query("traffic", evidence)["heavy"]}

    return app
