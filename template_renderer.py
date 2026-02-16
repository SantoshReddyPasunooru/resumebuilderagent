import os
import re
import shutil
import subprocess
import tempfile
import zipfile

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt
from docxtpl import DocxTemplate

try:
    from docx2pdf import convert as docx2pdf_convert
except Exception:
    docx2pdf_convert = None


PLACEHOLDER_MAP = {}


def _rewrite_placeholders(template_path):
    if not PLACEHOLDER_MAP:
        return template_path
    tmp_dir = tempfile.mkdtemp(prefix="resume_tpl_src_")
    out_path = os.path.join(tmp_dir, "template_rewritten.docx")
    with zipfile.ZipFile(template_path, "r") as zin:
        with zipfile.ZipFile(out_path, "w") as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename.startswith("word/") and item.filename.endswith(".xml"):
                    text = data.decode("utf-8")
                    for raw, safe in PLACEHOLDER_MAP.items():
                        text = text.replace(f"{{{{{raw}}}}}", f"{{{{{safe}}}}}")
                        text = text.replace(f"{{{{ {raw} }}}}", f"{{{{ {safe} }}}}")
                    data = text.encode("utf-8")
                zout.writestr(item, data)
    return out_path


def render_template_to_docx(template_path, context):
    rewritten = _rewrite_placeholders(template_path)
    doc = DocxTemplate(rewritten)
    doc.render(context)
    tmp_dir = tempfile.mkdtemp(prefix="resume_tpl_")
    out_docx = os.path.join(tmp_dir, "enhanced_resume.docx")
    doc.save(out_docx)
    _format_rendered_doc(out_docx, context=context, ai_point_lines=None)
    return out_docx


def _iter_paragraphs(doc):
    for p in doc.paragraphs:
        yield p
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    yield p


def _normalize_text(text):
    t = (text or "").strip()
    t = re.sub(r"^\s*[\u2022\u25cf\-\*]\s*", "", t)
    t = re.sub(r"\s+", " ", t)
    return t.lower().strip()


def _looks_like_bullet_line(paragraph, text):
    if re.match(r"^\s*[\u2022\u25cf\-\*]\s*", text or ""):
        return True
    style_name = (paragraph.style.name or "").lower() if paragraph.style else ""
    if "list" in style_name or "bullet" in style_name:
        return True
    return False


def _bold_label_before_colon(paragraph):
    text = (paragraph.text or "").strip()
    if ":" not in text:
        return False
    left, right = text.split(":", 1)
    if not left.strip() or len(left.strip()) > 45:
        return False
    paragraph.text = ""
    paragraph.add_run(left.strip() + ":").bold = True
    if right.strip():
        paragraph.add_run(" " + right.strip())
    return True


def _apply_keyword_bold(paragraph, terms):
    text = paragraph.text
    if not text:
        return
    escaped = [re.escape(t) for t in terms if t]
    if not escaped:
        return
    pattern = re.compile(r"\b(" + "|".join(escaped) + r")\b", flags=re.IGNORECASE)
    if not pattern.search(text):
        return

    paragraph.text = ""
    start = 0
    for match in pattern.finditer(text):
        if match.start() > start:
            paragraph.add_run(text[start : match.start()])
        r = paragraph.add_run(match.group(0))
        r.bold = True
        start = match.end()
    if start < len(text):
        paragraph.add_run(text[start:])


def _has_date_signal(text):
    lower = text.lower()
    if re.search(r"\b(19|20)\d{2}\b", text):
        return True
    if re.search(r"\b(present|current)\b", lower):
        return True
    month_pattern = (
        r"\b("
        r"jan|january|feb|february|mar|march|apr|april|may|jun|june|"
        r"jul|july|aug|august|sep|sept|september|oct|october|"
        r"nov|november|dec|december"
        r")\b"
    )
    return re.search(month_pattern, lower) is not None


def _is_company_or_project_header_line(text):
    t = (text or "").strip()
    if not t:
        return False
    if _has_date_signal(text):
        return True
    if _looks_like_job_header_line(t):
        return True
    words = t.split()
    if 1 <= len(words) <= 5 and not t.endswith(".") and ":" not in t:
        return True
    return False


def _set_bullet(paragraph):
    cleaned = re.sub(r"^\s*[\u2022\u25cf\-\*]\s*", "", (paragraph.text or "").strip())
    if cleaned:
        paragraph.text = "\u2022 " + cleaned
    paragraph.paragraph_format.left_indent = Pt(18)
    paragraph.paragraph_format.first_line_indent = Pt(-9)
    paragraph.paragraph_format.space_before = Pt(0)
    paragraph.paragraph_format.space_after = Pt(1)
    paragraph.paragraph_format.line_spacing = 1.05
    paragraph.paragraph_format.keep_together = True
    paragraph.paragraph_format.widow_control = True


def _delete_paragraph(paragraph):
    p = paragraph._element
    parent = p.getparent()
    if parent is not None:
        parent.remove(p)


def _remove_blank_paragraphs(doc):
    for p in list(doc.paragraphs):
        if not (p.text or "").strip():
            _delete_paragraph(p)


def _remove_bullet_artifacts_and_exact_duplicates(doc):
    seen = set()
    for p in list(doc.paragraphs):
        text = (p.text or "").strip()
        if not text:
            continue
        if re.fullmatch(r"[\u2022\u25cf\-\*]+", text):
            _delete_paragraph(p)
            continue
        if re.match(r"^\s*[\u2022\u25cf\-\*]\s*", text):
            norm = _normalize_text(text)
            if norm in seen:
                _delete_paragraph(p)
                continue
            seen.add(norm)


