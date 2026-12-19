"""Local chart-image indexing and nearest-match retrieval."""

from __future__ import annotations

import hashlib
import json
import mimetypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from database import DATA_DIR, ChartImageIndex, ChartMatchConfig, ChartMatchIndexState, ChartMatchQuery, utcnow
from models import ChartMatchConfigOut, ChartMatchConfigUpdate, ChartMatchIndexStats

ALLOWED_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
DEFAULT_TOP_K = 5
DEFAULT_MIN_SCORE = 0.55
IMPORTS_ROOT = DATA_DIR / "chart-match-imports"


@dataclass
class MatchRow:
    image_id: int
    file_path: str
    file_name: str
    score: float
    distance: float
    width: int | None
    height: int | None
    mtime_ns: int


def _normalize_path(raw: str) -> Path:
    candidate = Path(raw.strip()).expanduser()
    if not candidate.is_absolute():
        raise HTTPException(status_code=400, detail="Root folder must be an absolute path.")
    return candidate.resolve()


def validate_root_path(raw: str, local_only: bool = True) -> Path:
    root = _normalize_path(raw)
    if local_only and str(root).startswith("\\\\"):
        raise HTTPException(status_code=400, detail="UNC/network paths are disabled in local-only mode.")
    if not root.exists() or not root.is_dir():
        raise HTTPException(status_code=400, detail="Root folder does not exist or is not a directory.")
    return root


def _singleton_config(session: Session) -> ChartMatchConfig:
    row = session.get(ChartMatchConfig, 1)
    if row is None:
        row = ChartMatchConfig(id=1, root_path="", recursive=True, local_only=True, max_candidates=50000)
        session.add(row)
        session.flush()
    return row


def _singleton_index_state(session: Session) -> ChartMatchIndexState:
    row = session.get(ChartMatchIndexState, 1)
    if row is None:
        row = ChartMatchIndexState(
            id=1,
            active_root_path="",
            recursive=True,
            index_fingerprint="",
            is_dirty=True,
            indexed_file_count=0,
            indexed_at=None,
        )
        session.add(row)
        session.flush()
    return row


def _config_fingerprint(root_path: str, recursive: bool) -> str:
    payload = f"{root_path}|recursive={1 if recursive else 0}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _mark_index_dirty(session: Session, cfg: ChartMatchConfig) -> None:
    state = _singleton_index_state(session)
    state.active_root_path = cfg.root_path
    state.recursive = bool(cfg.recursive)
    state.index_fingerprint = _config_fingerprint(cfg.root_path, bool(cfg.recursive))
    state.is_dirty = True
    state.indexed_file_count = 0
    state.indexed_at = None
    state.updated_at = utcnow()
    session.flush()


def get_config(session: Session) -> ChartMatchConfigOut:
    row = _singleton_config(session)
    state = _singleton_index_state(session)
    expected_fingerprint = _config_fingerprint(row.root_path, bool(row.recursive)) if row.root_path else ""
    is_ready = bool(
        row.root_path
        and not state.is_dirty
        and state.active_root_path == row.root_path
        and state.index_fingerprint == expected_fingerprint
        and int(state.indexed_file_count) > 0
        and state.indexed_at is not None
    )
    return ChartMatchConfigOut(
        root_path=row.root_path,
        recursive=bool(row.recursive),
        local_only=bool(row.local_only),
        max_candidates=int(row.max_candidates),
        updated_at=row.updated_at.isoformat() if row.updated_at else None,
        is_index_ready=is_ready,
        indexed_file_count=int(state.indexed_file_count or 0),
        indexed_at=state.indexed_at.isoformat() if state.indexed_at else None,
        indexed_root_path=state.active_root_path or None,
    )


def update_config(session: Session, payload: ChartMatchConfigUpdate) -> ChartMatchConfigOut:
    root = validate_root_path(payload.root_path, payload.local_only)
    row = _singleton_config(session)
    row.root_path = str(root)
    row.recursive = payload.recursive
    row.local_only = payload.local_only
    row.max_candidates = payload.max_candidates
    row.updated_at = utcnow()
    _mark_index_dirty(session, row)
    session.flush()
    return get_config(session)


