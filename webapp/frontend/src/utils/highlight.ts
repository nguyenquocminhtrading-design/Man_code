export type HighlightTone = 'selected' | 'counterpart' | 'neutral';

const MONTHS = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'];

const FIELD_CHECK_ALIASES: Record<string, string[]> = {
  quantity_cases: ['qty', 'quantity', 'quantitycases', 'sl', 'sothung'],
  net_weight_kg: ['nw', 'netweight', 'netwt', 'trongluongtinh'],
  gross_weight_kg: ['gw', 'grossweight', 'grosswt', 'trongluongbi'],
  container_no: ['cntr', 'container', 'containerno', 'so Container'],
  seal_no: ['seal', 'sealno', 'soseal'],
  container_seal_pairs: ['cntr', 'seal', 'container', 'sealno'],
  container_rows: ['cntr', 'seal', 'gw', 'nw', 'qty', 'quantity', 'grossweight', 'netweight'],
  manufacture_date: ['mfg', 'manufacturedate', 'nsx', 'ngaysanxuat'],
  best_before_date: ['bbd', 'bestbefore', 'bestbeforedate', 'hansudung', 'expiry'],
  departure_date: ['dep', 'departure', 'etd', 'etdonboard', 'ngaydi'],
  etd: ['dep', 'etd', 'etdonboard'],
  on_board_date: ['onboard', 'etdonboard', 'onboarddate'],
  invoice_no: ['inv', 'invoiceno', 'invoicenumber', 'soinvoice', 'invoice', 'docno'],
  invoice_date: ['invoicedate', 'ngayinvoice', 'date'],
  contract_no: ['contractno', 'contract', 'docno', 'sohopdong'],
  po_no: ['po', 'ponumber', 'pono', 'po2chieu', 'sopo', 'so'],
  commodity_name: ['commodity', 'nameofcommodity', 'descriptionofgoods', 'tenhang', 'description'],
  total_amount: ['total', 'totalamount', 'totalvalue', 'tongtien', 'amount'],
  unit_price: ['price', 'unitprice', 'dongia'],
  port_of_loading: ['cangxep', 'portofloading', 'pol'],
  port_of_discharge: ['cangdo', 'portofdischarge', 'pod'],
  destination: ['destination', 'diemden', 'cangdo', 'pod'],
  vessel_name: ['vessel', 'oceanvessel', 'tentau', 'meansoftransport', 'vesselvoyage'],
  means_of_transport: ['meansoftransport', 'vessel', 'tentau'],
  phyto_item_name: ['tenhang', 'commodity', 'descriptionofgoods'],
  phyto_net_weight: ['nw', 'netweight'],
  phyto_gross_weight: ['gw', 'grossweight'],
  coa_result: ['coa', 'ketqua'],
  lot_numbers: ['lot', 'lotno', 'lotnumber'],
  lot_rows: ['lot', 'qty', 'quantity', 'mfg', 'bbd'],
  buyer_name: ['buyer', 'consignee', 'nguoimua', 'importer', 'applicant'],
  seller_name: ['seller', 'shipper', 'nguoiban', 'exporter', 'beneficiary'],
  shipper: ['shipper', 'seller'],
  consignee: ['consignee', 'buyer', 'applicant'],
  applicant: ['applicant', 'buyer'],
  carrier: ['carrier'],
  booking_no: ['booking', 'bookingno'],
  hs_code: ['hs', 'hscode'],
};

function stripDiacritics(value: string): string {
  return value
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/đ/g, 'd')
    .replace(/Đ/g, 'D');
}

export function normalizeLabel(value: string): string {
  return stripDiacritics(value).toLowerCase().replace(/[^a-z0-9]/g, '');
}

function normalizeVariant(value: string): string {
  return value.normalize('NFC').replace(/\s+/g, ' ').trim().toLowerCase();
}

function groupThousands(digits: string): string {
  return digits.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
}

function formatWithThousands(value: number, decimals: number): string {
  const fixed = value.toFixed(decimals);
  const [integer, fraction] = fixed.split('.');
  const grouped = groupThousands(integer);
  return fraction ? `${grouped}.${fraction}` : grouped;
}

