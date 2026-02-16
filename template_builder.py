import json
import os
import re
import shutil
import tempfile

from docx import Document
from pdf2docx import Converter


def convert_pdf_to_docx(pdf_path):
    tmp_dir = tempfile.mkdtemp(prefix="resume_pdf2docx_")
    out_docx = os.path.join(tmp_dir, "converted.docx")
    converter = Converter(pdf_path)
    converter.convert(out_docx, start=0, end=None)
    converter.close()
    return out_docx


def save_schema(schema, out_path):
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(schema, f, indent=2)


def apply_placeholders(docx_path, replacements):
    doc = Document(docx_path)

    def _process_paragraph(paragraph):
        text = paragraph.text
        if not text:
            return
        for item in replacements:
            original = item.get("original_text", "").strip()
            placeholder = item.get("placeholder", "").strip()
            if not original or not placeholder:
                continue
            if original in text:
                text = text.replace(original, f"{{{{{placeholder}}}}}")
        if text != paragraph.text:
            paragraph.text = text

    for p in doc.paragraphs:
        _process_paragraph(p)

    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    _process_paragraph(p)

    doc.save(docx_path)


def _iter_paragraphs(doc):
    for p in doc.paragraphs:
        yield p
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    yield p


def _is_experience_header(text):
    t = text.lower()
    return "experience" in t and (
        "professional" in t or "work" in t or t.strip() == "experience"
    )


def _is_projects_header(text):
    return "project" in text.lower()


def _is_other_section_header(text):
    t = text.lower()
    keywords = [
        "education",
        "certification",
        "technical skills",
        "skills",
        "summary",
    ]
    return any(k in t for k in keywords)


def _looks_like_bullet(paragraph, text):
    # Support common bullet symbols with or without following space.
    if re.match(r"^\s*[\u2022\u25cf\-\*]\s*", text):
        return True
    style_name = (paragraph.style.name or "").lower() if paragraph.style else ""
    if "list" in style_name or "bullet" in style_name:
        return True
    return False


def _clear_list_format(paragraph):
    p_pr = paragraph._p.pPr
    if p_pr is not None and p_pr.numPr is not None:
        p_pr.remove(p_pr.numPr)


def _slugify(value):
    s = (value or "").lower().strip()
    s = re.sub(r"[^a-z0-9]+", "_", s)
    s = re.sub(r"_+", "_", s).strip("_")
    return s or "item"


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