def _iter_image_paths(root: Path, recursive: bool, max_candidates: int) -> list[Path]:
    if recursive:
        items = (path for path in root.rglob("*") if path.is_file())
    else:
        items = (path for path in root.iterdir() if path.is_file())

    paths: list[Path] = []
    for path in items:
        if path.suffix.lower() not in ALLOWED_IMAGE_SUFFIXES:
            continue
        paths.append(path)
        if len(paths) >= max_candidates:
            break
    return paths


def _load_image_bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Cannot read image file: {path}") from exc


def _image_from_bytes(raw: bytes) -> np.ndarray:
    arr = np.frombuffer(raw, dtype=np.uint8)
    image = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise HTTPException(status_code=400, detail="Uploaded file is not a valid image.")
    return image


def _safe_div(a: np.ndarray, b: float) -> np.ndarray:
    if b == 0:
        return a
    return a / b


def _chart_region(gray: np.ndarray) -> np.ndarray:
    """Try to isolate the chart area and reduce UI chrome noise."""
    if gray.size == 0:
        return gray
    h, w = gray.shape[:2]
    if h < 60 or w < 60:
        return gray

    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blur, 60, 170)
    row_energy = edges.mean(axis=1)
    col_energy = edges.mean(axis=0)

    row_thr = float(np.percentile(row_energy, 55))
    col_thr = float(np.percentile(col_energy, 55))
    rows = np.where(row_energy >= row_thr)[0]
    cols = np.where(col_energy >= col_thr)[0]
    if len(rows) < 20 or len(cols) < 20:
        top = int(h * 0.10)
        bottom = int(h * 0.95)
        left = int(w * 0.06)
        right = int(w * 0.97)
        return gray[top:bottom, left:right]

    top = max(0, int(rows[0]) - 6)
    bottom = min(h, int(rows[-1]) + 7)
    left = max(0, int(cols[0]) - 6)
    right = min(w, int(cols[-1]) + 7)
    if bottom - top < int(h * 0.35) or right - left < int(w * 0.35):
        top = int(h * 0.10)
        bottom = int(h * 0.95)
        left = int(w * 0.06)
        right = int(w * 0.97)
    return gray[top:bottom, left:right]


def _edge_profile(gray: np.ndarray) -> np.ndarray:
    region = _chart_region(gray)
    resized = cv2.resize(region, (192, 192), interpolation=cv2.INTER_AREA)
    edges = cv2.Canny(resized, 50, 150).astype(np.float32) / 255.0
    row = edges.mean(axis=1)
    col = edges.mean(axis=0)
    profile = np.concatenate([row, col]).astype(np.float32)
    norm = float(np.linalg.norm(profile))
    return profile / norm if norm > 0 else profile


def compute_embedding(gray: np.ndarray) -> list[float]:
    """Compute a stable vector for candle-chart similarity."""
    region = _chart_region(gray)
    resized = cv2.resize(region, (256, 256), interpolation=cv2.INTER_AREA)
    normalized = cv2.equalizeHist(resized)
    blurred = cv2.GaussianBlur(normalized, (3, 3), 0)
    edges = cv2.Canny(blurred, 50, 150)

    hist = cv2.calcHist([normalized], [0], None, [32], [0, 256]).flatten().astype(np.float32)
    hist = _safe_div(hist, float(np.linalg.norm(hist) or 1.0))

    tiny_img = cv2.resize(normalized, (16, 16), interpolation=cv2.INTER_AREA).astype(np.float32).flatten() / 255.0
    tiny_edges = cv2.resize(edges, (16, 16), interpolation=cv2.INTER_AREA).astype(np.float32).flatten() / 255.0

    orb = cv2.ORB_create(nfeatures=256)
    keypoints, desc = orb.detectAndCompute(normalized, None)
    kp_count = float(len(keypoints))
    kp_sizes = np.array([kp.size for kp in keypoints], dtype=np.float32) if keypoints else np.zeros(1, dtype=np.float32)
    kp_responses = np.array([kp.response for kp in keypoints], dtype=np.float32) if keypoints else np.zeros(1, dtype=np.float32)
    kp_angles = np.array([kp.angle for kp in keypoints], dtype=np.float32) if keypoints else np.zeros(1, dtype=np.float32)
    kp_stats = np.array(
        [
            kp_count / 256.0,
            float(np.mean(kp_sizes)),
            float(np.std(kp_sizes)),
            float(np.mean(kp_responses)),
            float(np.mean(kp_angles) / 360.0),
        ],
        dtype=np.float32,
    )

    if desc is not None and len(desc):
        desc_mean = desc.astype(np.float32).mean(axis=0) / 255.0
    else:
        desc_mean = np.zeros(32, dtype=np.float32)

    vector = np.concatenate([hist, tiny_img, tiny_edges, kp_stats, desc_mean]).astype(np.float32)
    norm = float(np.linalg.norm(vector))
    if norm > 0:
        vector = vector / norm
    return vector.tolist()


