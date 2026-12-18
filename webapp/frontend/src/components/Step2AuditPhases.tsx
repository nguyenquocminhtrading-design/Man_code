import { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  Code2,
  Edit3,
  ExternalLink,
  Loader2,
  Lock,
  Play,
  Save,
  Table2,
  X,
} from 'lucide-react';
import { renderAsync } from 'docx-preview';
import { Document as PdfDocument, Page, pdfjs } from 'react-pdf';
import 'react-pdf/dist/Page/AnnotationLayer.css';
import 'react-pdf/dist/Page/TextLayer.css';
import { api } from '../api/client';
import type { AuditCheck, CheckStatus, SessionDetail } from '../types/audit';

pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  'pdfjs-dist/build/pdf.worker.min.mjs',
  import.meta.url
).toString();

interface Step2AuditPhasesProps {
  session: SessionDetail;
  onSessionUpdated: (s: SessionDetail) => void;
  onFinishToReport: () => void;
}

const STATUS_BADGE: Record<CheckStatus, string> = {
  PASS: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  FAIL: 'bg-red-50 text-red-700 border-red-200',
  THIẾU: 'bg-amber-50 text-amber-700 border-amber-200',
  NA: 'bg-slate-100 text-slate-600 border-slate-200',
};

function formatPreviewValue(value: unknown): string {
  if (Array.isArray(value)) {
    return value.map((item) => (typeof item === 'object' && item !== null ? JSON.stringify(item) : String(item))).join(', ');
  }
  if (typeof value === 'object' && value !== null) return JSON.stringify(value);
  return String(value);
}

interface WorkbookSheetPreview {
  name: string;
  rows: unknown[][];
}

interface WorkbookPreview {
  sheets: WorkbookSheetPreview[];
  truncated: boolean;
  row_limit: number;
  column_limit: number;
}

function columnName(index: number): string {
  let value = index + 1;
  let result = '';
  while (value > 0) {
    const remainder = (value - 1) % 26;
    result = String.fromCharCode(65 + remainder) + result;
    value = Math.floor((value - 1) / 26);
  }
  return result;
}

