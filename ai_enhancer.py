from openai import OpenAI
import os

import json
import re

from ats_engine import calculate_ats_score, extract_keywords

try:
    import streamlit as st
except Exception:
    st = None


MODEL_NAME = "x-ai/grok-4.1-fast"


def _get_api_key():
    if st is not None:
        try:
            if "OPENROUTER_API_KEY" in st.secrets:
                return st.secrets["OPENROUTER_API_KEY"]
        except Exception:
            pass
    return os.getenv("OPENROUTER_API_KEY") or os.getenv("OPENAI_API_KEY")


api_key = _get_api_key()

if not api_key:
    raise RuntimeError(
        "Missing API key. Set OPENROUTER_API_KEY (preferred) or OPENAI_API_KEY, "
        "or add OPENROUTER_API_KEY to Streamlit secrets."
    )

client = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=api_key,
)


def _safe_json_object(raw):
    text = (raw or "").strip()
    if not text:
        return None
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        pass

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        fragment = text[start : end + 1]
        try:
            data = json.loads(fragment)
            return data if isinstance(data, dict) else None
        except json.JSONDecodeError:
            return None
    return None


def _normalize_field_key(name):
    return re.sub(r"[^a-z0-9]+", "", str(name).lower())


def _normalize_text_for_compare(text):
    s = str(text or "").lower()
    s = re.sub(r"^\s*[\u2022\u25cf\-\*]+\s*", "", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _token_set(text):
    tokens = _normalize_text_for_compare(text).split()
    stop = {
        "a",
        "an",
        "and",
        "the",
        "to",
        "of",
        "for",
        "in",
        "on",
        "with",
        "using",
    }
    return {t for t in tokens if t and t not in stop}


def _near_duplicate(a, b, threshold=0.85):
    ta = _token_set(a)
    tb = _token_set(b)
    if not ta or not tb:
        return False
    inter = len(ta & tb)
    union = len(ta | tb)
    if union == 0:
        return False
    jaccard = inter / union
    return jaccard >= threshold


def _strip_leading_bullet(text):
    return re.sub(r"^\s*[\u2022\u25cf\-\*]+\s*", "", str(text or "").strip())


def _is_list_like_field(field_name):
    key = _normalize_field_key(field_name)
    list_tokens = ("skill", "keyword", "tool", "tech", "stack", "language", "course")
    return any(token in key for token in list_tokens)


def _is_bullet_like_field(field_name):
    key = _normalize_field_key(field_name)
    bullet_tokens = ("point", "bullet", "achievement", "impact", "responsibilit", "experience", "project")
    return any(token in key for token in bullet_tokens)


def _is_summary_like_field(field_name):
    key = _normalize_field_key(field_name)
    return any(token in key for token in ("summary", "profile", "objective", "about"))


def _enforce_length(field_name, value):
    if _is_summary_like_field(field_name):
        return value[:320].rstrip(",; ").strip()
    if _is_list_like_field(field_name):
        return value[:220].rstrip(",; ").strip()
    if _is_bullet_like_field(field_name):
        return value[:185].rstrip(",; ").strip()
    return value[:220].rstrip(",; ").strip()


def _clean_field_value(field_name, raw_value):
    if isinstance(raw_value, list):
        parts = [_strip_leading_bullet(x) for x in raw_value]
        parts = [p for p in parts if p]
        val = ", ".join(parts) if _is_list_like_field(field_name) else " ".join(parts)
    else:
        text = str(raw_value or "")
        if _is_list_like_field(field_name):
            chunks = [_strip_leading_bullet(x) for x in text.replace("\n", ",").split(",")]
            chunks = [c for c in chunks if c]
            val = ", ".join(chunks)
        else:
            val = _strip_leading_bullet(text.replace("\n", " "))

    val = re.sub(r"\s+", " ", val).strip().rstrip(",")
    val = _enforce_length(field_name, val)
    return val


def _call_text_prompt(prompt, temperature=0.2, max_attempts=2):
    last = ""
    for _ in range(max_attempts):
        response = client.chat.completions.create(
            model=MODEL_NAME,
            messages=[{"role": "user", "content": prompt}],
            temperature=temperature,
        )
        last = (response.choices[0].message.content or "").strip()
        if last:
            return last
    return last


def _call_json_prompt(prompt, temperature=0.2, max_attempts=2):
    for attempt in range(max_attempts):
        current_prompt = prompt
        if attempt > 0:
            current_prompt = (
                prompt
                + "\n\nYour previous response was not valid JSON. "
                + "Return ONLY a valid JSON object with double-quoted keys and no markdown."
            )
        response = client.chat.completions.create(
            model=MODEL_NAME,
            messages=[{"role": "user", "content": current_prompt}],
            temperature=temperature,
        )
        raw = (response.choices[0].message.content or "").strip()
        parsed = _safe_json_object(raw)
        if isinstance(parsed, dict):
            return parsed
    return {}


def _extract_values_for_placeholders(model_output, placeholders):
    if not isinstance(model_output, dict):
        return {}

    exact = {str(k): v for k, v in model_output.items()}
    lower = {str(k).lower(): v for k, v in model_output.items()}
    normalized = {_normalize_field_key(k): v for k, v in model_output.items()}

    out = {}
    for field in placeholders:
        if field in exact:
            val = exact[field]
        elif field.lower() in lower:
            val = lower[field.lower()]
        else:
            val = normalized.get(_normalize_field_key(field), "")
        out[field] = _clean_field_value(field, val)
    return out


def _chunked(items, size):
    for i in range(0, len(items), size):
        yield items[i : i + size]


def _extract_resume_bullets(resume_text):
    lines = []
    for raw in str(resume_text or "").splitlines():
        s = raw.strip()
        if not s:
            continue
        if re.match(r"^[\u2022\u25cf\-\*]\s+", s):
            cleaned = _strip_leading_bullet(s)
            if cleaned:
                lines.append(cleaned)
    return lines


def _dedupe_lines(lines):
    kept = []
    for line in lines:
        if not line:
            continue
        exists = False
        for prev in kept:
            if _normalize_text_for_compare(prev) == _normalize_text_for_compare(line) or _near_duplicate(prev, line):
                exists = True
                break
        if not exists:
            kept.append(line)
    return kept


def _postprocess_enhanced_resume(text):
    lines = [ln.rstrip() for ln in str(text or "").splitlines()]
    cleaned = []
    for ln in lines:
        s = ln.strip()
        if not s:
            cleaned.append("")
            continue

        # Drop bullet-only artifacts like stray 
        if re.fullmatch(r"[\u2022\u25cf\-\*]+", s):
            continue

        # Normalize bullet prefix.
        if re.match(r"^[\u2022\u25cf\-\*]\s*", s):
            s = "- " + _strip_leading_bullet(s)
        cleaned.append(s)

    out = []
    buffer_bullets = []

    def flush_bullets():
        nonlocal buffer_bullets
        if buffer_bullets:
            deduped = _dedupe_lines(buffer_bullets)
            out.extend(deduped)
            buffer_bullets = []

    for s in cleaned:
        if s.startswith("- "):
            txt = s[2:].strip()
            if txt:
                # Keep bullets concise for better visual density.
                words = txt.split()
                if len(words) > 34:
                    txt = " ".join(words[:34]).rstrip(",; ").strip() + "."
                buffer_bullets.append("- " + txt)
            continue

        flush_bullets()

        # Compress repeated spaces, keep headers as-is.
        s = re.sub(r"\s+", " ", s).strip()
        out.append(s)

    flush_bullets()

    # Collapse repeated blank lines.
    final = []
    blank = False
    for ln in out:
        if not ln:
            if blank:
                continue
            blank = True
            final.append("")
            continue
        blank = False
        final.append(ln)

    return "\n".join(final).strip()


def _ensure_min_ats_score(resume_text, job_description, min_score=95):
    if not job_description:
        return resume_text

    score, missing_keywords = calculate_ats_score(resume_text, job_description)
    if score >= min_score:
        return resume_text

    updated = resume_text
    updated_lower = updated.lower()

    sections = ["experience", "skills", "education", "projects"]
    missing_sections = [s for s in sections if s not in updated_lower]
    if missing_sections:
        section_block = "\n".join(s.title() for s in missing_sections)
        updated += "\n\n" + section_block
        updated_lower = updated.lower()

    if missing_keywords:
        if "skills" not in updated_lower:
            updated += "\n\nSkills"
        updated += "\nKeywords: " + ", ".join(sorted(set(missing_keywords)))

    score_after, _ = calculate_ats_score(updated, job_description)
    if score_after < min_score:
        jd_keywords = extract_keywords(job_description)
        if jd_keywords:
            updated += "\n\nKeywords: " + ", ".join(sorted(jd_keywords))

    return updated


def enhance_resume(resume_text, job_description):
    prompt = f"""
You are an elite resume editor for top-tier U.S. hiring bars.
Rewrite the resume for strong ATS alignment and human readability.

Job Description:
{job_description}

Base Resume:
{resume_text}

Requirements:
- Keep claims truthful to the base resume. Do not invent employers, titles, dates, degrees, or metrics.
- Remove repeated bullets and repeated ideas.
- Make bullets concise, action-first, and impact-oriented.
- Use metrics only if present or directly inferable from the base resume; otherwise keep impact specific without numbers.
- Keep a clean, scannable structure with standard sections.
- Avoid keyword stuffing and avoid listing too many tools in one bullet.
- Ensure each bullet has one clear achievement statement.

Output constraints:
- Return ONLY plain resume text.
- Keep bullet lines short enough for clean one-column rendering.
- Use '-' as bullet marker.
"""

    enhanced = _call_text_prompt(prompt, temperature=0.25, max_attempts=2)
    enhanced = _postprocess_enhanced_resume(enhanced)
    enhanced = _ensure_min_ats_score(enhanced, job_description, min_score=95)
    enhanced = _postprocess_enhanced_resume(enhanced)
    return enhanced


def generate_template_fields(resume_text, job_description, placeholders=None):
    if placeholders:
        return generate_dynamic_fields(resume_text, job_description, placeholders)

    schema = generate_template_schema(resume_text)
    inferred = schema.get("placeholders", []) if isinstance(schema, dict) else []
    if not inferred:
        return {}
    return generate_dynamic_fields(resume_text, job_description, inferred)


def generate_template_schema(resume_text):
    prompt = f"""
You are converting a resume into a DOCX template. Identify replaceable content only.

Rules:
- Keep headers/titles, company names, job titles, and dates FIXED (not placeholders).
- Replace only summary text, bullets under experience/projects, and skill lists.
- Placeholder values must be SINGLE LINE.
- Placeholder names must be unique and concise, e.g., Summary, Experience1Point1, Project1Point2, SkillsProgramming.
- Prefer deterministic names with entity context when available, e.g., CompanyX_ExperiencePoint1.
- Provide exact original text verbatim.

Resume:
{resume_text}

Return ONLY valid JSON:
{{
  "placeholders": ["Summary", "Experience1Point1"],
  "replacements": [
    {{"placeholder": "Summary", "original_text": "..."}}
  ]
}}
"""

    response = client.chat.completions.create(
        model=MODEL_NAME,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.15,
    )

    raw = (response.choices[0].message.content or "").strip()
    data = _safe_json_object(raw)
    if not data:
        return {}

    placeholders = data.get("placeholders", [])
    replacements = data.get("replacements", [])
    if not isinstance(placeholders, list) or not isinstance(replacements, list):
        return {}

    cleaned_placeholders = []
    seen = set()
    for p in placeholders:
        name = str(p).strip()
        if not name or name in seen:
            continue
        seen.add(name)
        cleaned_placeholders.append(name)

    cleaned_replacements = []
    for r in replacements:
        if not isinstance(r, dict):
            continue
        ph = str(r.get("placeholder", "")).strip()
        original = str(r.get("original_text", "")).strip()
        if not ph or not original:
            continue
        cleaned_replacements.append({"placeholder": ph, "original_text": original})

    return {"placeholders": cleaned_placeholders, "replacements": cleaned_replacements}


def _fill_missing_fields_from_resume(final, placeholders, resume_text):
    bullet_pool = _dedupe_lines(_extract_resume_bullets(resume_text))
    idx = 0

    for key in placeholders:
        if final.get(key):
            continue

        if _is_bullet_like_field(key):
            while idx < len(bullet_pool):
                candidate = _clean_field_value(key, bullet_pool[idx])
                idx += 1
                if candidate:
                    final[key] = candidate
                    break
        else:
            final[key] = ""

    for key in placeholders:
        final[key] = _clean_field_value(key, final.get(key, ""))

    return final


def _dedupe_placeholder_outputs(values):
    seen = []
    cleaned = {}
    for k, v in values.items():
        text = str(v or "").strip()
        if not text:
            cleaned[k] = ""
            continue
        is_dup = False
        for prev in seen:
            if _normalize_text_for_compare(prev) == _normalize_text_for_compare(text) or _near_duplicate(prev, text):
                is_dup = True
                break
        if is_dup and _is_bullet_like_field(k):
            cleaned[k] = ""
        else:
            cleaned[k] = text
            seen.append(text)
    return cleaned


def generate_dynamic_fields(resume_text, job_description, placeholders):
    if not placeholders:
        return {}

    clean_placeholders = []
    seen = set()
    for p in placeholders:
        name = str(p).strip()
        if name and name not in seen:
            clean_placeholders.append(name)
            seen.add(name)
    if not clean_placeholders:
        return {}

    final = {}
    for group in _chunked(clean_placeholders, 36):
        placeholder_lines = "\n".join(f"- {p}" for p in group)
        json_shape = "{\n" + ",\n".join(f'  "{p}": ""' for p in group) + "\n}"
        prompt = f"""
You are filling a resume template from a base resume and target JD.
Generate best-in-class concise content for ONLY these placeholders.

Job Description:
{job_description}

Base Resume:
{resume_text}

Placeholders:
{placeholder_lines}

Rules:
- Return ONLY valid JSON object. No markdown.
- Use exactly these keys. Do not add or remove keys.
- Every value must be SINGLE LINE.
- No leading bullets/dashes in values.
- Keep values concise for professional one-column resume rendering.
- Bullet-like placeholders: one achievement sentence, action-first, no keyword stuffing.
- Skills-like placeholders: comma-separated concise list.
- Do not fabricate employers, titles, dates, or unverifiable metrics.
- Use metrics only when present/inferable from base resume context.
- If a value is not inferable, return empty string.

Expected JSON shape:
{json_shape}
"""

        model_data = _call_json_prompt(prompt, temperature=0.2, max_attempts=2)
        cleaned = _extract_values_for_placeholders(model_data, group)
        for key in group:
            final[key] = cleaned.get(key, "")

    final = _dedupe_placeholder_outputs(final)
    final = _fill_missing_fields_from_resume(final, clean_placeholders, resume_text)
    return final


def detect_point_lines_for_layout(resume_text):
    prompt = f"""
You are a resume layout assistant.
From the resume text below, extract ONLY lines that should be rendered as bullet points.

Rules:
- Include experience/project responsibility lines only.
- Exclude section headers, company/job title lines, education lines, and certification lines.
- Return lines exactly as they appear (no rewrites).
- Return valid JSON only with this format:
{{
  "point_lines": ["line 1", "line 2"]
}}

Resume:
{resume_text}
"""

    response = client.chat.completions.create(
        model=MODEL_NAME,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.1,
    )
    raw = (response.choices[0].message.content or "").strip()
    try:
        data = json.loads(raw)
        lines = data.get("point_lines", [])
        if not isinstance(lines, list):
            return []

        cleaned = []
        for line in lines:
            s = str(line).strip()
            if s:
                cleaned.append(s)
        return _dedupe_lines(cleaned)
    except json.JSONDecodeError:
        return []
