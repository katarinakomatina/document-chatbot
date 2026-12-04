import io
import os
import shutil
import subprocess
import tempfile

from fastapi import FastAPI, UploadFile
from pypdf import PdfReader
from docx import Document

app = FastAPI()

chunks = []

CHUNK_WORDS = 300
OVERLAP_WORDS = 50

soffice = shutil.which("soffice") or shutil.which("libreoffice")
if soffice is None and os.path.exists(r"C:\Program Files\LibreOffice\program\soffice.exe"):
    soffice = r"C:\Program Files\LibreOffice\program\soffice.exe"


@app.post("/upload")
def upload(files: list[UploadFile]):
    pages = []

    for file in files:
        name = file.filename
        data = file.file.read()

        for chunk in list(chunks):
            if chunk["document"] == name:
                chunks.remove(chunk)
        pdf_data = None

        if name.lower().endswith(".pdf"):
            pdf_data = data

        elif name.lower().endswith(".docx") and soffice is not None:
            with tempfile.TemporaryDirectory() as folder:
                docx_path = os.path.join(folder, "input.docx")
                with open(docx_path, "wb") as f:
                    f.write(data)
                subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", folder, docx_path], timeout=120)
                pdf_path = os.path.join(folder, "input.pdf")
                if os.path.exists(pdf_path):
                    with open(pdf_path, "rb") as f:
                        pdf_data = f.read()

        if pdf_data is not None:
            reader = PdfReader(io.BytesIO(pdf_data))
            page_number = 1
            for page in reader.pages:
                text = page.extract_text() or ""
                pages.append({"document": name, "page": page_number, "page_exact": True, "paragraph": None, "text": text})
                page_number += 1

        elif name.lower().endswith(".docx"):
            doc = Document(io.BytesIO(data))
            full_xml = doc.element.xml
            has_page_marks = "<w:lastRenderedPageBreak" in full_xml or '<w:br w:type="page"' in full_xml
            page_number = 1
            paragraph_number = 0
            for paragraph in doc.paragraphs:
                xml = paragraph._p.xml
                page_number += xml.count("<w:lastRenderedPageBreak") + xml.count('<w:br w:type="page"')
                text = paragraph.text.strip()
                if text == "":
                    continue
                paragraph_number += 1
                page = page_number if has_page_marks else None
                pages.append({"document": name, "page": page, "page_exact": False, "paragraph": paragraph_number, "text": text})

    groups = []
    for item in pages:
        if groups and groups[-1]["document"] == item["document"] and groups[-1]["page"] == item["page"]:
            group = groups[-1]
        else:
            group = {"document": item["document"], "page": item["page"], "page_exact": item["page_exact"], "words": [], "paragraphs": []}
            groups.append(group)
        for word in item["text"].split():
            group["words"].append(word)
            group["paragraphs"].append(item["paragraph"])

    new_chunks = []
    for group in groups:
        start = 0
        while start < len(group["words"]):
            end = start + CHUNK_WORDS
            new_chunks.append({
                "document": group["document"],
                "page": group["page"],
                "page_exact": group["page_exact"],
                "paragraph_from": group["paragraphs"][start],
                "paragraph_to": group["paragraphs"][min(end, len(group["words"])) - 1],
                "text": " ".join(group["words"][start:end]),
            })
            if end >= len(group["words"]):
                break
            start = end - OVERLAP_WORDS

    chunks.extend(new_chunks)
    return new_chunks