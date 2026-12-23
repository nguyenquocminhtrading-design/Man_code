import { Building2, FileCheck2, History, PanelLeftClose, PanelLeftOpen, PlusCircle, ShieldCheck, Sparkles } from 'lucide-react';
import { getPartnerConfig, PARTNER_LIST, type PartnerId } from '../config/partners';

export type NavTab = 'wizard' | 'history';

interface SidebarProps {
  activeTab: NavTab;
  onSelectTab: (tab: NavTab) => void;
  selectedPartner: PartnerId;
  onSelectPartner: (partnerId: PartnerId) => void;
  onNewSession: () => void;
  onQuickSample: () => void;
  collapsed: boolean;
  onToggleCollapsed: () => void;
}

export function Sidebar({
  activeTab,
  onSelectTab,
  selectedPartner,
  onSelectPartner,
  onNewSession,
  onQuickSample,
  collapsed,
  onToggleCollapsed,
}: SidebarProps) {
  const partner = getPartnerConfig(selectedPartner);

  return (
    <aside
      className={`shrink-0 ${partner.sidebarBg} text-white flex min-h-screen flex-col justify-between border-r border-white/10 transition-all duration-200 ${
        collapsed ? 'w-16' : 'w-64'
      }`}
    >
      <div>
        {/* Brand Header */}
        <div className={`border-b border-white/10 py-5 ${collapsed ? 'px-2' : 'px-5'}`}>
          <div className={`flex ${collapsed ? 'flex-col items-center gap-3' : 'items-center justify-between gap-2.5'}`}>
            <div className={`w-9 h-9 rounded-lg ${partner.accentBg} flex items-center justify-center font-black text-sm tracking-tight shadow`}>
              DOF
            </div>
            {!collapsed && (
              <div className="min-w-0 flex-1">
                <div className="text-sm font-bold tracking-wide leading-tight truncate">{partner.fullName}</div>
                <div className="text-[11px] text-slate-300 truncate">{partner.subtitle}</div>
              </div>
            )}
            <button
              type="button"
              onClick={onToggleCollapsed}
              aria-label={collapsed ? 'Mở rộng thanh bên' : 'Thu gọn thanh bên'}
              aria-expanded={!collapsed}
              title={collapsed ? 'Mở rộng thanh bên' : 'Thu gọn thanh bên'}
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-slate-200 transition-colors hover:bg-white/10 hover:text-white"
            >
              {collapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
            </button>
          </div>
          <div className={`mt-3 h-0.5 w-full ${partner.accentBg} rounded-full`} />
        </div>

        {/* Partner Selector */}
        {!collapsed ? (
          <div className="px-4 pt-3 pb-2 border-b border-white/10">
            <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-300 mb-2">
              <Building2 className="w-3.5 h-3.5" />
              <span>Đối tác xuất khẩu</span>
            </div>
            <div className="grid grid-cols-2 gap-1.5">
              {PARTNER_LIST.map((item) => {
                const active = item.id === selectedPartner;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => onSelectPartner(item.id)}
                    className={`px-2 py-1.5 rounded-md text-[11px] font-semibold transition-colors text-left truncate ${
                      active
                        ? `${item.accentBg} text-white shadow-sm`
                        : 'bg-white/5 text-slate-300 hover:bg-white/10 hover:text-white'
                    }`}
                    title={item.fullName}
                  >
                    {item.shortName}
                  </button>
                );
              })}
            </div>
          </div>
        ) : (
          <div className="px-2 pt-3 pb-2 border-b border-white/10 flex justify-center">
            <span
              title={`Đối tác: ${partner.fullName}`}
              className={`px-1.5 py-1 rounded text-[10px] font-bold ${partner.accentBg} text-white`}
            >
              {partner.shortName.slice(0, 3)}
            </span>
          </div>
        )}

        {/* Navigation */}
        <nav className="p-3 space-y-1.5">
          <button
            onClick={() => {
              onSelectTab('wizard');
              onNewSession();
            }}
            aria-label="Tạo / Nạp Bộ Chứng Từ"
            title={collapsed ? 'Tạo / Nạp Bộ Chứng Từ' : undefined}
            className={`w-full flex items-center rounded-lg py-2.5 text-sm font-medium transition-colors ${
            collapsed ? 'justify-center px-2' : 'gap-3 px-3.5'
            } ${
              activeTab === 'wizard'
                ? `${partner.accentBg} text-white shadow-sm`
                : 'text-slate-200 hover:bg-white/10'
            }`}
          >
            <PlusCircle className="w-4 h-4 shrink-0" />
            {!collapsed && <span>Tạo / Nạp Bộ Chứng Từ</span>}
          </button>

          <button
            onClick={() => onSelectTab('history')}
            aria-label="Lịch sử Audit Chứng Từ"
            title={collapsed ? 'Lịch sử Audit Chứng Từ' : undefined}
            className={`w-full flex items-center rounded-lg py-2.5 text-sm font-medium transition-colors ${
            collapsed ? 'justify-center px-2' : 'gap-3 px-3.5'
            } ${
              activeTab === 'history'
                ? `${partner.accentBg} text-white shadow-sm`
                : 'text-slate-200 hover:bg-white/10'
            }`}
          >
            <History className="w-4 h-4 shrink-0" />
            {!collapsed && <span>Lịch sử Audit Chứng Từ</span>}
          </button>
        </nav>

        {/* Quick Sample Card */}
        <div className={`mt-2 ${collapsed ? 'px-2' : 'px-4'}`}>
          {collapsed ? (
            <button
              type="button"
              onClick={onQuickSample}
              aria-label={partner.sampleButton}
              title={partner.sampleButton}
              className="flex h-10 w-full items-center justify-center rounded-lg text-amber-300 transition-colors hover:bg-white/10"
            >
              <Sparkles className="h-4 w-4" />
            </button>
          ) : (
            <div className="rounded-lg bg-white/5 border border-white/10 p-3.5">
              <div className="flex items-center gap-2 text-xs font-semibold text-slate-200 mb-1.5">
                <FileCheck2 className="w-4 h-4 text-amber-400" />
                <span>{partner.sampleTitle}</span>
              </div>
              <p className="text-[11px] text-slate-300 leading-relaxed mb-3">
                {partner.sampleDesc}
              </p>
              <button
                type="button"
                onClick={onQuickSample}
                className="inline-flex items-center justify-center gap-1.5 w-full py-1.5 px-3 rounded bg-white text-dof-navy text-xs font-semibold hover:bg-slate-100 transition-colors"
              >
                <Sparkles className="w-3.5 h-3.5 text-dof-crimson" />
                {partner.sampleButton}
              </button>
            </div>
          )}
        </div>
      </div>

      {/* Footer */}
      <div className={`border-t border-white/10 text-[11px] text-slate-300 flex items-center ${
        collapsed ? 'justify-center p-3' : 'gap-2 p-4'
      }`}>
        <ShieldCheck className="w-4 h-4 text-emerald-400 shrink-0" />
        {!collapsed && <span>{partner.shortName} • Fuzzy theo phase</span>}
      </div>
    </aside>
  );
}