def _extract_company_slug(header_text):
    # If date tokens are attached to company text (e.g., "AmazonMay 2025"),
    # cut the string from the first month token onward.
    month_token = re.search(
        r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
        r"jul(?:y)?|aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)",
        header_text,
        flags=re.IGNORECASE,
    )
    if month_token:
        header_text = header_text[: month_token.start()].strip()

    if "," in header_text:
        parts = [p.strip() for p in header_text.split(",") if p.strip()]
        role_words = {
            "engineer",
            "developer",
            "analyst",
            "manager",
            "intern",
            "consultant",
            "architect",
            "lead",
            "scientist",
        }
        if len(parts) >= 2 and any(w in parts[0].lower() for w in role_words):
            company_part = parts[1]
            # Avoid sentence-like fragments becoming company names.
            if len(company_part.split()) <= 6 and not company_part.endswith("."):
                return _slugify(company_part)

    text = re.sub(r"\b(19|20)\d{2}\b", " ", header_text)
    text = re.sub(
        r"\b(jan|january|feb|february|mar|march|apr|april|may|jun|june|jul|july|aug|august|sep|september|oct|october|nov|november|dec|december|present|current)\b",
        " ",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"[\|\-\u2013\u2014]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    tokens = [t for t in text.split() if t]
    return _slugify(" ".join(tokens[:3])) if tokens else "company"


def _is_mostly_date_line(text):
    if not text:
        return False
    t = text.strip()
    if not _has_date_signal(t):
        return False
    # If it has very few alphabetic words beyond date/month/present tokens,
    # treat it as date-only line.
    lowered = t.lower()
    lowered = re.sub(r"\b(19|20)\d{2}\b", " ", lowered)
    lowered = re.sub(
        r"\b(jan|january|feb|february|mar|march|apr|april|may|jun|june|"
        r"jul|july|aug|august|sep|sept|september|oct|october|nov|november|"
        r"dec|december|present|current)\b",
        " ",
        lowered,
    )
    lowered = re.sub(r"[^a-z]+", " ", lowered)
    remaining = [w for w in lowered.split() if w]
    return len(remaining) <= 1


def _looks_like_role_company_line(text):
    t = (text or "").strip()
    if not t:
        return False
    if t.endswith(".") or ":" in t:
        return False
    if len(t.split()) > 14:
        return False
    if "," in t:
        parts = [p.strip() for p in t.split(",") if p.strip()]
        if len(parts) < 2:
            return False
        if len(parts[0].split()) > 8 or len(parts[1].split()) > 6:
            return False
        role_words = {
            "engineer",
            "developer",
            "analyst",
            "manager",
            "intern",
            "consultant",
            "architect",
            "lead",
            "scientist",
        }
        if any(w in parts[0].lower() for w in role_words):
            return True
    return False


def _extract_project_slug(header_text, used_names):
    cleaned = re.sub(r"[^A-Za-z0-9 ]+", " ", header_text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    words = [w for w in cleaned.split() if w]
    base = _slugify(" ".join(words[:3])) if words else "project"
    candidate = base
    idx = 2
    while candidate in used_names:
        candidate = f"{base}_{idx}"
        idx += 1
    used_names.add(candidate)
    return candidate


def _collect_section_items(doc):
    experience_items = []
    project_items = []
    exp_end_anchor = None
    proj_end_anchor = None
    section = None

    for p in _iter_paragraphs(doc):
        text = (p.text or "").strip()
        if not text:
            continue

        if _is_experience_header(text):
            if section == "project" and proj_end_anchor is None:
                proj_end_anchor = p
            section = "experience"
            continue
        if _is_projects_header(text):
            if section == "experience" and exp_end_anchor is None:
                exp_end_anchor = p
            section = "project"
            continue
        if _is_other_section_header(text):
            if section == "experience" and exp_end_anchor is None:
                exp_end_anchor = p
            if section == "project" and proj_end_anchor is None:
                proj_end_anchor = p
            section = None
            continue

        if section == "experience":
            experience_items.append((p, text))
        if section == "project":
            project_items.append((p, text))

    return experience_items, project_items, exp_end_anchor, proj_end_anchor


def _build_company_blocks(experience_items):
    blocks = []
    current = None
    prev_header_candidate = ""

    for p, text in experience_items:
        is_point = _looks_like_bullet(p, text)
        is_role_company = (not is_point) and _looks_like_role_company_line(text)
        is_date_header = (not is_point) and _has_date_signal(text)

        if is_role_company:
            if current is not None:
                blocks.append(current)
            current = {"header": (p, text), "points": []}
            prev_header_candidate = text
            continue

        if is_date_header:
            # If date line follows a role/company header, append date to current header.
            if current is not None and current["points"] == []:
                current["header"] = (
                    current["header"][0],
                    f"{current['header'][1]} {text}".strip(),
                )
                continue

            # Handle split headers only when previous candidate is a valid role/company line.
            if _is_mostly_date_line(text) and prev_header_candidate and _looks_like_role_company_line(prev_header_candidate):
                header_text = f"{prev_header_candidate} {text}".strip()
                if current is not None:
                    blocks.append(current)
                current = {"header": (p, header_text), "points": []}
            continue

        if current is None:
            if not is_point and _looks_like_role_company_line(text):
                prev_header_candidate = text
            continue

        # Any non-header line in this section is treated as replaceable point content.
        current["points"].append(p)
        if not is_point and _looks_like_role_company_line(text):
            prev_header_candidate = text

    if current is not None:
        blocks.append(current)

    return blocks


def _build_project_blocks(project_items):
    blocks = []
    current = None
    used_names = set()

    for p, text in project_items:
        is_point = _looks_like_bullet(p, text)
        words = text.split()
        is_title = (
            not is_point
            and 1 <= len(words) <= 10
            and not _has_date_signal(text)
        )

        if is_title:
            if current is not None:
                blocks.append(current)
            current = {
                "slug": _extract_project_slug(text, used_names),
                "header": (p, text),
                "points": [],
            }
            continue

        if current is None:
            current = {
                "slug": _extract_project_slug("project", used_names),
                "header": (p, text),
                "points": [],
            }

        current["points"].append(p)

    if current is not None:
        blocks.append(current)

    return blocks


def _replace_experience_project_with_named_placeholders(
    docx_path,
    top_company_points=5,
    other_company_points=3,
    project_points=3,
    company_point_counts=None,
    project_point_counts=None,
):
    doc = Document(docx_path)
    experience_items, project_items, exp_end_anchor, proj_end_anchor = _collect_section_items(
        doc
    )
    placeholders = []
    company_point_counts = company_point_counts or {}
    project_point_counts = project_point_counts or {}
    company_slugs_in_order = []
    project_slugs_in_order = []

    company_blocks = _build_company_blocks(experience_items)
    used_company_slugs = set()
    for company_idx, block in enumerate(company_blocks):
        header_text = block["header"][1]
        company_slug = _extract_company_slug(header_text)
        base_slug = company_slug
        suffix = 2
        while company_slug in used_company_slugs:
            company_slug = f"{base_slug}_{suffix}"
            suffix += 1
        used_company_slugs.add(company_slug)
        company_slugs_in_order.append(company_slug)
        explicit_count = company_point_counts.get(company_slug)
        if explicit_count is not None:
            target_count = max(0, int(explicit_count))
        else:
            target_count = top_company_points if company_idx == 0 else other_company_points

        for p in block["points"]:
            _clear_list_format(p)
            p.text = ""

        reused = 0
        for p in block["points"][:target_count]:
            reused += 1
            name = f"{company_slug}_experience_point_{reused}"
            p.text = f"{{{{{name}}}}}"
            placeholders.append(name)

        next_anchor = None
        if company_idx + 1 < len(company_blocks):
            next_anchor = company_blocks[company_idx + 1]["header"][0]
        elif exp_end_anchor is not None:
            next_anchor = exp_end_anchor

        for i in range(reused + 1, target_count + 1):
            name = f"{company_slug}_experience_point_{i}"
            if next_anchor is not None:
                new_p = next_anchor.insert_paragraph_before(f"{{{{{name}}}}}")
            else:
                new_p = doc.add_paragraph(f"{{{{{name}}}}}")
            _clear_list_format(new_p)
            placeholders.append(name)

    project_blocks = _build_project_blocks(project_items)
    for project_idx, block in enumerate(project_blocks):
        slug = block["slug"]
        project_slugs_in_order.append(slug)
        explicit_count = project_point_counts.get(slug)
        target_project_count = (
            max(0, int(explicit_count)) if explicit_count is not None else project_points
        )

        for p in block["points"]:
            _clear_list_format(p)
            p.text = ""

        reused = 0
        for p in block["points"][:target_project_count]:
            reused += 1
            name = f"{slug}_project_point_{reused}"
            p.text = f"{{{{{name}}}}}"
            placeholders.append(name)

        next_anchor = None
        if project_idx + 1 < len(project_blocks):
            next_anchor = project_blocks[project_idx + 1]["header"][0]
        elif proj_end_anchor is not None:
            next_anchor = proj_end_anchor

        for i in range(reused + 1, target_project_count + 1):
            name = f"{slug}_project_point_{i}"
            if next_anchor is not None:
                new_p = next_anchor.insert_paragraph_before(f"{{{{{name}}}}}")
            else:
                new_p = doc.add_paragraph(f"{{{{{name}}}}}")
            _clear_list_format(new_p)
            placeholders.append(name)

    doc.save(docx_path)
    return {
        "placeholders": placeholders,
        "replacements": [],
        "company_order": company_slugs_in_order,
        "project_order": project_slugs_in_order,
    }


def _merge_schema(base_schema, derived_schema):
    base_schema = base_schema or {}
    base_placeholders = base_schema.get("placeholders", []) or []
    base_replacements = base_schema.get("replacements", []) or []

    merged_placeholders = list(base_placeholders)
    seen_placeholders = set(merged_placeholders)
    seen_originals = {
        (r.get("placeholder", ""), r.get("original_text", ""))
        for r in base_replacements
        if isinstance(r, dict)
    }
    merged_replacements = [r for r in base_replacements if isinstance(r, dict)]

    for name in derived_schema.get("placeholders", []):
        if name not in seen_placeholders:
            merged_placeholders.append(name)
            seen_placeholders.add(name)

    for r in derived_schema.get("replacements", []):
        if not isinstance(r, dict):
            continue
        key = (r.get("placeholder", ""), r.get("original_text", ""))
        if key in seen_originals:
            continue
        merged_replacements.append(r)
        seen_originals.add(key)

    return {"placeholders": merged_placeholders, "replacements": merged_replacements}


def _clean_base_schema(base_schema):
    if not isinstance(base_schema, dict):
        return {"placeholders": [], "replacements": []}

    def _is_dynamic_exp_proj(name):
        n = (name or "").strip()
        return bool(
            re.match(r"^(Experience|Project)\d*Point\d+$", n, flags=re.IGNORECASE)
            or re.match(r"^(Experience|Project)Point\d+$", n, flags=re.IGNORECASE)
            or re.match(r"^[a-z0-9_]+_experience_point_\d+$", n, flags=re.IGNORECASE)
            or re.match(r"^[a-z0-9_]+_project_point_\d+$", n, flags=re.IGNORECASE)
        )

    placeholders = []
    for p in base_schema.get("placeholders", []) or []:
        if not _is_dynamic_exp_proj(str(p)):
            placeholders.append(p)

    replacements = []
    for r in base_schema.get("replacements", []) or []:
        if not isinstance(r, dict):
            continue
        if _is_dynamic_exp_proj(str(r.get("placeholder", ""))):
            continue
        replacements.append(r)

    return {"placeholders": placeholders, "replacements": replacements}


def build_template_from_pdf(pdf_path, schema):
    docx_path = convert_pdf_to_docx(pdf_path)
    cleaned_schema = _clean_base_schema(schema)
    apply_placeholders(docx_path, cleaned_schema.get("replacements", []))
    fixed_schema = _replace_experience_project_with_named_placeholders(
        docx_path,
        top_company_points=5,
        other_company_points=3,
        project_points=3,
        company_point_counts=None,
        project_point_counts=None,
    )
    final_schema = _merge_schema(cleaned_schema, fixed_schema)
    final_schema["company_order"] = fixed_schema.get("company_order", [])
    final_schema["project_order"] = fixed_schema.get("project_order", [])
    return docx_path, final_schema


def detect_entities_from_docx(docx_path):
    doc = Document(docx_path)
    experience_items, project_items, _exp_end, _proj_end = _collect_section_items(doc)
    company_blocks = _build_company_blocks(experience_items)
    project_blocks = _build_project_blocks(project_items)
    companies = []
    projects = []
    seen_c = set()
    for block in company_blocks:
        slug = _extract_company_slug(block["header"][1])
        if slug in seen_c:
            continue
        seen_c.add(slug)
        companies.append(slug)
    seen_p = set()
    for block in project_blocks:
        slug = block["slug"]
        if slug in seen_p:
            continue
        seen_p.add(slug)
        projects.append(slug)
    return {"companies": companies, "projects": projects}


def build_template_from_docx(
    docx_path,
    schema,
    company_point_counts=None,
    project_point_counts=None,
):
    tmp_dir = tempfile.mkdtemp(prefix="resume_docx_tpl_")
    out_docx = os.path.join(tmp_dir, "template_from_docx.docx")
    shutil.copyfile(docx_path, out_docx)

    cleaned_schema = _clean_base_schema(schema)
    apply_placeholders(out_docx, cleaned_schema.get("replacements", []))
    fixed_schema = _replace_experience_project_with_named_placeholders(
        out_docx,
        top_company_points=5,
        other_company_points=3,
        project_points=3,
        company_point_counts=company_point_counts,
        project_point_counts=project_point_counts,
    )
    final_schema = _merge_schema(cleaned_schema, fixed_schema)
    final_schema["company_order"] = fixed_schema.get("company_order", [])
    final_schema["project_order"] = fixed_schema.get("project_order", [])
    return out_docx, final_schema
