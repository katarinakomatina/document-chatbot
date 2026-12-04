import difflib
import io
import json
import math
import os
import re
import shutil
import subprocess
import tempfile

from dotenv import load_dotenv
from fastapi import FastAPI, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from openai import OpenAI
from pydantic import BaseModel
from pypdf import PdfReader
from docx import Document

load_dotenv()
client = OpenAI()

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:4200", "https://docs-qa-bot.vercel.app"], allow_methods=["*"], allow_headers=["*"])

chunks = []

CHUNK_WORDS = 300
OVERLAP_WORDS = 50
EMBEDDING_MODEL = "text-embedding-3-small"
CHAT_MODEL = "gpt-6-luna"
TOP_K = 5
MEANING_WEIGHT = 0.5
WORD_PREFIX = 4

TO_LATIN = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "ђ": "dj", "е": "e", "ж": "z", "з": "z", "и": "i",
    "ј": "j", "к": "k", "л": "l", "љ": "lj", "м": "m", "н": "n", "њ": "nj", "о": "o", "п": "p", "р": "r",
    "с": "s", "т": "t", "ћ": "c", "у": "u", "ф": "f", "х": "h", "ц": "c", "ч": "c", "џ": "dz", "ш": "s",
    "č": "c", "ć": "c", "š": "s", "ž": "z", "đ": "dj",
})

NORMALIZE_QUOTE = str.maketrans({
    "\"": None, "'": None, "“": None, "”": None, "„": None, "‟": None, "«": None, "»": None, "‘": None, "’": None, "‚": None, "`": None,
    "…": "...", "–": "-", "—": "-",
})

soffice = shutil.which("soffice") or shutil.which("libreoffice")
if soffice is None and os.path.exists(r"C:\Program Files\LibreOffice\program\soffice.exe"):
    soffice = r"C:\Program Files\LibreOffice\program\soffice.exe"


@app.post("/upload")
def upload(files: list[UploadFile]):
    uploaded = [(file.filename, file.file.read()) for file in files]

    def run():
        pages = []
        empty_files = []
        file_number = 1

        for name, data in uploaded:
            yield json.dumps({"phase": f"Reading {name} ({file_number}/{len(uploaded)})", "step": 0}) + "\n"
            file_number += 1

            for chunk in list(chunks):
                if chunk["document"] == name:
                    chunks.remove(chunk)

            if name.lower().endswith(".pdf"):
                reader = PdfReader(io.BytesIO(data))
                page_number = 1
                for page in reader.pages:
                    text = page.extract_text() or ""
                    pages.append({"document": name, "page": page_number, "page_exact": True, "paragraph": None, "text": text})
                    page_number += 1

            elif name.lower().endswith(".docx"):
                pdf_words = []
                pdf_word_pages = []
                if soffice is not None:
                    with tempfile.TemporaryDirectory() as folder:
                        docx_path = os.path.join(folder, "input.docx")
                        with open(docx_path, "wb") as f:
                            f.write(data)
                        subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", folder, docx_path], timeout=120)
                        pdf_path = os.path.join(folder, "input.pdf")
                        if os.path.exists(pdf_path):
                            page_number = 1
                            for page in PdfReader(pdf_path).pages:
                                for word in re.findall(r"[^\W\d_]+", page.extract_text() or ""):
                                    pdf_words.append(word)
                                    pdf_word_pages.append(page_number)
                                page_number += 1

                doc = Document(io.BytesIO(data))
                full_xml = doc.element.xml
                has_page_marks = "<w:lastRenderedPageBreak" in full_xml or '<w:br w:type="page"' in full_xml
                docx_words = []
                docx_word_items = []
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
                    item = {"document": name, "page": page, "page_exact": False, "paragraph": paragraph_number, "text": text}
                    pages.append(item)
                    for word in re.findall(r"[^\W\d_]+", text):
                        docx_words.append(word)
                        docx_word_items.append(item)

                if pdf_words:
                    for item in pages:
                        if item["document"] == name:
                            item["page"] = None
                            item["page_exact"] = True
                    for block in difflib.SequenceMatcher(None, docx_words, pdf_words).get_matching_blocks():
                        for offset in range(block.size):
                            item = docx_word_items[block.a + offset]
                            if item["page"] is None:
                                item["page"] = pdf_word_pages[block.b + offset]
                    page_number = 1
                    for item in pages:
                        if item["document"] == name:
                            if item["page"] is None:
                                item["page"] = page_number
                            page_number = item["page"]

            if not any(item["document"] == name and item["text"].strip() for item in pages):
                empty_files.append(name)

        yield json.dumps({"phase": "Splitting text into chunks", "step": 1}) + "\n"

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
                    "text": " ".join(group["words"][start:end]),
                    "word_paragraphs": group["paragraphs"][start:end],
                })
                if end >= len(group["words"]):
                    break
                start = end - OVERLAP_WORDS

        for start in range(0, len(new_chunks), 100):
            yield json.dumps({"phase": f"Indexing chunks ({min(start + 100, len(new_chunks))}/{len(new_chunks)})", "step": 2}) + "\n"
            batch = new_chunks[start:start + 100]
            search_texts = [os.path.splitext(chunk["document"])[0] + "\n" + chunk["text"] for chunk in batch]
            response = client.embeddings.create(model=EMBEDDING_MODEL, input=search_texts)
            for chunk, search_text, item in zip(batch, search_texts, response.data):
                chunk["embedding"] = item.embedding
                chunk["words"] = [word[:WORD_PREFIX] for word in re.findall(r"\w+", search_text.lower().translate(TO_LATIN))]

        chunks.extend(new_chunks)
        files_with_text = [name for name, data in uploaded if name not in empty_files]
        yield json.dumps({"done": True, "files": files_with_text, "empty_files": empty_files, "chunks_added": len(new_chunks), "chunks_total": len(chunks)}) + "\n"

    return StreamingResponse(run(), media_type="application/x-ndjson")


