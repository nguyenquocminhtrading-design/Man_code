import { useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  FileText,
  FolderOpen,
  Loader2,
  Shield,
  Sparkles,
  Trash2,
  UploadCloud,
  X,
} from 'lucide-react';
import { api } from '../api/client';
import { getPartnerConfig, type PartnerId } from '../config/partners';
import type { AuditDocument, SessionDetail } from '../types/audit';

interface BatchUploadItem {
  file: File;
  docType: string;
  suggestedDocType: string | null;
}

interface Step1ImportProps {
  selectedPartner: PartnerId;
  session: SessionDetail | null;
  onSessionLoaded: (session: SessionDetail) => void;
  onProceedToAudit: () => void;
}

const DEFAULT_DOC_SLOTS = [
  { key: 'contract_word', label: 'Contract (Word/PDF)', hint: 'Hợp đồng ngoại thương' },
  { key: 'po_customer', label: 'PO khách hàng', hint: 'Purchase Note / PO gốc (Source of Truth)' },
  { key: 'excel_inv_pl', label: 'Excel Invoice-Packing List', hint: 'Workbook Pack-Inv 1, BK-HD, CHECK LIST' },
  { key: 'commercial_invoice', label: 'Commercial Invoice', hint: 'Hóa đơn thương mại' },
  { key: 'phyto', label: 'Phyto (Phytosanitary)', hint: 'Giấy kiểm dịch thực vật (Mục 8)' },
  { key: 'co', label: 'CO (Certificate of Origin)', hint: 'C/O Form RCEP / E / B (Mục 4.0)' },
  { key: 'bol', label: 'BOL (Bill of Lading)', hint: 'Vận đơn đường biển' },
  { key: 'doc_report', label: 'File doc report (NSX / BBD) — 1 trong 2 file', hint: 'Report50001v10.docx (tùy chọn nếu đã có Shelf life)' },
  { key: 'co_lot_list', label: 'CO list theo lot / BBD / Shelf life — 1 trong 2 file', hint: 'BBD.xlsx / Shelf life.xlsx (tùy chọn nếu đã có Report)' },
];

const PARSE_STATUS_LABEL: Record<string, string> = {
  OK: 'Đọc OK',
  PARSE_PARTIAL: 'Đọc một phần',
  PARSE_FALLBACK: 'Scan / không có text',
  PARSE_ERROR: 'Lỗi đọc file',
};

const FIELD_LABELS: Record<string, string> = {
  contract_no: 'Số hợp đồng',
  po_no: 'Số PO',
  invoice_no: 'Số invoice',
  invoice_date: 'Ngày invoice',
  contract_date: 'Ngày hợp đồng',
  po_date: 'Ngày PO',
  seller_name: 'Người bán',
  buyer_name: 'Người mua',
  commodity_name: 'Tên hàng',
  quantity_cases: 'Số thùng',
  unit_price: 'Đơn giá',
  total_amount: 'Tổng tiền',
  net_weight_kg: 'Net weight (kg)',
  gross_weight_kg: 'Gross weight (kg)',
  port_of_loading: 'Cảng xếp',
  port_of_discharge: 'Cảng dỡ',
  destination: 'Điểm đến',
  vessel_name: 'Tên tàu',
  departure_date: 'Ngày khởi hành',
  container_no: 'Container',
  seal_no: 'Seal',
  container_seal_pairs: 'Container / Seal',
  container_rows: 'Chi tiết container',
  lot_numbers: 'Lot',
  lot_rows: 'Chi tiết lot',
  manufacture_date: 'Ngày sản xuất',
  best_before_date: 'Hạn sử dụng',
  phyto_item_name: 'Tên hàng trên Phyto',
};

