from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse

STATIC = Path(__file__).parent / "static"
HEADERS = {
    "Cache-Control": "no-cache",
    # Only our own files may run, so injected text can never become code.
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; "
        "connect-src 'self'; img-src 'self'; base-uri 'none'; "
        "form-action 'none'; frame-ancestors 'none'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


def create_router() -> APIRouter:
    """The files are public. All data still needs an API key."""
    router = APIRouter(include_in_schema=False)

    @router.get("/")
    async def page() -> FileResponse:
        return FileResponse(STATIC / "index.html", headers=HEADERS)

    @router.get("/ui/app.js")
    async def script() -> FileResponse:
        return _script("app.js")

    @router.get("/ui/view.js")
    async def view_script() -> FileResponse:
        return _script("view.js")

    @router.get("/ui/styles.css")
    async def styles() -> FileResponse:
        return FileResponse(STATIC / "styles.css", headers=HEADERS)

    return router


def _script(name: str) -> FileResponse:
    # Windows may register another type for .js, which browsers refuse to run.
    return FileResponse(STATIC / name, headers=HEADERS, media_type="text/javascript")
