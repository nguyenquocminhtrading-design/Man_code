export type PartnerId = 'sam' | 'dollarama' | 'dan_d_food' | 'loblaw';

export interface PartnerDocSlot {
  key: string;
  label: string;
  hint: string;
}

export interface PartnerConfig {
  id: PartnerId;
  shortName: string;
  fullName: string;
  subtitle: string;
  sidebarBg: string;
  accentBg: string;
  badgeClass: string;
  sampleTitle: string;
  sampleDesc: string;
  sampleButton: string;
  defaultSessionTitle: string;
  docSlots: PartnerDocSlot[];
}

export const PARTNER_CONFIGS: Record<PartnerId, PartnerConfig> = {
  sam: {
    id: 'sam',
    shortName: 'SAM',
    fullName: "SAM'S CLUB",
    subtitle: 'Export Audit • P1 → P2 → P3 → P4 → P5 → P6 → P7 → P8 → P9 → P10',
    sidebarBg: 'bg-dof-navy',
    accentBg: 'bg-dof-crimson',
    badgeClass: 'bg-red-100 text-red-800 border-red-200',
    sampleTitle: 'Bộ Chứng Từ Mẫu SAM',
    sampleDesc: 'Nạp nhanh 9 file thực tế trong thư mục Docs IPO26102600008 (P1 → P10).',
    sampleButton: 'Nạp Mẫu IPO26102600008',
    defaultSessionTitle: 'Audit Xuất Khẩu SAM • Lô Hàng Mới',
    docSlots: [
      { key: 'contract_word', label: 'Contract (Word/PDF)', hint: 'Hợp đồng ngoại thương' },
      { key: 'po_customer', label: 'PO khách hàng', hint: 'Purchase Note / PO gốc (Source of Truth)' },
      { key: 'excel_inv_pl', label: 'Excel Invoice-Packing List', hint: 'Workbook Pack-Inv 1, BK-HD, CHECK LIST' },
      { key: 'commercial_invoice', label: 'Commercial Invoice', hint: 'Hóa đơn thương mại' },
      { key: 'phyto', label: 'Phyto (Phytosanitary)', hint: 'Giấy kiểm dịch thực vật (Mục 8)' },
      { key: 'co', label: 'CO (Certificate of Origin)', hint: 'C/O Form RCEP / E / B (Mục 4.0)' },
      { key: 'bol', label: 'BOL (Bill of Lading)', hint: 'Vận đơn đường biển' },
      { key: 'doc_report', label: 'File doc report (NSX / BBD) — 1 trong 2 file', hint: 'Report50001v10.docx (tùy chọn nếu đã có Shelf life)' },
      { key: 'co_lot_list', label: 'CO list theo lot / BBD / Shelf life — 1 trong 2 file', hint: 'BBD.xlsx / Shelf life.xlsx (tùy chọn nếu đã có Report)' },
    ],
  },
  dollarama: {
    id: 'dollarama',
    shortName: 'DOLLARAMA',
    fullName: 'DOLLARAMA L.P.',
    subtitle: 'Export Audit • P1 → P2 → P3 → P4 → P5 → P6',
    sidebarBg: 'bg-emerald-950',
    accentBg: 'bg-emerald-600',
    badgeClass: 'bg-emerald-100 text-emerald-800 border-emerald-200',
    sampleTitle: 'Bộ Chứng Từ Mẫu DOLLARAMA',
    sampleDesc: 'Nạp bộ mẫu EX2611-33 (PO#4510559492 & 4510559493, SO, COA, CPTPP CO).',
    sampleButton: 'Nạp Mẫu DOLLARAMA EX2611-33',
    defaultSessionTitle: 'Audit Xuất Khẩu DOLLARAMA • Lô Hàng Mới',
    docSlots: [
      { key: 'contract_word', label: 'Contract (Excel)', hint: 'Contract EX2611-33 (.xls)' },
      { key: 'po_customer', label: 'SO / PO khách hàng (PDF)', hint: 'SO 2609.263.pdf, SO 2609.264.pdf (hỗ trợ OCR)' },
      { key: 'excel_inv_pl', label: 'Excel Packing List / Inv', hint: 'PKL EX2611-33 Dollarama.xls' },
      { key: 'commercial_invoice', label: 'Commercial Invoice (PDF)', hint: 'INV EX2611-33 Dollarama.pdf' },
      { key: 'packing_list', label: 'Packing List (PDF)', hint: 'PKL EX2611-33 Dollarama.pdf' },
      { key: 'co', label: 'CO CPTPP (PDF / Excel)', hint: 'CO EX2611-33 Dollarama.pdf' },
      { key: 'bol', label: 'BOL Draft (ONE Line)', hint: 'ONEYSGNGFU676700_draft...pdf' },
      { key: 'coa', label: 'COA (Certificate of Analysis)', hint: 'COA EX 26111-33 SO 2609.263/264.pdf' },
      { key: 'co_lot_list', label: 'Lot Code List (Excel)', hint: 'EX2611-33 SO 2609.263.xlsx' },
    ],
  },
  dan_d_food: {
    id: 'dan_d_food',
    shortName: 'LONDON DRUG',
    fullName: 'LONDON DRUG',
    subtitle: 'Export Audit • P1 → P2 → P3 → P4 → P5',
    sidebarBg: 'bg-indigo-950',
    accentBg: 'bg-indigo-500',
    badgeClass: 'bg-indigo-100 text-indigo-800 border-indigo-200',
    sampleTitle: 'Bộ Chứng Từ Mẫu LONDON DRUG',
    sampleDesc: 'Nạp bộ mẫu EX2611-34 (PO#303549 & #310845, P Inv, Telex HBL, CPTPP CO).',
    sampleButton: 'Nạp Mẫu LONDON DRUG EX2611-34',
    defaultSessionTitle: 'Audit Xuất Khẩu LONDON DRUG • Lô Hàng Mới',
    docSlots: [
      { key: 'contract_word', label: 'Contract (Excel)', hint: 'Contract EX2611-34 London Drugh...xls' },
      { key: 'po_customer', label: 'Purchase Order (PDF)', hint: 'Purchase Order #303549 / #310845 Order.pdf' },
      { key: 'excel_inv_pl', label: 'P Inv (Excel)', hint: 'P Inv EX2611-34.xls' },
      { key: 'commercial_invoice', label: 'Commercial Invoice (PDF)', hint: 'INV EX2611-34.pdf' },
      { key: 'packing_list', label: 'Packing List (PDF)', hint: 'PKL EX2611-34.pdf' },
      { key: 'co', label: 'CO CPTPP (PDF / Excel)', hint: 'CO EX2611-34.pdf' },
      { key: 'bol', label: 'Telex HBL (Bill of Lading)', hint: 'TELEX HBL#VAN112605278.pdf' },
    ],
  },
  loblaw: {
    id: 'loblaw',
    shortName: 'LOBLAW',
    fullName: 'LOBLAWS INC.',
    subtitle: 'Export Audit • P1 → P2 → P3 → P4',
    sidebarBg: 'bg-teal-950',
    accentBg: 'bg-teal-600',
    badgeClass: 'bg-teal-100 text-teal-800 border-teal-200',
    sampleTitle: 'Bộ Chứng Từ Mẫu LOBLAW',
    sampleDesc: 'Nạp bộ mẫu EX2612-11 (PO#488665675635261002, Copy of P Inv, INV, PKL, FCR).',
    sampleButton: 'Nạp Mẫu LOBLAW EX2612-11',
    defaultSessionTitle: 'Audit Xuất Khẩu LOBLAW • Lô Hàng Mới',
    docSlots: [
      { key: 'contract_word', label: 'Contract (Excel)', hint: 'Contract EX2612-11 LOBLAWS...xls' },
      { key: 'excel_inv_pl', label: 'Copy of P Inv (Excel)', hint: 'Copy of P Inv EX2612-11 Loblaws.xls' },
      { key: 'commercial_invoice', label: 'Commercial Invoice (PDF)', hint: 'INV EX2612-11 Loblaws.pdf' },
      { key: 'packing_list', label: 'Packing List (PDF)', hint: 'PKL EX2612-11 Loblaws.pdf' },
      { key: 'bol', label: 'FCR (Forwarder Cargo Receipt)', hint: 'FCR20263543321.pdf' },
    ],
  },
};

export const PARTNER_LIST: PartnerConfig[] = Object.values(PARTNER_CONFIGS);

export function getPartnerConfig(partnerId?: string | null): PartnerConfig {
  const key = (partnerId || 'sam').toLowerCase() as PartnerId;
  return PARTNER_CONFIGS[key] ?? PARTNER_CONFIGS.sam;
}
