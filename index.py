
from pathlib import Path
from fastapi.responses import FileResponse
from backend.main import app

PROJECT_DIR = Path(__file__).resolve().parent

@app.get("/", include_in_schema=False)
async def homepage():
    return FileResponse(PROJECT_DIR / "frontend" / "index.html")
