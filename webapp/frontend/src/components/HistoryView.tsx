import { useEffect, useState } from 'react';
import { ArrowRight, Clock, FileText, Loader2 } from 'lucide-react';
import { api } from '../api/client';
import { getPartnerConfig } from '../config/partners';
import type { AuditSession, SessionDetail } from '../types/audit';

interface HistoryViewProps {
  onOpenSession: (detail: SessionDetail) => void;
}

export function HistoryView({ onOpenSession }: HistoryViewProps) {
  const [sessions, setSessions] = useState<AuditSession[]>([]);
  const [loading, setLoading] = useState(true);
  const [openingId, setOpeningId] = useState<string | null>(null);

  useEffect(() => {
    api
      .listSessions()
      .then(setSessions)
      .finally(() => setLoading(false));
  }, []);

  const handleOpen = async (id: string) => {
    setOpeningId(id);
    try {
      const detail = await api.getSession(id);
      onOpenSession(detail);
    } finally {
      setOpeningId(null);
    }
  };

  return (
    <div className="max-w-5xl mx-auto p-6 space-y-4">
      <div className="bg-white rounded-xl border border-dof-border p-5 shadow-sm">
        <h1 className="text-lg font-bold text-dof-navy">Lịch sử Phiên Audit Chứng Từ</h1>
        <p className="text-xs text-slate-500 mt-0.5">Tra cứu và mở lại các phiên kiểm tra P1 → P2 → P3 → P4 → P5 → P6 → P7 đã lưu trong SQLite.</p>
      </div>

      {loading ? (
        <div className="p-8 text-center text-sm text-slate-500 flex items-center justify-center gap-2">
          <Loader2 className="w-4 h-4 animate-spin" /> Đang tải lịch sử...
        </div>
      ) : sessions.length === 0 ? (
        <div className="bg-white rounded-xl border border-dof-border p-8 text-center text-sm text-slate-500">
          Chưa có phiên audit nào. Hãy tạo phiên mới hoặc nạp bộ mẫu IPO26102600008.
        </div>
      ) : (
        <div className="space-y-3">
          {sessions.map((s) => (
            <div
              key={s.id}
              className="bg-white rounded-xl border border-dof-border p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 hover:border-dof-navy/40 transition-colors"
            >
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <FileText className="w-4 h-4 text-dof-crimson" />
                  <span className="text-sm font-bold text-dof-navy">{s.title}</span>
                  {(() => {
                    const p = getPartnerConfig(s.source_of_truth?.partner_id as string | undefined);
                    return (
                      <span className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border ${p.badgeClass}`}>
                        {p.shortName}
                      </span>
                    );
                  })()}
                  <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-slate-100 text-slate-700">
                    P{s.current_phase}
                  </span>
                </div>
                <div className="text-xs text-slate-500 flex items-center gap-3">
                  <span>PO: <strong>{s.po_number || 'N/A'}</strong></span>
                  <span>Contract: <strong>{s.contract_no || 'N/A'}</strong></span>
                  <span className="inline-flex items-center gap-1">
                    <Clock className="w-3 h-3" /> {new Date(s.updated_at).toLocaleString('vi-VN')}
                  </span>
                </div>
              </div>
              <button
                type="button"
                onClick={() => handleOpen(s.id)}
                disabled={openingId === s.id}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-dof-navy text-white text-xs font-semibold hover:bg-dof-navy-dark"
              >
                {openingId === s.id ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : null}
                Mở lại phiên
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
