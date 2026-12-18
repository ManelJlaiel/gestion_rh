import fitz  # PyMuPDF
from docx import Document
from io import BytesIO


def extract_text_from_pdf(file_content: bytes) -> str:
    text = ""

    pdf_document = fitz.open(stream=file_content, filetype="pdf")

    for page in pdf_document:
        text += page.get_text() + "\n"

    pdf_document.close()

    return text.strip()


def extract_text_from_docx(file_content: bytes) -> str:
    document = Document(BytesIO(file_content))

    paragraphs = [
        paragraph.text
        for paragraph in document.paragraphs
        if paragraph.text.strip()
    ]

    return "\n".join(paragraphs)


def extract_text(file_content: bytes, extension: str) -> str:

    if extension == ".pdf":
        return extract_text_from_pdf(file_content)

    elif extension == ".docx":
        return extract_text_from_docx(file_content)

    else:
        raise ValueError("Unsupported file format")