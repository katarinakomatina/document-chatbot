import { inject, Injectable } from '@angular/core';
import { HttpClient, HttpDownloadProgressEvent, HttpEvent, HttpEventType } from '@angular/common/http';

const LOCAL_API_URL = 'http://127.0.0.1:8000';
const ONLINE_API_URL = 'https://document-chatbot-7v8o.onrender.com';
const API_URL = location.hostname === 'localhost' ? LOCAL_API_URL : ONLINE_API_URL;

@Injectable({ providedIn: 'root' })
export class ApiService {
  private http = inject(HttpClient);

  upload(files: File[]) {
    const formData = new FormData();
    for (const file of files) {
      formData.append('files', file);
    }
    return this.http.post(`${API_URL}/upload`, formData, { observe: 'events', reportProgress: true, responseType: 'text' });
  }

  ask(questions: string[]) {
    return this.http.post(`${API_URL}/ask`, { questions }, { observe: 'events', reportProgress: true, responseType: 'text' });
  }

  lastLine(event: HttpEvent<string>) {
    let text = '';
    if (event.type === HttpEventType.Response) {
      text = event.body ?? '';
    } else {
      text = (event as HttpDownloadProgressEvent).partialText ?? '';
    }

    const completeLines = text.split('\n').slice(0, -1);
    if (completeLines.length === 0) {
      return null;
    }
    const lastCompleteLine = completeLines[completeLines.length - 1];
    return JSON.parse(lastCompleteLine);
  }
}