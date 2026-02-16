import json
import os
import re
import shutil
import tempfile
import base64
from datetime import datetime

import streamlit as st
import streamlit.components.v1 as components

from ai_enhancer import enhance_resume, generate_dynamic_fields
from ats_engine import calculate_ats_score
from pdf_generator import generate_resume_pdf
from resume_parser import parse_docx
from template_renderer import convert_docx_to_pdf, render_template_to_docx


APP_DIR = os.path.dirname(__file__)
ARTIFACTS_DIR = os.path.join(APP_DIR, "artifacts")
USERS_DIR = os.path.join(ARTIFACTS_DIR, "users")
USERS_DB_PATH = os.path.join(ARTIFACTS_DIR, "users.json")
GLOBAL_TEMPLATE_PATH = os.path.join(APP_DIR, "templates", "stanford_resume_template.docx")
GLOBAL_SCHEMA_PATH = os.path.join(APP_DIR, "templates", "stanford_resume_schema.json")

st.set_page_config(page_title="Resume ATS Platform", layout="wide")


def ensure_dirs():
    os.makedirs(ARTIFACTS_DIR, exist_ok=True)
    os.makedirs(USERS_DIR, exist_ok=True)


def load_users():
    if not os.path.isfile(USERS_DB_PATH):
        return {}
    try:
        with open(USERS_DB_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_users(data):
    ensure_dirs()
    with open(USERS_DB_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def user_id_from_email(email):
    cleaned = re.sub(r"[^a-zA-Z0-9_.-]+", "_", (email or "").strip().lower())
    return cleaned or "user"


def user_dir(user_email):
    return os.path.join(USERS_DIR, user_id_from_email(user_email))


def user_template_path(user_email):
    return os.path.join(user_dir(user_email), "stored_resume_template.docx")


def user_schema_path(user_email):
    return os.path.join(user_dir(user_email), "template_schema.json")


def user_base_text_path(user_email):
    return os.path.join(user_dir(user_email), "base_resume_text.txt")


def user_outputs_dir(user_email):
    return os.path.join(user_dir(user_email), "outputs")


def read_text_file(path):
    if not os.path.isfile(path):
        return ""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""


def read_schema(path):
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def append_metadata(user_email, metadata):
    out_dir = user_outputs_dir(user_email)
    os.makedirs(out_dir, exist_ok=True)
    meta_path = os.path.join(out_dir, "metadata.jsonl")
    with open(meta_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(metadata) + "\n")


def ensure_pdf_exists_for_docx(docx_path, pdf_path_hint=""):
    if pdf_path_hint and os.path.isfile(pdf_path_hint):
        return pdf_path_hint
    if not docx_path or not os.path.isfile(docx_path):
        return ""
    try:
        out_pdf = convert_docx_to_pdf(docx_path)
        if out_pdf and os.path.isfile(out_pdf):
            return out_pdf
    except Exception:
        pass

    # Fallback: generate a text-based PDF so preview/download still works.
    try:
        resume_text = parse_docx(docx_path)
        pdf_bytes = generate_resume_pdf(resume_text)
        fallback_pdf = os.path.splitext(docx_path)[0] + "_fallback.pdf"
        with open(fallback_pdf, "wb") as f:
            f.write(pdf_bytes)
        if os.path.isfile(fallback_pdf):
            return fallback_pdf
    except Exception:
        return ""
    return ""


def render_pdf_preview(pdf_path, height=420):
    if not pdf_path or not os.path.isfile(pdf_path):
        return False
    with open(pdf_path, "rb") as f:
        pdf_b64 = base64.b64encode(f.read()).decode("utf-8")
    html = f"""
    <embed src="data:application/pdf;base64,{pdf_b64}" type="application/pdf" width="100%" height="{height}px" />
    """
    components.html(html, height=height + 8, scrolling=False)
    return True


def register_user(
    email,
    password,
    confirm_password,
    first_name,
    middle_name,
    last_name,
    phone,
    gender,
    resume_file,
):
    email = (email or "").strip().lower()
    if not email:
        return False, "Email is required."
    if not password:
        return False, "Password is required."
    if password != confirm_password:
        return False, "Password and confirm password do not match."
    if resume_file is None:
        return False, "Resume DOCX is required."

    users = load_users()
    if email in users:
        return False, "Email already registered."

    with tempfile.NamedTemporaryFile(delete=False, suffix=".docx") as tmp:
        tmp.write(resume_file.getbuffer())
        uploaded_docx_path = tmp.name

    resume_text = parse_docx(uploaded_docx_path)
    if not resume_text:
        return False, "Unable to parse uploaded DOCX."

    udir = user_dir(email)
    os.makedirs(udir, exist_ok=True)
    shutil.copyfile(uploaded_docx_path, os.path.join(udir, "original_resume.docx"))
    with open(user_base_text_path(email), "w", encoding="utf-8") as f:
        f.write(resume_text)

    users[email] = {
        "password": password,
        "first_name": first_name.strip(),
        "middle_name": middle_name.strip(),
        "last_name": last_name.strip(),
        "phone": phone.strip(),
        "gender": gender.strip(),
        "created_at": datetime.utcnow().isoformat(),
    }
    save_users(users)
    return True, "Registration successful."


def authenticate(email, password):
    users = load_users()
    user = users.get((email or "").strip().lower())
    if not user:
        return False
    return user.get("password") == password


def init_state():
    if "logged_in" not in st.session_state:
        st.session_state["logged_in"] = False
    if "user_email" not in st.session_state:
        st.session_state["user_email"] = ""
    if "auth_mode" not in st.session_state:
        st.session_state["auth_mode"] = "login"
    if "generated_preview_text" not in st.session_state:
        st.session_state["generated_preview_text"] = ""
    if "generated_docx_path" not in st.session_state:
        st.session_state["generated_docx_path"] = ""
    if "generated_pdf_path" not in st.session_state:
        st.session_state["generated_pdf_path"] = ""


def inject_styles():
    st.markdown(
        """
        <style>
        .stApp {
            background: #ffffff;
        }
        .main .block-container {
            max-width: 100% !important;
            padding-top: 1.2rem;
            padding-left: 2rem;
            padding-right: 2rem;
        }
        .hero-title {
            color: #1f1f1f;
            font-weight: 700;
            font-size: 2.0rem;
            letter-spacing: 0.3px;
            margin-bottom: 8px;
        }
        .hero-subtitle {
            color: #2e2e2e;
            opacity: 0.85;
            margin-bottom: 14px;
        }
        .mode-title {
            color: #1f1f1f;
            font-weight: 600;
            margin-bottom: 8px;
        }
        .box-title {
            color: #1b1b1b;
            font-weight: 700;
            margin-bottom: 8px;
        }
        div[data-testid="stContainer"] {
            background: rgba(135, 135, 135, 0.18);
            backdrop-filter: blur(10px);
            -webkit-backdrop-filter: blur(10px);
            border: 2px solid #808080;
            border-radius: 16px;
            padding: 14px 14px 10px 14px;
            box-shadow: 0 6px 16px rgba(0, 0, 0, 0.08);
            height: 620px;
            overflow-y: auto;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def auth_page():
    st.markdown("<div class='hero-title'>Resume ATS Platform</div>", unsafe_allow_html=True)
    st.markdown(
        "<div class='hero-subtitle'>Login or create an account to generate ATS-optimized resumes from your stored template.</div>",
        unsafe_allow_html=True,
    )
    col_left, col_right = st.columns(2)

    with col_left:
        with st.container(border=True):
            st.markdown("<div class='box-title'>Testimonials</div>", unsafe_allow_html=True)
            st.info(
                "Used this tool to tailor resumes per job description and improved interview callbacks."
            )
            st.info("Template-based flow saved manual editing time for every application.")
            st.info("ATS-focused keyword optimization made resume updates more consistent.")
            st.info("Generated DOCX/PDF outputs are stored with metadata for tracking and reuse.")
            st.caption(
                "Tip: Register once with your resume template, then generate role-specific versions quickly."
            )

    with col_right:
        with st.container(border=True):
            st.markdown("<div class='box-title'>Account Access</div>", unsafe_allow_html=True)
            st.radio(
                "Auth Mode",
                ["login", "register"],
                horizontal=True,
                key="auth_mode",
                label_visibility="collapsed",
                format_func=lambda x: "Login" if x == "login" else "Register",
            )

            if st.session_state["auth_mode"] == "login":
                st.markdown("<div class='mode-title'>Login</div>", unsafe_allow_html=True)
                st.caption("Use your registered email and password to access your saved template.")
                login_email = st.text_input("Email", key="login_email")
                login_pass = st.text_input("Password", type="password", key="login_password")
                if st.button("Continue Login", use_container_width=True):
                    if authenticate(login_email, login_pass):
                        st.session_state["logged_in"] = True
                        st.session_state["user_email"] = login_email.strip().lower()
                        st.rerun()
                    else:
                        st.error("Invalid email or password.")
            else:
                st.markdown("<div class='mode-title'>Register</div>", unsafe_allow_html=True)
                row1 = st.columns(2)
                with row1[0]:
                    reg_email = st.text_input("Email", key="reg_email")
                with row1[1]:
                    reg_phone = st.text_input("Phone Number", key="reg_phone")

                row2 = st.columns(2)
                with row2[0]:
                    reg_pass = st.text_input("Password", type="password", key="reg_password")
                with row2[1]:
                    reg_confirm = st.text_input(
                        "Confirm Password", type="password", key="reg_confirm_password"
                    )

                row3 = st.columns(3)
                with row3[0]:
                    reg_first_name = st.text_input("First Name", key="reg_first_name")
                with row3[1]:
                    reg_middle_name = st.text_input("Middle Name", key="reg_middle_name")
                with row3[2]:
                    reg_last_name = st.text_input("Last Name", key="reg_last_name")

                row4 = st.columns(2)
                with row4[0]:
                    reg_gender = st.selectbox(
                        "Gender", ["Male", "Female", "Other"], key="reg_gender"
                    )
                with row4[1]:
                    reg_resume = st.file_uploader(
                        "Resume (DOCX only)", type=["docx"], key="reg_resume_docx"
                    )

                if st.button("Create Account", use_container_width=True):
                    with st.spinner("Creating template from uploaded DOCX..."):
                        ok, msg = register_user(
                            reg_email,
                            reg_pass,
                            reg_confirm,
                            reg_first_name,
                            reg_middle_name,
                            reg_last_name,
                            reg_phone,
                            reg_gender,
                            reg_resume,
                        )
                    if ok:
                        st.success(msg)
                        st.session_state["logged_in"] = True
                        st.session_state["user_email"] = reg_email.strip().lower()
                        st.rerun()
                    else:
                        st.error(msg)


def dashboard_page():
    user_email = st.session_state["user_email"]
    st.title("ATS Resume Generator")
    st.caption(f"Logged in as: {user_email}")

    if st.button("Logout"):
        st.session_state["logged_in"] = False
        st.session_state["user_email"] = ""
        st.session_state["generated_preview_text"] = ""
        st.session_state["generated_docx_path"] = ""
        st.session_state["generated_pdf_path"] = ""
        st.rerun()

    template_path = GLOBAL_TEMPLATE_PATH
    schema_path = GLOBAL_SCHEMA_PATH
    base_path = user_base_text_path(user_email)

    if not os.path.isfile(template_path) or not os.path.isfile(schema_path):
        st.error("Global Stanford template files are missing.")
        return

    base_resume_text = read_text_file(base_path)
    schema = read_schema(schema_path)
    placeholders = schema.get("placeholders", [])

    col_left, col_right = st.columns(2)
    with col_left:
        st.subheader("Job Description")
        jd_text = st.text_area("Paste Job Description", height=360, key="jd_input")
        if st.button("Generate ATS High Resume"):
            if not jd_text.strip():
                st.error("Job description is required.")
            elif not base_resume_text:
                st.error("Base resume text is missing for this user.")
            else:
                with st.spinner("Generating and formatting final resume..."):
                    score_before, _ = calculate_ats_score(base_resume_text, jd_text)
                    enhanced_resume = enhance_resume(base_resume_text, jd_text)
                    score_after, _ = calculate_ats_score(enhanced_resume, jd_text)

                    fields = generate_dynamic_fields(
                        enhanced_resume, jd_text, placeholders
                    )
                    out_docx_tmp = render_template_to_docx(template_path, fields)

                    out_dir = user_outputs_dir(user_email)
                    os.makedirs(out_dir, exist_ok=True)
                    stamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
                    final_docx = os.path.join(out_dir, f"final_resume_{stamp}.docx")
                    shutil.copyfile(out_docx_tmp, final_docx)

                    final_pdf = ""
                    try:
                        pdf_tmp = convert_docx_to_pdf(final_docx)
                        final_pdf = pdf_tmp if os.path.isfile(pdf_tmp) else ""
                    except Exception:
                        final_pdf = ""

                    preview_text = parse_docx(final_docx)
                    st.session_state["generated_preview_text"] = preview_text
                    st.session_state["generated_docx_path"] = final_docx
                    st.session_state["generated_pdf_path"] = final_pdf

                    metadata = {
                        "timestamp_utc": datetime.utcnow().isoformat(),
                        "email": user_email,
                        "ats_before": score_before,
                        "ats_after": score_after,
                        "template_path": template_path,
                        "output_docx": final_docx,
                        "output_pdf": final_pdf,
                        "placeholder_count": len(placeholders),
                        "job_description_excerpt": jd_text[:400],
                    }
                    append_metadata(user_email, metadata)
                    st.success("Final resume generated and stored with metadata.")

    with col_right:
        st.subheader("Generated Resume Preview")
        generated_docx = st.session_state.get("generated_docx_path", "")
        generated_pdf = st.session_state.get("generated_pdf_path", "")
        generated_pdf = ensure_pdf_exists_for_docx(generated_docx, generated_pdf)
        st.session_state["generated_pdf_path"] = generated_pdf

        pdf_rendered = render_pdf_preview(generated_pdf, height=420)
        if not pdf_rendered and generated_docx:
            st.info("PDF preview unavailable. DOCX preview is shown below.")

        preview = st.session_state.get("generated_preview_text", "")
        if (not preview) and generated_docx and os.path.isfile(generated_docx):
            preview = parse_docx(generated_docx)
            st.session_state["generated_preview_text"] = preview

        st.text_area("Preview", value=preview, height=360)

        if generated_docx and os.path.isfile(generated_docx):
            with open(generated_docx, "rb") as f:
                clicked_docx = st.download_button(
                    "Download DOCX",
                    data=f.read(),
                    file_name=os.path.basename(generated_docx),
                    mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    key="download_generated_docx",
                )
            if clicked_docx:
                append_metadata(
                    user_email,
                    {
                        "timestamp_utc": datetime.utcnow().isoformat(),
                        "email": user_email,
                        "event": "download_docx",
                        "file_path": generated_docx,
                    },
                )

        if generated_pdf and os.path.isfile(generated_pdf):
            with open(generated_pdf, "rb") as f:
                clicked_pdf = st.download_button(
                    "Download PDF",
                    data=f.read(),
                    file_name=os.path.basename(generated_pdf),
                    mime="application/pdf",
                    key="download_generated_pdf",
                )
            if clicked_pdf:
                append_metadata(
                    user_email,
                    {
                        "timestamp_utc": datetime.utcnow().isoformat(),
                        "email": user_email,
                        "event": "download_pdf",
                        "file_path": generated_pdf,
                    },
                )


def main():
    ensure_dirs()
    init_state()
    inject_styles()
    if st.session_state["logged_in"]:
        dashboard_page()
    else:
        auth_page()


main()
