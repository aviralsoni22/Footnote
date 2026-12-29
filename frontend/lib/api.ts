// Every call to the server goes through this file.

import type { AskEvent } from '@/types';

const UNREACHABLE = 'FootNote cannot be reached right now. Please try again in a minute.';

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request(method: string, path: string, options: RequestInit = {}) {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, { method, ...options });
  } catch {
    throw new ApiError(0, UNREACHABLE);
  }
  if (response.ok) return response;

  // The login ran out while the page was open, so start again at the login screen.
  if (response.status === 401 && path !== '/me') window.location.reload();

  const problem = await response.json().catch(() => null);
  throw new ApiError(response.status, problem?.detail ?? UNREACHABLE);
}

function json(body: unknown): RequestInit {
  return { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
}

export const api = {
  get: async <T>(path: string): Promise<T> => (await request('GET', path)).json(),
  post: async <T = void>(path: string, body: unknown = {}): Promise<T> => {
    const response = await request('POST', path, json(body));
    return (response.status === 204 ? undefined : await response.json()) as T;
  },
  put: async (path: string, body: unknown) => {
    await request('PUT', path, json(body));
  },
  delete: async (path: string) => {
    await request('DELETE', path);
  },
  upload: async (file: File, group: string, readers: string) => {
    const headers = {
      'X-File-Name': encodeURIComponent(file.name),
      'X-Group': encodeURIComponent(group),
      'X-Readers': encodeURIComponent(readers),
    };
    const response = await request('POST', '/reports', { headers, body: file });
    return (await response.json()) as { id: number; is_new: boolean };
  },
};

// The server sends one JSON object on each line, as soon as each thing happens.
export async function* ask(question: string, reportIds: number[], severalSteps: boolean, askAgain: boolean) {
  const body = { question, report_ids: reportIds, several_steps: severalSteps, ask_again: askAgain };
  const response = await request('POST', '/ask', json(body));
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader();

  let unread = '';
  while (true) {
    const { done, value } = await reader.read();
    if (done) return;

    const lines = (unread + value).split('\n');
    unread = lines.pop()!; // the last line may still be on its way
    for (const line of lines) yield JSON.parse(line) as AskEvent;
  }
}