ANSWER_INSTRUCTIONS = """You answer questions using only the numbered sources below.
Rules:
- Use only information from the sources. Never use your own knowledge.
- If the sources do not answer this exact question, set "found" to false and say in the answer that the documents do not contain it.
- Write the answer in the same language and the same script (Latin or Cyrillic) as the question, even if the sources use a different script.
- Do not put source numbers like [1] or quotes in the answer text. Quotes go only in "citations".
- If the sources give different information or one document changes another (for example an annex), say which information applies and from when.
- For every claim, add a citation with the source number and a quote.
- A quote must be copied exactly, word for word, from the source. Keep it short (one or two sentences). Do not translate or change it. Do not include headings in the quote.
Return only JSON in this format:
{"found": true, "answer": "...", "citations": [{"source": 1, "quote": "..."}]}"""

CHECK_INSTRUCTIONS = """You check an answer that was written from document quotes.
Rules:
- Keep only the parts of the answer that are directly supported by the quotes. Remove everything else.
- Use the source texts only to understand the quotes, for example table headers or titles.
- Do not add any new information.
- Keep the same language and script as the answer.
- If the quotes do not support the answer at all, or the answer does not answer the question, set "found" to false and say that the documents do not contain the answer.
Return only JSON in this format:
{"found": true, "answer": "..."}"""


class AskRequest(BaseModel):
    questions: list[str]


