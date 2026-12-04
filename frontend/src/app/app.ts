import { Component, computed, inject, signal } from '@angular/core';
import { HttpEventType } from '@angular/common/http';
import { ApiService } from './services/api.service';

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

const UPLOAD_STEPS = ['Reading files', 'Splitting text', 'Indexing chunks'];
const ASK_STEPS = ['Searching documents', 'Writing answer', 'Checking quotes', 'Checking answer'];

@Component({
  imports: [],
  selector: 'app-root',
  styleUrl: './app.css',
  templateUrl: './app.html',
})
export class App {
  private apiService = inject(ApiService);

  protected files = signal<string[]>([]);
  protected uploadError = signal('');
  protected questions = signal<string[]>(['']);
  protected askError = signal('');
  protected answers = signal<Answer[]>([]);
  protected progress = signal<Progress | null>(null);
  protected busy = computed(() => this.progress() !== null);

  protected upload(event: Event) {
    const input = event.target as HTMLInputElement;
    if (!input.files || input.files.length === 0) {
      return;
    }

    const selectedFiles = Array.from(input.files);
    input.value = '';

    this.progress.set({ title: 'Processing documents', steps: UPLOAD_STEPS, step: 0, detail: 'Uploading files', percent: 0 });
    this.uploadError.set('');

    this.apiService.upload(selectedFiles).subscribe({
      next: (httpEvent) => {
        if (httpEvent.type === HttpEventType.DownloadProgress) {
          const line = this.apiService.lastLine(httpEvent);
          if (line?.phase) {
            const stepsDone = line.step + 1;
            const totalSteps = UPLOAD_STEPS.length;
            this.progress.set({
              title: 'Processing documents',
              steps: UPLOAD_STEPS,
              step: line.step,
              detail: line.phase,
              percent: (stepsDone / totalSteps) * 100,
            });
          }
        }

        if (httpEvent.type === HttpEventType.Response) {
          const line = this.apiService.lastLine(httpEvent);
          const uploadedFiles: string[] = line.files;
          const olderFiles = this.files().filter((file) => !uploadedFiles.includes(file));
          this.files.set([...olderFiles, ...uploadedFiles]);

          if (line.empty_files.length > 0) {
            const emptyFileNames = line.empty_files.join(', ');
            this.uploadError.set(`No text found in ${emptyFileNames}. Scanned documents are not supported.`);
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
    this.questions.set([...this.questions(), '']);
  }

  protected removeQuestion(index: number) {
    const remainingQuestions = this.questions().filter((_, questionIndex) => questionIndex !== index);
    this.questions.set(remainingQuestions);
  }

  protected updateQuestion(index: number, value: string) {
    const updatedQuestions = [...this.questions()];
    updatedQuestions[index] = value;
    this.questions.set(updatedQuestions);
  }

  protected ask() {
    const questions: string[] = [];
    for (const question of this.questions()) {
      const trimmedQuestion = question.trim();
      if (trimmedQuestion !== '') {
        questions.push(trimmedQuestion);
      }
    }

    if (questions.length === 0 || this.busy()) {
      return;
    }

    this.progress.set({ title: 'Answering questions', steps: ASK_STEPS, step: 0, detail: '', percent: 0 });
    this.askError.set('');

    this.apiService.ask(questions).subscribe({
      next: (httpEvent) => {
        if (httpEvent.type === HttpEventType.DownloadProgress) {
          const line = this.apiService.lastLine(httpEvent);
          if (line?.phase) {
            const stepsDone = (line.question - 1) * ASK_STEPS.length + line.step + 1;
            const totalSteps = line.questions * ASK_STEPS.length;

            let detail = '';
            if (line.questions > 1) {
              detail = `Question ${line.question} of ${line.questions}`;
            }

            this.progress.set({
              title: 'Answering questions',
              steps: ASK_STEPS,
              step: line.step,
              detail: detail,
              percent: (stepsDone / totalSteps) * 100,
            });
          }
        }

        if (httpEvent.type === HttpEventType.Response) {
          const line = this.apiService.lastLine(httpEvent);
          this.answers.set([...this.answers(), ...line.answers]);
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