function SpreadsheetPreview({ workbook }: { workbook: WorkbookPreview }) {
  const [selectedSheet, setSelectedSheet] = useState(workbook.sheets[0]?.name ?? '');
  const sheet = workbook.sheets.find((item) => item.name === selectedSheet) ?? workbook.sheets[0];
  if (!sheet) return <p className="p-3 text-xs text-amber-800">Không có worksheet để xem.</p>;

  return (
    <div className="space-y-2">
      {workbook.sheets.length > 1 && (
        <label className="flex items-center gap-2 text-[10px] font-semibold text-slate-600">
          Sheet
          <select
            value={sheet.name}
            onChange={(event) => setSelectedSheet(event.target.value)}
            className="rounded border border-slate-300 px-2 py-1"
          >
            {workbook.sheets.map((item) => <option key={item.name} value={item.name}>{item.name}</option>)}
          </select>
        </label>
      )}
      <div className="max-h-[28rem] overflow-auto rounded border border-slate-300">
        <table className="min-w-full border-collapse text-[10px]">
          <thead className="sticky top-0 z-10 bg-slate-100">
            <tr>
              <th className="sticky left-0 border border-slate-300 bg-slate-100 px-2 py-1 text-slate-500">#</th>
              {(sheet.rows[0] ?? []).map((_, index) => (
                <th key={index} className="min-w-20 border border-slate-300 px-2 py-1 text-slate-500">
                  {columnName(index)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sheet.rows.map((row, rowIndex) => (
              <tr key={rowIndex} className="odd:bg-white even:bg-slate-50">
                <th className="sticky left-0 border border-slate-200 bg-slate-100 px-2 py-1 font-normal text-slate-500">
                  {rowIndex + 1}
                </th>
                {(sheet.rows[0] ?? []).map((_, columnIndex) => (
                  <td key={columnIndex} className="max-w-64 border border-slate-200 px-2 py-1 align-top">
                    {formatPreviewValue(row[columnIndex] ?? '')}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {workbook.truncated && (
        <p className="text-[10px] text-amber-800">
          Bảng lớn; preview đang giới hạn {workbook.row_limit} hàng và {workbook.column_limit} cột. File gốc không bị thay đổi.
        </p>
      )}
      <p className="text-[10px] text-slate-500">Hiển thị nội dung ô để đối chiếu; định dạng trang tính có thể khác Excel.</p>
    </div>
  );
}

function DocxPreview({ url }: { url: string }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const controller = new AbortController();
    setError('');
    container.replaceChildren();

    fetch(url, { signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error(`Không tải được DOCX (HTTP ${response.status}).`);
        return response.blob();
      })
      .then((blob) => renderAsync(blob, container, undefined, { breakPages: true }))
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          setError(reason instanceof Error ? reason.message : 'Không thể dựng preview DOCX.');
        }
      });

    return () => {
      controller.abort();
      container.replaceChildren();
    };
  }, [url]);

  return error ? (
    <p className="p-3 text-xs text-amber-800">{error}</p>
  ) : (
    <div ref={containerRef} className="docx-preview max-h-[28rem] overflow-auto rounded bg-slate-100 p-2" />
  );
}

interface OriginalDocumentPreviewProps {
  sessionId: string;
  document: SessionDetail['documents'][number];
}

function OriginalDocumentPreview({ sessionId, document }: OriginalDocumentPreviewProps) {
  const [previewUrl, setPreviewUrl] = useState('');
  const [previewError, setPreviewError] = useState('');
  const [previewLoading, setPreviewLoading] = useState(true);
  const [workbook, setWorkbook] = useState<WorkbookPreview | null>(null);
  const [pageNumber, setPageNumber] = useState(1);
  const [pageCount, setPageCount] = useState(0);
  const extension = document.filename.split('.').pop()?.toLowerCase() ?? '';

  useEffect(() => {
    const controller = new AbortController();
    let objectUrl = '';
    setPreviewUrl('');
    setWorkbook(null);
    setPreviewError('');
    setPreviewLoading(true);
    setPageNumber(1);
    setPageCount(0);

    const spreadsheet = extension === 'xls' || extension === 'xlsx';
    const url = spreadsheet
      ? api.documentSheetsUrl(sessionId, document.id)
      : extension === 'docx'
        ? api.documentFileUrl(sessionId, document.id)
        : api.documentPreviewUrl(sessionId, document.id);

    fetch(url, { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) {
          let message = `Không tải được preview (HTTP ${response.status}).`;
          try {
            const body = await response.json();
            if (typeof body.detail === 'string') message = body.detail;
          } catch {
            // Keep the HTTP status when the server response is not JSON.
          }
          throw new Error(message);
        }
        return spreadsheet ? response.json() as Promise<WorkbookPreview> : response.blob();
      })
      .then((result) => {
        if (spreadsheet) {
          setWorkbook(result as WorkbookPreview);
        } else {
          objectUrl = URL.createObjectURL(result as Blob);
          setPreviewUrl(objectUrl);
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setPreviewError(error instanceof Error ? error.message : 'Lỗi tải preview.');
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setPreviewLoading(false);
      });

    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [document.id, extension, sessionId]);

  if (previewLoading) {
    return (
      <div className="flex h-64 items-center justify-center gap-2 rounded border border-slate-200 text-xs text-slate-500">
        <Loader2 className="h-4 w-4 animate-spin" /> Đang mở file…
      </div>
    );
  }
  if (previewError) return <div className="rounded border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800">{previewError}</div>;
  if (workbook) return <SpreadsheetPreview workbook={workbook} />;
  if (!previewUrl) return null;
  if (extension === 'docx') return <DocxPreview url={previewUrl} />;
  if (extension === 'pdf') {
    return (
      <div className="max-h-[28rem] overflow-auto rounded border border-slate-200 bg-slate-100 p-2">
        <div className="mb-2 flex items-center justify-center gap-2">
          <button
            type="button"
            disabled={pageNumber <= 1}
            onClick={() => setPageNumber((current) => current - 1)}
            className="rounded border border-slate-300 bg-white px-2 py-1 text-[10px] disabled:opacity-40"
          >
            Trang trước
          </button>
          <span className="text-[10px] text-slate-600">{pageNumber} / {pageCount || '…'}</span>
          <button
            type="button"
            disabled={pageNumber >= pageCount}
            onClick={() => setPageNumber((current) => current + 1)}
            className="rounded border border-slate-300 bg-white px-2 py-1 text-[10px] disabled:opacity-40"
          >
            Trang sau
          </button>
        </div>
        <PdfDocument
          file={previewUrl}
          onLoadSuccess={({ numPages }) => setPageCount(numPages)}
          onLoadError={(error) => setPreviewError(`Không đọc được PDF: ${error.message}`)}
          loading={<div className="p-6 text-center text-xs text-slate-500">Đang giải mã PDF…</div>}
        >
          <Page pageNumber={pageNumber} width={480} />
        </PdfDocument>
      </div>
    );
  }
  if (extension === 'tif' || extension === 'tiff' || extension === 'png' || extension === 'jpg' || extension === 'jpeg') {
    return <img src={previewUrl} alt={`Preview ${document.filename}`} className="max-h-[28rem] w-full rounded border border-slate-200 object-contain" />;
  }
  return <p className="p-3 text-xs text-amber-800">Định dạng này chưa có bộ dựng preview trong app.</p>;
}

interface SourcePreviewPaneProps {
  sessionId: string;
  title: string;
  documents: SessionDetail['documents'];
  initialFilename?: string;
}

function SourcePreviewPane({ sessionId, title, documents, initialFilename }: SourcePreviewPaneProps) {
  const [selectedFilename, setSelectedFilename] = useState(initialFilename ?? '');
  const document = documents.find((item) => item.filename === selectedFilename) ?? documents[0];
  const extractedRows = document
    ? Object.entries(document.extracted).filter(
        ([key, value]) =>
          key !== 'parse_warnings' &&
          value !== '' &&
          value !== null &&
          value !== undefined &&
          (!Array.isArray(value) || value.length > 0)
      )
    : [];
  const warnings = Array.isArray(document?.extracted.parse_warnings)
    ? document.extracted.parse_warnings.filter((warning): warning is string => typeof warning === 'string')
    : [];

  return (
    <section className="min-w-0 rounded-lg border border-dof-border bg-white">
      <div className="flex items-center justify-between gap-2 border-b border-dof-border p-3">
        <div className="min-w-0">
          <h4 className="text-xs font-bold text-dof-navy">{title}</h4>
          <p className="truncate text-[10px] text-slate-500">
            {document?.filename ?? 'Chưa có file nguồn'}
          </p>
        </div>
        {document && (
          <div className="flex shrink-0 items-center gap-2">
            {documents.length > 1 && (
              <select
                aria-label={`Chọn file ${title}`}
                value={document.filename}
                onChange={(event) => setSelectedFilename(event.target.value)}
                className="max-w-40 rounded border border-dof-border px-2 py-1 text-[10px]"
              >
                {documents.map((item) => (
                  <option key={item.id} value={item.filename}>{item.filename}</option>
                ))}
              </select>
            )}
            <a
              href={api.documentFileUrl(sessionId, document.id)}
              className="inline-flex items-center gap-1 text-[10px] font-semibold text-dof-crimson hover:underline"
              title="Tải file gốc"
            >
              File gốc <ExternalLink className="h-3 w-3" />
            </a>
          </div>
        )}
      </div>

      {document ? (
        <div className="space-y-3 p-3">
          <div>
            <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-slate-500">Dữ liệu đã parse</div>
            {extractedRows.length ? (
              <div className="max-h-44 overflow-auto rounded border border-slate-200">
                <table className="w-full text-[10px]">
                  <tbody className="divide-y divide-slate-100">
                    {extractedRows.map(([key, value]) => (
                      <tr key={key}>
                        <th className="w-2/5 bg-slate-50 px-2 py-1 text-left font-medium text-slate-600">
                          {key.replace(/_/g, ' ')}
                        </th>
                        <td className="break-words px-2 py-1 text-slate-800">{formatPreviewValue(value)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="rounded border border-amber-200 bg-amber-50 p-2 text-[10px] text-amber-800">
                Chưa có trường dữ liệu trích xuất được.
              </p>
            )}
            {warnings.length > 0 && (
              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[10px] text-amber-800">
                {warnings.map((warning, index) => <li key={`${index}-${warning}`}>{warning}</li>)}
              </ul>
            )}
          </div>

          <div>
            <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-slate-500">Preview file gốc</div>
            <OriginalDocumentPreview key={document.id} sessionId={sessionId} document={document} />
          </div>
        </div>
      ) : (
        <div className="p-4 text-xs text-slate-500">Phase này chưa có chứng từ gắn trực tiếp với nguồn này.</div>
      )}
    </section>
  );
}

export function Step2AuditPhases({ session, onSessionUpdated, onFinishToReport }: Step2AuditPhasesProps) {
  const [selectedPhase, setSelectedPhase] = useState<number>(session.session.current_phase ?? 0);
  const [viewMode, setViewMode] = useState<'table' | 'json'>('table');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [editingCheck, setEditingCheck] = useState<AuditCheck | null>(null);
  const [editValA, setEditValA] = useState('');
  const [editValB, setEditValB] = useState('');
  const [editStatus, setEditStatus] = useState<CheckStatus>('PASS');
  const [editAction, setEditAction] = useState('');

  const phaseObj = session.phases.find((p) => p.phase_num === selectedPhase);
  const phaseDef = session.phase_definitions.find((d) => d.num === selectedPhase);
  const prevConfirmed =
    selectedPhase === 0 || Boolean(session.phases.find((p) => p.phase_num === selectedPhase - 1)?.confirmed);

  const handleRunPhase = async () => {
    setLoading(true);
    setError('');
    try {
      const updated = await api.runPhase(session.session.id, selectedPhase);
      onSessionUpdated(updated);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Lỗi chạy phase');
    } finally {
      setLoading(false);
    }
  };

  const handleConfirmPhase = async () => {
    setLoading(true);
    setError('');
    try {
      const updated = await api.confirmPhase(session.session.id, selectedPhase);
      onSessionUpdated(updated);
      if (selectedPhase < 8) {
        setSelectedPhase(selectedPhase + 1);
      } else {
        onFinishToReport();
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Lỗi xác nhận phase');
    } finally {
      setLoading(false);
    }
  };

  const openEdit = (chk: AuditCheck) => {
    setEditingCheck(chk);
    setEditValA(chk.giá_trị_A);
    setEditValB(chk.giá_trị_B);
    setEditStatus(chk.status);
    setEditAction(chk.hành_động);
  };

  const saveEdit = async () => {
    if (!editingCheck) return;
    setLoading(true);
    try {
      const updated = await api.updateCheck(session.session.id, selectedPhase, editingCheck.id, {
        status: editStatus,
        giá_trị_A: editValA,
        giá_trị_B: editValB,
        hành_động: editAction,
      });
      onSessionUpdated(updated);
      setEditingCheck(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Lỗi cập nhật check');
    } finally {
      setLoading(false);
    }
  };

  const checks = phaseObj?.checks ?? [];
  const hasRun = checks.length > 0;
  const relevantDocuments = session.documents.filter((doc) =>
    checks.some((check) =>
      [check.source_file_1, check.source_file_2]
        .filter((name): name is string => Boolean(name))
        .some((name) => name.split('; ').includes(doc.filename))
    )
  );
  const sourceDocuments = (field: 'source_file_1' | 'source_file_2') => {
    const sourceNames = new Set(
      checks.flatMap((check) =>
        (check[field] ?? '')
          .split(';')
          .map((name) => name.trim())
          .filter(Boolean)
      )
    );
    const matched = session.documents.filter((doc) => sourceNames.has(doc.filename));
    return matched.length ? matched : relevantDocuments.length ? relevantDocuments : session.documents;
  };
  const sourceDocumentsA = sourceDocuments('source_file_1');
  const sourceDocumentsB = sourceDocuments('source_file_2');

  return (
    <div className="max-w-6xl mx-auto p-6 space-y-5">
      {/* Phase 0-8 Stepper Bar */}
      <div className="bg-white rounded-xl border border-dof-border p-4 shadow-sm">
        <div className="flex items-center justify-between mb-3">
          <div>
            <h2 className="text-sm font-bold text-dof-navy">Tiến trình Audit Theo Phase (Mỗi lượt 1 Phase)</h2>
            <p className="text-xs text-slate-500">
              PO: <strong>{session.session.po_number || 'N/A'}</strong> • Contract:{' '}
              <strong>{session.session.contract_no || 'N/A'}</strong>
            </p>
          </div>
          {session.phases.every((p) => p.confirmed) && (
            <button
              type="button"
              onClick={onFinishToReport}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-semibold hover:bg-emerald-700"
            >
              Xem Báo cáo Tổng hợp
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          )}
        </div>

        <div className="grid grid-cols-3 sm:grid-cols-5 md:grid-cols-9 gap-2">
          {session.phase_definitions.map((pd) => {
            const pState = session.phases.find((p) => p.phase_num === pd.num);
            const isSelected = selectedPhase === pd.num;
            const isConfirmed = Boolean(pState?.confirmed);
            const isUnlocked =
              pd.num === 0 || Boolean(session.phases.find((p) => p.phase_num === pd.num - 1)?.confirmed);
            return (
              <button
                key={pd.num}
                type="button"
                onClick={() => setSelectedPhase(pd.num)}
                className={`p-2 rounded-lg border text-left transition-all ${
                  isSelected
                    ? 'border-dof-crimson bg-red-50/70 ring-1 ring-dof-crimson'
                    : isConfirmed
                      ? 'border-emerald-200 bg-emerald-50/50 hover:bg-emerald-50'
                      : isUnlocked
                        ? 'border-dof-border bg-white hover:bg-slate-50'
                        : 'border-slate-200 bg-slate-50 opacity-60'
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-bold text-dof-navy">P{pd.num}</span>
                  {isConfirmed ? (
                    <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                  ) : !isUnlocked ? (
                    <Lock className="w-3 h-3 text-slate-400" />
                  ) : null}
                </div>
                <div className="text-[10px] text-slate-600 truncate mt-0.5">
                  {pd.name.replace(/^Phase \d+:\s*/, '')}
                </div>
              </button>
            );
          })}
        </div>
      </div>

      {/* Active Phase Detail Card */}
      <div className="bg-white rounded-xl border border-dof-border p-5 shadow-sm space-y-4">
        <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-3 pb-4 border-b border-dof-border">
          <div>
            <div className="flex items-center gap-2">
              <h3 className="text-base font-bold text-dof-navy">{phaseDef?.name}</h3>
              {phaseObj?.confirmed ? (
                <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
                  Đã xác nhận
                </span>
              ) : null}
            </div>
            <p className="text-xs text-slate-500 mt-0.5">{phaseDef?.desc}</p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex rounded-lg border border-dof-border p-0.5 bg-slate-50">
              <button
                type="button"
                onClick={() => setViewMode('table')}
                className={`inline-flex items-center gap-1 px-2.5 py-1 rounded text-xs font-semibold ${
                  viewMode === 'table' ? 'bg-white text-dof-navy shadow-sm' : 'text-slate-600'
                }`}
              >
                <Table2 className="w-3.5 h-3.5" />
                Bảng
              </button>
              <button
                type="button"
                onClick={() => setViewMode('json')}
                className={`inline-flex items-center gap-1 px-2.5 py-1 rounded text-xs font-semibold ${
                  viewMode === 'json' ? 'bg-white text-dof-navy shadow-sm' : 'text-slate-600'
                }`}
              >
                <Code2 className="w-3.5 h-3.5" />
                JSON
              </button>
            </div>

            <button
              type="button"
              onClick={handleRunPhase}
              disabled={loading || !prevConfirmed}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-dof-navy text-white text-xs font-semibold hover:bg-dof-navy-dark disabled:opacity-45"
            >
              {loading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}
              {hasRun ? `Chạy lại Phase ${selectedPhase}` : `Chạy Phase ${selectedPhase}`}
            </button>

            {hasRun && (
              <button
                type="button"
                onClick={handleConfirmPhase}
                disabled={loading}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-dof-crimson text-white text-xs font-semibold hover:bg-dof-crimson-dark disabled:opacity-50"
              >
                <CheckCircle2 className="w-3.5 h-3.5" />
                {selectedPhase < 8 ? `Xác nhận & Sang Phase ${selectedPhase + 1}` : 'Chốt Phase 8 & Xem Báo cáo'}
              </button>
            )}
          </div>
        </div>

        {!prevConfirmed && (
          <div className="p-3 rounded-lg bg-amber-50 border border-amber-200 text-amber-800 text-xs flex items-center gap-2">
            <Lock className="w-4 h-4 shrink-0" />
            <span>
              Theo quy trình từng bước, vui lòng chạy và bấm <strong>Xác nhận</strong> ở Phase {selectedPhase - 1} trước khi chạy Phase {selectedPhase}.
            </span>
          </div>
        )}

        {error && (
          <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-red-700 text-xs flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {phaseObj?.summary_text && (
          <div className="p-3 rounded-lg bg-slate-50 border border-dof-border text-xs text-slate-700">
            <strong>Tóm tắt Phase {selectedPhase}:</strong> {phaseObj.summary_text}
          </div>
        )}

        {hasRun && (
          <div className="space-y-3">
            <div>
              <h4 className="text-sm font-bold text-dof-navy">Preview đối chứng hai nguồn • Phase {selectedPhase}</h4>
              <p className="mt-0.5 text-[11px] text-slate-500">
                Hàng PASS được tô đậm theo quy tắc kiểm tra của phase; FAIL và THIẾU vẫn được đánh dấu riêng để dễ rà soát.
              </p>
            </div>
            <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
              <SourcePreviewPane
                key={`${selectedPhase}-source-a`}
                sessionId={session.session.id}
                title="Nguồn A • Chứng từ gốc"
                documents={sourceDocumentsA}
                initialFilename={checks[0]?.source_file_1?.split(';')[0]?.trim()}
              />
              <SourcePreviewPane
                key={`${selectedPhase}-source-b`}
                sessionId={session.session.id}
                title="Nguồn B • Chứng từ đối chiếu"
                documents={sourceDocumentsB}
                initialFilename={checks[0]?.source_file_2?.split(';')[0]?.trim()}
              />
            </div>
            <div className="overflow-x-auto rounded-lg border border-dof-border bg-white">
              <table className="w-full border-collapse text-xs">
                <thead>
                  <tr className="border-b border-dof-border bg-slate-50 text-left text-slate-600">
                    <th className="px-3 py-2 font-semibold">Check / trường đối chiếu</th>
                    <th className="px-3 py-2 font-semibold">Nguồn A</th>
                    <th className="px-3 py-2 font-semibold">Nguồn B</th>
                    <th className="px-3 py-2 font-semibold">Kết quả</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-dof-border">
                  {checks.map((check) => {
                    const matched = check.status === 'PASS';
                    const rowTone =
                      check.status === 'PASS'
                        ? 'bg-emerald-50/70 font-bold text-emerald-900'
                        : check.status === 'FAIL'
                          ? 'bg-red-50/60 text-red-900'
                          : check.status === 'THIẾU'
                            ? 'bg-amber-50/70 text-amber-900'
                            : 'text-slate-700';
                    return (
                      <tr key={`preview-${check.id}`} className={rowTone}>
                        <th className="px-3 py-2 text-left">
                          <span>{check.id}</span>
                          <span className="ml-2 font-normal">{check.bằng_chứng}</span>
                        </th>
                        <td className="max-w-xs break-words px-3 py-2">
                          <div className="text-[10px]">{check.source_file_1 ?? 'Nguồn dữ liệu gốc'}</div>
                          <div className={matched ? 'font-bold' : ''}>{check.giá_trị_A}</div>
                        </td>
                        <td className="max-w-xs break-words px-3 py-2">
                          <div className="text-[10px]">{check.source_file_2 ?? 'Nguồn dữ liệu đối chiếu'}</div>
                          <div className={matched ? 'font-bold' : ''}>{check.giá_trị_B}</div>
                        </td>
                        <td className="whitespace-nowrap px-3 py-2">{check.status} • {check.độ_giống}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {!hasRun ? (
          <div className="py-10 text-center text-sm text-slate-500">
            Bấm <strong>Chạy Phase {selectedPhase}</strong> để hệ thống trích xuất và đối chiếu các mục kiểm tra.
          </div>
        ) : viewMode === 'json' ? (
          <pre className="p-4 rounded-lg bg-slate-900 text-slate-100 text-xs overflow-x-auto leading-relaxed">
            {checks
              .map((c) =>
                JSON.stringify({
                  id: c.id,
                  status: c.status,
                  source_file_1: c.source_file_1,
                  source_value_1: c.giá_trị_A,
                  source_file_2: c.source_file_2,
                  source_value_2: c.giá_trị_B,
                  độ_giống: c.độ_giống,
                  bằng_chứng: c.bằng_chứng,
                  hành_động: c.hành_động,
                })
              )
              .join('\n')}
          </pre>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs border-collapse">
              <thead>
                <tr className="bg-slate-50 border-b border-dof-border text-left text-slate-600">
                  <th className="py-2.5 px-3 font-semibold">ID</th>
                  <th className="py-2.5 px-3 font-semibold">Trạng thái</th>
                  <th className="py-2.5 px-3 font-semibold">Chứng từ gốc / dữ liệu</th>
                  <th className="py-2.5 px-3 font-semibold">Chứng từ đối chiếu / dữ liệu</th>
                  <th className="py-2.5 px-3 font-semibold">Độ giống</th>
                  <th className="py-2.5 px-3 font-semibold">Bằng chứng</th>
                  <th className="py-2.5 px-3 font-semibold">Hành động / Khắc phục</th>
                  <th className="py-2.5 px-3 font-semibold text-right">Sửa</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-dof-border">
                {checks.map((c) => (
                  <tr key={c.id} className="hover:bg-slate-50/70 align-top">
                    <td className="py-2.5 px-3 font-bold text-dof-navy whitespace-nowrap">{c.id}</td>
                    <td className="py-2.5 px-3 whitespace-nowrap">
                      <span className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border ${STATUS_BADGE[c.status]}`}>
                        {c.status}
                      </span>
                    </td>
                    <td className="py-2.5 px-3 max-w-[240px] break-words">
                      <div className="text-[10px] font-semibold text-dof-navy">{c.source_file_1 ?? 'Nguồn dữ liệu gốc'}</div>
                      <div className="mt-1 text-slate-700">{c.giá_trị_A}</div>
                    </td>
                    <td className="py-2.5 px-3 max-w-[240px] break-words">
                      <div className="text-[10px] font-semibold text-dof-navy">{c.source_file_2 ?? 'Nguồn dữ liệu đối chiếu'}</div>
                      <div className="mt-1 text-slate-700">{c.giá_trị_B}</div>
                    </td>
                    <td className="py-2.5 px-3 font-semibold whitespace-nowrap">{c.độ_giống}</td>
                    <td className="py-2.5 px-3 max-w-[180px] text-slate-600">{c.bằng_chứng}</td>
                    <td className="py-2.5 px-3 max-w-[260px] text-slate-700">
                      <div>{c.hành_động}</div>
                      {c.status === 'FAIL' && (
                        <div className="mt-1 text-[11px] text-red-700 bg-red-50/70 p-1.5 rounded border border-red-100">
                          <div><strong>Nguyên nhân:</strong> {c.nguyên_nhân}</div>
                          <div><strong>Cách sửa:</strong> {c.cách_sửa}</div>
                          <div><strong>Nguồn gốc:</strong> {c.nguồn_gốc}</div>
                        </div>
                      )}
                    </td>
                    <td className="py-2.5 px-3 text-right">
                      <button
                        type="button"
                        onClick={() => openEdit(c)}
                        className="p-1.5 rounded hover:bg-slate-200/70 text-slate-600"
                        title="Cập nhật thủ công"
                      >
                        <Edit3 className="w-3.5 h-3.5" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Inline Edit Modal */}
      {editingCheck && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-xl border border-dof-border max-w-lg w-full p-5 shadow-xl space-y-4">
            <div className="flex items-center justify-between border-b border-dof-border pb-3">
              <h4 className="text-sm font-bold text-dof-navy">Cập nhật Check {editingCheck.id}</h4>
              <button type="button" onClick={() => setEditingCheck(null)} className="text-slate-400 hover:text-slate-600">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="space-y-3 text-xs">
              <div>
                <label className="block font-semibold text-slate-600 mb-1">Trạng thái</label>
                <select
                  value={editStatus}
                  onChange={(e) => setEditStatus(e.target.value as CheckStatus)}
                  className="w-full px-3 py-2 rounded-lg border border-dof-border"
                >
                  <option value="PASS">PASS</option>
                  <option value="FAIL">FAIL</option>
                  <option value="THIẾU">THIẾU</option>
                  <option value="NA">NA</option>
                </select>
              </div>
              <div>
                <label className="block font-semibold text-slate-600 mb-1">
                  Dữ liệu • {editingCheck.source_file_1 ?? 'Chứng từ gốc'}
                </label>
                <input
                  type="text"
                  value={editValA}
                  onChange={(e) => setEditValA(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg border border-dof-border"
                />
              </div>
              <div>
                <label className="block font-semibold text-slate-600 mb-1">
                  Dữ liệu • {editingCheck.source_file_2 ?? 'Chứng từ đối chiếu'}
                </label>
                <input
                  type="text"
                  value={editValB}
                  onChange={(e) => setEditValB(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg border border-dof-border"
                />
              </div>
              <div>
                <label className="block font-semibold text-slate-600 mb-1">Hành động / Ghi chú</label>
                <textarea
                  rows={2}
                  value={editAction}
                  onChange={(e) => setEditAction(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg border border-dof-border"
                />
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setEditingCheck(null)}
                className="px-3.5 py-2 rounded-lg border border-dof-border text-xs font-semibold text-slate-600"
              >
                Hủy
              </button>
              <button
                type="button"
                onClick={saveEdit}
                disabled={loading}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-dof-crimson text-white text-xs font-semibold"
              >
                <Save className="w-3.5 h-3.5" />
                Lưu thay đổi
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
