import json
import os
import re
import shutil
import sys
import tempfile
import traceback
import hashlib
import hmac
import base64
from datetime import datetime
from pathlib import Path
from typing import Dict

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel


ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.append(str(ROOT_DIR))

DB_IMPORT_ERROR = ""
FORCE_LOCAL_USERS = os.getenv("FORCE_LOCAL_USERS", "").strip().lower() in {"1", "true", "yes"}
try:
    if FORCE_LOCAL_USERS:
        raise RuntimeError("Forced local users mode by FORCE_LOCAL_USERS.")
    from backend.db import authenticate_user, create_user, init_users_table
except Exception as e:
    DB_IMPORT_ERROR = str(e)

    def _load_users_local(path: Path) -> Dict:
        if not path.exists():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save_users_local(path: Path, data: Dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def _hash_password_local(password: str) -> str:
        iterations = 120_000
        salt = os.urandom(16)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
        return (
            "pbkdf2_sha256$"
            + str(iterations)
            + "$"
            + base64.b64encode(salt).decode("ascii")
            + "$"
            + base64.b64encode(digest).decode("ascii")
        )

    def _verify_password_local(password: str, stored: str) -> bool:
        try:
            algo, iter_s, salt_b64, digest_b64 = stored.split("$", 3)
            if algo != "pbkdf2_sha256":
                return False
            iterations = int(iter_s)
            salt = base64.b64decode(salt_b64.encode("ascii"))
            expected = base64.b64decode(digest_b64.encode("ascii"))
            actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
            return hmac.compare_digest(actual, expected)
        except Exception:
            return False

    def init_users_table():
        return

    def create_user(email, password, first_name, middle_name, last_name, phone, gender):
        email = (email or "").strip().lower()
        users = _load_users_local(USERS_DB_PATH)
        if email in users:
            return False, "Email already registered."
        users[email] = {
            "password_hash": _hash_password_local(password),
            "first_name": first_name or "",
            "middle_name": middle_name or "",
            "last_name": last_name or "",
            "phone": phone or "",
            "gender": gender or "",
            "created_at": datetime.utcnow().isoformat(),
        }
        _save_users_local(USERS_DB_PATH, users)
        return True, ""

    def authenticate_user(email, password):
        email = (email or "").strip().lower()
        users = _load_users_local(USERS_DB_PATH)
        rec = users.get(email)
        if not rec:
            return False
        return _verify_password_local(password, rec.get("password_hash", ""))
APP_IMPORT_ERROR = ""
try:
    from ai_enhancer import (
        detect_point_lines_for_layout,
        enhance_resume,
        generate_dynamic_fields,
        generate_template_schema,
    )
    from ats_engine import calculate_ats_score
    from pdf_generator import generate_resume_pdf
    from resume_parser import parse_docx
    from template_builder import build_template_from_docx, save_schema
    from template_renderer import (
        convert_docx_to_pdf,
        post_process_docx_with_ai_layout,
        render_template_to_docx,
    )
except Exception as e:
    APP_IMPORT_ERROR = str(e)

    def _raise_import_error():
        raise RuntimeError(f"Application modules unavailable: {APP_IMPORT_ERROR}")

    def detect_point_lines_for_layout(*args, **kwargs):
        _raise_import_error()

    def enhance_resume(*args, **kwargs):
        _raise_import_error()

    def generate_dynamic_fields(*args, **kwargs):
        _raise_import_error()

    def generate_template_schema(*args, **kwargs):
        _raise_import_error()

    def calculate_ats_score(*args, **kwargs):
        _raise_import_error()

    def generate_resume_pdf(*args, **kwargs):
        _raise_import_error()

    def parse_docx(*args, **kwargs):
        _raise_import_error()

    def build_template_from_docx(*args, **kwargs):
        _raise_import_error()

    def save_schema(*args, **kwargs):
        _raise_import_error()

    def convert_docx_to_pdf(*args, **kwargs):
        _raise_import_error()

    def post_process_docx_with_ai_layout(*args, **kwargs):
        _raise_import_error()

    def render_template_to_docx(*args, **kwargs):
        _raise_import_error()


ARTIFACTS_DIR = ROOT_DIR / "artifacts"
USERS_DIR = ARTIFACTS_DIR / "users"
USERS_DB_PATH = ARTIFACTS_DIR / "users.json"
FRONTEND_DIST_DIR = ROOT_DIR / "frontend" / "dist"
GLOBAL_TEMPLATE_PATH = ROOT_DIR / "templates" / "stanford_resume_template.docx"
GLOBAL_SCHEMA_PATH = ROOT_DIR / "templates" / "stanford_resume_schema.json"


DEFAULT_GLOBAL_PLACEHOLDERS = [
    "Name", "Location", "Phone", "Email", "Summary",
    "Experience1RoleCompany", "Experience1Date", "Experience1Point1", "Experience1Point2", "Experience1Point3", "Experience1Point4",
    "Experience2RoleCompany", "Experience2Date", "Experience2Point1", "Experience2Point2", "Experience2Point3",
    "Experience3RoleCompany", "Experience3Date", "Experience3Point1", "Experience3Point2", "Experience3Point3",
    "Project1Name", "Project1Point1", "Project1Point2",
    "Project2Name", "Project2Point1", "Project2Point2",
    "SkillsProgramming", "SkillsFrameworks", "SkillsData", "SkillsCloud",
    "EducationDegreeSchool", "EducationDate", "EducationCoursework",
    "Cert1Name", "Cert1Date", "Cert2Name", "Cert2Date",
]


def _create_default_global_template(template_path: Path, schema_path: Path) -> None:
    from docx import Document
    from docx.shared import Pt

    template_path.parent.mkdir(parents=True, exist_ok=True)
    schema_path.parent.mkdir(parents=True, exist_ok=True)

    if not template_path.exists():
        doc = Document()
        style = doc.styles["Normal"]
        style.font.name = "Times New Roman"
        style.font.size = Pt(11)

        def ph(name: str) -> str:
            return "{{" + name + "}}"

        p = doc.add_paragraph(ph("Name"))
        p.alignment = 1
        for r in p.runs:
            r.bold = True
            r.font.size = Pt(16)
        p = doc.add_paragraph(f"{ph('Location')} | {ph('Phone')} | {ph('Email')}")
        p.alignment = 1

        doc.add_paragraph("SUMMARY").runs[0].bold = True
        doc.add_paragraph(ph("Summary"))
        doc.add_paragraph("PROFESSIONAL EXPERIENCE").runs[0].bold = True
        for i, bullets in [(1, 4), (2, 3), (3, 3)]:
            doc.add_paragraph(ph(f"Experience{i}RoleCompany")).runs[0].bold = True
            doc.add_paragraph(ph(f"Experience{i}Date"))
            for j in range(1, bullets + 1):
                doc.add_paragraph(ph(f"Experience{i}Point{j}"))
        doc.add_paragraph("RECENT PROJECTS").runs[0].bold = True
        for i, bullets in [(1, 2), (2, 2)]:
            doc.add_paragraph(ph(f"Project{i}Name")).runs[0].bold = True
            for j in range(1, bullets + 1):
                doc.add_paragraph(ph(f"Project{i}Point{j}"))
        doc.add_paragraph("TECHNICAL SKILLS").runs[0].bold = True
        doc.add_paragraph(f"Programming & Scripting: {ph('SkillsProgramming')}")
        doc.add_paragraph(f"Frameworks: {ph('SkillsFrameworks')}")
        doc.add_paragraph(f"Data & Semantic Integration: {ph('SkillsData')}")
        doc.add_paragraph(f"DevOps & Cloud: {ph('SkillsCloud')}")
        doc.add_paragraph("EDUCATION").runs[0].bold = True
        doc.add_paragraph(ph("EducationDegreeSchool"))
        doc.add_paragraph(ph("EducationDate"))
        doc.add_paragraph(f"Course Work: {ph('EducationCoursework')}")
        doc.add_paragraph("CERTIFICATIONS").runs[0].bold = True
        doc.add_paragraph(ph("Cert1Name"))
        doc.add_paragraph(ph("Cert1Date"))
        doc.add_paragraph(ph("Cert2Name"))
        doc.add_paragraph(ph("Cert2Date"))
        doc.save(template_path)

    if not schema_path.exists():
        schema_path.write_text(
            json.dumps({"placeholders": DEFAULT_GLOBAL_PLACEHOLDERS, "replacements": []}, indent=2),
            encoding="utf-8",
        )


def _ensure_global_template_assets() -> None:
    if GLOBAL_TEMPLATE_PATH.exists() and GLOBAL_SCHEMA_PATH.exists():
        return
    _create_default_global_template(GLOBAL_TEMPLATE_PATH, GLOBAL_SCHEMA_PATH)

app = FastAPI(title="Resume ATS API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
USERS_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/artifacts", StaticFiles(directory=str(ARTIFACTS_DIR)), name="artifacts")
if (FRONTEND_DIST_DIR / "assets").exists():
    app.mount(
        "/assets",
        StaticFiles(directory=str(FRONTEND_DIST_DIR / "assets")),
        name="frontend-assets",
    )


class LoginRequest(BaseModel):
    email: str
    password: str


class RegisterRequest(BaseModel):
    email: str
    password: str
    confirm_password: str
    first_name: str = ""
    middle_name: str = ""
    last_name: str = ""
    phone: str = ""
    gender: str = ""


class GenerateRequest(BaseModel):
    email: str
    password: str
    job_description: str
    company_point_counts: Dict[str, int] = {}
    project_point_counts: Dict[str, int] = {}


def _user_id_from_email(email: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_.-]+", "_", (email or "").strip().lower()) or "user"


def _user_dir(email: str) -> Path:
    return USERS_DIR / _user_id_from_email(email)


def _user_template_path(email: str) -> Path:
    return _user_dir(email) / "stored_resume_template.docx"


def _user_schema_path(email: str) -> Path:
    return _user_dir(email) / "template_schema.json"


def _user_base_text_path(email: str) -> Path:
    return _user_dir(email) / "base_resume_text.txt"


def _user_outputs_dir(email: str) -> Path:
    return _user_dir(email) / "outputs"


def _user_original_docx_path(email: str) -> Path:
    return _user_dir(email) / "original_resume.docx"


def _user_filter_config_path(email: str) -> Path:
    return _user_dir(email) / "filter_config.json"


def _authenticate(email: str, password: str) -> bool:
    return authenticate_user(email, password)


def _append_metadata(email: str, metadata: Dict) -> None:
    out_dir = _user_outputs_dir(email)
    out_dir.mkdir(parents=True, exist_ok=True)
    meta_path = out_dir / "metadata.jsonl"
    with meta_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(metadata) + "\n")


def _artifacts_url(path: Path) -> str:
    rel = path.resolve().relative_to(ARTIFACTS_DIR.resolve())
    return "/artifacts/" + str(rel).replace("\\", "/")


def _ensure_pdf_for_docx(docx_path: Path) -> Path | None:
    try:
        out_pdf = Path(convert_docx_to_pdf(str(docx_path)))
        if out_pdf.exists():
            return out_pdf
    except Exception:
        pass
    try:
        resume_text = parse_docx(str(docx_path))
        pdf_bytes = generate_resume_pdf(resume_text)
        fallback = docx_path.with_name(docx_path.stem + "_fallback.pdf")
        fallback.write_bytes(pdf_bytes)
        return fallback if fallback.exists() else None
    except Exception:
        return None


@app.get("/api/health")
def health():
    return {
        "ok": not bool(APP_IMPORT_ERROR),
        "db_import_error": DB_IMPORT_ERROR or "",
        "app_import_error": APP_IMPORT_ERROR or "",
    }


@app.on_event("startup")
def _startup():
    if DB_IMPORT_ERROR:
        print(f"Startup warning: DB module unavailable, using local users file fallback. Error: {DB_IMPORT_ERROR}")
    if APP_IMPORT_ERROR:
        print(f"Startup warning: App module import failed. Error: {APP_IMPORT_ERROR}")
    try:
        init_users_table()
    except Exception as e:
        # Keep API process alive; DB wiring can be fixed post-deploy.
        print(f"Startup warning: DB init failed: {e}")
    try:
        _ensure_global_template_assets()
    except Exception as e:
        print(f"Startup warning: Global template init failed: {e}")


@app.post("/api/auth/register")
def register(payload: RegisterRequest):
    try:
        email = payload.email.strip().lower()
        if payload.password != payload.confirm_password:
            raise HTTPException(status_code=400, detail="Passwords do not match.")
        ok, err = create_user(
            email=email,
            password=payload.password,
            first_name=payload.first_name,
            middle_name=payload.middle_name,
            last_name=payload.last_name,
            phone=payload.phone,
            gender=payload.gender,
        )
        if not ok:
            raise HTTPException(status_code=400, detail=err or "Unable to create user.")
        return {"ok": True}
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Register failed: {e}")


@app.post("/api/auth/login")
def login(payload: LoginRequest):
    if not _authenticate(payload.email, payload.password):
        raise HTTPException(status_code=401, detail="Invalid credentials.")
    filter_config = {}
    filter_path = _user_filter_config_path(payload.email.strip().lower())
    if filter_path.exists():
        try:
            filter_config = json.loads(filter_path.read_text(encoding="utf-8"))
        except Exception:
            filter_config = {}
    return {"ok": True, "filters": filter_config}


@app.post("/api/template/setup")
async def setup_template(
    email: str = Form(...),
    password: str = Form(...),
    resume: UploadFile = File(...),
):
    email = email.strip().lower()
    if not _authenticate(email, password):
        raise HTTPException(status_code=401, detail="Invalid credentials.")
    filename = (resume.filename or "").lower()
    if not filename.endswith(".docx"):
        raise HTTPException(status_code=400, detail="Resume must be DOCX.")

    with tempfile.NamedTemporaryFile(delete=False, suffix=".docx") as tmp:
        tmp.write(await resume.read())
        uploaded_docx_path = tmp.name

    resume_text = parse_docx(uploaded_docx_path)
    if not resume_text:
        raise HTTPException(status_code=400, detail="Unable to parse uploaded DOCX.")

    udir = _user_dir(email)
    udir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(uploaded_docx_path, _user_original_docx_path(email))
    _user_base_text_path(email).write_text(resume_text, encoding="utf-8")
    _user_filter_config_path(email).write_text(
        json.dumps(
            {
                "companies": [],
                "projects": [],
                "company_point_counts": {},
                "project_point_counts": {},
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    return {
        "ok": True,
        "filters": {
            "companies": [],
            "projects": [],
            "company_point_counts": {},
            "project_point_counts": {},
        },
    }


@app.post("/api/resume/generate")
def generate(payload: GenerateRequest):
    email = payload.email.strip().lower()
    if not _authenticate(email, payload.password):
        raise HTTPException(status_code=401, detail="Invalid credentials.")
    if not payload.job_description.strip():
        raise HTTPException(status_code=400, detail="Job description is required.")

    _ensure_global_template_assets()
    template_path = GLOBAL_TEMPLATE_PATH
    schema_path = GLOBAL_SCHEMA_PATH
    base_text_path = _user_base_text_path(email)
    if not base_text_path.exists():
        raise HTTPException(status_code=400, detail="Global template or user base resume not found.")

    base_resume_text = base_text_path.read_text(encoding="utf-8")
    try:
        schema_data = json.loads(schema_path.read_text(encoding="utf-8"))
    except Exception:
        schema_data = {}
    placeholders = schema_data.get("placeholders", []) if isinstance(schema_data, dict) else []

    score_before, _ = calculate_ats_score(base_resume_text, payload.job_description)
    enhanced_resume = enhance_resume(base_resume_text, payload.job_description)
    score_after, _ = calculate_ats_score(enhanced_resume, payload.job_description)
    fields = generate_dynamic_fields(enhanced_resume, payload.job_description, placeholders)

    out_docx_tmp = render_template_to_docx(str(template_path), fields)
    try:
        rendered_text = parse_docx(out_docx_tmp)
        ai_point_lines = detect_point_lines_for_layout(rendered_text)
        post_process_docx_with_ai_layout(out_docx_tmp, ai_point_lines)
    except Exception:
        # Continue with base rendered file if AI layout pass fails.
        pass

    out_dir = _user_outputs_dir(email)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    final_docx = out_dir / f"final_resume_{stamp}.docx"
    shutil.copyfile(out_docx_tmp, final_docx)

    final_pdf = _ensure_pdf_for_docx(final_docx)
    preview_text = parse_docx(str(final_docx))

    metadata = {
        "timestamp_utc": datetime.utcnow().isoformat(),
        "email": email,
        "ats_before": score_before,
        "ats_after": score_after,
        "output_docx": str(final_docx),
        "output_pdf": str(final_pdf) if final_pdf else "",
        "placeholder_count": len(placeholders),
        "company_point_counts": payload.company_point_counts,
        "project_point_counts": payload.project_point_counts,
        "job_description_excerpt": payload.job_description[:400],
    }
    _append_metadata(email, metadata)

    return {
        "ok": True,
        "ats_before": score_before,
        "ats_after": score_after,
        "preview_text": preview_text,
        "docx_url": _artifacts_url(final_docx),
        "pdf_url": _artifacts_url(final_pdf) if final_pdf else "",
    }


@app.get("/", include_in_schema=False)
def serve_frontend_root():
    index_path = FRONTEND_DIST_DIR / "index.html"
    if index_path.exists():
        return FileResponse(str(index_path), media_type="text/html")
    return HTMLResponse(
        "<h3>Frontend build not found.</h3><p>Build React app into frontend/dist.</p>",
        status_code=503,
    )


@app.get("/{full_path:path}", include_in_schema=False)
def serve_frontend_spa(full_path: str):
    if full_path.startswith("api/") or full_path.startswith("artifacts/"):
        raise HTTPException(status_code=404, detail="Not found")

    candidate = FRONTEND_DIST_DIR / full_path
    if candidate.exists() and candidate.is_file():
        return FileResponse(str(candidate))

    index_path = FRONTEND_DIST_DIR / "index.html"
    if index_path.exists():
        return FileResponse(str(index_path), media_type="text/html")
    return HTMLResponse("Frontend build not found.", status_code=503)
