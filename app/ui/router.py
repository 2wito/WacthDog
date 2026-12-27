from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

STATIC = Path(__file__).parent / "static"
# Set explicitly: Windows may register another type for .js, which browsers
# refuse to run.
MEDIA_TYPES = {".js": "text/javascript", ".css": "text/css"}
FILES = {path.name: path for path in STATIC.iterdir() if path.suffix in MEDIA_TYPES}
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

    @router.get("/ui/{name}")
    async def file(name: str) -> FileResponse:
        # Looked up in a fixed list, so no path from outside is ever opened.
        if name not in FILES:
            raise HTTPException(404)
        path = FILES[name]
        media_type = MEDIA_TYPES[path.suffix]
        return FileResponse(path, headers=HEADERS, media_type=media_type)

    return router
