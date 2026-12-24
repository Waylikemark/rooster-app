"""The answer to a form.

With JavaScript the page stays where it is: the browser gets JSON and shows the message
at the bottom of the screen. Without it the answer is a message and a redirect.
"""
from __future__ import annotations

from flask import flash, jsonify, redirect, request


def wants_json() -> bool:
    return request.headers.get("X-Requested-With") == "fetch"


def saved(page: str, message: str = "", task: bool = False, goto: str = ""):
    """It worked. `page` is where the form lives, `goto` an address to move on to."""
    if wants_json():
        return jsonify(ok=True, message=message, task=task, goto=goto)
    if message:
        flash(message, "success")
    return redirect(goto or page)


def refused(page: str, message: str):
    """It did not work. The form stays open with what the user typed."""
    if wants_json():
        return jsonify(ok=False, message=message)
    flash(message, "error")
    return redirect(page)
