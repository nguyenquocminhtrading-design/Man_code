import { useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  Code2,
  Edit3,
  ExternalLink,
  Loader2,
  Lock,
  Maximize2,
  Move,
  Play,
  RotateCcw,
  Save,
  Table2,
  X,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';
import { renderAsync } from 'docx-preview';
import { Document as PdfDocument, Page, pdfjs } from 'react-pdf';
import 'react-pdf/dist/Page/AnnotationLayer.css';
import 'react-pdf/dist/Page/TextLayer.css';
import { api } from '../api/client';
import type { AuditCheck, CheckStatus, SessionDetail } from '../types/audit';
import {
  buildHighlightVariants,
  checkTextHasFieldLabel,
  escapeHtml,
  extractHighlightTerms,
  fieldContextScore,
  fieldLeafKey,
  findMatchRanges,
  markClassName,
  markInlineStyle,
  matchesAnyVariant,
  renderHighlightedHtml,
  renderRangesHtml,
  type HighlightTone,
} from '../utils/highlight';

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

function cleanJsonNumber(_key: string, value: unknown): unknown {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return Number(value.toPrecision(12));
  }
  return value;
}

function formatPreviewValue(value: unknown): string {
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return String(value);
    return String(Number.isInteger(value) ? value : Number(value.toPrecision(12)));
  }
  if (Array.isArray(value)) {
    return value
      .map((item) => {
        if (typeof item === 'number') return formatPreviewValue(item);
        if (typeof item === 'object' && item !== null) {
          return JSON.stringify(item, cleanJsonNumber);
        }
        return String(item);
      })
      .join(', ');
  }
  if (typeof value === 'object' && value !== null) {
    return JSON.stringify(value, cleanJsonNumber);
  }
  return String(value);
}

type HighlightMode = 'none' | 'neutral' | 'selected' | 'counterpart';

interface FieldSelection {
  side: 'A' | 'B';
  key: string;
  path: string;
  value: unknown;
  displayValue: string;
  filename?: string;
}

interface ExtractedDisplayRow {
  key: string;
  fieldKey: string;
  path: string;
  label: string;
  value: unknown;
  displayValue: string;
  depth: number;
}

function highlightTone(mode: HighlightMode): HighlightTone {
  if (mode === 'selected') return 'selected';
  if (mode === 'counterpart') return 'counterpart';
  return 'neutral';
}

function flattenExtractedRows(extracted: Record<string, unknown>): ExtractedDisplayRow[] {
  const rows: ExtractedDisplayRow[] = [];
  for (const [key, value] of Object.entries(extracted)) {
    if (
      key === 'parse_warnings' ||
      value === '' ||
      value === null ||
      value === undefined ||
      (Array.isArray(value) && value.length === 0)
    ) {
      continue;
    }
    const baseLabel = key.replace(/_/g, ' ');
    if (
      Array.isArray(value) &&
      value.some((item) => typeof item === 'object' && item !== null)
    ) {
      rows.push({
        key,
        fieldKey: key,
        path: key,
        label: baseLabel,
        value,
        displayValue: formatPreviewValue(value),
        depth: 0,
      });
      value.forEach((item, index) => {
        if (typeof item !== 'object' || item === null) return;
        for (const [subKey, subValue] of Object.entries(item as Record<string, unknown>)) {
          if (subValue === '' || subValue === null || subValue === undefined) continue;
          rows.push({
            key: `${key}[${index}].${subKey}`,
            fieldKey: subKey,
            path: `${key}[${index}].${subKey}`,
            label: `${index + 1}. ${subKey.replace(/_/g, ' ')}`,
            value: subValue,
            displayValue: formatPreviewValue(subValue),
            depth: 1,
          });
        }
      });
    } else {
      rows.push({
        key,
        fieldKey: key,
        path: key,
        label: baseLabel,
        value,
        displayValue: formatPreviewValue(value),
        depth: 0,
      });
    }
  }
  return rows;
}

function splitSourceFiles(value?: string | null): string[] {
  return (value ?? '')
    .split(';')
    .map((name) => name.trim())
    .filter(
      (name) =>
        Boolean(name) &&
        !name.startsWith('Thiếu file') &&
        name !== 'Không có file đối chiếu',
    );
}

function pickPreviewFile(
  candidates: string[],
  documents: SessionDetail['documents'],
  targetVariants: string[],
): string {
  if (!candidates.length) return '';
  if (targetVariants.length) {
    const matched = candidates.find((name) => {
      const document = documents.find((item) => item.filename === name);
      if (!document) return false;
      return matchesAnyVariant(JSON.stringify(document.extracted ?? {}), targetVariants);
    });
    if (matched) return matched;
  }
  return candidates[0];
}

const SEMANTIC_FIELD_ALIASES: Record<string, string[]> = {
  shipper: ['shipper', 'seller_name'],
  seller_name: ['seller_name', 'shipper'],
  consignee: ['consignee', 'buyer_name'],
  buyer_name: ['buyer_name', 'consignee'],
  departure_date: ['departure_date', 'etd', 'on_board_date'],
  etd: ['etd', 'departure_date', 'on_board_date'],
  on_board_date: ['on_board_date', 'departure_date', 'etd'],
  vessel_name: ['vessel_name', 'means_of_transport'],
  means_of_transport: ['means_of_transport', 'vessel_name'],
  port_of_discharge: ['port_of_discharge', 'place_of_delivery', 'destination'],
  destination: ['destination', 'port_of_discharge', 'place_of_delivery'],
  place_of_delivery: ['place_of_delivery', 'port_of_discharge', 'destination'],
  port_of_loading: ['port_of_loading', 'destination'],
};

function collectScalarValues(value: unknown, output: unknown[]): void {
  if (value === null || value === undefined || value === '') return;
  if (typeof value === 'string' || typeof value === 'number') {
    output.push(value);
    return;
  }
  if (Array.isArray(value)) {
    for (const item of value) collectScalarValues(item, output);
    return;
  }
  if (typeof value === 'object') {
    for (const item of Object.values(value as Record<string, unknown>)) {
      collectScalarValues(item, output);
    }
  }
}

function getValueByPath(root: unknown, path: string): unknown {
  const segments = path
    .replace(/\[(\d+)\]/g, '.$1')
    .split('.')
    .map((segment) => segment.trim())
    .filter(Boolean);
  let current: unknown = root;
  for (const segment of segments) {
    if (Array.isArray(current)) {
      const index = Number(segment);
      if (!Number.isInteger(index)) return undefined;
      current = current[index];
    } else if (typeof current === 'object' && current !== null) {
      current = (current as Record<string, unknown>)[segment];
    } else {
      return undefined;
    }
    if (current === undefined || current === null) return undefined;
  }
  return current;
}

function collectValuesByKey(
  value: unknown,
  keys: Set<string>,
  output: unknown[],
): void {
  if (Array.isArray(value)) {
    for (const item of value) collectValuesByKey(item, keys, output);
    return;
  }
  if (typeof value !== 'object' || value === null) return;
  for (const [key, child] of Object.entries(value as Record<string, unknown>)) {
    if (keys.has(key)) collectScalarValues(child, output);
    collectValuesByKey(child, keys, output);
  }
}

function getDocumentFieldValues(
  document: SessionDetail['documents'][number] | undefined,
  path: string,
  fieldKey: string,
): unknown[] {
  if (!document) return [];
  const extracted = (document.extracted ?? {}) as Record<string, unknown>;
  const aliases = new Set(SEMANTIC_FIELD_ALIASES[fieldKey] ?? [fieldKey]);
  const values: unknown[] = [];
  const direct = getValueByPath(extracted, path);
  if (direct !== undefined && direct !== null && direct !== '') {
    collectScalarValues(direct, values);
  }
  if (!path.includes('[')) {
    for (const alias of aliases) {
      if (alias in extracted) collectScalarValues(extracted[alias], values);
    }
  }
  if (!values.length) {
    collectValuesByKey(extracted, aliases, values);
  }
  return [
    ...new Map(
      values
        .filter((item) => item !== null && item !== undefined && item !== '')
        .map((item) => [String(item), item]),
    ).values(),
  ];
}

