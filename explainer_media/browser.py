"""One Chromium page per piece of work. Fonts are served from disk, not Google."""

import re
from pathlib import Path

from .layout import COLLECT_JS

VIEWPORT = {"width": 1920, "height": 1080}


class PageScriptError(Exception):
    def __init__(self, errors: list[dict]):
        self.errors = errors
        first = errors[0] if errors else {}
        line = f" line {first['line']}" if first.get("line") else ""
        super().__init__(f"{first.get('message', 'pageerror')}{line}")


def _line_of(exc) -> int | None:
    stack = getattr(exc, "stack", "") or str(exc)
    match = re.search(r":(\d+)(?::\d+)?", stack)
    return int(match.group(1)) if match else None


def record_pageerror(errors: list[dict], exc) -> None:
    errors.append({
        "message": getattr(exc, "message", None) or str(exc),
        "line": _line_of(exc),
    })


def install_font_routes(page, fonts_dir: Path) -> None:
    fonts_dir = fonts_dir.resolve()

    def fulfill_file(route, path: Path, content_type: str) -> None:
        route.fulfill(path=str(path), content_type=content_type)

    def google(route) -> None:
        # The request URL is fonts.googleapis.com, so a root-relative font url would miss /fonts/.
        url = route.request.url
        if "css" in url:
            css = (fonts_dir / "fonts.css").read_text(encoding="utf-8")
            css = css.replace("url(/fonts/", "url(http://127.0.0.1/fonts/")
            route.fulfill(body=css, content_type="text/css")
        else:
            route.abort()

    def local_font(route) -> None:
        name = route.request.url.split("/fonts/")[-1].split("?")[0]
        if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
            route.abort()
            return
        path = (fonts_dir / name).resolve()
        if path.parent != fonts_dir or not path.is_file():
            route.abort()
            return
        media = "text/css" if name.endswith(".css") else "font/woff2"
        fulfill_file(route, path, media)

    page.route("**/*fonts.googleapis.com/**", google)
    page.route("**/*fonts.gstatic.com/**", google)
    page.route("**/fonts/**", local_font)


class SceneContractError(Exception):
    """scene.html does not follow the contract: window.READY = true and a global seek(t)."""


def open_scene(playwright, work: Path, fonts_dir: Path, ready_timeout_ms: int, frame_timeout_ms: int, scale: float = 1.0):
    """scale < 1 renders the same 1920x1080 layout into fewer pixels (draft renders)."""
    errors: list[dict] = []
    browser = playwright.chromium.launch()
    page = browser.new_page(viewport=VIEWPORT, device_scale_factor=scale)
    page.set_default_timeout(frame_timeout_ms)
    page.on("pageerror", lambda exc: record_pageerror(errors, exc))
    install_font_routes(page, fonts_dir)
    page.goto((work / "scene.html").resolve().as_uri())
    try:
        page.wait_for_function("window.READY === true", timeout=ready_timeout_ms)
    except Exception:
        browser.close()
        if errors:
            raise PageScriptError(errors)
        raise SceneContractError(
            f"scene.html did not set window.READY = true within {ready_timeout_ms / 1000:.0f} s "
            "and threw no page error. Set READY after fonts load (document.fonts.ready)."
        ) from None
    if errors:
        browser.close()
        raise PageScriptError(errors)
    if not page.evaluate("typeof window.seek === 'function'"):
        browser.close()
        raise SceneContractError("scene.html must define a global function seek(t) that draws the frame at t seconds")
    return browser, page, errors


def seek(page, seconds: float, errors: list[dict]) -> None:
    try:
        page.evaluate("(t) => seek(t)", seconds)
    except Exception as exc:
        if errors:
            raise PageScriptError(list(errors)) from None
        raise PageScriptError([{"message": f"seek({seconds}) failed: {exc}".splitlines()[0], "line": _line_of(exc)}]) from None
    if errors:
        raise PageScriptError(list(errors))


def collect_boxes(page) -> list[dict]:
    return page.evaluate(COLLECT_JS)
