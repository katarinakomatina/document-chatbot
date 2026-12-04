# Document Chatbot

Document Chatbot is a mini project that analyzes PDF or DOCX documents that the user uploads and answers the user's questions about them. The user can upload one or more documents and ask one or more questions at once. Every answer has a citation: the document, the page and the exact text that confirms the answer.

Live demo: https://docs-qa-bot.vercel.app

## Tech stack

- Backend: Python
- Frontend: Angular
- AI: OpenAI Embeddings API (text-embedding-3-small) for search and OpenAI Responses API (gpt-6-luna) for answers
- Editor: Visual Studio Code

Python libraries (exact versions are in requirements.txt):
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
1. The text of a PDF is read page by page. The text of a Word file is always read from the Word file, paragraph by paragraph. If LibreOffice is installed, the Word file is also converted to PDF, but only to find the exact page of every paragraph. Tables in Word files are read row by row, in the same order as in the document, with the cells of a row separated by " | " (for example "Website | 800 €"). The header row stays right above the other rows, so the AI sees which column is which.
2. The text is split into chunks of 300 words with 50 words overlap, so a sentence is not lost between two chunks. A chunk never goes over two pages, so every chunk has its page.
3. Every chunk gets an embedding (text turned into numbers that show its meaning). The file name is added to the chunk text for search, so a question can also find a document by its name.

When a question is asked:
1. Hybrid search: the question is compared with every chunk by meaning (embeddings) and by keywords (BM25). Keyword search compares only the first 4 letters of every word, because Serbian words change their endings (for example "kazna", "kazne", "kaznom"). Both scores are added together and the 5 best chunks are chosen. Meaning search finds answers written with different words, and keyword search finds exact things like "Article 9", names and numbers.
2. The AI writes the answer only from these 5 chunks and returns quotes for its claims. If two documents say different things (for example an annex that changes a contract), the answer says which one applies and from when.
3. The code checks that every quote exists word by word in the chunk. Quotes that do not exist are removed.
4. A second AI call checks the answer and removes everything that the quotes do not confirm. It also gets the chunks of the quotes, so it understands quotes from tables (for example the table header).
5. If there is no answer in the documents, the app says so instead of guessing.

The frontend shows the progress (steps and a progress bar) while the backend works. All calls to the backend are in one Angular service (ApiService).

## Decisions

- A Word file does not save exact page numbers. It saves only manual page breaks, and Word calculates the other pages when it opens the document (they depend on font, margins and paper size). If LibreOffice is installed, the Word file is converted to PDF only to find the pages. The text is always read from the Word file, because text from the converted PDF can come in the wrong order (for example numbers in Cyrillic documents). Words from the Word file and from the PDF are matched, so every paragraph gets its exact page. Without LibreOffice, the app counts the page marks that Word saves, and the page is shown as approximate (~page) together with the paragraph number, which is always exact.
- Documents are kept in memory, because they are temporary and do not need to stay after the app is closed. Uploading a file with the same name replaces the old one.
- Questions in Latin script also find text in Cyrillic (and the other way around), and the answer is written in the same language and script as the question.
- Everything is prepared during upload, so the questions are fast.
- No ready-made search services are used. Search, quote check and answer check are written in the code.
- It is better to say that there is no answer than to give a wrong answer, because the goal is accuracy.
- requirements.txt has exact versions, so everyone installs the same versions that I tested.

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
- I asked "What is written in the first sermon?" and got a wrong answer from another document. The search did not connect "besedi" with "beseda" and did not look at file names, and the answer check did not check if the answer fits the question. Now the search compares the first 4 letters of words and uses file names, and an unclear question gets "no answer".
- On Render, the backend failed on every request because a newer version of a library was installed. Now requirements.txt has exact versions.
- The answer to "What was the total revenue in 2025?" was removed, because the answer check saw only the quote "Total 503,000" without the table header. Now the check also sees the chunk of the quote.
- A question in English got an answer in Serbian. Now the answer is in the language of the question.
- The paragraph of a quote pointed to the heading above the sentence. Now it is the paragraph where most words of the quote are.
- With LibreOffice, the text of a Cyrillic Word file came in the wrong order (numbers at the start of a line), because LibreOffice used another font for Cyrillic letters. Now the text is read from the Word file and the PDF is used only for the pages.
- Tables in Word files were not read at all. Now every table row is read, and a quote from a table shows the real cell values from the document.
- The quote check removed quote marks and apostrophes, and the changed text was shown to the user (for example "dont" instead of "don't"). Now the changed text is used only to find the quote, and the original text from the document is shown.
- If the second AI check did not return a valid answer, the first answer was shown anyway. Now the app says that the answer could not be verified.
- Uploading a new version of a file deleted the old version before the new one was processed, so a failed upload lost the document. Now the old version is replaced only after the new one is ready.

I also tested questions that have no answer in the documents (for example, "What is the capital of France?"), questions with numbers and article names, questions written with different words than the document, uploading the same file twice, and more documents and questions at once.

At the end I made a test set of 7 documents with traps (a contract and an annex that changes it, a Cyrillic document, an English report with a table, a price list, a scanned PDF and an empty file) and about 32 questions, including questions with a wrong assumption (for example "Why is the rent 500 euros?" when it is 450).

## Live demo

The frontend is on Vercel and the backend is on Render. The frontend calls the local backend when it runs on localhost and the Render backend when it runs on Vercel. The API key is saved only in the Render settings.

## Limitations and next steps

- Scanned PDFs are not supported, because they are images without text. Next step: OCR.
- Documents are lost when the backend is restarted. Next step: a database.
- Without LibreOffice, Word pages are approximate. Next step: an online conversion service that turns Word into PDF for everyone, without installing anything, but it costs money and the file is sent to another server.
- Not every sentence in the answer always gets its own quote, but the second AI check removes claims that are not confirmed.
- The quote check proves that the quote exists in the document. The second AI check tries to confirm that the quote supports the answer, but an AI check is never 100% reliable.
- A Word paragraph that goes over two pages gets the page where it starts.
- The answer and the check use the same AI model. Next step: a different or stronger model for the check, so it is more independent, but it is slower and costs more.
- There is no limit for the number of files or questions. For a real product I would add a maximum file size and number of questions, because of time and API cost.
- Questions about all documents at once (for example "summarize every document") can miss a document, because the AI gets only the 5 best chunks. Next step: for such questions, take the best chunks from every document.
- The live demo has no LibreOffice, so Word pages are approximate there. Uploaded documents are lost when the server restarts, and all visitors share the same documents.
- Comparing the first 4 letters is a simple solution for Serbian word endings. A real Serbian stemmer would be better.
- The frontend has one component and one service (ApiService) for the backend calls. For a bigger app I would split the upload, questions, answers and progress pop-up into separate components.
- Next step: an automatic test that runs all test questions and measures accuracy after every change.