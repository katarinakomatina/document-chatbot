import io
import math
import os
import re
import shutil
import subprocess
import tempfile

from dotenv import load_dotenv
from fastapi import FastAPI, UploadFile
from openai import OpenAI
from pypdf import PdfReader
from docx import Document

load_dotenv()
client = OpenAI()

app = FastAPI()

chunks = []

CHUNK_WORDS = 300
OVERLAP_WORDS = 50
EMBEDDING_MODEL = "text-embedding-3-small"
TOP_K = 5
MEANING_WEIGHT = 0.5

TO_LATIN = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "ђ": "dj", "е": "e", "ж": "z", "з": "z", "и": "i",
    "ј": "j", "к": "k", "л": "l", "љ": "lj", "м": "m", "н": "n", "њ": "nj", "о": "o", "п": "p", "р": "r",
    "с": "s", "т": "t", "ћ": "c", "у": "u", "ф": "f", "х": "h", "ц": "c", "ч": "c", "џ": "dz", "ш": "s",
    "č": "c", "ć": "c", "š": "s", "ž": "z", "đ": "dj",
})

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

    for start in range(0, len(new_chunks), 100):
        batch = new_chunks[start:start + 100]
        response = client.embeddings.create(model=EMBEDDING_MODEL, input=[chunk["text"] for chunk in batch])
        for chunk, item in zip(batch, response.data):
            chunk["embedding"] = item.embedding
            chunk["words"] = re.findall(r"\w+", chunk["text"].lower().translate(TO_LATIN))

    chunks.extend(new_chunks)
    return {"files": [file.filename for file in files], "chunks_added": len(new_chunks), "chunks_total": len(chunks)}


@app.get("/search")
def search(question: str):
    if not chunks:
        return []

    question_embedding = client.embeddings.create(model=EMBEDDING_MODEL, input=[question]).data[0].embedding
    question_words = set(re.findall(r"\w+", question.lower().translate(TO_LATIN)))

    average_length = sum(len(chunk["words"]) for chunk in chunks) / len(chunks)
    document_frequency = {}
    for word in question_words:
        document_frequency[word] = sum(1 for chunk in chunks if word in chunk["words"])

    meaning_scores = []
    keyword_scores = []
    for chunk in chunks:
        meaning_scores.append(sum(a * b for a, b in zip(question_embedding, chunk["embedding"])))

        keyword_score = 0
        for word in question_words:
            count = chunk["words"].count(word)
            if count == 0:
                continue
            idf = math.log(1 + (len(chunks) - document_frequency[word] + 0.5) / (document_frequency[word] + 0.5))
            keyword_score += idf * count * 2.5 / (count + 1.5 * (0.25 + 0.75 * len(chunk["words"]) / average_length))
        keyword_scores.append(keyword_score)

    lowest_meaning = min(meaning_scores)
    highest_meaning = max(meaning_scores)
    highest_keyword = max(keyword_scores)

    results = []
    for chunk, meaning, keyword in zip(chunks, meaning_scores, keyword_scores):
        meaning_normalized = (meaning - lowest_meaning) / (highest_meaning - lowest_meaning) if highest_meaning > lowest_meaning else 0
        keyword_normalized = keyword / highest_keyword if highest_keyword > 0 else 0
        results.append({
            "document": chunk["document"],
            "page": chunk["page"],
            "page_exact": chunk["page_exact"],
            "paragraph_from": chunk["paragraph_from"],
            "paragraph_to": chunk["paragraph_to"],
            "meaning_score": round(meaning_normalized, 3),
            "keyword_score": round(keyword_normalized, 3),
            "score": round(MEANING_WEIGHT * meaning_normalized + (1 - MEANING_WEIGHT) * keyword_normalized, 3),
            "text": chunk["text"],
        })

    results.sort(key=lambda result: result["score"], reverse=True)
    return results[:TOP_K]