function formatExtractedValue(key: string, value: unknown): string {
  if (key === 'container_rows' && Array.isArray(value)) {
    return value
      .map((item) => {
        if (typeof item !== 'object' || item === null) return String(item);
        const row = item as {
          container_no?: string;
          seal_no?: string;
          quantity_cases?: number | null;
          net_weight_kg?: number | null;
          gross_weight_kg?: number | null;
        };
        const identity = [row.container_no, row.seal_no].filter(Boolean).join(' / ');
        const metrics = [
          row.quantity_cases != null ? `${row.quantity_cases} thùng` : '',
          row.net_weight_kg != null ? `N.W. ${row.net_weight_kg} kg` : '',
          row.gross_weight_kg != null ? `G.W. ${row.gross_weight_kg} kg` : '',
        ]
          .filter(Boolean)
          .join(', ');
        return [identity, metrics].filter(Boolean).join(': ');
      })
      .join('; ');
  }
  if (key === 'container_seal_pairs' && Array.isArray(value)) {
    return value
      .map((item) => {
        if (typeof item !== 'object' || item === null) return String(item);
        const pair = item as { container_no?: string; seal_no?: string };
        return [pair.container_no, pair.seal_no].filter(Boolean).join(' / ');
      })
      .join('; ');
  }
  if (key === 'lot_rows' && Array.isArray(value)) {
    return value
      .map((item) => {
        if (typeof item !== 'object' || item === null) return String(item);
        const row = item as {
          lot?: string;
          quantity_cases?: number | null;
          manufacture_date?: string;
          best_before_date?: string;
        };
        return [
          row.lot,
          row.quantity_cases != null ? `${row.quantity_cases} thùng` : '',
          [row.manufacture_date, row.best_before_date].filter(Boolean).join(' → '),
        ]
          .filter(Boolean)
          .join(': ');
      })
      .join('; ');
  }
  if (key === 'bol_table_rows' && Array.isArray(value)) {
    return value
      .map((item) => {
        if (typeof item !== 'object' || item === null) return String(item);
        const row = item as {
          mark_number?: string;
          number_of_packages?: number | null;
          gross_weight?: number | null;
        };
        return [
          row.mark_number,
          row.number_of_packages != null ? `${row.number_of_packages} kiện` : '',
          row.gross_weight != null ? `${row.gross_weight} kg` : '',
        ]
          .filter(Boolean)
          .join(' / ');
      })
      .join('; ');
  }
  return Array.isArray(value) ? value.join(', ') : String(value);
}

