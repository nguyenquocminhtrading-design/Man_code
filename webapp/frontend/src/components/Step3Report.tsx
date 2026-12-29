import { useEffect, useState } from 'react';
import { AlertTriangle, Bot, CheckCircle2, FileDown, Loader2, ShieldAlert } from 'lucide-react';
import { api } from '../api/client';
import type { FinalReport, SessionDetail } from '../types/audit';

interface Step3ReportProps {
  session: SessionDetail;
}

export function Step3Report({ session }: Step3ReportProps) {
  const [report, setReport] = useState<FinalReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    setLoading(true);
    setError('');
    api
      .getReport(session.session.id)
      .then(setReport)
      .catch((e: unknown) => setError(e instanceof Error ? e.message : 'Không tải được báo cáo'))
      .finally(() => setLoading(false));
  }, [session.session.id]);

  if (loading) {
    return (
      <div className="p-12 flex items-center justify-center text-slate-500 gap-2 text-sm">
        <Loader2 className="w-4 h-4 animate-spin" />
        Đang tổng hợp báo cáo Audit...
      </div>
    );
  }

  if (error || !report) {
    return (
      <div role="alert" className="m-6 p-4 rounded-lg bg-red-50 border border-red-200 text-red-700 text-sm">
        {error || 'Không có dữ liệu báo cáo cho phiên audit này.'}
      </div>
    );
  }

  return (
    <div className="max-w-6xl mx-auto p-6 space-y-6">
      {/* Header & Export */}
      <div className="bg-white rounded-xl border border-dof-border p-6 shadow-sm flex flex-col md:flex-row md:items-center md:justify-between gap-4">
        <div>
          <div className="text-xs font-semibold text-dof-crimson uppercase tracking-wider">Báo cáo Tổng hợp</div>
          <h1 className="text-xl font-bold text-dof-navy mt-0.5">{report.title}</h1>
          <p className="text-xs text-slate-500 mt-1">
            PO: <strong>{report.po_number || 'N/A'}</strong> • Contract: <strong>{report.contract_no || 'N/A'}</strong>
          </p>
        </div>
        <a
          href={api.exportExcelUrl(report.session_id)}
          className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg bg-dof-crimson text-white text-sm font-semibold hover:bg-dof-crimson-dark shadow-sm"
        >
          <FileDown className="w-4 h-4" />
          Xuất Báo Cáo Excel (.xlsx)
        </a>
      </div>

      {report.overall_status === 'INCOMPLETE' && (
        <div role="alert" className="p-4 rounded-lg bg-amber-50 border border-amber-300 text-amber-900 text-xs space-y-1">
          <div className="font-bold">Báo cáo CHƯA ĐẦY ĐỦ — không kết luận PASS toàn bộ.</div>
          <div>
            Độ đầy đủ dữ liệu: <strong>{report.completeness_rate ?? 0}%</strong> • Thiếu: <strong>{report.missing_count}</strong>
            {report.unconfirmed_phases && report.unconfirmed_phases.length > 0
              ? ` • Phase chưa xác nhận: ${report.unconfirmed_phases.join(', ')}`
              : ''}
          </div>
        </div>
      )}

      {/* KPI Cards */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <div className="bg-white rounded-xl border border-dof-border p-4">
          <div className="text-xs text-slate-500">Tỉ lệ PASS (không tính THIẾU/NA)</div>
          <div className="text-2xl font-black text-emerald-600 mt-1">{report.pass_rate}%</div>
          <div className="text-[11px] text-slate-500 mt-0.5">
            {report.passed}/{report.scoreable_total ?? report.total_checks} checks chấm điểm
          </div>
          <div className="text-[11px] text-slate-500 mt-0.5">
            Độ đầy đủ dữ liệu: {report.completeness_rate ?? 0}% • Trạng thái: {report.overall_status ?? '—'}
          </div>
        </div>
        <div className="bg-white rounded-xl border border-dof-border p-4">
          <div className="text-xs text-slate-500">Số mục PASS</div>
          <div className="text-2xl font-black text-dof-navy mt-1">{report.passed}</div>
          <div className="text-[11px] text-emerald-600 flex items-center gap-1 mt-0.5">
            <CheckCircle2 className="w-3 h-3" /> Đạt chuẩn đối chiếu
          </div>
        </div>
        <div className="bg-white rounded-xl border border-dof-border p-4">
          <div className="text-xs text-slate-500">Số mục FAIL</div>
          <div className="text-2xl font-black text-dof-crimson mt-1">{report.failed_count}</div>
          <div className="text-[11px] text-red-600 flex items-center gap-1 mt-0.5">
            <ShieldAlert className="w-3 h-3" /> Cần xử lý trước phát hành
          </div>
        </div>
        <div className="bg-white rounded-xl border border-dof-border p-4">
          <div className="text-xs text-slate-500">Dữ liệu THIẾU</div>
          <div className="text-2xl font-black text-amber-600 mt-1">{report.missing_count}</div>
          <div className="text-[11px] text-amber-700 flex items-center gap-1 mt-0.5">
            <AlertTriangle className="w-3 h-3" /> Bổ sung / đối chiếu tay
          </div>
        </div>
      </div>

      {/* Risk Matrix */}
      <div className="bg-white rounded-xl border border-dof-border p-5 shadow-sm space-y-4">
        <h2 className="text-sm font-bold text-dof-navy">Danh sách FAIL / THIẾU theo mức độ rủi ro</h2>
        {(['Cao', 'Trung bình', 'Thấp'] as const).map((level) => {
          const items = report.risk_groups[level] || [];
          if (items.length === 0) return null;
          return (
            <div key={level} className="space-y-2">
              <div className="text-xs font-bold text-slate-700">
                Rủi ro {level} ({items.length} mục)
              </div>
              <div className="divide-y divide-dof-border border border-dof-border rounded-lg">
                {items.map((item) => (
                  <div key={`${item.phase_num}-${item.id}`} className="p-3 text-xs flex flex-col md:flex-row md:items-center justify-between gap-2">
                    <div>
                      <div className="text-[10px] text-slate-500 mb-1">Phase {item.phase_num}: {item.phase_name}</div>
                      <span className="font-bold text-dof-navy mr-2">[{item.id}]</span>
                      <span className="px-1.5 py-0.5 rounded bg-red-50 text-dof-crimson font-semibold mr-2">{item.status}</span>
                      <span className="text-slate-700">{item.hành_động}</span>
                      <div className="mt-1 text-[11px] text-slate-600">
                        {item.source_file_1 || 'Nguồn gốc'}: <strong>{item.giá_trị_A}</strong>
                        {' → '}
                        {item.source_file_2 || 'Nguồn đối chiếu'}: <strong>{item.giá_trị_B}</strong>
                      </div>
                    </div>
                    <div className="text-[11px] text-slate-500 shrink-0">
                      Nguồn gốc: <strong>{item.nguồn_gốc || 'PO / Contract'}</strong>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          );
        })}
        {report.failed_count === 0 && report.missing_count === 0 && (
          <div className="p-4 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs">
            Không có mục nào bị FAIL hoặc THIẾU. Bộ chứng từ sẵn sàng phát hành!
          </div>
        )}
      </div>

      {/* RPA Suggestions */}
      <div className="bg-white rounded-xl border border-dof-border p-5 shadow-sm space-y-3">
        <div className="flex items-center gap-2">
          <Bot className="w-4 h-4 text-dof-crimson" />
          <h2 className="text-sm font-bold text-dof-navy">Đề xuất Tự động hóa (Script / RPA)</h2>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {report.rpa_suggestions.map((s, idx) => (
            <div key={idx} className="p-4 rounded-lg bg-slate-50 border border-dof-border text-xs space-y-1.5">
              <div className="font-bold text-dof-navy">{s.check_group}</div>
              <p className="text-slate-700">{s.rpa_action}</p>
              <div className="text-[11px] text-slate-500"><strong>Công cụ:</strong> {s.tool}</div>
              <div className="text-[11px] text-emerald-700 font-medium">{s.impact}</div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
