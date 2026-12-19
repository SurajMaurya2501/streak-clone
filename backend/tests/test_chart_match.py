from __future__ import annotations

import shutil
from pathlib import Path

import cv2
import numpy as np
from fastapi.testclient import TestClient

from main import app


def _draw_chart(path: Path, *, up_bias: bool = True) -> None:
    canvas = np.full((320, 480, 3), 245, dtype=np.uint8)
    x = 35
    price = 140.0
    rng = np.random.default_rng(7 if up_bias else 11)
    for _ in range(24):
        drift = rng.normal(2.5 if up_bias else -2.5, 5.0)
        open_p = price
        close_p = price + drift
        high_p = max(open_p, close_p) + abs(rng.normal(4.0, 1.3))
        low_p = min(open_p, close_p) - abs(rng.normal(4.0, 1.3))
        y_open = int(250 - open_p)
        y_close = int(250 - close_p)
        y_high = int(250 - high_p)
        y_low = int(250 - low_p)
        color = (30, 160, 30) if close_p >= open_p else (30, 30, 200)
        cv2.line(canvas, (x, y_high), (x, y_low), color, 1)
        cv2.rectangle(canvas, (x - 4, min(y_open, y_close)), (x + 4, max(y_open, y_close)), color, -1)
        x += 16
        price = close_p
    cv2.imwrite(str(path), canvas)


def test_chart_match_end_to_end(tmp_path: Path):
    root = tmp_path / "charts"
    root.mkdir(parents=True, exist_ok=True)
    _draw_chart(root / "up_a.png", up_bias=True)
    _draw_chart(root / "up_b.png", up_bias=True)
    _draw_chart(root / "down_a.png", up_bias=False)

    client = TestClient(app)

    cfg = client.post(
        "/api/chart-match/config",
        json={
            "root_path": str(root),
            "recursive": True,
            "local_only": True,
            "max_candidates": 1000,
        },
    )
    assert cfg.status_code == 200, cfg.text

    index_res = client.post("/api/chart-match/index", json={"rebuild": True})
    assert index_res.status_code == 200, index_res.text
    assert index_res.json()["stats"]["total_indexed"] >= 3

    query_file = root / "query.png"
    shutil.copyfile(root / "up_a.png", query_file)
    with query_file.open("rb") as handle:
        query_res = client.post(
            "/api/chart-match/query",
            files={"image": ("query.png", handle.read(), "image/png")},
            data={"top_k": "3", "min_score": "0.1"},
        )
    assert query_res.status_code == 200, query_res.text
    payload = query_res.json()
    assert payload["indexed_images"] >= 3
    assert len(payload["matches"]) >= 1
    assert payload["matches"][0]["score"] >= 0.1

    preview_id = payload["matches"][0]["image_id"]
    preview_res = client.get(f"/api/chart-match/image/{preview_id}")
    assert preview_res.status_code == 200
    assert preview_res.headers["content-type"].startswith("image/")


def test_folder_change_requires_reindex_and_scopes_results(tmp_path: Path):
    root_a = tmp_path / "root_a"
    root_b = tmp_path / "root_b"
    root_a.mkdir(parents=True, exist_ok=True)
    root_b.mkdir(parents=True, exist_ok=True)
    _draw_chart(root_a / "a_up.png", up_bias=True)
    _draw_chart(root_a / "a_down.png", up_bias=False)
    _draw_chart(root_b / "b_up.png", up_bias=True)

    client = TestClient(app)

    cfg_a = client.post(
        "/api/chart-match/config",
        json={"root_path": str(root_a), "recursive": True, "local_only": True, "max_candidates": 1000},
    )
    assert cfg_a.status_code == 200, cfg_a.text
    assert cfg_a.json().get("is_index_ready") is False

    idx_a = client.post("/api/chart-match/index", json={"rebuild": True})
    assert idx_a.status_code == 200, idx_a.text
    assert idx_a.json()["stats"]["is_index_ready"] is True

    cfg_b = client.post(
        "/api/chart-match/config",
        json={"root_path": str(root_b), "recursive": True, "local_only": True, "max_candidates": 1000},
    )
    assert cfg_b.status_code == 200, cfg_b.text
    assert cfg_b.json().get("is_index_ready") is False

    query_file = root_b / "query_b.png"
    shutil.copyfile(root_b / "b_up.png", query_file)
    with query_file.open("rb") as handle:
        stale = client.post(
            "/api/chart-match/query",
            files={"image": ("query_b.png", handle.read(), "image/png")},
            data={"top_k": "3", "min_score": "0.1"},
        )
    assert stale.status_code == 400
    assert "rebuild index first" in stale.text.lower()

    idx_b = client.post("/api/chart-match/index", json={"rebuild": True})
    assert idx_b.status_code == 200, idx_b.text
    assert idx_b.json()["stats"]["total_indexed"] >= 1

    with query_file.open("rb") as handle:
        good = client.post(
            "/api/chart-match/query",
            files={"image": ("query_b.png", handle.read(), "image/png")},
            data={"top_k": "3", "min_score": "0.1"},
        )
    assert good.status_code == 200, good.text
    payload = good.json()
    assert payload["matches"], payload
    for row in payload["matches"]:
        assert str(root_b.resolve()) in row["file_path"]