@app.post("/ask")
def ask(request: AskRequest):
    def run():
        answers = []
        question_number = 1

        for question in request.questions:
            progress = {"question": question_number, "questions": len(request.questions)}
            question_number += 1

            if not chunks:
                answers.append({"question": question, "found": False, "answer": "No documents uploaded yet.", "citations": []})
                continue

            yield json.dumps({"phase": "Searching documents", "step": 0, **progress}) + "\n"

            question_embedding = client.embeddings.create(model=EMBEDDING_MODEL, input=[question]).data[0].embedding
            question_words = set(word[:WORD_PREFIX] for word in re.findall(r"\w+", question.lower().translate(TO_LATIN)))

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
                results.append({"chunk": chunk, "score": MEANING_WEIGHT * meaning_normalized + (1 - MEANING_WEIGHT) * keyword_normalized})

            results.sort(key=lambda result: result["score"], reverse=True)
            sources = [result["chunk"] for result in results[:TOP_K]]

            sources_text = ""
            number = 1
            for source in sources:
                sources_text += f"[{number}] {source['document']}, page {source['page']}:\n{source['text']}\n\n"
                number += 1

            script = "Cyrillic" if re.search(r"[\u0400-\u04FF]", question) else "Latin"

            yield json.dumps({"phase": "Writing answer", "step": 1, **progress}) + "\n"

            response = client.responses.create(
                model=CHAT_MODEL,
                instructions=ANSWER_INSTRUCTIONS,
                input=f"Sources:\n{sources_text}Question: {question}\n\nWrite the answer in the same language as the question, in {script} script. Answer in JSON.",
                reasoning={"effort": "low"},
                text={"format": {"type": "json_object"}},
            )

            try:
                result = json.loads(response.output_text)
            except json.JSONDecodeError:
                answers.append({"question": question, "found": False, "answer": "The answer could not be read. Please try again.", "citations": []})
                continue

            yield json.dumps({"phase": "Checking quotes", "step": 2, **progress}) + "\n"

            citations = []
            cited_sources = []
            for citation in result.get("citations", []):
                number = citation.get("source")
                quote = " ".join(str(citation.get("quote", "")).translate(NORMALIZE_QUOTE).split())
                if not isinstance(number, int) or number < 1 or number > len(sources) or quote == "":
                    continue
                source = sources[number - 1]
                source_text = source["text"].translate(NORMALIZE_QUOTE)
                position = source_text.find(quote)
                if position == -1:
                    continue
                word_index = source_text[:position].count(" ")
                quote_paragraphs = source["word_paragraphs"][word_index:word_index + len(quote.split())]
                if source not in cited_sources:
                    cited_sources.append(source)
                citations.append({
                    "document": source["document"],
                    "page": source["page"],
                    "page_exact": source["page_exact"],
                    "paragraph": max(quote_paragraphs, key=quote_paragraphs.count),
                    "quote": quote,
                })

            if not result.get("found"):
                answers.append({"question": question, "found": False, "answer": result.get("answer", ""), "citations": []})
                continue

            if not citations:
                answers.append({"question": question, "found": False, "answer": "I could not find a reliable answer with an exact quote in the uploaded documents.", "citations": []})
                continue

            yield json.dumps({"phase": "Checking answer", "step": 3, **progress}) + "\n"

            quotes_text = "\n".join(f"- {citation['quote']}" for citation in citations)
            context_text = "\n\n".join(f"{source['document']}, page {source['page']}:\n{source['text']}" for source in cited_sources)
            check = client.responses.create(
                model=CHAT_MODEL,
                instructions=CHECK_INSTRUCTIONS,
                input=f"Question: {question}\n\nAnswer: {result.get('answer', '')}\n\nQuotes:\n{quotes_text}\n\nSource texts of the quotes:\n{context_text}\n\nAnswer in JSON.",
                reasoning={"effort": "low"},
                text={"format": {"type": "json_object"}},
            )

            try:
                checked = json.loads(check.output_text)
            except json.JSONDecodeError:
                checked = {"found": True, "answer": result.get("answer", "")}

            if not checked.get("found"):
                answers.append({"question": question, "found": False, "answer": checked.get("answer", ""), "citations": []})
                continue

            answers.append({"question": question, "found": True, "answer": checked.get("answer", ""), "citations": citations})

        yield json.dumps({"done": True, "answers": answers}) + "\n"

    return StreamingResponse(run(), media_type="application/x-ndjson")