function addDateVariants(
  year: number,
  month: number,
  day: number,
  add: (term: string) => void,
): void {
  if (
    !Number.isFinite(year) ||
    !Number.isFinite(month) ||
    !Number.isFinite(day) ||
    month < 1 ||
    month > 12 ||
    day < 1 ||
    day > 31
  ) {
    return;
  }
  const monthName = MONTHS[month - 1];
  const dd = String(day).padStart(2, '0');
  const mm = String(month).padStart(2, '0');
  add(`${dd}/${mm}/${year}`);
  add(`${day}/${month}/${year}`);
  add(`${mm}/${dd}/${year}`);
  add(`${month}/${day}/${year}`);
  add(`${dd}-${monthName}-${year}`);
  add(`${dd}/${monthName}/${year}`);
  add(`${day}/${monthName}/${year}`);
  add(`${day} ${monthName} ${year}`);
  add(`${dd} ${monthName} ${year}`);
  add(`${day} ${monthName}., ${year}`);
  add(`${dd} ${monthName}., ${year}`);
  add(`${day} ${monthName}.,${year}`);
  add(`${dd} ${monthName}.,${year}`);
  add(`${day} ${monthName}, ${year}`);
  add(`${dd} ${monthName}, ${year}`);
  add(`${monthName} ${day}, ${year}`);
  add(`${monthName} ${dd}, ${year}`);
  add(`${year}/${mm}/${dd}`);
  add(`${year}-${mm}-${dd}`);
}

function addTrimmedNumberVariants(value: number, add: (term: string) => void): void {
  for (const decimals of [0, 2, 3]) {
    const fixed = value.toFixed(decimals);
    const trimmed = fixed.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '');
    add(trimmed);
    const grouped = formatWithThousands(value, decimals)
      .replace(/(\.\d*?)0+$/, '$1')
      .replace(/\.$/, '');
    add(grouped);
  }
}