def _parse_embedding(payload: str) -> np.ndarray:
    raw = json.loads(payload or "[]")
    if not isinstance(raw, list):
        return np.zeros(1, dtype=np.float32)
    return np.array(raw, dtype=np.float32)


def _score(query_vec: np.ndarray, candidate_vec: np.ndarray) -> tuple[float, float]:
    if candidate_vec.size == 0 or query_vec.size != candidate_vec.size:
        return 0.0, 1.0
    score = float(np.dot(query_vec, candidate_vec))
    score = max(0.0, min(1.0, score))
    return score, 1.0 - score


def _corr(a: np.ndarray, b: np.ndarray) -> float:
    if a.size == 0 or b.size == 0 or a.size != b.size:
        return 0.0
    a0 = a - float(np.mean(a))
    b0 = b - float(np.mean(b))
    den = float(np.linalg.norm(a0) * np.linalg.norm(b0))
    if den <= 1e-9:
        return 0.0
    value = float(np.dot(a0, b0) / den)
    return max(0.0, min(1.0, (value + 1.0) * 0.5))


def _orb_score(gray_a: np.ndarray, gray_b: np.ndarray) -> float:
    region_a = cv2.resize(_chart_region(gray_a), (256, 256), interpolation=cv2.INTER_AREA)
    region_b = cv2.resize(_chart_region(gray_b), (256, 256), interpolation=cv2.INTER_AREA)
    orb = cv2.ORB_create(nfeatures=400)
    kp_a, des_a = orb.detectAndCompute(region_a, None)
    kp_b, des_b = orb.detectAndCompute(region_b, None)
    if des_a is None or des_b is None or len(kp_a) < 10 or len(kp_b) < 10:
        return 0.0
    matcher = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=False)
    knn = matcher.knnMatch(des_a, des_b, k=2)
    good = []
    for pair in knn:
        if len(pair) < 2:
            continue
        m, n = pair
        if m.distance < 0.78 * n.distance:
            good.append(m)
    denom = max(20.0, float(min(len(kp_a), len(kp_b))))
    ratio = min(1.0, len(good) / denom)
    return float(ratio)


