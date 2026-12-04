# Document Chatbot

Document Chatbot is a mini project that analyzes PDF or DOCX documents that the user uploads and answers the user's questions about them. The user can upload one or more documents and ask one or more questions at once. Every answer has a citation: the document, the page and the exact text that confirms the answer.

## Tech stack

- Backend: Python
- Frontend: Angular
- AI: OpenAI API (text-embedding-3-small for embeddings, gpt-6-luna for answers)
- Editor: Visual Studio Code

Python libraries:
- fastapi - backend routes (/upload and /ask)
- uvicorn - runs the backend
- openai - calls the OpenAI API
- pypdf - reads PDF files
- python-docx - reads Word files
- python-dotenv - reads the API key from .env
- python-multipart - file upload

## How to run

You need:
- Python 3.10 or newer
- Node.js (current LTS version)
- OpenAI API key
- Optional: LibreOffice, for exact page numbers in Word documents

### Backend

```
cd backend
py -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

On Mac/Linux use `python3 -m venv venv` and `source venv/bin/activate`.

Create a file `backend/.env` with one line:

```
OPENAI_API_KEY=your-key-here
```

Start the backend:

```
uvicorn main:app
```

The backend runs on http://127.0.0.1:8000

### Frontend

In a new terminal:

```
cd frontend
npm install
npm start
```

Open http://localhost:4200 in the browser.

## How it works

When documents are uploaded (done once):
1. The text is read page by page (PDF, or Word converted to PDF with LibreOffice) or paragraph by paragraph (Word without LibreOffice).
2. The text is split into chunks of 300 words with 50 words overlap, so a sentence is not lost between two chunks. A chunk never goes over two pages, so every chunk has its page.
3. Every chunk gets an embedding (text turned into numbers that show its meaning).

When a question is asked:
1. Hybrid search: the question is compared with every chunk by meaning (embeddings) and by keywords (BM25). Both scores are added together and the 5 best chunks are chosen. Meaning search finds answers written with different words, and keyword search finds exact things like "Article 9", names and numbers.
2. The AI writes the answer only from these 5 chunks and returns quotes for its claims.
3. The code checks that every quote exists word by word in the chunk. Quotes that do not exist are removed.
4. A second AI call checks the answer and removes everything that the quotes do not confirm.
5. If there is no answer in the documents, the app says so instead of guessing.

The frontend shows the progress (steps and a progress bar) while the backend works.

## Decisions

- A Word file does not save exact page numbers. It saves only manual page breaks, and Word calculates the other pages when it opens the document (they depend on font, margins and paper size). If LibreOffice is installed, the Word file is converted to PDF and the pages are exact. If not, the app counts the page marks that Word saves, and the page is shown as approximate (~page) together with the paragraph number, which is always exact.
- Documents are kept in memory, because they are temporary and do not need to stay after the app is closed. Uploading a file with the same name replaces the old one.
- Questions in Latin script also find text in Cyrillic (and the other way around), and the answer is written in the same script as the question.
- Everything is prepared during upload, so the questions are fast.
- No ready-made search services are used. Search, quote check and answer check are written in the code.

## Testing

I tested the program a lot and found different bugs (testing never really ends, so there may be some I did not see). The bugs I found and fixed:
- The hidden Word page marks were not reliable (11 marks in a document with 19 pages), so I added the LibreOffice conversion.
- My test document had the word of the page mark in its text, so it was counted as a new page. Now the code looks for the real mark only.
- A question in Latin script did not find text written in Cyrillic. Now both are compared in Latin script.
- I asked a question in Latin script and got the answer in Cyrillic. Now the code checks the script of the question and tells the AI which script to use.
- I asked for the 3 most important quotes and got only 1. The other 2 were correct, but the AI wrote "…" where the document had "...", so the quote check removed them. The same happened with different quote marks („ “ instead of " ") and dashes. Now the quote check ignores these differences.
- The AI put source numbers like [1] and repeated the quotes in the answer text. Now quotes are shown only as citations.
- The OpenAI API returned an error because JSON answers require the word "json" in the message.
- Scanned PDFs and empty files gave no answers without explanation. Now the app shows a warning.

I also tested questions that have no answer in the documents (for example, "What is the capital of France?"), questions with numbers and article names, questions written with different words than the document, uploading the same file twice, and more documents and questions at once.

## Limitations and next steps

- Scanned PDFs are not supported, because they are images without text. Next step: OCR.
- Documents are lost when the backend is restarted. Next step: a database.
- Without LibreOffice, Word pages are approximate. Next step: an online conversion service that turns Word into PDF for everyone, without installing anything, but it costs money and the file is sent to another server.
- Not every sentence in the answer always gets its own quote, but the second AI check removes claims that are not confirmed.
- The answer and the check use the same AI model. Next step: a different or stronger model for the check, so it is more independent, but it is slower and costs more.
- There is no limit for the number of files or questions. For a real product I would add a maximum file size and number of questions, because of time and API cost.