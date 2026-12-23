import { Check } from 'lucide-react';

interface WizardStepperProps {
  currentStep: 1 | 2 | 3;
  onStepClick: (step: 1 | 2 | 3) => void;
  hasSession: boolean;
}

const STEPS = [
  { num: 1 as const, title: 'Bước 1: Nạp & Phân loại Chứng từ', desc: '9 loại chứng từ & Source of Truth' },
  { num: 2 as const, title: 'Bước 2: Audit Từng P (P1 → P2 → P3 → P4 → P5 → P6 → P7)', desc: 'Đối chiếu từng bước & xác nhận' },
  { num: 3 as const, title: 'Bước 3: Báo cáo Tổng hợp & RPA', desc: 'Tỉ lệ Pass, Rủi ro FAIL & Xuất Excel' },
];

export function WizardStepper({ currentStep, onStepClick, hasSession }: WizardStepperProps) {
  return (
    <div className="bg-white border-b border-dof-border px-6 py-3.5">
      <div className="max-w-6xl mx-auto grid grid-cols-1 md:grid-cols-3 gap-3">
        {STEPS.map((s) => {
          const isDone = currentStep > s.num;
          const isActive = currentStep === s.num;
          const disabled = s.num > 1 && !hasSession;
          return (
            <button
              key={s.num}
              type="button"
              disabled={disabled}
              onClick={() => !disabled && onStepClick(s.num)}
              className={`flex items-center gap-3 p-2.5 rounded-lg border text-left transition-all ${
                isActive
                  ? 'border-dof-crimson bg-red-50/50'
                  : isDone
                    ? 'border-emerald-200 bg-emerald-50/40 hover:bg-emerald-50'
                    : 'border-dof-border bg-white opacity-70'
              } ${disabled ? 'cursor-not-allowed opacity-45' : 'cursor-pointer'}`}
            >
              <div
                className={`w-7 h-7 rounded-full flex items-center justify-center text-xs font-bold shrink-0 ${
                  isActive
                    ? 'bg-dof-crimson text-white'
                    : isDone
                      ? 'bg-emerald-600 text-white'
                      : 'bg-slate-200 text-slate-600'
                }`}
              >
                {isDone ? <Check className="w-4 h-4" /> : s.num}
              </div>
              <div className="min-w-0">
                <div className="text-xs font-bold text-dof-navy truncate">{s.title}</div>
                <div className="text-[11px] text-slate-500 truncate">{s.desc}</div>
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
}