function pickCounterpartFileForField(
  candidates: string[],
  documents: SessionDetail['documents'],
  field: FieldSelection,
): string {
  if (!candidates.length) return '';
  const targetVariants = buildHighlightVariants(field.value);
  const clickedText = formatPreviewValue(field.value);
  let bestName = candidates[0];
  let bestScore = 0;
  for (const name of candidates) {
    const document = documents.find((item) => item.filename === name);
    if (!document) continue;
    const values = getDocumentFieldValues(document, field.path, field.key);
    let score = 0;
    if (values.length) {
      score += 5;
      const valuesText = values.map((item) => formatPreviewValue(item)).join(' | ');
      if (
        matchesAnyVariant(valuesText, targetVariants) ||
        matchesAnyVariant(clickedText, buildHighlightVariants(values))
      ) {
        score += 20;
      } else if (
        matchesAnyVariant(JSON.stringify(document.extracted ?? {}), targetVariants)
      ) {
        score += 10;
      }
    }
    if (score > bestScore) {
      bestScore = score;
      bestName = name;
    }
  }
  return bestName;
}

function scrollHighlightIntoView(mark: HTMLElement, viewport: HTMLElement | null): void {
  if (!viewport) return;
  const markRect = mark.getBoundingClientRect();
  const viewportRect = viewport.getBoundingClientRect();
  if (
    markRect.top < viewportRect.top ||
    markRect.bottom > viewportRect.bottom ||
    markRect.left < viewportRect.left ||
    markRect.right > viewportRect.right
  ) {
    viewport.scrollTop +=
      markRect.top - viewportRect.top - viewport.clientHeight / 2 + markRect.height / 2;
    viewport.scrollLeft +=
      markRect.left - viewportRect.left - viewport.clientWidth / 2 + markRect.width / 2;
  }
}

interface WorkbookSheetPreview {
  name: string;
  rows: unknown[][];
}

interface WorkbookPreview {
  sheets: WorkbookSheetPreview[];
  truncated?: boolean;
  row_limit?: number | null;
  column_limit?: number | null;
}

const PREVIEW_ROWS_PER_PAGE = 200;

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

