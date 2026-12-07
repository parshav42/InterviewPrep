from io import BytesIO
from pathlib import Path
from threading import Lock
from zipfile import BadZipFile

import fitz
from docx import Document
from docx.opc.exceptions import OpcError
from lxml.etree import XMLSyntaxError


pdf_lock = Lock()


def extract_pdf_text(content: bytes) -> str:
    # PyMuPDF requires serial access when called from the request thread pool.
    with pdf_lock, fitz.open(stream=content, filetype="pdf") as document:
        if document.needs_pass:
            raise ValueError("This PDF is password-protected. Upload an unlocked copy.")
        pages = []
        for page in document:
            text = page.get_text(sort=True).strip()
            has_text = any(character.isalnum() for character in text)
            images = page.get_image_info()
            if has_text:
                should_ocr = any(fitz.Rect(image["bbox"]).get_area() >= page.rect.get_area() / 10 for image in images)
            else:
                should_ocr = bool(images or page.get_drawings())
            if should_ocr:
                # Bound the rendered pixel dimensions of unusually large pages.
                dpi = min(200, int(3000 * 72 / max(page.rect.width, page.rect.height, 1)))
                try:
                    text_page = page.get_textpage_ocr(flags=fitz.TEXTFLAGS_TEXT, dpi=max(dpi, 1), full=not has_text)
                    text = page.get_text(textpage=text_page, sort=True).strip() or text
                except (RuntimeError, ValueError) as exc:
                    raise ValueError("Could not extract text from a scanned part of this PDF. Try a clear scan or a text-based copy.") from exc
            if text:
                pages.append(text)
        return "\n\n".join(pages)


def extract_resume_text(content: bytes, filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        return extract_pdf_text(content)
    if suffix == ".docx":
        try:
            document = Document(BytesIO(content))
        except (BadZipFile, KeyError, OpcError, XMLSyntaxError) as exc:
            raise ValueError("Could not read this DOCX. Upload a fresh copy of the file.") from exc
        return "\n".join(paragraph.text for paragraph in document.paragraphs).strip()
    raise ValueError("Unsupported resume format")


def parse_profile(text: str) -> dict:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    name = ""
    email = ""
    summary = " ".join(lines[:3])[:500] if lines else ""
    for line in lines:
        lowered = line.lower()
        if "@" in line and "." in line:
            email = line
            break
    for line in lines:
        if len(line.split()) <= 5 and not any(marker in line.lower() for marker in ["@", "http", "linkedin", "github", "education", "experience", "skills"]):
            name = line
            break
    skills = []
    normalized_text = " ".join(lines).lower()
    for keyword in ["python", "sql", "javascript", "aws", "docker", "fastapi", "react", "postgres", "ml", "machine learning", "data", "api"]:
        if keyword in normalized_text:
            skills.append(keyword)
    experience_years = 0
    for line in lines:
        match = __import__("re").search(r"(\d+)\s*(?:\+\s*)?years?", line, __import__("re").IGNORECASE)
        if match:
            experience_years = max(experience_years, int(match.group(1)))
    return {
        "name": name,
        "email": email,
        "skills": skills,
        "experience_years": experience_years,
        "experience": [],
        "education": [],
        "projects": [],
        "certifications": [],
        "summary": summary,
        "source_line_count": len(lines),
    }
