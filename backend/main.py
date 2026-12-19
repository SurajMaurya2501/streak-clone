"""FastAPI application combining data, strategies, backtests, scans, and paper trading."""

from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backtester import router as backtest_router
from chart_match import router as chart_match_router
from data_service import router as data_router
from database import init_db
from paper_trader import router as paper_router
from scanner import router as scanner_router
from strategies import router as strategy_router, seed_templates

logging.basicConfig(level=logging.INFO)

app = FastAPI(
    title="Streak Clone",
    version="0.2.0",
    description="Local NSE strategy builder, backtester, scanner, and paper trader.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "https://streak-clone.vercel.app",
    ],
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1|.*\.trycloudflare\.com|.*\.vercel\.app)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(data_router)
app.include_router(strategy_router)
app.include_router(backtest_router)
app.include_router(scanner_router)
app.include_router(paper_router)
app.include_router(chart_match_router)


@app.on_event("startup")
def on_startup() -> None:
    init_db()
    seed_templates()


@app.get("/health")
def health():
    return {"status": "ok", "db": "sqlite"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=False)
