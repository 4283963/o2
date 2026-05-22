from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.api.routes import router as api_router


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version=settings.version,
        description="银行流水对账系统 - 支持多账套、多币种过滤、自定义公式对账",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(api_router)

    @app.get("/health")
    async def health_check():
        return {
            "status": "healthy",
            "app": settings.app_name,
            "version": settings.version,
        }

    @app.get("/")
    async def root():
        return {
            "message": "银行流水对账系统 API",
            "version": settings.version,
            "docs": "/docs",
            "endpoints": {
                "upload": "/api/v1/upload",
                "formulas": "/api/v1/formulas",
                "reconcile": "/api/v1/reconcile/{file_id}",
            },
        }

    return app


app = create_app()