def _sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def build_or_refresh_index(session: Session, rebuild: bool = False) -> ChartMatchIndexStats:
    cfg = _singleton_config(session)
    if not cfg.root_path:
        raise HTTPException(status_code=400, detail="Set chart-match root folder first.")
    root = validate_root_path(cfg.root_path, cfg.local_only)

    if rebuild:
        session.query(ChartImageIndex).delete()
        session.flush()

    existing_rows = session.execute(select(ChartImageIndex)).scalars().all()
    existing_map = {row.file_path: row for row in existing_rows}

    discovered = _iter_image_paths(root, bool(cfg.recursive), int(cfg.max_candidates))
    seen = set()
    added = 0
    updated = 0
    skipped = 0

    for path in discovered:
        full_path = str(path.resolve())
        seen.add(full_path)
        stat = path.stat()
        current = existing_map.get(full_path)
        if current and int(current.mtime_ns) == int(stat.st_mtime_ns) and int(current.size_bytes) == int(stat.st_size):
            skipped += 1
            continue

        raw = _load_image_bytes(path)
        gray = _image_from_bytes(raw)
        vec = compute_embedding(gray)
        sha = _sha256_bytes(raw)

        if current is None:
            row = ChartImageIndex(
                file_path=full_path,
                file_name=path.name,
                mtime_ns=int(stat.st_mtime_ns),
                size_bytes=int(stat.st_size),
                width=int(gray.shape[1]),
                height=int(gray.shape[0]),
                sha256=sha,
                embedding_json=json.dumps(vec),
                indexed_at=utcnow(),
            )
            session.add(row)
            added += 1
        else:
            current.file_name = path.name
            current.mtime_ns = int(stat.st_mtime_ns)
            current.size_bytes = int(stat.st_size)
            current.width = int(gray.shape[1])
            current.height = int(gray.shape[0])
            current.sha256 = sha
            current.embedding_json = json.dumps(vec)
            current.indexed_at = utcnow()
            updated += 1

    removed = 0
    for row in existing_rows:
        if row.file_path not in seen:
            session.delete(row)
            removed += 1

    session.flush()
    total = session.execute(select(ChartImageIndex.id)).all()
    total_count = len(total)
    state = _singleton_index_state(session)
    state.active_root_path = str(root)
    state.recursive = bool(cfg.recursive)
    state.index_fingerprint = _config_fingerprint(cfg.root_path, bool(cfg.recursive))
    state.is_dirty = False
    state.indexed_file_count = total_count
    state.indexed_at = utcnow()
    state.updated_at = utcnow()
    session.flush()
    return ChartMatchIndexStats(
        total_indexed=total_count,
        added=added,
        updated=updated,
        removed=removed,
        skipped=skipped,
        is_index_ready=total_count > 0,
        indexed_file_count=total_count,
        indexed_at=state.indexed_at.isoformat() if state.indexed_at else None,
    )


def query_similar_images(
    session: Session,
    query_bytes: bytes,
    query_name: str,
    *,
    top_k: int = DEFAULT_TOP_K,
    min_score: float = DEFAULT_MIN_SCORE,
) -> dict[str, Any]:
    top_k = max(1, min(int(top_k), 50))
    min_score = max(0.0, min(float(min_score), 1.0))

    cfg = _singleton_config(session)
    if not cfg.root_path:
        raise HTTPException(status_code=400, detail="Set chart-match root folder first.")
    root = validate_root_path(cfg.root_path, bool(cfg.local_only))
    state = _singleton_index_state(session)
    expected_fingerprint = _config_fingerprint(cfg.root_path, bool(cfg.recursive))
    if (
        state.is_dirty
        or state.active_root_path != cfg.root_path
        or state.index_fingerprint != expected_fingerprint
        or int(state.indexed_file_count or 0) <= 0
    ):
        raise HTTPException(status_code=400, detail="Source changed, rebuild index first.")

    query_gray = _image_from_bytes(query_bytes)
    query_vec = np.array(compute_embedding(query_gray), dtype=np.float32)
    query_edge = _edge_profile(query_gray)
    rows = session.execute(select(ChartImageIndex)).scalars().all()
    scoped_rows: list[ChartImageIndex] = []
    for row in rows:
        row_path = Path(row.file_path).resolve()
        if row_path == root or root in row_path.parents:
            scoped_rows.append(row)
    rows = scoped_rows
    indexed_count = len(rows)
    if indexed_count == 0:
        raise HTTPException(status_code=400, detail="No indexed images found for the active source. Rebuild index first.")

    base_scored: list[tuple[ChartImageIndex, float, float]] = []
    for row in rows:
        candidate_vec = _parse_embedding(row.embedding_json)
        base_score, base_dist = _score(query_vec, candidate_vec)
        base_scored.append((row, base_score, base_dist))
    base_scored.sort(key=lambda item: item[1], reverse=True)

    shortlist = base_scored[: max(30, top_k * 12)]
    reranked: list[MatchRow] = []
    for row, base_score, _base_dist in shortlist:
        try:
            raw = Path(row.file_path).read_bytes()
            cand_gray = _image_from_bytes(raw)
        except Exception:
            continue
        edge_score = _corr(query_edge, _edge_profile(cand_gray))
        orb_score = _orb_score(query_gray, cand_gray)
        final_score = (0.45 * base_score) + (0.35 * orb_score) + (0.20 * edge_score)
        final_score = max(0.0, min(1.0, float(final_score)))
        if final_score < min_score:
            continue
        reranked.append(
            MatchRow(
                image_id=int(row.id),
                file_path=row.file_path,
                file_name=row.file_name,
                score=round(final_score, 6),
                distance=round(1.0 - final_score, 6),
                width=row.width,
                height=row.height,
                mtime_ns=int(row.mtime_ns),
            )
        )
    reranked.sort(key=lambda item: item.score, reverse=True)
    matches = reranked[:top_k]

    history_payload = [
        {
            "image_id": item.image_id,
            "file_path": item.file_path,
            "file_name": item.file_name,
            "score": item.score,
            "distance": item.distance,
        }
        for item in matches
    ]
    session.add(
        ChartMatchQuery(
            file_name=query_name or "query-image",
            top_k=top_k,
            min_score=min_score,
            result_json=json.dumps(history_payload),
            created_at=utcnow(),
        )
    )
    session.flush()

    return {
        "query_file": query_name or "query-image",
        "top_k": top_k,
        "min_score": min_score,
        "indexed_images": indexed_count,
        "matches": [item.__dict__ for item in matches],
        "message": None if matches else "No confident match found. Try lowering the score threshold or indexing more examples.",
    }


