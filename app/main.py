from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

# Use absolute imports instead of relative (.) imports
from app.core.quick_tech_config import get_settings
from app.core.quick_tech_database import SessionLocal, init_db
from app.features.admin.quick_tech_admin_router import router as admin_router
from app.features.admin.quick_tech_admin_router import ui_router as admin_ui_router
from app.features.admin.quick_tech_admin_service import ensure_bootstrap_admin
from app.features.auth.quick_tech_auth_router import router as auth_router
from app.features.premium.quick_tech_premium_router import router as premium_router
from app.features.sync.quick_tech_sync_router import router as sync_router
from app.features.users.quick_tech_users_router import router as users_router


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    with SessionLocal() as db:
        ensure_bootstrap_admin(db)
    yield


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title=s.app_name, version="1.0.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_list,
        allow_credentials=False,  # bearer tokens, no cookies
        allow_methods=["*"],
        allow_headers=["*"],
    )

    api = "/api/v1"
    app.include_router(auth_router, prefix=api)
    app.include_router(users_router, prefix=api)
    app.include_router(sync_router, prefix=api)
    app.include_router(premium_router, prefix=api)
    app.include_router(admin_router, prefix=api)
    app.include_router(admin_ui_router)

    @app.get("/health", tags=["meta"])
    def health():
        return {"status": "ok"}

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    # Pass as a string to enable reload=True without warnings
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
