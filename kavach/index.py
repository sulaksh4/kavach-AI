"""Vercel entry point for the KAVACH FastAPI application."""

from pathlib import Path
from fastapi.responses import FileResponse

from backend.main import app

PROJECT_DIR = Path(__file__).resolve().parent
FRONTEND_INDEX = PROJECT_DIR / "frontend" / "index.html"


@app.get("/", include_in_schema=False)
async def homepage():
    """Serve the KAVACH frontend at the root URL."""
    return FileResponse(FRONTEND_INDEX)