def _looks_like_name_line(text):
    t = (text or "").strip()
    if not t:
        return False
    if "@" in t or "|" in t:
        return False
    words = t.split()
    return 2 <= len(words) <= 5 and t == t.upper()


def _looks_like_contact_line(text):
    t = (text or "").strip().lower()
    if not t:
        return False
    return ("@" in t) or ("|" in t and (re.search(r"\d{3}", t) is not None))


def _looks_like_job_header_line(text):
    t = (text or "").strip()
    if not t:
        return False
    if _has_date_signal(t):
        return False
    if ":" in t or t.endswith("."):
        return False
    if "," not in t:
        return False
    parts = [p.strip() for p in t.split(",") if p.strip()]
    if len(parts) < 2:
        return False
    left, right = parts[0], parts[1]
    if len(left.split()) > 8 or len(right.split()) > 6:
        return False
    role_tokens = {
        "engineer",
        "developer",
        "architect",
        "scientist",
        "analyst",
        "manager",
        "consultant",
        "intern",
        "lead",
        "specialist",
    }
    right_lower = right.lower()
    disallowed_right = {"designed", "built", "implemented", "developed", "communicated"}
    if any(tok in right_lower for tok in disallowed_right):
        return False
    left_lower = left.lower()
    return any(tok in left_lower for tok in role_tokens)


def _should_auto_bullet_line(paragraph, text, current_section):
    if current_section not in {"experience", "projects"}:
        return False
    t = (text or "").strip()
    if not t:
        return False
    if _is_company_or_project_header_line(t):
        return False
    if ":" in t:
        return False
    if len(t.split()) > 28:
        return False
    if _looks_like_contact_line(t) or _looks_like_name_line(t):
        return False
    if _looks_like_bullet_line(paragraph, t):
        return True
    action_starts = (
        "designed",
        "built",
        "developed",
        "implemented",
        "integrated",
        "optimized",
        "deployed",
        "engineered",
        "managed",
        "led",
        "created",
        "automated",
    )
    return t.lower().startswith(action_starts)


def _format_rendered_doc(docx_path, context=None, ai_point_lines=None):
    doc = Document(docx_path)
    current_section = None

    point_texts = set()
    for k, v in (context or {}).items():
        key = str(k).lower()
        if "experience_point_" in key or "project_point_" in key:
            s = str(v).strip()
            if s:
                point_texts.add(_normalize_text(s))
    for line in (ai_point_lines or []):
        s = str(line).strip()
        if s:
            point_texts.add(_normalize_text(s))

    header_tokens = {
        "professional experience",
        "experience",
        "recent projects",
        "projects",
        "technical skills",
        "education",
        "certifications",
        "skills",
    }
    for p in _iter_paragraphs(doc):
        text = (p.text or "").strip()
        if not text:
            continue

        # Global compact professional spacing.
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = 1.05
        p.paragraph_format.widow_control = True

        lower_norm = re.sub(r"\s+", " ", text.lower()).strip()

        if _looks_like_name_line(text):
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.keep_with_next = True
            for r in p.runs:
                r.bold = True
            continue

        if _looks_like_contact_line(text):
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(6)
            p.paragraph_format.keep_with_next = True
            continue

        if lower_norm in {"professional experience", "experience"}:
            current_section = "experience"
            p.paragraph_format.space_before = Pt(8)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.keep_with_next = True
            for r in p.runs:
                r.bold = True
            continue
        if lower_norm in {"recent projects", "projects"}:
            current_section = "projects"
            p.paragraph_format.space_before = Pt(8)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.keep_with_next = True
            for r in p.runs:
                r.bold = True
            continue
        if lower_norm in {"technical skills", "education", "certifications", "skills"}:
            current_section = None
            p.paragraph_format.space_before = Pt(8)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.keep_with_next = True
            for r in p.runs:
                r.bold = True
            continue

        if lower_norm in header_tokens or (text.isupper() and len(text.split()) <= 5):
            p.paragraph_format.space_before = Pt(8)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.keep_with_next = True
            for r in p.runs:
                r.bold = True
            current_section = None

        if _looks_like_job_header_line(text):
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(1)
            p.paragraph_format.keep_with_next = True
            for r in p.runs:
                r.bold = True
            continue

        if _bold_label_before_colon(p):
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(1)
            continue

        norm_text = _normalize_text(text)
        is_mapped_point = norm_text in point_texts
        if is_mapped_point:
            _set_bullet(p)
            continue

        if _should_auto_bullet_line(p, text, current_section):
            _set_bullet(p)

    _remove_bullet_artifacts_and_exact_duplicates(doc)
    _remove_blank_paragraphs(doc)
    doc.save(docx_path)


def post_process_docx_with_ai_layout(docx_path, ai_point_lines):
    _format_rendered_doc(docx_path, context=None, ai_point_lines=ai_point_lines)
    return docx_path


def convert_docx_to_pdf(docx_path):
    out_pdf = os.path.splitext(docx_path)[0] + ".pdf"
    out_dir = os.path.dirname(docx_path) or "."

    # Linux containers should use LibreOffice headless conversion.
    soffice_bin = shutil.which("soffice")
    if soffice_bin:
        cmd = [
            soffice_bin,
            "--headless",
            "--norestore",
            "--nodefault",
            "--nolockcheck",
            "--convert-to",
            "pdf",
            "--outdir",
            out_dir,
            docx_path,
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode == 0 and os.path.exists(out_pdf):
            return out_pdf

    # Fallback for local Windows/macOS environments with docx2pdf support.
    if docx2pdf_convert is not None:
        docx2pdf_convert(docx_path, out_pdf)
        if os.path.exists(out_pdf):
            return out_pdf

    raise RuntimeError("DOCX to PDF conversion failed: soffice/docx2pdf unavailable or failed.")