def query_history(session: Session, limit: int = 20) -> list[dict[str, Any]]:
    rows = (
        session.execute(select(ChartMatchQuery).order_by(ChartMatchQuery.created_at.desc()).limit(max(1, min(limit, 100))))
        .scalars()
        .all()
    )
    out: list[dict[str, Any]] = []
    for row in rows:
        out.append(
            {
                "id": row.id,
                "file_name": row.file_name,
                "top_k": row.top_k,
                "min_score": row.min_score,
                "results": json.loads(row.result_json or "[]"),
                "created_at": row.created_at.isoformat(),
            }
        )
    return out


def resolve_image_preview(session: Session, image_id: int) -> tuple[bytes, str]:
    row = session.get(ChartImageIndex, int(image_id))
    if row is None:
        raise HTTPException(status_code=404, detail="Indexed image not found.")
    cfg = _singleton_config(session)
    root = validate_root_path(cfg.root_path, cfg.local_only)
    path = Path(row.file_path).resolve()
    if root not in path.parents and path != root:
        raise HTTPException(status_code=403, detail="Image path is outside configured root.")
    raw = _load_image_bytes(path)
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return raw, mime


def _safe_relative_path(name: str) -> Path:
    cleaned = str(name or "").replace("\\", "/").strip("/")
    if not cleaned:
        raise HTTPException(status_code=400, detail="Uploaded file has no valid name.")
    parts = [part for part in cleaned.split("/") if part not in {"", ".", ".."}]
    if not parts:
        raise HTTPException(status_code=400, detail="Uploaded file path is invalid.")
    return Path(*parts)


def import_uploaded_folder(session: Session, files: list[tuple[str, bytes]]) -> dict[str, Any]:
    if not files:
        raise HTTPException(status_code=400, detail="No files uploaded.")
    if len(files) > 20000:
        raise HTTPException(status_code=400, detail="Too many files uploaded at once (max 20000).")

    IMPORTS_ROOT.mkdir(parents=True, exist_ok=True)
    import_dir = IMPORTS_ROOT / f"import-{int(utcnow().timestamp())}"
    import_dir.mkdir(parents=True, exist_ok=True)

    imported = 0
    skipped = 0
    total_bytes = 0

    for original_name, raw in files:
        rel = _safe_relative_path(original_name)
        if rel.suffix.lower() not in ALLOWED_IMAGE_SUFFIXES:
            skipped += 1
            continue
        total_bytes += len(raw)
        if total_bytes > 512 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="Upload payload too large (max 512 MB per import).")
        target = (import_dir / rel).resolve()
        if import_dir not in target.parents and target != import_dir:
            raise HTTPException(status_code=400, detail="Unsafe uploaded path.")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
        imported += 1

    if imported == 0:
        raise HTTPException(status_code=400, detail="No valid image files found in uploaded folder.")

    cfg = _singleton_config(session)
    cfg.root_path = str(import_dir.resolve())
    cfg.recursive = True
    cfg.local_only = True
    cfg.max_candidates = max(cfg.max_candidates, imported)
    cfg.updated_at = utcnow()
    _mark_index_dirty(session, cfg)
    session.flush()
    return {"root_path": cfg.root_path, "imported": imported, "skipped": skipped}
