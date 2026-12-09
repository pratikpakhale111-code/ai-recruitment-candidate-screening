from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.router import api_router
from app.api.auth import require_recruiter, router as auth_router
from app.api.health import router as health_router
from app.db.session import init_db
from app.settings import settings


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title=settings.app_name,
    description="Evidence-based candidate screening with recruiter-controlled decisions.",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(health_router)
app.include_router(auth_router, prefix="/api/v1")
app.include_router(api_router, prefix="/api/v1", dependencies=[Depends(require_recruiter)])


class DashboardFiles(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        # Revalidate dashboard assets so an updated API never leaves the UI behind.
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/dashboard", DashboardFiles(directory=Path(__file__).parent / "dashboard", html=True), name="dashboard")


@app.get("/", tags=["service"], summary="Describe the API")
def root() -> dict[str, str]:
    return {
        "service": settings.app_name,
        "status": "ready",
        "docs": "/docs",
        "dashboard": "/dashboard/",
    }