export function Step1Import({ selectedPartner, session, onSessionLoaded, onProceedToAudit }: Step1ImportProps) {
  const partner = getPartnerConfig(session?.partner_id || selectedPartner);
  const docSlots = partner.docSlots;
  const [title, setTitle] = useState(partner.defaultSessionTitle);
  const [poSource, setPoSource] = useState('po_customer');
  const [contractSource, setContractSource] = useState('contract_word');
  const [loading, setLoading] = useState(false);
  const [uploadingKey, setUploadingKey] = useState<string | null>(null);
  const [batchFiles, setBatchFiles] = useState<BatchUploadItem[]>([]);
  const [error, setError] = useState('');

  const handleLoadSample = async () => {
    setLoading(true);
    setError('');
    try {
      const data = await api.loadSample(selectedPartner);
      onSessionLoaded(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Lỗi nạp bộ mẫu');
    } finally {
      setLoading(false);
    }
  };

  const handleCreateSession = async () => {
    setLoading(true);
    setError('');
    try {
      const data = await api.createSession(title, {
        partner_id: selectedPartner,
        po: poSource,
        contract: contractSource,
      });
      onSessionLoaded(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Lỗi tạo phiên audit');
    } finally {
      setLoading(false);
    }
  };

  const handleUpload = async (docType: string, file: File) => {
    setUploadingKey(docType);
    setError('');
    try {
      let current = session;
      if (!current) {
        current = await api.createSession(title, {
          partner_id: selectedPartner,
          po: poSource,
          contract: contractSource,
        });
      }
      const updated = await api.uploadDoc(current.session.id, docType, file);
      onSessionLoaded(updated);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Lỗi tải file');
    } finally {
      setUploadingKey(null);
    }
  };

  const handleBatchSelection = async (files: File[]) => {
    if (!files.length) return;
    setLoading(true);
    setError('');
    try {
      const suggestions = await api.classifyFiles(
        files.map((file) => file.name),
        selectedPartner
      );
      setBatchFiles(
        files.map((file, index) => {
          const suggestedDocType = suggestions[index]?.doc_type ?? null;
          return {
            file,
            suggestedDocType,
            docType: suggestedDocType ?? '',
          };
        })
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Lỗi phân loại tên file');
      setBatchFiles([]);
    } finally {
      setLoading(false);
    }
  };

  const handleBatchTypeChange = (index: number, docType: string) => {
    setBatchFiles((current) =>
      current.map((item, itemIndex) => (itemIndex === index ? { ...item, docType } : item))
    );
  };

  const handleRemoveBatchFile = (index: number) => {
    setBatchFiles((current) => current.filter((_, i) => i !== index));
  };

  const handleDeleteDoc = async (docId: number) => {
    if (!session) return;
    setLoading(true);
    setError('');
    try {
      const updated = await api.deleteDoc(session.session.id, docId);
      onSessionLoaded(updated);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Lỗi gỡ file');
    } finally {
      setLoading(false);
    }
  };

  const handleDeleteAllDocs = async () => {
    if (!session) return;
    setLoading(true);
    setError('');
    try {
      const updated = await api.deleteAllDocs(session.session.id);
      onSessionLoaded(updated);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Lỗi xóa toàn bộ file');
    } finally {
      setLoading(false);
    }
  };

  const handleBatchUpload = async () => {
    if (!batchFiles.length || batchFiles.some((item) => !item.docType)) return;
    setLoading(true);
    setError('');
    try {
      let current = session;
      if (!current) {
        current = await api.createSession(title, {
          partner_id: selectedPartner,
          po: poSource,
          contract: contractSource,
        });
      }
      const updated = await api.uploadBatch(
        current.session.id,
        batchFiles.map(({ file, docType }) => ({ file, docType }))
      );
      onSessionLoaded(updated);
      setBatchFiles([]);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Lỗi tải batch chứng từ');
    } finally {
      setLoading(false);
    }
  };

  const docMap = new Map<string, AuditDocument[]>();
  for (const doc of session?.documents ?? []) {
    const docs = docMap.get(doc.doc_type) ?? [];
    docs.push(doc);
    docMap.set(doc.doc_type, docs);
  }

  return (
    <div className="max-w-6xl mx-auto p-6 space-y-6">
      {/* Top Hero Card */}
      <div className="bg-white rounded-xl border border-dof-border p-6 shadow-sm">
        <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4">
          <div>
            <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-full bg-red-50 text-dof-crimson text-xs font-semibold mb-2">
              <Shield className="w-3.5 h-3.5" />
              P1 • Chuẩn bị & Xác định Source of Truth
            </div>
            <h1 className="text-xl font-bold text-dof-navy">Nạp Bộ Chứng Từ • {partner.fullName}</h1>
            <p className="text-sm text-slate-600 mt-1">
              {partner.subtitle} — Chọn nhiều file để hệ thống tự gợi ý phân loại theo bộ chứng từ của {partner.shortName}.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              onClick={handleLoadSample}
              disabled={loading}
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg bg-dof-navy text-white text-sm font-semibold hover:bg-dof-navy-dark transition-colors disabled:opacity-50 shadow-sm"
            >
              {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4 text-amber-300" />}
              {partner.sampleButton}
            </button>
            {session && (
              <button
                type="button"
                onClick={onProceedToAudit}
                className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg bg-dof-crimson text-white text-sm font-semibold hover:bg-dof-crimson-dark transition-colors shadow-sm"
              >
                Bắt đầu Audit (P1)
                <ArrowRight className="w-4 h-4" />
              </button>
            )}
          </div>
        </div>

        {error && (
          <div className="mt-4 p-3 rounded-lg bg-red-50 border border-red-200 text-red-700 text-sm flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {/* Session & Source of Truth Config */}
        <div className="mt-5 pt-5 border-t border-dof-border grid grid-cols-1 md:grid-cols-4 gap-4">
          <div className="md:col-span-2">
            <label className="block text-xs font-semibold text-slate-600 mb-1">Tên phiên Audit</label>
            <input
              type="text"
              value={session ? session.session.title : title}
              onChange={(e) => setTitle(e.target.value)}
              disabled={Boolean(session)}
              className="w-full px-3 py-2 rounded-lg border border-dof-border text-sm focus:outline-none focus:border-dof-navy disabled:bg-slate-50"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">Nguồn gốc PO / Số tiền</label>
            <select
              value={poSource}
              onChange={(e) => setPoSource(e.target.value)}
              disabled={Boolean(session)}
              className="w-full px-3 py-2 rounded-lg border border-dof-border text-sm bg-white"
            >
              <option value="po_customer">PO khách hàng (Mặc định)</option>
              <option value="contract_word">Contract</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">Nguồn gốc Contract / Hàng</label>
            <select
              value={contractSource}
              onChange={(e) => setContractSource(e.target.value)}
              disabled={Boolean(session)}
              className="w-full px-3 py-2 rounded-lg border border-dof-border text-sm bg-white"
            >
              <option value="contract_word">Contract (Mặc định)</option>
              <option value="excel_inv_pl">Excel Invoice-PL</option>
            </select>
          </div>
        </div>

        <section className="mt-5 rounded-xl border border-dof-border bg-slate-50 p-4">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h2 className="text-sm font-bold text-dof-navy">Nạp nhiều chứng từ cùng lúc</h2>
              <p className="mt-1 text-xs text-slate-600">
                Chọn toàn bộ file của lô hàng; kiểm tra hoặc chỉnh loại chứng từ mà hệ thống gợi ý theo tên file.
              </p>
            </div>
            <label className="inline-flex shrink-0 cursor-pointer items-center justify-center gap-2 rounded-lg bg-dof-navy px-4 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-dof-navy-dark">
              {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <UploadCloud className="h-4 w-4" />}
              Chọn batch file
              <input
                type="file"
                multiple
                className="hidden"
                accept=".pdf,.docx,.xls,.xlsx,.png,.jpg,.jpeg,.tif,.tiff"
                disabled={loading}
                onChange={(e) => {
                  const files = Array.from(e.currentTarget.files ?? []);
                  e.currentTarget.value = '';
                  void handleBatchSelection(files);
                }}
              />
            </label>
          </div>

          {batchFiles.length > 0 && (
            <div className="mt-4 space-y-2">
              {batchFiles.map((item, index) => (
                <div
                  key={`${item.file.name}-${index}`}
                  className="grid grid-cols-1 gap-2 rounded-lg border border-slate-200 bg-white p-3 sm:grid-cols-[minmax(0,1fr)_minmax(220px,0.7fr)_auto] sm:items-center"
                >
                  <div className="min-w-0">
                    <div className="break-all text-xs font-semibold text-slate-800">{item.file.name}</div>
                    <div className={`mt-1 text-[11px] ${item.suggestedDocType ? 'text-emerald-700' : 'text-amber-700'}`}>
                      {item.suggestedDocType
                        ? `Gợi ý theo tên: ${docSlots.find((slot) => slot.key === item.suggestedDocType)?.label ?? item.suggestedDocType}`
                        : 'Chưa nhận dạng được tên — vui lòng chọn loại chứng từ'}
                    </div>
                  </div>
                  <select
                    aria-label={`Loại chứng từ cho ${item.file.name}`}
                    value={item.docType}
                    onChange={(e) => handleBatchTypeChange(index, e.target.value)}
                    className="w-full rounded-lg border border-dof-border bg-white px-3 py-2 text-xs"
                  >
                    <option value="">Chọn loại chứng từ</option>
                    {docSlots.map((slot) => (
                      <option key={slot.key} value={slot.key}>{slot.label}</option>
                    ))}
                  </select>
                  <button
                    type="button"
                    onClick={() => handleRemoveBatchFile(index)}
                    title="Gỡ file khỏi batch"
                    className="inline-flex items-center justify-center rounded-lg border border-slate-200 p-2 text-slate-500 hover:border-red-200 hover:bg-red-50 hover:text-dof-crimson"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
              <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                <span className="text-xs text-slate-600">{batchFiles.length} file trong batch</span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setBatchFiles([])}
                    disabled={loading}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-white px-3 py-2 text-xs font-semibold text-dof-crimson hover:bg-red-50 disabled:opacity-50"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    Xóa toàn bộ
                  </button>
                  <button
                    type="button"
                    onClick={handleBatchUpload}
                    disabled={loading || batchFiles.some((item) => !item.docType)}
                    className="inline-flex items-center gap-2 rounded-lg bg-dof-crimson px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-dof-crimson-dark disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {loading && <Loader2 className="h-4 w-4 animate-spin" />}
                    Nạp toàn bộ batch
                  </button>
                </div>
              </div>
            </div>
          )}
        </section>

        {!session && (
          <div className="mt-4 flex justify-end">
            <button
              type="button"
              onClick={handleCreateSession}
              disabled={loading}
              className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg border border-dof-navy text-dof-navy text-xs font-semibold hover:bg-slate-50"
            >
              <FolderOpen className="w-4 h-4" />
              Khởi tạo phiên trống
            </button>
          </div>
        )}
      </div>

      {/* Document Slots Grid */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {docSlots.map((slot) => {
          const docs = docMap.get(slot.key) ?? [];
          const isUploading = uploadingKey === slot.key;
          const parseStatusClass =
            docs.every((doc) => doc.parse_status === 'OK')
              ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
              : docs.some((doc) => doc.parse_status === 'PARSE_ERROR')
                ? 'bg-red-50 text-red-700 border-red-200'
                : 'bg-amber-50 text-amber-700 border-amber-200';
          return (
            <div
              key={slot.key}
              className={`bg-white rounded-xl border p-4 transition-all flex flex-col justify-between ${
                docs.length > 0 ? 'border-emerald-300 shadow-sm' : 'border-dof-border'
              }`}
            >
              <div>
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="text-sm font-bold text-dof-navy">{slot.label}</div>
                    <div className="text-xs text-slate-500 mt-0.5">{slot.hint}</div>
                  </div>
                  {docs.length > 0 ? (
                    <span
                      className={`px-2 py-0.5 rounded-full text-[11px] font-semibold shrink-0 ${
                        parseStatusClass
                      }`}
                    >
                      {docs.length === 1
                        ? PARSE_STATUS_LABEL[docs[0].parse_status] ?? docs[0].parse_status
                        : `${docs.length} file`}
                    </span>
                  ) : (
                    <span className="px-2 py-0.5 rounded-full text-[11px] font-medium bg-slate-100 text-slate-500 shrink-0">
                      Chưa có
                    </span>
                  )}
                </div>

                {docs.map((doc) => (
                  <div key={doc.id} className="mt-3 p-2.5 rounded-lg bg-slate-50 border border-slate-200/80 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-1.5 font-medium text-slate-700">
                        <FileText className="w-3.5 h-3.5 text-dof-navy shrink-0" />
                        <span className="break-all">{doc.filename}</span>
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <span className="text-[10px] text-slate-500">
                          {PARSE_STATUS_LABEL[doc.parse_status] ?? doc.parse_status}
                        </span>
                        <button
                          type="button"
                          onClick={() => handleDeleteDoc(doc.id)}
                          disabled={loading}
                          title="Gỡ file này"
                          className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-semibold text-red-600 hover:bg-red-100 disabled:opacity-40"
                        >
                          <Trash2 className="w-3 h-3" />
                          Gỡ
                        </button>
                      </div>
                    </div>
                    {doc.extracted && (
                      <>
                        {Array.isArray(doc.extracted.parse_warnings) && doc.extracted.parse_warnings.length > 0 && (
                          <ul className="mt-2 list-disc pl-4 space-y-0.5 text-[11px] text-amber-800">
                            {doc.extracted.parse_warnings.map((warning, index) => (
                              <li key={index}>{String(warning)}</li>
                            ))}
                          </ul>
                        )}
                        <details className="mt-2">
                          <summary className="cursor-pointer font-semibold text-dof-navy">
                            Xem dữ liệu đã trích xuất
                          </summary>
                          <dl className="mt-2 grid grid-cols-1 gap-1.5">
                            {Object.entries(doc.extracted)
                              .filter(([key, value]) => key !== 'parse_warnings' && value !== '' && value !== null && value !== undefined && (!Array.isArray(value) || value.length > 0))
                              .map(([key, value]) => (
                                <div key={key} className="grid grid-cols-[minmax(100px,0.8fr)_2fr] gap-2">
                                  <dt className="text-slate-500">{FIELD_LABELS[key] ?? key}</dt>
                                  <dd className="break-words text-slate-800">{formatExtractedValue(key, value)}</dd>
                                </div>
                              ))}
                          </dl>
                          {doc.raw_preview && (
                            <pre className="mt-3 max-h-40 overflow-auto whitespace-pre-wrap rounded bg-white p-2 text-[10px] text-slate-600 border border-slate-200">
                              {doc.raw_preview}
                            </pre>
                          )}
                        </details>
                      </>
                    )}
                  </div>
                ))}
              </div>

              <label className="mt-4 inline-flex items-center justify-center gap-2 px-3 py-2 rounded-lg border border-dashed border-slate-300 hover:border-dof-crimson hover:bg-red-50/30 text-xs font-semibold text-slate-700 cursor-pointer transition-colors">
                {isUploading ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin text-dof-crimson" />
                ) : (
                  <UploadCloud className="w-3.5 h-3.5 text-dof-navy" />
                )}
                <span>{docs.length > 0 ? 'Thêm / thay thế file' : 'Chọn file tải lên'}</span>
                <input
                  type="file"
                  className="hidden"
                  accept=".pdf,.docx,.xls,.xlsx,.png,.jpg,.jpeg,.tif,.tiff"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) handleUpload(slot.key, f);
                  }}
                />
              </label>
            </div>
          );
        })}
      </div>

      {session && (
        <div className="flex items-center justify-between bg-emerald-50 border border-emerald-200 rounded-xl p-4">
          <div className="flex items-center gap-2.5 text-sm text-emerald-900">
            <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0" />
            <span>
              Đã nạp <strong>{session.documents.length}</strong> chứng từ cho phiên{' '}
              <strong>{session.session.title}</strong>.
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {session.documents.length > 0 && (
              <button
                type="button"
                onClick={handleDeleteAllDocs}
                disabled={loading}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-red-200 bg-white text-dof-crimson text-xs font-semibold hover:bg-red-50 disabled:opacity-50"
              >
                <Trash2 className="w-3.5 h-3.5" />
                Xóa toàn bộ file đã nạp
              </button>
            )}
            <button
              type="button"
              onClick={onProceedToAudit}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-dof-crimson text-white text-sm font-semibold hover:bg-dof-crimson-dark"
            >
              Sang Bước 2: Chạy P1 → P2 → P3 → P4 → P5 → P6 → P7
              <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
