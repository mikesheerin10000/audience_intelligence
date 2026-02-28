from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.routes import backtests, config, daily_brief, kindle, operations, topics, watchlist

app = FastAPI(title="Audience Intelligence API", version="0.2.0")

frontend_origin = os.getenv("FRONTEND_ORIGIN", "http://localhost:5173")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(topics.router)
app.include_router(watchlist.router)
app.include_router(daily_brief.router)
app.include_router(kindle.router)
app.include_router(operations.router)
app.include_router(config.router)
app.include_router(backtests.router)