function SpreadsheetPreview({
  workbook,
  highlightVariants,
  highlightMode,
  selectionNonce,
  fieldKey,
  preferTotal = false,
}: {
  workbook: WorkbookPreview;
  highlightVariants: string[];
  highlightMode: HighlightMode;
  selectionNonce: number;
  fieldKey?: string;
  preferTotal?: boolean;
}) {
  const [selectedSheet, setSelectedSheet] = useState(workbook.sheets[0]?.name ?? '');
  const [page, setPage] = useState(1);
  const tableWrapRef = useRef<HTMLDivElement>(null);
  const highlightKey = highlightVariants.join('\u0001');
  const tone = highlightTone(highlightMode);

  const matchSummary = useMemo<{
    bestBySheet: Record<string, { rowIndex: number; columnIndex: number; score: number }>;
    best: { sheet: string; rowIndex: number; columnIndex: number; score: number } | null;
    count: number;
  }>(() => {
    const bestBySheet: Record<
      string,
      { rowIndex: number; columnIndex: number; score: number }
    > = {};
    let best: { sheet: string; rowIndex: number; columnIndex: number; score: number } | null =
      null;
    let count = 0;
    if (highlightVariants.length) {
      for (const sheetItem of workbook.sheets) {
        for (let rowIndex = 0; rowIndex < sheetItem.rows.length; rowIndex += 1) {
          const row = sheetItem.rows[rowIndex] ?? [];
          for (let columnIndex = 0; columnIndex < row.length; columnIndex += 1) {
            const cellText = formatPreviewValue(row[columnIndex] ?? '');
            if (!matchesAnyVariant(cellText, highlightVariants)) continue;
            count += 1;
            const columnContext: string[] = [];
            for (
              let headerRow = Math.max(0, rowIndex - 50);
              headerRow <= rowIndex;
              headerRow += 1
            ) {
              const headerCell = sheetItem.rows[headerRow]?.[columnIndex];
              if (headerCell !== undefined && headerCell !== null && headerCell !== '') {
                columnContext.push(formatPreviewValue(headerCell));
              }
            }
            const rowContext = row.map((value) => formatPreviewValue(value ?? '')).join(' ');
            const score =
              fieldContextScore(columnContext.join(' '), fieldKey, preferTotal) +
              fieldContextScore(rowContext, fieldKey, preferTotal);
            const existingSheet = bestBySheet[sheetItem.name];
            if (!existingSheet || score > existingSheet.score) {
              bestBySheet[sheetItem.name] = { rowIndex, columnIndex, score };
            }
            if (
              !best ||
              score > best.score ||
              (score === best.score && sheetItem.name === selectedSheet && best.sheet !== selectedSheet)
            ) {
              best = { sheet: sheetItem.name, rowIndex, columnIndex, score };
            }
          }
        }
      }
    }
    return { bestBySheet, best, count };
  }, [workbook, highlightKey, fieldKey, preferTotal]);
  const currentSheetRef = useRef(selectedSheet);
  currentSheetRef.current = selectedSheet;

  useEffect(() => {
    setSelectedSheet(workbook.sheets[0]?.name ?? '');
    setPage(1);
  }, [workbook]);

  useEffect(() => {
    const currentBest = matchSummary.bestBySheet[currentSheetRef.current];
    const target =
      currentBest &&
      (!matchSummary.best || currentBest.score >= matchSummary.best.score)
        ? { ...currentBest, sheet: currentSheetRef.current }
        : matchSummary.best;
    if (!target) return;
    setSelectedSheet(target.sheet);
    setPage(Math.floor(target.rowIndex / PREVIEW_ROWS_PER_PAGE) + 1);
  }, [matchSummary, selectionNonce]);

  useEffect(() => {
    if (!highlightVariants.length) return;
    const frame = window.requestAnimationFrame(() => {
      const wrap = tableWrapRef.current;
      if (!wrap) return;
      const sheetBest = matchSummary.bestBySheet[selectedSheet];
      const targetBest = sheetBest
        ? { ...sheetBest, sheet: selectedSheet }
        : matchSummary.best;
      let cell: HTMLElement | null = null;
      if (targetBest && targetBest.sheet === selectedSheet) {
        cell = wrap.querySelector<HTMLElement>(
          `[data-highlight-match="true"][data-cell-row="${targetBest.rowIndex}"][data-cell-col="${targetBest.columnIndex}"]`,
        );
      }
      if (!cell) {
        cell = wrap.querySelector<HTMLElement>('[data-highlight-match="true"]');
      }
      if (cell) scrollHighlightIntoView(cell, wrap);
    });
    return () => window.cancelAnimationFrame(frame);
  }, [selectedSheet, page, highlightKey, workbook, selectionNonce, matchSummary]);

  const sheet = workbook.sheets.find((item) => item.name === selectedSheet) ?? workbook.sheets[0];
  if (!sheet) return <p className="p-3 text-xs text-amber-800">Không có worksheet để xem.</p>;

  const columnCount = sheet.rows.reduce((max, row) => Math.max(max, row.length), 0);
  const totalRows = sheet.rows.length;
  const totalPages = Math.max(1, Math.ceil(totalRows / PREVIEW_ROWS_PER_PAGE));
  const currentPage = Math.min(page, totalPages);
  const startRow = (currentPage - 1) * PREVIEW_ROWS_PER_PAGE;
  const visibleRows = sheet.rows.slice(startRow, startRow + PREVIEW_ROWS_PER_PAGE);
  const headerRow = sheet.rows[0] ?? [];
  const cellHighlightClass =
    tone === 'selected'
      ? 'bg-blue-200 font-bold text-slate-950 ring-1 ring-inset ring-blue-400'
      : 'bg-amber-200 font-bold text-slate-950 ring-1 ring-inset ring-amber-400';

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        {workbook.sheets.length > 1 ? (
          <label className="flex items-center gap-2 text-[10px] font-semibold text-slate-600">
            Sheet
            <select
              value={sheet.name}
              onChange={(event) => {
                setSelectedSheet(event.target.value);
                setPage(1);
              }}
              className="rounded border border-slate-300 px-2 py-1"
            >
              {workbook.sheets.map((item) => <option key={item.name} value={item.name}>{item.name}</option>)}
            </select>
          </label>
        ) : <span />}
        {totalPages > 1 && (
          <div className="flex items-center gap-1.5 text-[10px] text-slate-600">
            <button
              type="button"
              disabled={currentPage <= 1}
              onClick={() => setPage((value) => Math.max(1, value - 1))}
              className="rounded border border-slate-300 bg-white px-2 py-1 disabled:opacity-40"
            >
              Trang trước
            </button>
            <span>{currentPage} / {totalPages}</span>
            <button
              type="button"
              disabled={currentPage >= totalPages}
              onClick={() => setPage((value) => Math.min(totalPages, value + 1))}
              className="rounded border border-slate-300 bg-white px-2 py-1 disabled:opacity-40"
            >
              Trang sau
            </button>
          </div>
        )}
      </div>
      {highlightVariants.length > 0 && (
        <p className="text-[10px] font-semibold text-dof-navy">
          {matchSummary.count > 0
            ? `Đã tô ${matchSummary.count} ô khớp và tự chuyển tới sheet/trang chứa giá trị.`
            : 'Không tìm thấy giá trị khớp trong bảng tính.'}
        </p>
      )}
      <div ref={tableWrapRef} className="max-h-[28rem] overflow-auto rounded border border-slate-300">
        <table className="min-w-full border-collapse text-[10px]">
          <thead className="sticky top-0 z-10 bg-slate-100">
            <tr>
              <th className="sticky left-0 border border-slate-300 bg-slate-100 px-2 py-1 text-slate-500">#</th>
              {Array.from({ length: columnCount }, (_, index) => (
                <th key={index} className="min-w-20 border border-slate-300 px-2 py-1 text-slate-500">
                  {columnName(index)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visibleRows.map((row, rowIndex) => (
              <tr key={startRow + rowIndex} className="odd:bg-white even:bg-slate-50">
                <th className="sticky left-0 border border-slate-200 bg-slate-100 px-2 py-1 font-normal text-slate-500">
                  {startRow + rowIndex + 1}
                </th>
                {Array.from({ length: columnCount }, (_, columnIndex) => {
                  const displayValue = formatPreviewValue(row[columnIndex] ?? '');
                  const matched = matchesAnyVariant(displayValue, highlightVariants);
                  return (
                    <td
                      key={columnIndex}
                      data-highlight-match={matched ? 'true' : undefined}
                      data-cell-row={matched ? startRow + rowIndex : undefined}
                      data-cell-col={matched ? columnIndex : undefined}
                      className={`max-w-64 border border-slate-200 px-2 py-1 align-top ${
                        matched ? cellHighlightClass : ''
                      }`}
                    >
                      {displayValue}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-[10px] text-slate-500">
        {headerRow.length > 0 ? 'Hiển thị nội dung ô để đối chiếu; ' : ''}
        toàn bộ {totalRows} hàng × {columnCount} cột (không cắt dữ liệu). Định dạng trang tính có thể khác Excel.
      </p>
    </div>
  );
}

function applyDocxHighlights(
  container: HTMLElement,
  variants: string[],
  tone: HighlightTone,
): void {
  container.querySelectorAll('mark[data-highlight-mark="true"]').forEach((mark) => {
    const textNode = document.createTextNode(mark.textContent ?? '');
    mark.replaceWith(textNode);
  });
  container.normalize();
  if (!variants.length) return;

  const blocks = Array.from(container.querySelectorAll<HTMLElement>('p, li, td, th')).filter(
    (block) => !block.querySelector('p, li, td, th'),
  );
  const roots: HTMLElement[] = blocks.length ? blocks : [container];
  for (const block of roots) {
    const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT);
    const textNodes: Array<{ node: Text; start: number; end: number }> = [];
    let combined = '';
    while (walker.nextNode()) {
      const node = walker.currentNode as Text;
      if (!node.textContent || (node.parentElement && node.parentElement.closest('mark'))) {
        continue;
      }
      const start = combined.length;
      combined += node.textContent;
      textNodes.push({ node, start, end: combined.length });
    }
    if (!combined) continue;
    const ranges = findMatchRanges(combined, variants);
    if (!ranges.length) continue;
    for (const entry of textNodes) {
      const text = entry.node.textContent ?? '';
      const localRanges = ranges
        .filter(([start, end]) => end > entry.start && start < entry.end)
        .map(([start, end]) => [
          Math.max(0, start - entry.start),
          Math.min(text.length, end - entry.start),
        ] as [number, number])
        .sort((a, b) => a[0] - b[0]);
      if (!localRanges.length) continue;
      const fragment = document.createDocumentFragment();
      let cursor = 0;
      for (const [start, end] of localRanges) {
        if (start > cursor) {
          fragment.append(document.createTextNode(text.slice(cursor, start)));
        }
        const mark = document.createElement('mark');
        mark.setAttribute('data-highlight-mark', 'true');
        mark.className = markClassName(tone);
        mark.textContent = text.slice(start, end);
        fragment.append(mark);
        cursor = end;
      }
      if (cursor < text.length) {
        fragment.append(document.createTextNode(text.slice(cursor)));
      }
      entry.node.parentNode?.replaceChild(fragment, entry.node);
    }
  }
}

function DocxPreview({
  url,
  zoom,
  highlightVariants,
  highlightMode,
  selectionNonce,
  fieldKey,
  preferTotal = false,
}: {
  url: string;
  zoom: number;
  highlightVariants: string[];
  highlightMode: HighlightMode;
  selectionNonce: number;
  fieldKey?: string;
  preferTotal?: boolean;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [error, setError] = useState('');
  const [renderedVersion, setRenderedVersion] = useState(0);
  const highlightKey = highlightVariants.join('\u0001');
  const tone = highlightTone(highlightMode);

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
      .then((blob) =>
        renderAsync(blob, container, undefined, { breakPages: true }).then(() => {
          setRenderedVersion((value) => value + 1);
        })
      )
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

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    applyDocxHighlights(container, highlightVariants, tone);
    const frame = window.requestAnimationFrame(() => {
      const marks = Array.from(
        container.querySelectorAll<HTMLElement>('mark[data-highlight-mark="true"]'),
      );
      if (!marks.length) return;
      let targetMark = marks[0];
      let bestScore = -1;
      for (const mark of marks) {
        const contextElement =
          mark.closest('tr') ??
          mark.closest('p, li, td, th') ??
          mark.parentElement ??
          container;
        const score = fieldContextScore(
          contextElement.textContent ?? '',
          fieldKey,
          preferTotal,
        );
        if (score > bestScore) {
          bestScore = score;
          targetMark = mark;
        }
      }
      const viewport = container.closest<HTMLElement>('[data-preview-viewport="true"]');
      scrollHighlightIntoView(targetMark, viewport);
    });
    return () => window.cancelAnimationFrame(frame);
  }, [highlightKey, highlightMode, renderedVersion, selectionNonce, fieldKey, preferTotal]);

  return error ? (
    <p className="p-3 text-xs text-amber-800">{error}</p>
  ) : (
    <div
      style={{
        transform: `scale(${zoom})`,
        transformOrigin: 'top left',
        width: `${Math.round(100 / zoom)}%`,
      }}
    >
      <div ref={containerRef} className="docx-preview p-2" />
    </div>
  );
}

function mapRangesToPdfItems(
  items: string[],
  variants: string[],
  separator: '' | ' ',
): Record<number, Array<[number, number]>> | null {
  const combined = items.join(separator);
  const ranges = findMatchRanges(combined, variants);
  if (!ranges.length) return null;
  const result: Record<number, Array<[number, number]>> = {};
  let offset = 0;
  items.forEach((item, index) => {
    const start = offset;
    const end = offset + item.length;
    const localRanges: Array<[number, number]> = [];
    for (const [rangeStart, rangeEnd] of ranges) {
      if (rangeEnd <= start || rangeStart >= end) continue;
      const localStart = Math.max(0, rangeStart - start);
      const localEnd = Math.min(item.length, rangeEnd - start);
      if (localEnd > localStart) localRanges.push([localStart, localEnd]);
    }
    if (localRanges.length) result[index] = localRanges;
    offset = end + separator.length;
  });
  return Object.keys(result).length ? result : null;
}

interface OcrWordBox {
  text: string;
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

interface OcrLine {
  text: string;
  words: OcrWordBox[];
}

interface OcrBoxesResponse {
  page?: number;
  page_count?: number;
  lines: OcrLine[];
}

interface OcrMark {
  left: number;
  top: number;
  width: number;
  height: number;
}

function mapRangesToOcrMarks(lines: OcrLine[], variants: string[]): OcrMark[] {
  const marks: OcrMark[] = [];
  for (const line of lines) {
    if (!line.words?.length) continue;
    let offset = 0;
    const wordRanges: Array<{ word: OcrWordBox; start: number; end: number }> = [];
    const parts: string[] = [];
    for (const word of line.words) {
      if (offset > 0) offset += 1;
      wordRanges.push({ word, start: offset, end: offset + word.text.length });
      parts.push(word.text);
      offset += word.text.length;
    }
    const combined = parts.join(' ');
    const ranges = findMatchRanges(combined, variants);
    if (!ranges.length) continue;
    for (const [start, end] of ranges) {
      const hitWords = wordRanges
        .filter((entry) => entry.end > start && entry.start < end)
        .map((entry) => entry.word);
      if (!hitWords.length) continue;
      const x0 = Math.min(...hitWords.map((word) => word.x0));
      const y0 = Math.min(...hitWords.map((word) => word.y0));
      const x1 = Math.max(...hitWords.map((word) => word.x1));
      const y1 = Math.max(...hitWords.map((word) => word.y1));
      marks.push({
        left: x0 * 100,
        top: y0 * 100,
        width: Math.max(0.5, (x1 - x0) * 100),
        height: Math.max(0.5, (y1 - y0) * 100),
      });
    }
  }
  return marks;
}

function ocrMarkStyle(tone: HighlightTone): CSSProperties {
  const colors: Record<HighlightTone, { background: string; border: string }> = {
    selected: { background: 'rgba(147, 197, 253, 0.45)', border: '#3b82f6' },
    counterpart: { background: 'rgba(253, 230, 138, 0.5)', border: '#f59e0b' },
    neutral: { background: 'rgba(253, 230, 138, 0.5)', border: '#f59e0b' },
  };
  return {
    backgroundColor: colors[tone].background,
    boxShadow: `inset 0 0 0 1.5px ${colors[tone].border}`,
  };
}

interface OriginalDocumentPreviewProps {
  sessionId: string;
  document: SessionDetail['documents'][number];
  highlightVariants: string[];
  highlightMode: HighlightMode;
  selectionNonce: number;
  highlightFieldKey?: string;
  preferTotal?: boolean;
}

function OriginalDocumentPreview({
  sessionId,
  document,
  highlightVariants,
  highlightMode,
  selectionNonce,
  highlightFieldKey,
  preferTotal = false,
}: OriginalDocumentPreviewProps) {
  const [previewUrl, setPreviewUrl] = useState('');
  const [previewError, setPreviewError] = useState('');
  const [previewLoading, setPreviewLoading] = useState(true);
  const [workbook, setWorkbook] = useState<WorkbookPreview | null>(null);
  const [pageNumber, setPageNumber] = useState(1);
  const [pageCount, setPageCount] = useState(0);
  const [zoom, setZoom] = useState(1);
  const [isDragging, setIsDragging] = useState(false);
  const [pdfItemHighlights, setPdfItemHighlights] = useState<
    Record<number, Record<number, Array<[number, number]>>>
  >({});
  const [pdfNoTextLayer, setPdfNoTextLayer] = useState(false);
  const [ocrLines, setOcrLines] = useState<OcrLine[]>([]);
  const [ocrLoading, setOcrLoading] = useState(false);
  const [ocrError, setOcrError] = useState('');
  const pdfTextCacheRef = useRef<{ url: string; pages: string[][] } | null>(null);
  const viewportRef = useRef<HTMLDivElement>(null);
  const dragOrigin = useRef<{ x: number; y: number; left: number; top: number } | null>(null);
  const extension = document.filename.split('.').pop()?.toLowerCase() ?? '';
  const isTiff = extension === 'tif' || extension === 'tiff';
  const isImage = isTiff || extension === 'png' || extension === 'jpg' || extension === 'jpeg';
  const previewPage = isTiff ? pageNumber : 1;
  const highlightKey = highlightVariants.join('\u0001');
  const tone = highlightTone(highlightMode);
  const hasHighlightVariants = highlightVariants.length > 0;

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if ((e.target as HTMLElement).closest('button, select, input, a')) return;
    const vp = viewportRef.current;
    if (!vp) return;
    dragOrigin.current = { x: e.clientX, y: e.clientY, left: vp.scrollLeft, top: vp.scrollTop };
    setIsDragging(true);
    vp.setPointerCapture(e.pointerId);
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!dragOrigin.current || !viewportRef.current) return;
    const dx = e.clientX - dragOrigin.current.x;
    const dy = e.clientY - dragOrigin.current.y;
    viewportRef.current.scrollLeft = dragOrigin.current.left - dx;
    viewportRef.current.scrollTop = dragOrigin.current.top - dy;
  };

  const handlePointerUp = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!dragOrigin.current || !viewportRef.current) return;
    dragOrigin.current = null;
    setIsDragging(false);
    try {
      viewportRef.current.releasePointerCapture(e.pointerId);
    } catch {
      // ignore
    }
  };

  const handleFit = () => {
    const viewport = viewportRef.current;
    if (!viewport) return;
    if (extension === 'png' || extension === 'jpg' || extension === 'jpeg' || extension === 'tif' || extension === 'tiff') {
      setZoom(1);
      return;
    }
    const content = viewport.querySelector<HTMLElement>('.docx-preview');
    const contentWidth = extension === 'pdf' ? 620 : content?.scrollWidth;
    if (!contentWidth) {
      setZoom(1);
      return;
    }
    const availableWidth = Math.max(1, viewport.clientWidth - 24);
    setZoom(Math.min(2.5, Math.max(0.5, Number((availableWidth / contentWidth).toFixed(2)))));
  };

  useEffect(() => {
    setPageNumber(1);
    setPageCount(0);
  }, [document.id, extension, sessionId]);

  useEffect(() => {
    const controller = new AbortController();
    let objectUrl = '';
    setPreviewUrl('');
    setWorkbook(null);
    setPreviewError('');
    setPreviewLoading(true);
    setOcrLines([]);
    setOcrError('');
    setOcrLoading(false);

    const spreadsheet = extension === 'xls' || extension === 'xlsx';
    const url = spreadsheet
      ? api.documentSheetsUrl(sessionId, document.id)
      : extension === 'docx'
        ? api.documentFileUrl(sessionId, document.id)
        : isTiff
          ? `${api.documentPreviewUrl(sessionId, document.id)}?page=${previewPage}`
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
        if (isImage) {
          const totalPages = Number(response.headers.get('X-Page-Count') || '0');
          setPageCount(totalPages > 0 ? totalPages : 1);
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
  }, [document.id, extension, isImage, previewPage, sessionId]);

  useEffect(() => {
    if (extension !== 'pdf') return;
    if (!previewUrl || !highlightVariants.length) {
      setPdfItemHighlights({});
      setPdfNoTextLayer(false);
      return;
    }
    let cancelled = false;
    setPdfItemHighlights({});
    setPdfNoTextLayer(false);
    const timer = window.setTimeout(() => {
      const loadPageTexts = async (): Promise<string[][]> => {
        const cached = pdfTextCacheRef.current;
        if (cached && cached.url === previewUrl) return cached.pages;
        const pdf = await pdfjs.getDocument(previewUrl).promise;
        const pages: string[][] = [];
        for (let page = 1; page <= pdf.numPages; page += 1) {
          const pageObject = await pdf.getPage(page);
          const textContent = await pageObject.getTextContent();
          pages.push(
            textContent.items.map((item) =>
              'str' in item ? item.str : '',
            ),
          );
        }
        await pdf.destroy();
        pdfTextCacheRef.current = { url: previewUrl, pages };
        return pages;
      };

      loadPageTexts()
        .then((pages) => {
          if (cancelled) return;
          if (pages.every((items) => items.join('').trim().length === 0)) {
            setPdfNoTextLayer(true);
            return;
          }
          const highlightsByPage: Record<
            number,
            Record<number, Array<[number, number]>>
          > = {};
          let bestPageIndex = -1;
          let bestScore = -1;
          pages.forEach((items, index) => {
            const compact = items.join('');
            const spaced = items.join(' ');
            if (
              !matchesAnyVariant(compact, highlightVariants) &&
              !matchesAnyVariant(spaced, highlightVariants)
            ) {
              return;
            }
            const mapped =
              mapRangesToPdfItems(items, highlightVariants, '') ??
              mapRangesToPdfItems(items, highlightVariants, ' ');
            if (!mapped) return;
            highlightsByPage[index + 1] = mapped;
            const score = fieldContextScore(
              compact,
              highlightFieldKey,
              preferTotal,
            );
            if (score > bestScore) {
              bestScore = score;
              bestPageIndex = index;
            }
          });
          setPdfItemHighlights(highlightsByPage);
          if (bestPageIndex >= 0) {
            setPageNumber(bestPageIndex + 1);
          }
        })
        .catch(() => {
          // PDF search failure is non-fatal; the current page remains visible.
        });
    }, 120);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [
    extension,
    previewUrl,
    highlightKey,
    selectionNonce,
    highlightFieldKey,
    preferTotal,
  ]);

  useEffect(() => {
    if (
      extension !== 'pdf' ||
      !previewUrl ||
      !pdfNoTextLayer ||
      !hasHighlightVariants
    ) {
      setOcrLines([]);
      setOcrError('');
      setOcrLoading(false);
      return;
    }
    let cancelled = false;
    const controller = new AbortController();
    setOcrLines([]);
    setOcrLoading(true);
    setOcrError('');
    fetch(api.documentOcrBoxesUrl(sessionId, document.id, pageNumber), {
      signal: controller.signal,
    })
      .then(async (response) => {
        if (!response.ok) {
          let message = `Không OCR được trang (HTTP ${response.status}).`;
          try {
            const body = await response.json();
            if (typeof body.detail === 'string') message = body.detail;
          } catch {
            // Keep HTTP status message.
          }
          throw new Error(message);
        }
        return response.json() as Promise<OcrBoxesResponse>;
      })
      .then((result) => {
        if (!cancelled) setOcrLines(result.lines ?? []);
      })
      .catch((reason: unknown) => {
        if (
          !cancelled &&
          !(reason instanceof DOMException && reason.name === 'AbortError')
        ) {
          setOcrError(
            reason instanceof Error ? reason.message : 'Lỗi OCR trang scan.',
          );
        }
      })
      .finally(() => {
        if (!cancelled) setOcrLoading(false);
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [
    extension,
    previewUrl,
    pdfNoTextLayer,
    hasHighlightVariants,
    pageNumber,
    sessionId,
    document.id,
  ]);

  const ocrMarks = useMemo(
    () =>
      pdfNoTextLayer && hasHighlightVariants
        ? mapRangesToOcrMarks(ocrLines, highlightVariants)
        : [],
    [pdfNoTextLayer, hasHighlightVariants, ocrLines, highlightKey],
  );

  useEffect(() => {
    if (!ocrMarks.length) return;
    const frame = window.requestAnimationFrame(() => {
      const viewport = viewportRef.current;
      const mark = viewport?.querySelector<HTMLElement>('[data-ocr-mark="true"]');
      if (mark && viewport) scrollHighlightIntoView(mark, viewport);
    });
    return () => window.cancelAnimationFrame(frame);
  }, [ocrMarks]);

  useEffect(() => {
    if (extension !== 'pdf' || !highlightVariants.length) return;
    let cancelled = false;
    let attempts = 0;
    let timer: number | undefined;
    const tryScroll = () => {
      if (cancelled) return;
      const viewport = viewportRef.current;
      const mark = viewport?.querySelector<HTMLElement>(
        '.react-pdf__Page__textContent mark',
      );
      if (mark && viewport) {
        scrollHighlightIntoView(mark, viewport);
        return;
      }
      if (attempts < 25) {
        attempts += 1;
        timer = window.setTimeout(tryScroll, 80);
      }
    };
    timer = window.setTimeout(tryScroll, 80);
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
  }, [
    extension,
    pageNumber,
    highlightKey,
    selectionNonce,
    pdfItemHighlights,
  ]);

  if (previewLoading) {
    return (
      <div className="flex h-64 items-center justify-center gap-2 rounded border border-slate-200 text-xs text-slate-500">
        <Loader2 className="h-4 w-4 animate-spin" /> Đang mở file…
      </div>
    );
  }
  if (previewError) return <div className="rounded border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800">{previewError}</div>;
  if (workbook) {
    return (
      <SpreadsheetPreview
        workbook={workbook}
        highlightVariants={highlightVariants}
        highlightMode={highlightMode}
        selectionNonce={selectionNonce}
        fieldKey={highlightFieldKey}
        preferTotal={preferTotal}
      />
    );
  }
  if (!previewUrl) return null;

  const zoomToolbar = (
    <div className="flex flex-wrap items-center justify-between gap-2 rounded-t border border-b-0 border-slate-300 bg-slate-50 px-2.5 py-1.5 text-[11px]">
      <div className="flex items-center gap-1.5 text-slate-600">
        <Move className="h-3.5 w-3.5 text-dof-navy" />
        <span>Kéo chuột để di chuyển • Kéo góc dưới để giãn khung</span>
      </div>
      <div className="flex items-center gap-1">
        <button
          type="button"
          onClick={() => setZoom((z) => Math.max(0.5, Number((z - 0.15).toFixed(2))))}
          className="rounded border border-slate-300 bg-white p-1 hover:bg-slate-100"
          title="Thu nhỏ"
        >
          <ZoomOut className="h-3.5 w-3.5" />
        </button>
        <span className="min-w-12 text-center font-semibold text-dof-navy">{Math.round(zoom * 100)}%</span>
        <button
          type="button"
          onClick={() => setZoom((z) => Math.min(2.5, Number((z + 0.15).toFixed(2))))}
          className="rounded border border-slate-300 bg-white p-1 hover:bg-slate-100"
          title="Phóng to"
        >
          <ZoomIn className="h-3.5 w-3.5" />
        </button>
        <button
          type="button"
          onClick={() => setZoom(1)}
          className="ml-1 inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2 py-0.5 text-[10px] font-semibold hover:bg-slate-100"
          title="Đặt lại 100%"
        >
          <RotateCcw className="h-3 w-3" /> 100%
        </button>
        <button
          type="button"
          onClick={handleFit}
          className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2 py-0.5 text-[10px] font-semibold hover:bg-slate-100"
          title="Vừa khung"
        >
          <Maximize2 className="h-3 w-3" /> Fit
        </button>
      </div>
    </div>
  );

  if (extension === 'docx') {
    return (
      <div>
        {zoomToolbar}
        <div
          ref={viewportRef}
          data-preview-viewport="true"
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          onPointerCancel={handlePointerUp}
          className={`h-[40rem] min-h-[24rem] resize-y overflow-auto rounded-b border border-slate-300 bg-slate-100 p-2 select-none ${
            isDragging ? 'cursor-grabbing' : 'cursor-grab'
          }`}
        >
          <DocxPreview
            url={previewUrl}
            zoom={zoom}
            highlightVariants={highlightVariants}
            highlightMode={highlightMode}
            selectionNonce={selectionNonce}
            fieldKey={highlightFieldKey}
            preferTotal={preferTotal}
          />
        </div>
      </div>
    );
  }
  if (extension === 'pdf') {
    return (
      <div>
        {zoomToolbar}
        <div
          ref={viewportRef}
          data-preview-viewport="true"
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          onPointerCancel={handlePointerUp}
          className={`h-[40rem] min-h-[24rem] resize-y overflow-auto rounded-b border border-slate-300 bg-slate-100 p-2 select-none ${
            isDragging ? 'cursor-grabbing' : 'cursor-grab'
          }`}
        >
          {pdfNoTextLayer && highlightVariants.length > 0 && (
            <p className="mb-2 rounded border border-amber-200 bg-amber-50 p-2 text-[10px] text-amber-800">
              {ocrLoading
                ? 'PDF không có text layer — đang OCR trang scan để tô vùng tương ứng…'
                : ocrError
                  ? `PDF không có text layer; OCR lỗi: ${ocrError}`
                  : ocrMarks.length > 0
                    ? `PDF không có text layer — đã tô ${ocrMarks.length} vùng theo OCR.`
                    : 'PDF không có text layer — OCR không tìm thấy giá trị cần đối chiếu trên trang này.'}
            </p>
          )}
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
            <div
              className="relative mx-auto"
              style={{ width: Math.round(620 * zoom) }}
            >
              <Page
                pageNumber={pageNumber}
                width={Math.round(620 * zoom)}
                customTextRenderer={({ str, itemIndex }) => {
                  const ranges = pdfItemHighlights[pageNumber]?.[itemIndex];
                  if (ranges?.length) {
                    return renderRangesHtml(str, ranges, tone);
                  }
                  return renderHighlightedHtml(str, highlightVariants, tone);
                }}
              />
              {pdfNoTextLayer && highlightVariants.length > 0 && ocrMarks.length > 0 && (
                <div className="pointer-events-none absolute inset-0">
                  {ocrMarks.map((mark, index) => (
                    <span
                      key={`${index}-${mark.left}-${mark.top}`}
                      data-ocr-mark="true"
                      className="absolute rounded-sm"
                      style={{
                        left: `${mark.left}%`,
                        top: `${mark.top}%`,
                        width: `${mark.width}%`,
                        height: `${mark.height}%`,
                        ...ocrMarkStyle(tone),
                      }}
                    />
                  ))}
                </div>
              )}
            </div>
          </PdfDocument>
        </div>
      </div>
    );
  }
  if (extension === 'tif' || extension === 'tiff' || extension === 'png' || extension === 'jpg' || extension === 'jpeg') {
    return (
      <div>
        {zoomToolbar}
        <div
          ref={viewportRef}
          data-preview-viewport="true"
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          onPointerCancel={handlePointerUp}
          className={`h-[40rem] min-h-[24rem] resize-y overflow-auto rounded-b border border-slate-300 bg-slate-100 p-2 select-none ${
            isDragging ? 'cursor-grabbing' : 'cursor-grab'
          }`}
        >
          {highlightVariants.length > 0 && (
            <p className="mb-2 rounded border border-amber-200 bg-amber-50 p-2 text-[10px] text-amber-800">
              File ảnh/scan không có tọa độ OCR nên không thể tô chính xác vùng trên ảnh; dữ liệu parse ở bảng trên vẫn được đối chiếu.
            </p>
          )}
          {pageCount > 1 && (
            <div className="mb-2 flex items-center justify-center gap-2">
              <button
                type="button"
                disabled={pageNumber <= 1}
                onClick={() => setPageNumber((current) => current - 1)}
                className="rounded border border-slate-300 bg-white px-2 py-1 text-[10px] disabled:opacity-40"
              >
                Trang trước
              </button>
              <span className="text-[10px] text-slate-600">{pageNumber} / {pageCount}</span>
              <button
                type="button"
                disabled={pageNumber >= pageCount}
                onClick={() => setPageNumber((current) => current + 1)}
                className="rounded border border-slate-300 bg-white px-2 py-1 text-[10px] disabled:opacity-40"
              >
                Trang sau
              </button>
            </div>
          )}
          <img
            src={previewUrl}
            alt={`Preview ${document.filename}`}
            style={{ width: `${Math.round(100 * zoom)}%`, maxWidth: 'none' }}
            className="rounded border border-slate-200 object-contain"
          />
        </div>
      </div>
    );
  }
  return <p className="p-3 text-xs text-amber-800">Định dạng này chưa có bộ dựng preview trong app.</p>;
}

interface SourcePreviewPaneProps {
  sessionId: string;
  title: string;
  documents: SessionDetail['documents'];
  desiredFilename?: string;
  highlightVariants: string[];
  highlightMode?: HighlightMode;
  selectedField: FieldSelection | null;
  selectionNonce: number;
  highlightFieldKey?: string;
  preferTotal?: boolean;
  side: 'A' | 'B';
  activeSide: 'A' | 'B' | null;
  activeCheckId: string | null;
  onSelectField: (field: FieldSelection) => void;
}

function SourcePreviewPane({
  sessionId,
  title,
  documents,
  desiredFilename,
  highlightVariants,
  highlightMode = 'none',
  selectedField,
  selectionNonce,
  highlightFieldKey,
  preferTotal = false,
  side,
  activeSide,
  activeCheckId,
  onSelectField,
}: SourcePreviewPaneProps) {
  const [selectedFilename, setSelectedFilename] = useState(desiredFilename ?? '');
  useEffect(() => {
    if (desiredFilename) setSelectedFilename(desiredFilename);
  }, [desiredFilename, selectionNonce, activeCheckId, side]);
  const desiredMissing =
    Boolean(desiredFilename) &&
    !documents.some((item) => item.filename === desiredFilename);
  const document = desiredMissing
    ? undefined
    : documents.find((item) => item.filename === selectedFilename) ??
      (desiredFilename
        ? documents.find((item) => item.filename === desiredFilename)
        : undefined) ??
      documents[0];
  const extractedRows = document
    ? flattenExtractedRows(
        document.extracted as unknown as Record<string, unknown>,
      )
    : [];
  const warnings = Array.isArray(document?.extracted.parse_warnings)
    ? document.extracted.parse_warnings.filter((warning): warning is string => typeof warning === 'string')
    : [];

  return (
    <section
      className={`min-w-0 rounded-lg border bg-white transition-all ${
        highlightMode === 'selected'
          ? 'border-blue-400 ring-2 ring-blue-300/70 shadow-lg shadow-blue-100'
          : highlightMode === 'counterpart'
            ? 'border-amber-400 ring-2 ring-amber-300/70 shadow-lg shadow-amber-100'
            : highlightMode === 'neutral'
              ? 'border-dof-crimson ring-1 ring-dof-crimson/40'
              : 'border-dof-border'
      }`}
    >
      <div className="flex items-center justify-between gap-2 border-b border-dof-border p-3">
        <div className="min-w-0">
          <h4 className="text-xs font-bold text-dof-navy">{title}</h4>
          <p className="truncate text-[10px] text-slate-500">
            {activeCheckId ? `Check ${activeCheckId} • ` : ''}
            {document?.filename ?? 'Chưa có file nguồn'}
          </p>
        </div>
        {document && (
          <div className="flex shrink-0 items-center gap-2">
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
                    {extractedRows.map((row) => {
                      const leafKey = fieldLeafKey(row.path);
                      const rowSelected =
                        selectedField?.side === side && selectedField.path === row.path;
                      const counterpartFieldSelected =
                        highlightMode === 'counterpart' &&
                        selectedField !== null &&
                        selectedField.side !== side &&
                        (selectedField.path === row.path ||
                          fieldLeafKey(selectedField.path) === leafKey);
                      const rowHighlighted =
                        highlightMode !== 'none' &&
                        (counterpartFieldSelected ||
                          matchesAnyVariant(row.displayValue, highlightVariants));
                      return (
                        <tr
                          key={row.path}
                          onClick={() => {
                            onSelectField({
                              side,
                              key: row.fieldKey,
                              path: row.path,
                              value: row.value,
                              displayValue: row.displayValue,
                              filename: document?.filename,
                            });
                          }}
                          className={`cursor-pointer ${rowSelected
                            ? 'bg-blue-100 ring-2 ring-inset ring-blue-500'
                            : rowHighlighted
                              ? highlightMode === 'selected'
                                ? 'bg-blue-100 ring-1 ring-inset ring-blue-400'
                                : highlightMode === 'counterpart'
                                  ? 'bg-amber-100 ring-1 ring-inset ring-amber-400'
                                  : 'bg-red-50 ring-1 ring-inset ring-dof-crimson/40'
                              : ''}`}
                        >
                          <th
                            className="w-2/5 bg-slate-50 px-2 py-1 text-left font-medium text-slate-600"
                            style={{ paddingLeft: 8 + row.depth * 14 }}
                          >
                            {row.label}
                          </th>
                          <td className="break-words px-2 py-1 text-slate-800">{row.displayValue}</td>
                        </tr>
                      );
                    })}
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
            <OriginalDocumentPreview
              key={document.id}
              sessionId={sessionId}
              document={document}
              highlightVariants={highlightVariants}
              highlightMode={highlightMode}
              selectionNonce={selectionNonce}
              highlightFieldKey={highlightFieldKey}
              preferTotal={preferTotal}
            />
          </div>
        </div>
      ) : desiredMissing ? (
        <div className="p-4 text-xs text-amber-800">
          Không tìm thấy file <strong>{desiredFilename}</strong> trong danh sách chứng từ của phase này.
        </div>
      ) : (
        <div className="p-4 text-xs text-slate-500">Phase này chưa có chứng từ gắn trực tiếp với nguồn này.</div>
      )}
    </section>
  );
}

export function Step2AuditPhases({ session, onSessionUpdated, onFinishToReport }: Step2AuditPhasesProps) {
  const activePhaseNums = session.phase_definitions.map((phase) => phase.num);
  const initialPhase = activePhaseNums.includes(session.session.current_phase)
    ? session.session.current_phase
    : activePhaseNums[0] ?? 0;
  const [selectedPhase, setSelectedPhase] = useState<number>(initialPhase);
  const [viewMode, setViewMode] = useState<'table' | 'json'>('table');
  const [loading, setLoading] = useState(false);
  const [runningAllPhase, setRunningAllPhase] = useState<number | null>(null);
  const [error, setError] = useState('');
  const [editingCheck, setEditingCheck] = useState<AuditCheck | null>(null);
  const [editValA, setEditValA] = useState('');
  const [editValB, setEditValB] = useState('');
  const [editStatus, setEditStatus] = useState<CheckStatus>('PASS');
  const [editAction, setEditAction] = useState('');
  const [activeCheckId, setActiveCheckId] = useState<string | null>(null);
  const [activeSide, setActiveSide] = useState<'A' | 'B' | null>(null);
  const [selectedField, setSelectedField] = useState<FieldSelection | null>(null);
  const [selectionNonce, setSelectionNonce] = useState(0);
  const defaultThresholds = useMemo(() => {
    const raw = session.default_thresholds ?? {};
    const mapped: Record<number, number> = {};
    for (const [k, v] of Object.entries(raw)) {
      mapped[Number(k)] = Number(v);
    }
    return mapped;
  }, [session.default_thresholds]);
  const savedThresholds =
    (session.session.source_of_truth?.phase_fuzzy_thresholds as Record<string, number> | undefined) ?? {};
  const [phaseThresholds, setPhaseThresholds] = useState<Record<number, number>>(() => ({
    ...defaultThresholds,
    ...Object.fromEntries(
      Object.entries(savedThresholds).map(([k, v]) => [Number(k), Number(v)])
    ),
  }));

  useEffect(() => {
    const saved =
      (session.session.source_of_truth?.phase_fuzzy_thresholds as Record<string, number> | undefined) ?? {};
    setPhaseThresholds({
      ...defaultThresholds,
      ...Object.fromEntries(
        Object.entries(saved).map(([k, v]) => [Number(k), Number(v)])
      ),
    });
  }, [session.session.id, defaultThresholds]);

  const currentFuzzyThreshold =
    phaseThresholds[selectedPhase] ?? defaultThresholds[selectedPhase] ?? 80;

  useEffect(() => {
    setActiveCheckId(null);
    setActiveSide(null);
    setSelectedField(null);
  }, [selectedPhase]);

  useEffect(() => {
    const phaseChecks =
      session.phases.find((phase) => phase.phase_num === selectedPhase)?.checks ?? [];
    if (!phaseChecks.length) return;
    setActiveCheckId((previous) => {
      if (previous && phaseChecks.some((check) => check.id === previous)) {
        return previous;
      }
      return phaseChecks[0].id;
    });
  }, [selectedPhase, session.phases]);

  const phaseObj = session.phases.find((p) => p.phase_num === selectedPhase);
  const phaseDef = session.phase_definitions.find((d) => d.num === selectedPhase);
  const priorPhaseNums = activePhaseNums.filter((phaseNum) => phaseNum < selectedPhase);
  const previousPhaseNum = priorPhaseNums[priorPhaseNums.length - 1];
  const nextPhaseNum = activePhaseNums.find((phaseNum) => phaseNum > selectedPhase);
  const prevConfirmed =
    previousPhaseNum === undefined ||
    Boolean(session.phases.find((p) => p.phase_num === previousPhaseNum)?.confirmed);

  const handleRunPhase = async () => {
    setLoading(true);
    setError('');
    try {
      const updated = await api.runPhase(
        session.session.id,
        selectedPhase,
        currentFuzzyThreshold
      );
      onSessionUpdated(updated);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Lỗi chạy phase');
    } finally {
      setLoading(false);
    }
  };

  const handleRunAllPhases = async () => {
    setLoading(true);
    setError('');
    try {
      for (const phaseNum of activePhaseNums) {
        setRunningAllPhase(phaseNum);
        try {
          const threshold =
            phaseThresholds[phaseNum] ?? defaultThresholds[phaseNum] ?? 80;
          const phaseResult = await api.runPhase(session.session.id, phaseNum, threshold);
          onSessionUpdated(phaseResult);
          const confirmedResult = await api.confirmPhase(session.session.id, phaseNum);
          onSessionUpdated(confirmedResult);
        } catch (e) {
          const detail = e instanceof Error ? e.message : 'Lỗi không xác định';
          throw new Error(`Dừng tại P${phaseNum}: ${detail}`);
        }
      }
      onFinishToReport();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Lỗi chạy toàn bộ quy trình audit');
    } finally {
      setRunningAllPhase(null);
      setLoading(false);
    }
  };

  const handleConfirmPhase = async () => {
    setLoading(true);
    setError('');
    try {
      const updated = await api.confirmPhase(session.session.id, selectedPhase);
      onSessionUpdated(updated);
      if (nextPhaseNum !== undefined) {
        setSelectedPhase(nextPhaseNum);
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
  const activeCheck =
    checks.find((c) => c.id === activeCheckId) ?? checks[0];
  const highlightMode = (side: 'A' | 'B'): HighlightMode => {
    if (!activeCheckId && !selectedField) return 'none';
    if (!activeSide) return 'neutral';
    return activeSide === side ? 'selected' : 'counterpart';
  };
  const checkVariantsA = extractHighlightTerms(activeCheck?.giá_trị_A);
  const checkVariantsB = extractHighlightTerms(activeCheck?.giá_trị_B);
  const checkVariants = [...new Set([...checkVariantsA, ...checkVariantsB])].sort(
    (a, b) => b.length - a.length,
  );
  const checkFilesA = splitSourceFiles(activeCheck?.source_file_1);
  const checkFilesB = splitSourceFiles(activeCheck?.source_file_2);
  let desiredFileA = '';
  let desiredFileB = '';
  if (selectedField) {
    if (selectedField.side === 'A') {
      desiredFileA =
        selectedField.filename ||
        checkFilesA[0] ||
        sourceDocumentsA[0]?.filename ||
        '';
      desiredFileB =
        pickCounterpartFileForField(checkFilesB, session.documents, selectedField) ||
        pickPreviewFile(checkFilesB, session.documents, checkVariants) ||
        checkFilesB[0] ||
        sourceDocumentsB[0]?.filename ||
        '';
    } else {
      desiredFileB =
        selectedField.filename ||
        checkFilesB[0] ||
        sourceDocumentsB[0]?.filename ||
        '';
      desiredFileA =
        pickCounterpartFileForField(checkFilesA, session.documents, selectedField) ||
        pickPreviewFile(checkFilesA, session.documents, checkVariants) ||
        checkFilesA[0] ||
        sourceDocumentsA[0]?.filename ||
        '';
    }
  } else {
    desiredFileA =
      pickPreviewFile(checkFilesA, session.documents, checkVariants) ||
      checkFilesA[0] ||
      sourceDocumentsA[0]?.filename ||
      '';
    desiredFileB =
      pickPreviewFile(checkFilesB, session.documents, checkVariants) ||
      checkFilesB[0] ||
      sourceDocumentsB[0]?.filename ||
      '';
  }
  const activeDocA = session.documents.find((document) => document.filename === desiredFileA);
  const activeDocB = session.documents.find((document) => document.filename === desiredFileB);
  const counterpartValuesA = selectedField
    ? getDocumentFieldValues(activeDocA, selectedField.path, selectedField.key)
    : [];
  const counterpartValuesB = selectedField
    ? getDocumentFieldValues(activeDocB, selectedField.path, selectedField.key)
    : [];
  const selectedValueVariants = selectedField
    ? buildHighlightVariants(selectedField.value)
    : [];
  const highlightVariantsA = selectedField
    ? selectedField.side === 'A'
      ? selectedValueVariants
      : counterpartValuesA.length
        ? buildHighlightVariants(counterpartValuesA)
        : selectedValueVariants
    : checkVariants;
  const highlightVariantsB = selectedField
    ? selectedField.side === 'B'
      ? selectedValueVariants
      : counterpartValuesB.length
        ? buildHighlightVariants(counterpartValuesB)
        : selectedValueVariants
    : checkVariants;

  const handleSelectField = (field: FieldSelection) => {
    const hasFieldLabel = (check: AuditCheck) =>
      checkTextHasFieldLabel(check.giá_trị_A, field.key) ||
      checkTextHasFieldLabel(check.giá_trị_B, field.key);
    const matchesSideFile = (check: AuditCheck) => {
      if (!field.filename) return true;
      const raw = field.side === 'A' ? check.source_file_1 : check.source_file_2;
      return (raw ?? '')
        .split(';')
        .map((name) => name.trim())
        .includes(field.filename);
    };
    const current = checks.find((check) => check.id === activeCheckId);
    const matchingLabel = checks.filter(hasFieldLabel);
    const preferred =
      current && hasFieldLabel(current) && matchesSideFile(current)
        ? current
        : matchingLabel.find(matchesSideFile) ??
          matchingLabel[0] ??
          current ??
          activeCheck;
    setSelectedField(field);
    setActiveSide(field.side);
    setSelectionNonce((value) => value + 1);
    if (preferred?.id) {
      setActiveCheckId(preferred.id);
    }
  };

  return (
    <div className="max-w-[1600px] mx-auto p-6 space-y-5">
      {/* Active phase stepper */}
      <div className="bg-white rounded-xl border border-dof-border p-4 shadow-sm">
        <div className="flex items-center justify-between mb-3">
          <div>
            <h2 className="text-sm font-bold text-dof-navy">Tiến trình Audit Theo Phase</h2>
            <p className="text-xs text-slate-500">
              Chạy từng phase hoặc tự động toàn bộ quy trình. PO: <strong>{session.session.po_number || 'N/A'}</strong> • Contract:{' '}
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

        <div className="grid grid-cols-3 sm:grid-cols-5 gap-2">
          {session.phase_definitions.map((pd) => {
            const pState = session.phases.find((p) => p.phase_num === pd.num);
            const isSelected = selectedPhase === pd.num;
            const isConfirmed = Boolean(pState?.confirmed);
            const isUnlocked =
              pd.num === 0 ||
              Boolean(
                session.phases.find(
                  (p) =>
                    p.phase_num ===
                    activePhaseNums.filter((phaseNum) => phaseNum < pd.num)[
                      activePhaseNums.filter((phaseNum) => phaseNum < pd.num).length - 1
                    ]
                )?.confirmed
              );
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

            {phaseDef?.has_fuzzy !== false && (
              <label
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs text-slate-700"
                title="Ngưỡng độ giống Fuzzy (%) áp dụng cho phase này"
              >
                <span className="font-medium text-slate-600">Fuzzy ≥</span>
                <input
                  type="number"
                  min={0}
                  max={100}
                  step={5}
                  value={currentFuzzyThreshold}
                  onChange={(e) => {
                    const next = Math.max(0, Math.min(100, Number(e.target.value) || 0));
                    setPhaseThresholds((prev) => ({ ...prev, [selectedPhase]: next }));
                  }}
                  className="w-12 rounded border border-slate-300 bg-white px-1.5 py-0.5 text-center text-xs font-semibold text-dof-navy focus:border-dof-navy focus:outline-none"
                />
                <span className="text-slate-500">%</span>
              </label>
            )}

            <button
              type="button"
              onClick={handleRunAllPhases}
              disabled={loading}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-emerald-700 text-white text-xs font-semibold hover:bg-emerald-800 disabled:opacity-45"
            >
              {runningAllPhase !== null ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Play className="w-3.5 h-3.5" />
              )}
              {runningAllPhase !== null
                ? `Đang chạy P${runningAllPhase}...`
                : `Chạy toàn bộ P1–P${activePhaseNums[activePhaseNums.length - 1] ?? 1} → Báo cáo`}
            </button>

            <button
              type="button"
              onClick={handleRunPhase}
              disabled={loading || !prevConfirmed}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-dof-navy text-white text-xs font-semibold hover:bg-dof-navy-dark disabled:opacity-45"
            >
              {loading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}
              {hasRun ? `Chạy lại P${selectedPhase}` : `Chạy P${selectedPhase}`}
            </button>

            {hasRun && (
              <button
                type="button"
                onClick={handleConfirmPhase}
                disabled={loading}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-dof-crimson text-white text-xs font-semibold hover:bg-dof-crimson-dark disabled:opacity-50"
              >
                <CheckCircle2 className="w-3.5 h-3.5" />
                {nextPhaseNum !== undefined
                  ? `Xác nhận & Sang Phase ${nextPhaseNum}`
                  : 'Chốt & Xem Báo cáo'}
              </button>
            )}
          </div>
        </div>

        {!prevConfirmed && (
          <div className="p-3 rounded-lg bg-amber-50 border border-amber-200 text-amber-800 text-xs flex items-center gap-2">
            <Lock className="w-4 h-4 shrink-0" />
            <span>
              Theo quy trình từng bước, vui lòng chạy và bấm <strong>Xác nhận</strong> ở P{previousPhaseNum} trước khi chạy P{selectedPhase}.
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
            <strong>Tóm tắt P{selectedPhase}:</strong> {phaseObj.summary_text}
          </div>
        )}

        {hasRun && (
          <div className="space-y-3">
            <div>
              <h4 className="text-sm font-bold text-dof-navy">Preview đối chứng hai nguồn • P{selectedPhase}</h4>
              <p className="mt-0.5 text-[11px] text-slate-500">
                Bấm vào một dòng trong bảng đối chứng hoặc một trường dữ liệu đã parse để đồng bộ đúng cặp file Nguồn A ↔ Nguồn B lên khung Preview lớn.
              </p>
              {activeCheck && (
                <p className="mt-1 rounded border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-[10px] font-medium text-slate-700">
                  Check {activeCheck.id} • Nguồn A: <strong>{desiredFileA || 'Chưa có file'}</strong> ↔ Nguồn B:{' '}
                  <strong>{desiredFileB || 'Chưa có file'}</strong>
                </p>
              )}
            </div>
            <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
              <SourcePreviewPane
                key={`${selectedPhase}-source-a`}
                sessionId={session.session.id}
                title="Nguồn A • Chứng từ gốc"
                documents={sourceDocumentsA}
                desiredFilename={desiredFileA}
                highlightVariants={highlightVariantsA}
                highlightMode={highlightMode('A')}
                selectedField={selectedField}
                selectionNonce={selectionNonce}
                highlightFieldKey={selectedField?.key}
                preferTotal={selectedField ? !selectedField.path.includes('[') : false}
                side="A"
                activeSide={activeSide}
                activeCheckId={activeCheckId}
                onSelectField={handleSelectField}
              />
              <SourcePreviewPane
                key={`${selectedPhase}-source-b`}
                sessionId={session.session.id}
                title="Nguồn B • Chứng từ đối chiếu"
                documents={sourceDocumentsB}
                desiredFilename={desiredFileB}
                highlightVariants={highlightVariantsB}
                highlightMode={highlightMode('B')}
                selectedField={selectedField}
                selectionNonce={selectionNonce}
                highlightFieldKey={selectedField?.key}
                preferTotal={selectedField ? !selectedField.path.includes('[') : false}
                side="B"
                activeSide={activeSide}
                activeCheckId={activeCheckId}
                onSelectField={handleSelectField}
              />
            </div>
          </div>
        )}

        {!hasRun ? (
          <div className="py-10 text-center text-sm text-slate-500">
            Bấm <strong>Chạy P{selectedPhase}</strong> để hệ thống trích xuất và đối chiếu các mục kiểm tra.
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
                  <tr
                    key={c.id}
                    onClick={() => {
                      setActiveCheckId(c.id);
                      setActiveSide(null);
                      setSelectedField(null);
                      setSelectionNonce((value) => value + 1);
                    }}
                    className={`cursor-pointer align-top transition-colors ${
                      activeCheck?.id === c.id ? 'bg-blue-50/60' : 'hover:bg-slate-50/70'
                    }`}
                  >
                    <td className="py-2.5 px-3 font-bold text-dof-navy whitespace-nowrap">{c.id}</td>
                    <td className="py-2.5 px-3 whitespace-nowrap">
                      <span className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border ${STATUS_BADGE[c.status]}`}>
                        {c.status}
                      </span>
                    </td>
                    <td
                      onClick={(event) => {
                        event.stopPropagation();
                        setActiveCheckId(c.id);
                        setActiveSide('A');
                        setSelectedField(null);
                        setSelectionNonce((value) => value + 1);
                      }}
                      className={`cursor-pointer py-2.5 px-3 max-w-[240px] break-words transition-colors ${
                        activeCheck?.id === c.id && activeSide === 'A'
                          ? 'bg-blue-100 ring-1 ring-inset ring-blue-400'
                          : activeCheck?.id === c.id && activeSide === 'B'
                            ? 'bg-amber-100 ring-1 ring-inset ring-amber-400'
                            : ''
                      }`}
                    >
                      <div className="text-[10px] font-semibold text-dof-navy">{c.source_file_1 ?? 'Nguồn dữ liệu gốc'}</div>
                      <div className="mt-1 text-slate-700">{c.giá_trị_A}</div>
                    </td>
                    <td
                      onClick={(event) => {
                        event.stopPropagation();
                        setActiveCheckId(c.id);
                        setActiveSide('B');
                        setSelectedField(null);
                        setSelectionNonce((value) => value + 1);
                      }}
                      className={`cursor-pointer py-2.5 px-3 max-w-[240px] break-words transition-colors ${
                        activeCheck?.id === c.id && activeSide === 'B'
                          ? 'bg-blue-100 ring-1 ring-inset ring-blue-400'
                          : activeCheck?.id === c.id && activeSide === 'A'
                            ? 'bg-amber-100 ring-1 ring-inset ring-amber-400'
                            : ''
                      }`}
                    >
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
