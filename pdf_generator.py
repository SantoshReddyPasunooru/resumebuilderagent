from io import BytesIO
from textwrap import wrap

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas


def _split_lines(text, max_chars=95):
    lines = []
    for raw in text.splitlines():
        if not raw.strip():
            lines.append("")
            continue
        for chunk in wrap(raw, max_chars):
            lines.append(chunk)
    return lines


def generate_resume_pdf(text):
    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=letter)
    width, height = letter

    left_margin = 50
    right_margin = 50
    top_margin = 60
    bottom_margin = 60
    line_height = 14

    c.setFont("Helvetica", 11)
    x = left_margin
    y = height - top_margin

    max_chars = int((width - left_margin - right_margin) / 6)
    lines = _split_lines(text, max_chars=max_chars)

    for line in lines:
        if y <= bottom_margin:
            c.showPage()
            c.setFont("Helvetica", 11)
            y = height - top_margin
        c.drawString(x, y, line)
        y -= line_height

    c.save()
    buffer.seek(0)
    return buffer.getvalue()
