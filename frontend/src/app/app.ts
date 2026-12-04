import { Component, inject, signal } from '@angular/core';
import { HttpClient } from '@angular/common/http';

interface Citation {
  document: string;
  page: number | null;
  page_exact: boolean;
  paragraph: number | null;
  quote: string;
}

interface Answer {
  found: boolean;
  answer: string;
  citations: Citation[];
}

interface Message {
  question: string;
  answer?: Answer;
  error?: string;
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
  protected uploading = signal(false);
  protected uploadError = signal('');
  protected messages = signal<Message[]>([]);
  protected questions = signal<string[]>(['']);
  protected pending = signal(0);

  protected upload(event: Event) {
    const input = event.target as HTMLInputElement;
    if (!input.files || input.files.length === 0) {
      return;
    }

    const formData = new FormData();
    for (const file of Array.from(input.files)) {
      formData.append('files', file);
    }

    this.uploading.set(true);
    this.uploadError.set('');

    this.http.post<{ files: string[] }>(`${API_URL}/upload`, formData).subscribe({
      next: (result) => {
        this.files.update((files) => [...files.filter((file) => !result.files.includes(file)), ...result.files]);
        this.uploading.set(false);
        input.value = '';
      },
      error: () => {
        this.uploadError.set('Upload failed. Is the backend running?');
        this.uploading.set(false);
        input.value = '';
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
    if (questions.length === 0 || this.pending() > 0) {
      return;
    }

    this.questions.set(['']);

    for (const question of questions) {
      const index = this.messages().length;
      this.messages.update((messages) => [...messages, { question }]);
      this.pending.update((count) => count + 1);

      this.http.get<Answer>(`${API_URL}/ask`, { params: { question } }).subscribe({
        next: (answer) => {
          this.messages.update((messages) => messages.map((message, i) => (i === index ? { ...message, answer } : message)));
          this.pending.update((count) => count - 1);
        },
        error: () => {
          this.messages.update((messages) =>
            messages.map((message, i) => (i === index ? { ...message, error: 'Something went wrong. Please try again.' } : message)),
          );
          this.pending.update((count) => count - 1);
        },
      });
    }
  }
}