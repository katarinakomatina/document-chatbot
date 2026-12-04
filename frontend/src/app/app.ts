import { Component, computed, inject, signal } from '@angular/core';
import { HttpClient, HttpDownloadProgressEvent, HttpEvent, HttpEventType } from '@angular/common/http';

interface Citation {
  document: string;
  page: number | null;
  page_exact: boolean;
  paragraph: number | null;
  quote: string;
}

interface Progress {
  title: string;
  steps: string[];
  step: number;
  detail: string;
  percent: number;
}

interface Answer {
  question: string;
  found: boolean;
  answer: string;
  citations: Citation[];
}

const API_URL = location.hostname === 'localhost' ? 'http://127.0.0.1:8000' : 'https://document-chatbot-7v8o.onrender.com';
const UPLOAD_STEPS = ['Reading files', 'Splitting text', 'Indexing chunks'];
const ASK_STEPS = ['Searching documents', 'Writing answer', 'Checking quotes', 'Checking answer'];

@Component({
  imports: [],
  selector: 'app-root',
  styleUrl: './app.css',
  templateUrl: './app.html',
})
export class App {
  private http = inject(HttpClient);

  protected files = signal<string[]>([]);
  protected uploadError = signal('');
  protected questions = signal<string[]>(['']);
  protected askError = signal('');
  protected answers = signal<Answer[]>([]);
  protected progress = signal<Progress | null>(null);
  protected busy = computed(() => this.progress() !== null);

  private lastLine(event: HttpEvent<string>) {
    const text = event.type === HttpEventType.Response ? (event.body ?? '') : ((event as HttpDownloadProgressEvent).partialText ?? '');
    const lines = text.split('\n').slice(0, -1);
    return lines.length > 0 ? JSON.parse(lines[lines.length - 1]) : null;
  }

  protected upload(event: Event) {
    const input = event.target as HTMLInputElement;
    if (!input.files || input.files.length === 0) {
      return;
    }

    const formData = new FormData();
    for (const file of Array.from(input.files)) {
      formData.append('files', file);
    }
    input.value = '';

    this.progress.set({ title: 'Processing documents', steps: UPLOAD_STEPS, step: 0, detail: 'Uploading files', percent: 0 });
    this.uploadError.set('');

    this.http.post(`${API_URL}/upload`, formData, { observe: 'events', reportProgress: true, responseType: 'text' }).subscribe({
      next: (httpEvent) => {
        if (httpEvent.type === HttpEventType.DownloadProgress) {
          const line = this.lastLine(httpEvent);
          if (line?.phase) {
            this.progress.set({
              title: 'Processing documents',
              steps: UPLOAD_STEPS,
              step: line.step,
              detail: line.phase,
              percent: ((line.step + 1) / UPLOAD_STEPS.length) * 100,
            });
          }
        }
        if (httpEvent.type === HttpEventType.Response) {
          const line = this.lastLine(httpEvent);
          this.files.update((files) => [...files.filter((file) => !line.files.includes(file)), ...line.files]);
          if (line.empty_files.length > 0) {
            this.uploadError.set(`No text found in ${line.empty_files.join(', ')}. Scanned documents are not supported.`);
          }
          this.progress.set(null);
        }
      },
      error: () => {
        this.uploadError.set('Upload failed. Is the backend running?');
        this.progress.set(null);
      },
    });
  }

  protected addQuestion() {
    this.questions.update((questions) => [...questions, '']);
  }

  protected removeQuestion(index: number) {
    this.questions.update((questions) => questions.filter((_, i) => i !== index));
  }

  protected updateQuestion(index: number, value: string) {
    this.questions.update((questions) => questions.map((question, i) => (i === index ? value : question)));
  }

  protected ask() {
    const questions = this.questions()
      .map((question) => question.trim())
      .filter((question) => question !== '');
    if (questions.length === 0 || this.busy()) {
      return;
    }

    this.progress.set({ title: 'Answering questions', steps: ASK_STEPS, step: 0, detail: '', percent: 0 });
    this.askError.set('');

    this.http.post(`${API_URL}/ask`, { questions }, { observe: 'events', reportProgress: true, responseType: 'text' }).subscribe({
      next: (httpEvent) => {
        if (httpEvent.type === HttpEventType.DownloadProgress) {
          const line = this.lastLine(httpEvent);
          if (line?.phase) {
            this.progress.set({
              title: 'Answering questions',
              steps: ASK_STEPS,
              step: line.step,
              detail: line.questions > 1 ? `Question ${line.question} of ${line.questions}` : '',
              percent: (((line.question - 1) * ASK_STEPS.length + line.step + 1) / (line.questions * ASK_STEPS.length)) * 100,
            });
          }
        }
        if (httpEvent.type === HttpEventType.Response) {
          const line = this.lastLine(httpEvent);
          this.answers.update((answers) => [...answers, ...line.answers]);
          this.questions.set(['']);
          this.progress.set(null);
        }
      },
      error: () => {
        this.askError.set('Something went wrong. Please try again.');
        this.progress.set(null);
      },
    });
  }
}