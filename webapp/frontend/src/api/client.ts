import type { AuditSession, FinalReport, FilenameClassification, SessionDetail } from '../types/audit';

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, options);
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      msg = body.detail || msg;
    } catch {
      // ignore
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const api = {
  listSessions: () => request<AuditSession[]>('/api/sessions'),
  createSession: (title: string, source_of_truth: Record<string, unknown>) =>
    request<SessionDetail>('/api/sessions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title, source_of_truth }),
    }),
  getSession: (id: string) => request<SessionDetail>(`/api/sessions/${id}`),
  loadSample: (partnerId = 'sam') =>
    request<SessionDetail>(`/api/sessions/load-sample?partner_id=${encodeURIComponent(partnerId)}`, {
      method: 'POST',
    }),
  classifyFiles: (filenames: string[], partnerId = 'sam') =>
    request<FilenameClassification[]>(`/api/classify-files?partner_id=${encodeURIComponent(partnerId)}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ filenames }),
    }),
  uploadDoc: (sessionId: string, docType: string, file: File) => {
    const fd = new FormData();
    fd.append('doc_type', docType);
    fd.append('file', file);
    return request<SessionDetail>(`/api/sessions/${sessionId}/upload`, {
      method: 'POST',
      body: fd,
    });
  },
  uploadBatch: (sessionId: string, files: { file: File; docType: string }[]) => {
    const fd = new FormData();
    for (const item of files) {
      fd.append('files', item.file);
      fd.append('doc_types', item.docType);
    }
    return request<SessionDetail>(`/api/sessions/${sessionId}/upload-batch`, {
      method: 'POST',
      body: fd,
    });
  },
  documentPreviewUrl: (sessionId: string, documentId: number) =>
    `/api/sessions/${sessionId}/documents/${documentId}/preview`,
  documentSheetsUrl: (sessionId: string, documentId: number) =>
    `/api/sessions/${sessionId}/documents/${documentId}/sheets`,
  documentOcrBoxesUrl: (sessionId: string, documentId: number, page = 1) =>
    `/api/sessions/${sessionId}/documents/${documentId}/ocr-boxes?page=${page}`,
  documentFileUrl: (sessionId: string, documentId: number) =>
    `/api/sessions/${sessionId}/documents/${documentId}/file`,
  deleteDoc: (sessionId: string, documentId: number) =>
    request<SessionDetail>(`/api/sessions/${sessionId}/documents/${documentId}`, {
      method: 'DELETE',
    }),
  deleteAllDocs: (sessionId: string) =>
    request<SessionDetail>(`/api/sessions/${sessionId}/documents`, {
      method: 'DELETE',
    }),
  runPhase: (sessionId: string, phaseNum: number, fuzzyThreshold?: number) =>
    request<SessionDetail>(`/api/sessions/${sessionId}/phases/${phaseNum}/run`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(
        fuzzyThreshold !== undefined ? { fuzzy_threshold: fuzzyThreshold } : {}
      ),
    }),
  updateCheck: (
    sessionId: string,
    phaseNum: number,
    checkId: string,
    payload: { status?: string; giá_trị_A?: string; giá_trị_B?: string; hành_động?: string }
  ) =>
    request<SessionDetail>(`/api/sessions/${sessionId}/phases/${phaseNum}/checks/${checkId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  confirmPhase: (sessionId: string, phaseNum: number) =>
    request<SessionDetail>(`/api/sessions/${sessionId}/phases/${phaseNum}/confirm`, {
      method: 'POST',
    }),
  getReport: (sessionId: string) => request<FinalReport>(`/api/sessions/${sessionId}/report`),
  exportExcelUrl: (sessionId: string) => `/api/sessions/${sessionId}/export-excel`,
};
