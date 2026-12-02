"""Demo Library API for apifuzz.

create_app(buggy=False) follows demo/openapi.yaml exactly.
create_app(buggy=True) has six planted bugs (marked BUG below) for apifuzz to find.
Run: python -m demo.library_api [--buggy] [--port 8000]
"""
from __future__ import annotations

import argparse
import math

from flask import Flask, jsonify, request

GENRES = {"fiction", "science", "history"}
FIELDS = {"title": (str, 1, 120), "author": (str, 1, 80), "year": (int, 1450, 2100), "genre": (str, None, None), "copies": (int, 0, 1000)}
REQUIRED = {"title", "author", "year", "genre"}
SEED = [
    {"id": 1, "title": "The Left Hand of Darkness", "author": "Ursula K. Le Guin", "year": 1969, "genre": "fiction", "copies": 3},
    {"id": 2, "title": "A Brief History of Time", "author": "Stephen Hawking", "year": 1988, "genre": "science", "copies": 2},
    {"id": 3, "title": "The Discovery of India", "author": "Jawaharlal Nehru", "year": 1946, "genre": "history", "copies": 1},
]


def is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def create_app(buggy: bool = False) -> Flask:
    app = Flask(__name__)
    books = {b["id"]: dict(b) for b in SEED}
    state = {"next": 4}

    def err(status, code, message):
        return jsonify(error=code, message=message), status

    def parse_int(raw, name, lo, hi=None):
        try:
            v = int(raw)
            if str(v) != str(raw).strip():
                raise ValueError
        except (TypeError, ValueError):
            return None, err(400, "bad_request", f"{name} must be an integer")
        if v < lo or (hi is not None and v > hi):
            return None, err(400, "bad_request", f"{name} must be between {lo} and {hi if hi is not None else 'any'}")
        return v, None

    @app.get("/books")
    def list_books():
        limit = request.args.get("limit", "10")
        if buggy and limit == "0":
            pages = math.ceil(len(books) / int(limit))           # BUG 4: limit=0 divides by zero -> 500
        n, e = parse_int(limit, "limit", 1, 50)
        if e:
            return e
        genre = request.args.get("genre")
        if genre is not None and genre not in GENRES:
            return err(400, "bad_request", "genre must be fiction, science or history")
        found = [b for b in books.values() if genre is None or b["genre"] == genre][:n]
        return jsonify(books=found, count=len(found))

    @app.post("/books")
    def create_book():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return err(400, "bad_request", "body must be a JSON object")
        unknown = set(body) - set(FIELDS)
        if unknown and not buggy:                                   # BUG 6 (buggy): unknown fields silently accepted
            return err(400, "bad_request", f"unknown field(s): {', '.join(sorted(unknown))}")
        missing = REQUIRED - set(body)
        if missing:
            return err(400, "bad_request", f"missing field(s): {', '.join(sorted(missing))}")
        for name, (typ, lo, hi) in FIELDS.items():
            if name not in body:
                continue
            v = body[name]
            if typ is int:
                if not is_int(v):
                    return err(400, "bad_request", f"{name} must be an integer")
                if buggy and name == "copies":
                    continue                                        # BUG 2: copies range never checked (negative accepted)
                if v < lo or v > hi:
                    return err(400, "bad_request", f"{name} must be between {lo} and {hi}")
            else:
                if not isinstance(v, str):
                    return err(400, "bad_request", f"{name} must be a string")
                if lo is not None and not (lo <= len(v) <= hi):
                    return err(400, "bad_request", f"{name} must be {lo}-{hi} characters")
        if body["genre"] not in GENRES:
            return err(400, "bad_request", "genre must be fiction, science or history")
        if buggy:
            body["title"].encode("ascii")                           # BUG 1: non-ASCII titles crash with a 500
        book = {"id": state["next"], **{k: body[k] for k in FIELDS if k in body}}
        book.setdefault("copies", 1)
        books[book["id"]] = book
        state["next"] += 1
        return jsonify(book), 201

    @app.get("/books/<raw_id>")
    def get_book(raw_id):
        book_id, e = parse_int(raw_id, "bookId", 1)
        if e:
            return e
        b = books.get(book_id)
        if not b:
            return err(404, "not_found", "no such book")
        if buggy:
            return jsonify({**b, "year": str(b["year"])})          # BUG 3: year returned as a string
        return jsonify(b)

    @app.delete("/books/<raw_id>")
    def delete_book(raw_id):
        book_id, e = parse_int(raw_id, "bookId", 1)
        if e:
            return e
        if book_id not in books:
            return err(404, "not_found", "no such book")
        del books[book_id]
        if buggy:
            return jsonify(deleted=book_id), 200                   # BUG 5: 200 is not documented (spec says 204)
        return "", 204

    @app.errorhandler(404)
    def not_found(_):
        return err(404, "not_found", "no such endpoint")

    @app.errorhandler(405)
    def not_allowed(_):
        return err(405, "method_not_allowed", "method not allowed")

    @app.errorhandler(500)
    def crashed(_):
        return err(500, "internal_error", "internal server error")

    return app


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--buggy", action="store_true"); ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    create_app(a.buggy).run(port=a.port)
