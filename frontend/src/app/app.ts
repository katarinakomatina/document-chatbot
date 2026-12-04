import { Component, inject, signal } from '@angular/core';
import { HttpClient, HttpDownloadProgressEvent, HttpEvent, HttpEventType } from '@angular/common/http';

interface Citation {
  document: string;
  page: number | null;
  page_exact: boolean;
  paragraph: number | null;
  quote: string;
}

interface Answer {
  question: string;
  found: boolean;
  answer: string;
  citations: Citation[];
}

const API_URL = 'http://127.0.0.1:8000';

@Component({
  imports: [],
  selector: 'app-root',
  styleUrl: './app.css',
  templateUrl: './app.html',
})
export class App {
  private http = inject(HttpClient);

  protected files = signal<string[]>([]);
  protected uploadPhase = signal('');
  protected uploadError = signal('');
  protected questions = signal<string[]>(['']);
  protected askPhase = signal('');
  protected askError = signal('');
  protected answers = signal<Answer[]>([]);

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

    this.uploadPhase.set('Uploading files');
    this.uploadError.set('');

    this.http.post(`${API_URL}/upload`, formData, { observe: 'events', reportProgress: true, responseType: 'text' }).subscribe({
      next: (httpEvent) => {
        if (httpEvent.type === HttpEventType.DownloadProgress) {
          const line = this.lastLine(httpEvent);
          if (line?.phase) {
            this.uploadPhase.set(line.phase);
          }
        }
        if (httpEvent.type === HttpEventType.Response) {
          const line = this.lastLine(httpEvent);
          this.files.update((files) => [...files.filter((file) => !line.files.includes(file)), ...line.files]);
          if (line.empty_files.length > 0) {
            this.uploadError.set(`No text found in ${line.empty_files.join(', ')}. Scanned documents are not supported.`);
          }
          this.uploadPhase.set('');
        }
      },
      error: () => {
        this.uploadError.set('Upload failed. Is the backend running?');
        this.uploadPhase.set('');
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
    if (questions.length === 0 || this.askPhase() !== '') {
      return;
    }

    this.askPhase.set('Sending questions');
    this.askError.set('');

    this.http.post(`${API_URL}/ask`, { questions }, { observe: 'events', reportProgress: true, responseType: 'text' }).subscribe({
      next: (httpEvent) => {
        if (httpEvent.type === HttpEventType.DownloadProgress) {
          const line = this.lastLine(httpEvent);
          if (line?.phase) {
            this.askPhase.set(line.phase);
          }
        }
        if (httpEvent.type === HttpEventType.Response) {
          const line = this.lastLine(httpEvent);
          this.answers.update((answers) => [...answers, ...line.answers]);
          this.questions.set(['']);
          this.askPhase.set('');
        }
      },
      error: () => {
        this.askError.set('Something went wrong. Please try again.');
        this.askPhase.set('');
      },
    });
  }
}