import { useState } from 'react';
import { api } from './api/client';
import { HistoryView } from './components/HistoryView';
import { Sidebar, type NavTab } from './components/Sidebar';
import { Step1Import } from './components/Step1Import';
import { Step2AuditPhases } from './components/Step2AuditPhases';
import { Step3Report } from './components/Step3Report';
import { WizardStepper } from './components/WizardStepper';
import type { SessionDetail } from './types/audit';

export default function App() {
  const [activeTab, setActiveTab] = useState<NavTab>('wizard');
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [currentSession, setCurrentSession] = useState<SessionDetail | null>(null);

  const handleQuickSample = async () => {
    const detail = await api.loadSample();
    setCurrentSession(detail);
    setActiveTab('wizard');
    setStep(2);
  };

  return (
    <div className="min-h-screen flex bg-dof-canvas">
      <Sidebar
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        onNewSession={() => {
          setCurrentSession(null);
          setStep(1);
        }}
        onQuickSample={handleQuickSample}
        collapsed={sidebarCollapsed}
        onToggleCollapsed={() => setSidebarCollapsed((current) => !current)}
      />

      <div className="flex-1 flex flex-col min-w-0">
        {activeTab === 'wizard' ? (
          <>
            <WizardStepper currentStep={step} onStepClick={setStep} hasSession={Boolean(currentSession)} />
            <main className="flex-1 overflow-y-auto">
              {step === 1 && (
                <Step1Import
                  session={currentSession}
                  onSessionLoaded={setCurrentSession}
                  onProceedToAudit={() => setStep(2)}
                />
              )}
              {step === 2 && currentSession && (
                <Step2AuditPhases
                  session={currentSession}
                  onSessionUpdated={setCurrentSession}
                  onFinishToReport={() => setStep(3)}
                />
              )}
              {step === 3 && currentSession && <Step3Report session={currentSession} />}
            </main>
          </>
        ) : (
          <main className="flex-1 overflow-y-auto">
            <HistoryView
              onOpenSession={(detail) => {
                setCurrentSession(detail);
                setActiveTab('wizard');
                setStep(2);
              }}
            />
          </main>
        )}
      </div>
    </div>
  );
}
