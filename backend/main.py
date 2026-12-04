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
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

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
BM25_K1 = 1.5
BM25_B = 0.75

WORD_PATTERN = r"\w+"
LETTERS_ONLY_PATTERN = r"[^\W\d_]+"
PAGE_MARK = "<w:lastRenderedPageBreak"
PAGE_BREAK = '<w:br w:type="page"'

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
    uploaded = []
    for file in files:
        uploaded.append((file.filename, file.file.read()))

    def run():
        pages = []
        empty_files = []
        file_number = 1

        for name, data in uploaded:
            yield json.dumps({"phase": f"Reading {name} ({file_number}/{len(uploaded)})", "step": 0}) + "\n"
            file_number += 1

            is_pdf = name.lower().endswith(".pdf")
            is_docx = name.lower().endswith(".docx")

            if is_pdf:
                reader = PdfReader(io.BytesIO(data))
                page_number = 1
                for page in reader.pages:
                    page_text = page.extract_text() or ""
                    pages.append({"document": name, "page": page_number, "page_exact": True, "paragraph": None, "text": page_text})
                    page_number += 1

            if is_docx:
                pdf_words = []
                pdf_word_pages = []

                if soffice is not None:
                    with tempfile.TemporaryDirectory() as folder:
                        docx_path = os.path.join(folder, "input.docx")
                        pdf_path = os.path.join(folder, "input.pdf")
                        with open(docx_path, "wb") as docx_file:
                            docx_file.write(data)
                        subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", folder, docx_path], timeout=120)

                        if os.path.exists(pdf_path):
                            page_number = 1
                            for page in PdfReader(pdf_path).pages:
                                page_text = page.extract_text() or ""
                                for word in re.findall(LETTERS_ONLY_PATTERN, page_text):
                                    pdf_words.append(word)
                                    pdf_word_pages.append(page_number)
                                page_number += 1

                document = Document(io.BytesIO(data))
                document_xml = document.element.xml
                has_page_marks = PAGE_MARK in document_xml or PAGE_BREAK in document_xml

                docx_words = []
                docx_word_paragraphs = []
                page_number = 1
                paragraph_number = 0

                blocks = []
                for element in document.element.body.iterchildren():
                    if element.tag == qn("w:p"):
                        paragraph = Paragraph(element, document)
                        blocks.append((element.xml, paragraph.text))

                    if element.tag == qn("w:tbl"):
                        table = Table(element, document)
                        header_cells = []
                        for row_index, row in enumerate(table.rows):
                            row_cells = []
                            for cell in row.cells:
                                row_cells.append(cell.text.strip())

                            if row_index == 0:
                                header_cells = row_cells
                                blocks.append((row._tr.xml, " | ".join(row_cells)))
                                continue

                            row_parts = []
                            for header, value in zip(header_cells, row_cells):
                                row_parts.append(f"{header}: {value}")
                            blocks.append((row._tr.xml, " | ".join(row_parts)))

                for block_xml, block_text in blocks:
                    page_number += block_xml.count(PAGE_MARK)
                    page_number += block_xml.count(PAGE_BREAK)

                    paragraph_text = block_text.strip()
                    if paragraph_text == "":
                        continue
                    paragraph_number += 1

                    if has_page_marks:
                        approximate_page = page_number
                    else:
                        approximate_page = None

                    paragraph_item = {"document": name, "page": approximate_page, "page_exact": False, "paragraph": paragraph_number, "text": paragraph_text}
                    pages.append(paragraph_item)

                    for word in re.findall(LETTERS_ONLY_PATTERN, paragraph_text):
                        docx_words.append(word)
                        docx_word_paragraphs.append(paragraph_item)

                if pdf_words:
                    for item in pages:
                        if item["document"] == name:
                            item["page"] = None
                            item["page_exact"] = True

                    matcher = difflib.SequenceMatcher(None, docx_words, pdf_words)
                    for block in matcher.get_matching_blocks():
                        for offset in range(block.size):
                            paragraph_item = docx_word_paragraphs[block.a + offset]
                            pdf_page = pdf_word_pages[block.b + offset]
                            if paragraph_item["page"] is None:
                                paragraph_item["page"] = pdf_page

                    previous_page = 1
                    for item in pages:
                        if item["document"] == name:
                            if item["page"] is None:
                                item["page"] = previous_page
                                item["page_exact"] = False
                            previous_page = item["page"]

            has_text = False
            for item in pages:
                if item["document"] == name and item["text"].strip() != "":
                    has_text = True
            if not has_text:
                empty_files.append(name)

        yield json.dumps({"phase": "Splitting text into chunks", "step": 1}) + "\n"

        groups = []
        for item in pages:
            same_page_as_last_group = groups and groups[-1]["document"] == item["document"] and groups[-1]["page"] == item["page"]
            if same_page_as_last_group:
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
                chunk_words = group["words"][start:end]
                chunk_paragraphs = group["paragraphs"][start:end]
                new_chunks.append({
                    "document": group["document"],
                    "page": group["page"],
                    "page_exact": group["page_exact"],
                    "text": " ".join(chunk_words),
                    "word_paragraphs": chunk_paragraphs,
                })

                if end >= len(group["words"]):
                    break
                start = end - OVERLAP_WORDS

        for start in range(0, len(new_chunks), 100):
            batch = new_chunks[start:start + 100]
            indexed_count = min(start + 100, len(new_chunks))
            yield json.dumps({"phase": f"Indexing chunks ({indexed_count}/{len(new_chunks)})", "step": 2}) + "\n"

            search_texts = []
            for chunk in batch:
                document_title = os.path.splitext(chunk["document"])[0]
                search_texts.append(document_title + "\n" + chunk["text"])

            response = client.embeddings.create(model=EMBEDDING_MODEL, input=search_texts)

            for chunk, search_text, embedding_item in zip(batch, search_texts, response.data):
                chunk["embedding"] = embedding_item.embedding

                latin_text = search_text.lower().translate(TO_LATIN)
                chunk["words"] = []
                for word in re.findall(WORD_PATTERN, latin_text):
                    chunk["words"].append(word[:WORD_PREFIX])

        uploaded_names = []
        for name, data in uploaded:
            uploaded_names.append(name)

        for old_chunk in list(chunks):
            if old_chunk["document"] in uploaded_names:
                chunks.remove(old_chunk)

        chunks.extend(new_chunks)

        files_with_text = []
        for name, data in uploaded:
            if name not in empty_files:
                files_with_text.append(name)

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

            question_words = set()
            latin_question = question.lower().translate(TO_LATIN)
            for word in re.findall(WORD_PATTERN, latin_question):
                question_words.add(word[:WORD_PREFIX])

            total_words = 0
            for chunk in chunks:
                total_words += len(chunk["words"])
            average_length = total_words / len(chunks)

            document_frequency = {}
            for word in question_words:
                document_frequency[word] = 0
                for chunk in chunks:
                    if word in chunk["words"]:
                        document_frequency[word] += 1

            meaning_scores = []
            keyword_scores = []
            for chunk in chunks:
                meaning_score = 0
                for question_value, chunk_value in zip(question_embedding, chunk["embedding"]):
                    meaning_score += question_value * chunk_value
                meaning_scores.append(meaning_score)

                keyword_score = 0
                length_ratio = len(chunk["words"]) / average_length
                for word in question_words:
                    count = chunk["words"].count(word)
                    if count == 0:
                        continue
                    chunks_with_word = document_frequency[word]
                    chunks_without_word = len(chunks) - chunks_with_word
                    rarity = math.log(1 + (chunks_without_word + 0.5) / (chunks_with_word + 0.5))
                    frequency = count * (BM25_K1 + 1) / (count + BM25_K1 * (1 - BM25_B + BM25_B * length_ratio))
                    keyword_score += rarity * frequency
                keyword_scores.append(keyword_score)

            lowest_meaning = min(meaning_scores)
            highest_meaning = max(meaning_scores)
            highest_keyword = max(keyword_scores)

            results = []
            for chunk, meaning_score, keyword_score in zip(chunks, meaning_scores, keyword_scores):
                if highest_meaning > lowest_meaning:
                    meaning_normalized = (meaning_score - lowest_meaning) / (highest_meaning - lowest_meaning)
                else:
                    meaning_normalized = 0

                if highest_keyword > 0:
                    keyword_normalized = keyword_score / highest_keyword
                else:
                    keyword_normalized = 0

                score = MEANING_WEIGHT * meaning_normalized + (1 - MEANING_WEIGHT) * keyword_normalized
                results.append({"chunk": chunk, "score": score})

            results.sort(key=lambda result: result["score"], reverse=True)

            sources = []
            for result in results[:TOP_K]:
                sources.append(result["chunk"])

            sources_text = ""
            source_number = 1
            for source in sources:
                sources_text += f"[{source_number}] {source['document']}, page {source['page']}:\n{source['text']}\n\n"
                source_number += 1

            if re.search(r"[\u0400-\u04FF]", question):
                script = "Cyrillic"
            else:
                script = "Latin"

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
                source_index = citation.get("source")
                raw_quote = str(citation.get("quote", ""))
                quote = " ".join(raw_quote.translate(NORMALIZE_QUOTE).split())

                if not isinstance(source_index, int):
                    continue
                if source_index < 1 or source_index > len(sources):
                    continue
                if quote == "":
                    continue

                source = sources[source_index - 1]
                original_text = source["text"]
                normalized_text = ""
                original_positions = []
                for original_index, character in enumerate(original_text):
                    for normalized_character in character.translate(NORMALIZE_QUOTE):
                        normalized_text += normalized_character
                        original_positions.append(original_index)

                position = normalized_text.find(quote)
                if position == -1:
                    continue

                quote_start = original_positions[position]
                quote_end = original_positions[position + len(quote) - 1] + 1
                original_quote = original_text[quote_start:quote_end]

                first_word_index = original_text[:quote_start].count(" ")
                quote_word_count = len(original_quote.split())
                quote_paragraphs = source["word_paragraphs"][first_word_index:first_word_index + quote_word_count]
                most_common_paragraph = max(quote_paragraphs, key=quote_paragraphs.count)

                if source not in cited_sources:
                    cited_sources.append(source)

                citations.append({
                    "document": source["document"],
                    "page": source["page"],
                    "page_exact": source["page_exact"],
                    "paragraph": most_common_paragraph,
                    "quote": original_quote,
                })

            if not result.get("found"):
                answers.append({"question": question, "found": False, "answer": result.get("answer", ""), "citations": []})
                continue

            if not citations:
                answers.append({"question": question, "found": False, "answer": "I could not find a reliable answer with an exact quote in the uploaded documents.", "citations": []})
                continue

            yield json.dumps({"phase": "Checking answer", "step": 3, **progress}) + "\n"

            quotes_text = ""
            for citation in citations:
                quotes_text += f"- {citation['quote']}\n"

            context_text = ""
            for source in cited_sources:
                context_text += f"{source['document']}, page {source['page']}:\n{source['text']}\n\n"

            check = client.responses.create(
                model=CHAT_MODEL,
                instructions=CHECK_INSTRUCTIONS,
                input=f"Question: {question}\n\nAnswer: {result.get('answer', '')}\n\nQuotes:\n{quotes_text}\nSource texts of the quotes:\n{context_text}Answer in JSON.",
                reasoning={"effort": "low"},
                text={"format": {"type": "json_object"}},
            )

            try:
                checked = json.loads(check.output_text)
            except json.JSONDecodeError:
                checked = {"found": False, "answer": "The answer could not be verified. Please try again."}

            if not checked.get("found"):
                answers.append({"question": question, "found": False, "answer": checked.get("answer", ""), "citations": []})
                continue

            answers.append({"question": question, "found": True, "answer": checked.get("answer", ""), "citations": citations})

        yield json.dumps({"done": True, "answers": answers}) + "\n"

    return StreamingResponse(run(), media_type="application/x-ndjson")