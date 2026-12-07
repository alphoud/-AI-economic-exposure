from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.v1.api import api_router

app = FastAPI(
    title="Labor Exposure & Layered Oversight Intelligence API",
    version="2.0.0",
    description=(
        "Plateforme d'intelligence du marché de l'emploi combinant décomposition d'exposition IA "
        "par tâches & goulots humains (Anthropic 2026) et surveillance d'agents en 2 couches (OpenAI/DeepMind 2026)."
    ),
    docs_url="/docs",
    redoc_url="/redoc",
)

# Configuration CORS pour autoriser le futur frontend Next.js
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api/v1")


@app.get("/health", tags=["Health"])
async def health_check():
    """Healthcheck pour orchestrateur ou monitoring."""
    return {"status": "HEALTHY", "service": "api"}