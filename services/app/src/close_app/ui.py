"""The UI (Stage 9a): the built single-page app, served beside the API.

``make ui`` builds the app into ``frontend/dist``, and ``tools/build_dist.py`` copies it to ``close_app/ui_dist`` before
it builds the wheel, so both app artifacts carry it and a Databricks App needs no Node.js. The app serves:

- ``/assets/*``: content-hashed files, cached for a year;
- the other files at the top of the build (``/favicon.svg``), revalidated on every use;
- ``index.html`` for every other GET outside the API, so the UI's own addresses load on a refresh or a bookmark.

**The UI needs no identity of its own.** In a Databricks App the Apps proxy signs every request in before it reaches
the app, files included; locally the shell loads without a login and its API calls answer 401 until there is one.

**Every UI response carries a content security policy** that allows only this origin: no inline scripts or styles,
no other hosts (a customer's workspace may block egress), and no framing. Without a built UI (a Python-only
checkout), ``/`` says how to build one, and the API is unaffected.
"""

from __future__ import annotations

import secrets
from importlib import resources
from pathlib import Path
from typing import Final

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, Response

from close_app.errors import problem_response

CSP: Final = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
    "connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
# Stage 14: the UI's components (Mantine, AG Grid) put their theme's CSS in <style> elements as the page runs. Each
# page gets a nonce of its own, which only those elements carry: the policy still refuses any other inline style.
NONCE_MARK: Final = "__CSP_NONCE__"


def csp(nonce: str | None = None) -> str:
    """The content security policy, allowing the <style> elements that carry ``nonce`` when there is one."""
    return CSP if nonce is None else CSP.replace("style-src 'self'", f"style-src 'self' 'nonce-{nonce}'", 1)


HEADERS: Final = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
}
IMMUTABLE: Final = "public, max-age=31536000, immutable"
REVALIDATE: Final = "no-cache"
# Paths the UI never answers: the API (a JSON 404 there), the health checks, FastAPI's documents, devproxy's own.
RESERVED: Final = frozenset({"api", "healthz", "readyz", "openapi.json", "docs", "redoc", "__dev"})  # first segments
NOT_BUILT: Final = (
    '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Month-end close</title></head><body>'
    "<h1>The UI isn't built</h1><p>Build it with <code>make ui</code>; the API at <code>/api/v1</code> works "
    "without it.</p></body></html>"
)


def packaged() -> Path | None:
    """The UI built into the installed app, if there is one."""
    found = Path(str(resources.files("close_app") / "ui_dist"))
    return found if (found / "index.html").is_file() else None


def install(app: FastAPI, ui_dir: str | None) -> None:
    """Serve the UI from ``ui_dir`` (or the packaged copy) for GETs no route answers: it is the app's 404 handler,
    so it never shadows a route, whenever that route is added."""
    root = Path(ui_dir) if ui_dir else packaged()

    async def not_found(request: Request, exc: Exception) -> Response:
        path = request.url.path.lstrip("/")
        if request.method not in ("GET", "HEAD") or path.split("/", 1)[0] in RESERVED:
            detail = exc.detail if isinstance(exc, HTTPException) else "Not Found"
            return problem_response(request, 404, str(detail))
        return serve(request, root, path)

    app.add_exception_handler(404, not_found)


def serve(request: Request, root: Path | None, path: str) -> Response:
    """A file of the build, ``index.html`` for one of the UI's own addresses, or a 404 for a missing file."""
    if root is None or not (root / "index.html").is_file():
        return HTMLResponse(NOT_BUILT, status_code=503, headers=HEADERS | {"Cache-Control": "no-store"})
    file = _file(root, path)
    if file is not None and file.name != "index.html":
        cache = IMMUTABLE if path.startswith("assets/") else REVALIDATE
        return FileResponse(file, headers=HEADERS | {"Cache-Control": cache})
    if file is None and (path.startswith("assets/") or "." in path.rsplit("/", 1)[-1]):
        return problem_response(request, 404, "Not Found")  # a missing file, not a page of the UI
    return page(root / "index.html")


def page(index: Path) -> HTMLResponse:
    """The UI's page with a nonce of its own, in the page and in its policy. Never stored: a stored page would carry a
    nonce its next policy doesn't allow."""
    nonce = secrets.token_urlsafe(18)
    html = index.read_text(encoding="utf-8").replace(NONCE_MARK, nonce)
    return HTMLResponse(html, headers=HEADERS | {"Content-Security-Policy": csp(nonce), "Cache-Control": "no-store"})


def _file(root: Path, path: str) -> Path | None:
    """The file ``path`` names inside ``root``, never outside it and never a hidden one."""
    if not path or any(part.startswith(".") for part in path.split("/")):
        return None
    base = root.resolve()
    candidate = (base / path).resolve()
    return candidate if candidate.is_relative_to(base) and candidate.is_file() else None
