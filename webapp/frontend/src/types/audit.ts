export type CheckStatus = 'PASS' | 'FAIL' | 'NA' | 'THIẾU';

export interface AuditCheck {
  id: string;
  status: CheckStatus;
  giá_trị_A: string;
  giá_trị_B: string;
  độ_giống: string;
  bằng_chứng: string;
  hành_động: string;
  source_file_1?: string;
  source_file_2?: string;
  nguyên_nhân?: string;
  cách_sửa?: string;
  nguồn_gốc?: string;
  rủi_ro?: 'Cao' | 'Trung bình' | 'Thấp';
}

export interface PhaseResult {
  id: number;
  session_id: string;
  phase_num: number;
  phase_name: string;
  status: string;
  confirmed: number;
  summary_text: string;
  checks: AuditCheck[];
  updated_at: string;
}

export interface AuditDocument {
  id: number;
  session_id: string;
  doc_type: string;
  filename: string;
  parse_status: string;
  fallback_used: number;
  extracted: Record<string, unknown>;
  raw_preview: string;
}

export interface AuditSession {
  id: string;
  title: string;
  po_number: string;
  contract_no: string;
  source_of_truth: Record<string, unknown>;
  current_phase: number;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface DocTypeMeta {
  key: string;
  label: string;
  required: string;
}

export interface FilenameClassification {
  filename: string;
  doc_type: string | null;
  label: string | null;
}

export interface PhaseDef {
  num: number;
  name: string;
  desc: string;
  has_fuzzy?: boolean;
}

export interface SessionDetail {
  session: AuditSession;
  partner_id?: string;
  documents: AuditDocument[];
  phases: PhaseResult[];
  phase_definitions: PhaseDef[];
  doc_types: DocTypeMeta[];
  default_thresholds?: Record<string, number>;
}

export interface FinalReport {
  session_id: string;
  title: string;
  po_number: string;
  contract_no: string;
  total_checks: number;
  scoreable_total: number;
  passed: number;
  failed_count: number;
  missing_count: number;
  na_count: number;
  pass_rate: number;
  completeness_rate?: number;
  overall_status?: 'PASS' | 'REVIEW' | 'INCOMPLETE' | string;
  unconfirmed_phases?: number[];
  logic_version?: string;
  phase_fuzzy_thresholds?: Record<string, number>;
  risk_groups: Record<string, (AuditCheck & { phase_num: number; phase_name: string })[]>;
  rpa_suggestions: {
    check_group: string;
    rpa_action: string;
    tool: string;
    impact: string;
  }[];
  all_checks: (AuditCheck & { phase_num: number; phase_name: string })[];
}
