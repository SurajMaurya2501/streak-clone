# Streak Clone

Local NSE strategy builder, backtester, scanner, and paper trader.

## Backend

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

API docs: http://127.0.0.1:8000/docs

## Frontend

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:3000. The Next.js app proxies `/api/*` and `/health` to the FastAPI backend.
