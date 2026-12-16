import secrets
from pathlib import Path

import click
from flask import Flask, abort, request, session

from . import db, demo
from .web import web


def create_app(config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        DATABASE=Path(app.instance_path) / "clinic.sqlite",
        SECRET_KEY=secrets.token_hex(32),
        CLOCK=db.local_clock,
        MAX_CONTENT_LENGTH=3 * 1024 * 1024,
        SESSION_COOKIE_SAMESITE="Strict",
        TRUSTED_HOSTS=["127.0.0.1", "localhost"],
    )
    if config:
        app.config.update(config)
    Path(app.instance_path).mkdir(exist_ok=True)
    app.teardown_appcontext(db.close)
    app.register_blueprint(web)
    with app.app_context():
        db.initialize()

    @app.before_request
    def verify():
        if request.endpoint == "static":
            return
        token = session.setdefault("csrf", secrets.token_hex(32))
        if request.method == "POST" and not secrets.compare_digest(
            request.form.get("csrf", "").encode(), token.encode()
        ):
            abort(400, "Сеанс устарел. Обновите страницу и повторите действие.")

    @app.after_request
    def protect(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.cli.command("demo")
    def load_demo():
        folder = demo.seed()
        click.echo(f"Примеры: {folder}" if folder else "В базе есть данные. Загрузка пропущена.")

    return app