function addScalarVariants(value: unknown, add: (term: string) => void): void {
  if (value === null || value === undefined) return;
  if (typeof value === 'number') {
    if (Number.isFinite(value)) {
      add(String(value));
      add(value.toFixed(2));
      add(value.toFixed(3));
      add(formatWithThousands(value, 0));
      add(formatWithThousands(value, 2));
      add(formatWithThousands(value, 3));
      addTrimmedNumberVariants(value, add);
      if (Number.isInteger(value)) {
        add(formatWithThousands(value, 2).replace(/\.00$/, ''));
      }
    }
    return;
  }
  if (typeof value !== 'string') return;
  const raw = value.normalize('NFC').replace(/\s+/g, ' ').trim();
  if (!raw) return;
  add(raw);

  const numericPattern = /^-?\d{1,3}(?:,\d{3})*(?:\.\d+)?$|^-?\d+(?:\.\d+)?$/;
  if (numericPattern.test(raw)) {
    const numberValue = Number(raw.replace(/,/g, ''));
    if (Number.isFinite(numberValue)) {
      add(String(numberValue));
      add(numberValue.toFixed(2));
      add(numberValue.toFixed(3));
      add(formatWithThousands(numberValue, 0));
      add(formatWithThousands(numberValue, 2));
      add(formatWithThousands(numberValue, 3));
      addTrimmedNumberVariants(numberValue, add);
    }
  }

  const ipoMatch = raw.match(/^IPO\s*(\d{8,})$/i);
  if (ipoMatch) {
    add(`IPO${ipoMatch[1]}`);
    add(`IPO ${ipoMatch[1]}`);
  }

  if (/-/.test(raw) && /[A-Za-z]/.test(raw) && /\d/.test(raw) && raw.length <= 30) {
    add(raw.replace(/-/g, ''));
    add(raw.replace(/-/g, ' '));
  }

  const isoDate = raw.match(/^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$/);
  if (isoDate) {
    addDateVariants(Number(isoDate[1]), Number(isoDate[2]), Number(isoDate[3]), add);
  }

  const numericDate = raw.match(/^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$/);
  if (numericDate) {
    const year = Number(numericDate[3]);
    const first = Number(numericDate[1]);
    const second = Number(numericDate[2]);
    addDateVariants(year, second, first, add);
    addDateVariants(year, first, second, add);
  }

  if (raw.includes(' / ')) {
    for (const part of raw.split(' / ')) {
      const trimmed = part.trim();
      if (trimmed.length >= 2) add(trimmed);
    }
  }

  if (/\d/.test(raw)) {
    const words = raw.split(/\s+/).filter(Boolean);
    if (words.length >= 2 && words.length <= 4) {
      for (const word of words) {
        const cleaned = word.replace(/[.,;:]+$/g, '');
        if (cleaned.length >= 3) add(cleaned);
      }
      if (words.length >= 3) {
        add(words.slice(0, 2).join(' ').replace(/[.,;:]+$/g, ''));
      }
    }
  }

  if (/[A-Za-z]/.test(raw) && /[.’'\-–—_]/.test(raw)) {
    add(raw.replace(/[’']/g, "'"));
    add(raw.replace(/[–—]/g, '-'));
    add(raw.replace(/[._-]+/g, ' '));
    add(raw.replace(/[._-]+/g, ''));
  }

  if (raw.includes(', ')) {
    const commaParts = raw.split(/,\s+/).map((part) => part.trim()).filter(Boolean);
    const isNumericList =
      commaParts.length > 1 &&
      commaParts.every((part) => /^-?[\d.,]+$/.test(part));
    if (isNumericList) {
      for (const part of commaParts) addScalarVariants(part, add);
    }
  }
  if (/[;|/]/.test(raw) && !isoDate && !numericDate && !raw.includes(' ')) {
    for (const part of raw.split(/[;|/]+/)) {
      const trimmed = part.trim();
      if (trimmed.length >= 2) add(trimmed);
    }
  }
}

export function buildHighlightVariants(value: unknown): string[] {
  const terms = new Set<string>();
  const add = (term: string) => {
    const normalized = normalizeVariant(term);
    if (normalized.length >= 2 && normalized !== 'thiếu' && normalized !== 'thieu') {
      terms.add(normalized);
    }
  };
  const visit = (item: unknown): void => {
    if (Array.isArray(item)) {
      for (const child of item) visit(child);
      return;
    }
    if (typeof item === 'object' && item !== null) {
      for (const child of Object.values(item)) visit(child);
      return;
    }
    addScalarVariants(item, add);
  };
  visit(value);
  return [...terms].sort((a, b) => b.length - a.length);
}

function splitNumberSafeCommas(text: string): string[] {
  const parts = text
    .split(/,\s+/)
    .map((part) => part.trim())
    .filter(Boolean);
  if (
    parts.length > 1 &&
    parts.every((part) => /^-?[\d.,]+$/.test(part))
  ) {
    return parts;
  }
  return [text.trim()].filter(Boolean);
}

export function parseCheckLabelValues(text?: string | null): Record<string, string[]> {
  const result: Record<string, string[]> = {};
  if (!text) return result;
  const pattern = /(^|[\|,;\n]\s*)([^=|;,\n]{1,80}?)\s*[=:]\s*/g;
  const matches: Array<{ start: number; label: string; valueStart: number }> = [];
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(text)) !== null) {
    const label = match[2]?.trim();
    if (!label) continue;
    matches.push({
      start: match.index,
      label,
      valueStart: pattern.lastIndex,
    });
  }
  for (let index = 0; index < matches.length; index += 1) {
    const current = matches[index];
    const next = matches[index + 1];
    const valueEnd = next ? next.start : text.length;
    const rawValue = text
      .slice(current.valueStart, valueEnd)
      .replace(/[\s|;,]+$/g, '')
      .trim();
    if (!rawValue) continue;
    const key = normalizeLabel(current.label);
    if (!key) continue;
    result[key] = [...(result[key] ?? []), rawValue];
  }
  return result;
}

function fieldAliases(fieldKey: string): Set<string> {
  return new Set(
    [...(FIELD_CHECK_ALIASES[fieldKey] ?? []), fieldKey].map(normalizeLabel),
  );
}

function labelMatchesAliases(label: string, aliases: Set<string>): boolean {
  if (aliases.has(label)) return true;
  for (const alias of aliases) {
    if (alias.length >= 3 && (label.includes(alias) || alias.includes(label))) {
      return true;
    }
    if (alias.length === 2 && label.startsWith(alias)) {
      return true;
    }
  }
  return false;
}

export function checkTextHasFieldLabel(
  checkText: string | undefined,
  fieldKey: string,
): boolean {
  if (!checkText) return false;
  const labelValues = parseCheckLabelValues(checkText);
  const aliases = fieldAliases(fieldKey);
  return Object.keys(labelValues).some((label) =>
    labelMatchesAliases(label, aliases),
  );
}

export function counterpartVariantsForField(
  checkText: string | undefined,
  fieldKey: string,
  fallbackToCheckTerms = true,
): string[] {
  if (!checkText) return [];
  const labelValues = parseCheckLabelValues(checkText);
  const aliases = fieldAliases(fieldKey);
  const matchedValues: string[] = [];
  for (const [label, values] of Object.entries(labelValues)) {
    if (labelMatchesAliases(label, aliases)) {
      matchedValues.push(...values);
    }
  }
  if (!matchedValues.length) {
    return fallbackToCheckTerms ? extractHighlightTerms(checkText) : [];
  }
  const terms = new Set<string>();
  for (const value of matchedValues) {
    for (const variant of buildHighlightVariants(value)) terms.add(variant);
  }
  return [...terms].sort((a, b) => b.length - a.length);
}

export function extractHighlightTerms(text?: string | null): string[] {
  if (!text) return [];
  const terms = new Set<string>();
  const addValue = (value: string) => {
    for (const variant of buildHighlightVariants(value)) terms.add(variant);
  };

  const labelValues = parseCheckLabelValues(text);
  for (const values of Object.values(labelValues)) {
    for (const value of values) {
      for (const part of splitNumberSafeCommas(value)) addValue(part);
    }
  }

  for (const segment of text.split(/[|;\n]+/)) {
    const cleaned = segment
      .trim()
      .replace(/^[^=:]{1,60}?[=:]\s*/, '')
      .trim();
    if (!cleaned) continue;
    for (const part of splitNumberSafeCommas(cleaned)) addValue(part);
  }
  return [...terms].sort((a, b) => b.length - a.length);
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

export function findMatchRanges(
  text: string,
  variants: string[],
): Array<[number, number]> {
  if (!text || !variants.length) return [];
  const ranges: Array<[number, number]> = [];
  for (const variant of variants) {
    const normalized = variant.trim();
    if (normalized.length < 2) continue;
    const escaped = normalized
      .split(/\s+/)
      .map(escapeRegExp)
      .join('\\s+');
    const numericLike = /^[\d.,-]+$/.test(normalized);
    const source = numericLike
      ? `(?<!\\d)${escaped}(?!\\d)`
      : escaped;
    let regex: RegExp;
    try {
      regex = new RegExp(source, 'gi');
    } catch {
      continue;
    }
    let match: RegExpExecArray | null;
    while ((match = regex.exec(text)) !== null) {
      if (!match[0]) {
        regex.lastIndex += 1;
        continue;
      }
      ranges.push([match.index, match.index + match[0].length]);
    }
  }
  if (!ranges.length) return [];
  ranges.sort((a, b) => a[0] - b[0] || b[1] - a[1]);
  const merged: Array<[number, number]> = [];
  for (const range of ranges) {
    const previous = merged[merged.length - 1];
    if (previous && range[0] <= previous[1]) {
      previous[1] = Math.max(previous[1], range[1]);
    } else {
      merged.push([range[0], range[1]]);
    }
  }
  return merged;
}

export function matchesAnyVariant(text: string, variants: string[]): boolean {
  return findMatchRanges(text, variants).length > 0;
}

export function escapeHtml(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

export function markInlineStyle(tone: HighlightTone): string {
  const colors: Record<HighlightTone, { bg: string; ring: string }> = {
    selected: { bg: '#bfdbfe', ring: '#60a5fa' },
    counterpart: { bg: '#fde68a', ring: '#f59e0b' },
    neutral: { bg: '#fde68a', ring: '#f59e0b' },
  };
  const color = colors[tone];
  return `background-color:${color.bg};color:#0f172a;font-weight:700;border-radius:2px;padding:0 2px;box-shadow:inset 0 0 0 1px ${color.ring};`;
}

export function markClassName(tone: HighlightTone): string {
  if (tone === 'selected') {
    return 'rounded bg-blue-200 px-0.5 font-bold text-slate-950 ring-1 ring-blue-400';
  }
  return 'rounded bg-amber-200 px-0.5 font-bold text-slate-950 ring-1 ring-amber-400';
}

export function renderHighlightedHtml(
  text: string,
  variants: string[],
  tone: HighlightTone,
): string {
  const ranges = findMatchRanges(text, variants);
  if (!ranges.length) return escapeHtml(text);
  let html = '';
  let cursor = 0;
  for (const [start, end] of ranges) {
    if (start > cursor) html += escapeHtml(text.slice(cursor, start));
    html += `<mark style="${markInlineStyle(tone)}">${escapeHtml(text.slice(start, end))}</mark>`;
    cursor = end;
  }
  if (cursor < text.length) html += escapeHtml(text.slice(cursor));
  return html;
}

const FIELD_CONTEXT_KEYWORDS: Record<string, string[]> = {
  quantity_cases: ['QUANTITY', 'QTY', 'CARTON', 'CASE', 'BAG', 'PACK'],
  net_weight_kg: ['N.W', 'NET WEIGHT', 'NET WT', 'NET'],
  gross_weight_kg: ['G.W', 'GROSS WEIGHT', 'GROSS WT', 'GROSS'],
  container_no: ['CONTAINER', 'CNTR', "CON'T", 'CONT NO'],
  seal_no: ['SEAL'],
  container_seal_pairs: ['CONTAINER', 'CNTR', 'SEAL'],
  container_rows: ['CONTAINER', 'CNTR', 'SEAL', 'N.W', 'G.W', 'QUANTITY', 'QTY'],
  manufacture_date: ['MFG', 'MANUFACTURE', 'PRODUCT DATE', 'NSX'],
  best_before_date: ['BBD', 'BEST BEFORE', 'EXPIRY'],
  departure_date: ['ETD', 'DEPARTURE', 'SAILING', 'ONBOARD', 'DEP'],
  etd: ['ETD', 'DEPARTURE', 'SAILING'],
  invoice_no: ['INVOICE', 'INV'],
  invoice_date: ['INVOICE DATE', 'DATE'],
  contract_no: ['CONTRACT', 'DOC NO'],
  po_no: ['PO', 'P.O', 'PURCHASE ORDER'],
  commodity_name: ['DESCRIPTION', 'COMMODITY', 'GOODS', 'NAME OF'],
  total_amount: ['TOTAL AMOUNT', 'TOTAL VALUE', 'TOTAL', 'AMOUNT'],
  unit_price: ['UNIT PRICE', 'PRICE', 'USD/CASE', 'USD/CARTON'],
  port_of_loading: ['PORT OF LOADING', 'PLACE OF RECEIPT'],
  port_of_discharge: ['PORT OF DISCHARGE', 'DISCHARGE'],
  destination: ['DESTINATION', 'PLACE OF DELIVERY', 'DISCHARGE'],
  vessel_name: ['VESSEL', 'OCEAN VESSEL', 'MEANS OF TRANSPORT'],
  means_of_transport: ['MEANS OF TRANSPORT', 'VESSEL'],
  phyto_item_name: ['DESCRIPTION', 'NAME OF'],
  lot_numbers: ['LOT', 'BATCH'],
  lot_rows: ['LOT', 'BATCH', 'MFG', 'BBD'],
  buyer_name: ['BUYER', 'CONSIGNEE', 'APPLICANT', 'IMPORTER'],
  seller_name: ['SELLER', 'SHIPPER', 'EXPORTER', 'BENEFICIARY'],
};

export function fieldContextKeywords(fieldKey?: string): string[] {
  if (!fieldKey) return [];
  return FIELD_CONTEXT_KEYWORDS[fieldKey] ?? [];
}

export function fieldContextScore(
  text: string | undefined,
  fieldKey: string | undefined,
  preferTotal = false,
): number {
  if (!text) return 0;
  const upper = text.toUpperCase();
  let score = 0;
  for (const keyword of fieldContextKeywords(fieldKey)) {
    if (upper.includes(keyword.toUpperCase())) score += 10;
  }
  if (preferTotal && /\bTOTAL\b|\bTONG CONG\b|\bTỔNG CỘNG\b/i.test(text)) {
    score += 5;
  }
  return score;
}

export function fieldLeafKey(path: string): string {
  const lastSegment = path.split('.').pop() ?? path;
  return lastSegment.replace(/\[\d+\]/g, '');
}

export function renderRangesHtml(
  text: string,
  ranges: Array<[number, number]>,
  tone: HighlightTone,
): string {
  if (!ranges.length) return escapeHtml(text);
  let html = '';
  let cursor = 0;
  for (const [start, end] of ranges) {
    if (start > cursor) html += escapeHtml(text.slice(cursor, start));
    html += `<mark style="${markInlineStyle(tone)}">${escapeHtml(text.slice(start, end))}</mark>`;
    cursor = end;
  }
  if (cursor < text.length) html += escapeHtml(text.slice(cursor));
  return html;
}
