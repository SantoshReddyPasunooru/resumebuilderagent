## Resume ATS Platform (React + FastAPI)

This project is now split into:
- `backend/` FastAPI API server
- `frontend/` React (Vite) web app

The backend reuses your existing Python resume pipeline:
- template generation from uploaded DOCX
- ATS-targeted resume enhancement (OpenRouter / Grok)
- placeholder filling + final DOCX/PDF generation
- per-user metadata storage

### Run

1. Install Python dependencies:
```bash
pip install -r requirements.txt
```

2. Start backend:
```bash
cd backend
uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

3. Start frontend:
```bash
cd frontend
npm install
npm run dev
```

4. Open:
- Frontend: `http://127.0.0.1:5173`
- Backend API: `http://127.0.0.1:8000`

