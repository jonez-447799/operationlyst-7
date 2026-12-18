/**
 * Operationalyst Canonical Engines & ERP Normalizer (Phase 1 & Phase 2)
 * Pure TypeScript implementation - 0 Node dependencies for browser safety.
 * Enforces RFC-4180 CSV parsing, Tally/SAP/Busy header alias resolution,
 * Web Crypto SHA-256 client-side vendor stripping, and OP-13 OWASP formula sanitization.
 */

import { resolveP1InventoryColumns } from '../utils/columnAliasResolver';

export const CRITICAL_PROTECTED_SPARE_SKUS = new Set<string>([
  'SP-2210',
  'MRO-SIEM-PLC-840D',
  'MRO-FANUC-SRV-09',
  'MRO-INDUCT-SCR-12',
  'MRO-NSK-7018-CTY',
  'MRO-REX-PV7-HYD',
  'MRO-MAZAK-SPN-01',
  'MRO-HAAS-ENC-02',
  'MRO-DMG-ATC-03',
  'MRO-MITS-DRV-04',
  'MRO-HEID-SCL-05',
  'MRO-THK-BLS-06',
  'MRO-BOSCH-PROP-07',
  'MRO-FAG-7214-08',
  'MRO-OMRON-SAF-10',
  'MRO-ABB-VFD-11',
  'MRO-SMC-PNEU-13',
  'MRO-REN-PRB-14',
  'MRO-SCHUNK-CHK-15',
]);

export const FORBIDDEN_VENDOR_PII_KEYS = new Set<string>([
  'vendor_name',
  'supplier_name',
  'party_gstin',
  'vendor_phone',
  'supplier_gstin',
  'vendor_gstin',
]);

export interface RawErpRow {
  skuId?: string;
  itemDescription?: string;
  description?: string;
  category?: string;
  stockQty?: string | number;
  unitCost?: string | number;
  nrvFloorPrice?: string | number;
  ageDays?: string | number;
  lastMovementDate?: string;
  uom?: string;
  storageLocation?: string;
  isCriticalSpare?: boolean | string;
  isCriticalCncSpare?: boolean | string;
  leadTimeDays?: string | number;
  minSafetyQty?: string | number;
  vendorHash?: string;
  [key: string]: unknown;
}

export interface QuarantinedRow {
  rawRow: RawErpRow;
  reasonCode: 'MISSING_SKU' | 'NEGATIVE_QTY' | 'INVALID_COST' | 'NAN_FIELD';
  message: string;
}

export interface NormalizedErpRow {
  skuId: string;
  itemDescription: string;
  description: string;
  category: string;
  stockQty: number;
  unitCost: number;
  nrvFloorPrice: number;
  ageDays: number;
  lastMovementDate: string;
  uom: string;
  isCriticalSpare: boolean;
  isCriticalCncSpare: boolean;
  leadTimeDays: number;
  minSafetyQty: number;
  totalBookValue: number;
  totalValue: number;
  vendorHash?: string;
}

export interface NormalizationResult {
  validRows: NormalizedErpRow[];
  quarantinedRows: QuarantinedRow[];
}

export interface ClientSha256StripResult {
  sanitizedRows: Array<Record<string, unknown>>;
  strippedColumns: string[];
  vendorHashes: Array<{ rowIndex: number; column: string; vendorHash: string }>;
}

export interface EngineP1Result {
  totalInventoryValue: number;
  deadStockValueOver180d: number;
  slowMovingValue91to180d: number;
  annualOdCarryingBurn22Pct: number;
  caroBankDpExposure75PctHaircut: number;
  as2Buckets: {
    b0to90: number;
    b91to180: number;
    b181to365: number;
    bOver365: number;
  };
  scrapRecoveryPotential: number;
  criticalCncSparesShieldedCount: number;
  criticalSpareRestockAlerts: {
    skuId: string;
    itemDescription: string;
    stockQty: number;
    minSafetyQty: number;
    leadTimeDays: number;
  }[];
}

export interface OtifDispatchRow {
  orderId: string;
  promisedDate: string;
  factoryDispatchDate: string;
  actualDeliveryDate: string;
  orderedQty: number;
  shippedQty: number;
}

export interface EngineP2Result {
  totalOrders: number;
  gate1FactoryDelayCount: number;
  gate2TransitDelayCount: number;
  shortShippedCount: number;
  perfectOtifCount: number;
  trueOtifPct: number;
}

export interface FreightShipmentRow {
  shipmentId: string;
  transporterCode: string;
  lrNumber: string;
  contractedRate: number;
  billedRate: number;
  detentionHours: number;
  freeWindowHours?: number;
  detentionRatePerHour?: number;
}

export interface EngineP3Result {
  totalBilledFreight: number;
  totalContractedFreight: number;
  overbillingAmount: number;
  detentionChargesAllowed: number;
  duplicateLrs: string[];
  auditedPayableFreight: number;
}

export interface BlindBinRow {
  skuId: string;
  bookQty: number;
  unitCost: number;
  pass1Count: number;
  pass2Count: number;
}

export interface EngineP4Result {
  totalItems: number;
  matchedCount: number;
  recountRequiredCount: number;
  totalShrinkageQty: number;
  totalShrinkageValue: number;
  totalSurplusQty: number;
  totalSurplusValue: number;
  netRupeeVariance: number;
}

function roundPaise(val: number): number {
  return Math.round(val * 100) / 100;
}

/**
 * OP-13: Recursively strips leading OWASP CSV/Excel formula injection triggers
 * (=, +, -, @, \t, \r, |) and leading whitespace/control chars from text fields.
 */
export function stripOwaspFormulaPrefixes(val: unknown): string {
  if (val === null || val === undefined) return '';
  let current = String(val);
  const rx = /^[\s\u0000-\u001F]*[=+\-@\t\r|]+/;
  while (rx.test(current)) {
    current = current.replace(rx, '');
  }
  return current.trim();
}

/**
 * RFC-4180 compliant CSV parser supporting quoted commas (e.g. "₹1,450.00"),
 * escaped quotes (""), and CRLF/LF line endings.
 */
export function parseRfc4180Csv(csvText: string): {
  headers: string[];
  rows: Array<Record<string, string>>;
} {
  const input = String(csvText || '').replace(/^\uFEFF/, '');
  if (!input.trim()) return { headers: [], rows: [] };

  const records: string[][] = [];
  let row: string[] = [];
  let field = '';
  let inQuotes = false;

  for (let i = 0; i < input.length; i++) {
    const ch = input[i];
    const next = input[i + 1];

    if (inQuotes) {
      if (ch === '"' && next === '"') {
        field += '"';
        i++;
      } else if (ch === '"') {
        inQuotes = false;
      } else {
        field += ch;
      }
      continue;
    }

    if (ch === '"') {
      inQuotes = true;
    } else if (ch === ',') {
      row.push(field.trim());
      field = '';
    } else if (ch === '\r' && next === '\n') {
      row.push(field.trim());
      if (row.some((c) => c.length > 0)) records.push(row);
      row = [];
      field = '';
      i++;
    } else if (ch === '\n' || ch === '\r') {
      row.push(field.trim());
      if (row.some((c) => c.length > 0)) records.push(row);
      row = [];
      field = '';
    } else {
      field += ch;
    }
  }

  row.push(field.trim());
  if (row.some((c) => c.length > 0)) records.push(row);

  if (records.length < 2) {
    return { headers: records[0] || [], rows: [] };
  }

  const headers = records[0].map((h) => h.trim());
  const rows: Array<Record<string, string>> = [];

  for (let r = 1; r < records.length; r++) {
    const cols = records[r];
    const obj: Record<string, string> = {};
    for (let c = 0; c < headers.length; c++) {
      obj[headers[c]] = cols[c] ?? '';
    }
    rows.push(obj);
  }

  return { headers, rows };
}

/**
 * Browser Web Crypto SHA-256 vendor PII stripping.
 * Removes vendor_name, supplier_name, party_gstin, and vendor_phone before data leaves browser.
 */
export async function stripVendorColumnsClientSideSha256(
  rawRows: Array<Record<string, unknown>>,
  clientSalt: string = 'operationalyst-browser-salt'
): Promise<ClientSha256StripResult> {
  const subtle = globalThis.crypto?.subtle;
  if (!subtle) {
    throw new Error('Web Crypto SubtleCrypto SHA-256 is required for client-side vendor stripping.');
  }

  const strippedSet = new Set<string>();
  const vendorHashes: Array<{ rowIndex: number; column: string; vendorHash: string }> = [];
  const sanitizedRows: Array<Record<string, unknown>> = [];

  const hashText = async (rawVal: string): Promise<string> => {
    const payload = `${clientSalt.trim()}::${rawVal.trim().toUpperCase()}`;
    const bytes = new TextEncoder().encode(payload);
    const digest = await subtle.digest('SHA-256', bytes);
    const hex = Array.from(new Uint8Array(digest))
      .map((b) => b.toString(16).padStart(2, '0'))
      .join('')
      .slice(0, 16)
      .toUpperCase();
    return `VND_${hex}`;
  };

  for (let i = 0; i < rawRows.length; i++) {
    const row = rawRows[i] || {};
    const next: Record<string, unknown> = {};
    const piiTokens: string[] = [];

    for (const [k, v] of Object.entries(row)) {
      const normKey = k.trim().toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
      if (FORBIDDEN_VENDOR_PII_KEYS.has(normKey)) {
        strippedSet.add(k);
        const strVal = String(v ?? '').trim();
        if (strVal.length > 0) {
          const singleHash = await hashText(`${normKey}=${strVal}`);
          vendorHashes.push({ rowIndex: i + 1, column: k, vendorHash: singleHash });
          piiTokens.push(`${normKey}=${strVal}`);
        }
      } else {
        next[k] = v;
      }
    }

    if (piiTokens.length > 0) {
      next.vendorHash = await hashText(piiTokens.join('|'));
    }
    sanitizedRows.push(next);
  }

  return {
    sanitizedRows,
    strippedColumns: Array.from(strippedSet).sort(),
    vendorHashes,
  };
}

/**
 * Parses Indian comma currency strings while strictly preserving negative signs
 * so negative stock or unit costs are quarantined instead of flipped positive.
 */
export function parseIndianNumber(val: string | number | undefined | null): number {
  if (val === undefined || val === null || val === '') return NaN;
  if (typeof val === 'number') return Number.isFinite(val) ? val : NaN;

  let clean = val.toString().trim();
  if (!clean) return NaN;

  // Peel off the "/-" suffix, accounting brackets and currency markers in any
  // order until nothing changes, so "₹(1,250)", "(1,250 Rs)", "1,250 Rs/-" and
  // "1,250/- Rs" all parse. "Rs" / "Rs." is stripped only as a prefix to a number
  // or as a trailing suffix, so a typo like "Rs..50" stays invalid.
  let isNegativeParen = false;
  for (let pass = 0; pass < 4; pass++) {
    const before = clean;
    clean = clean.replace(/\/-\s*$/, '').trim();
    if (/^\(.*\)$/.test(clean)) {
      isNegativeParen = true;
      clean = clean.slice(1, -1).trim();
    }
    clean = clean.replace(/₹|\bINR\b|\bRS\b\.?(?=\s*[-+(\d])|\bRS\b\.?\s*$/gi, '').trim();
    if (clean === before) break;
  }
  clean = clean.replace(/\s*(Nos|Kg|Kgs|Mtr|Mtrs|Pcs|Boxes|Units|Ltr|Ltrs)\b\.?/gi, '');
  clean = clean.replace(/\s*(Cr|Dr)\b/gi, '');
  clean = clean.replace(/,/g, '');
  clean = clean.replace(/\s+/g, '');

  if (isNegativeParen && !clean.startsWith('-')) {
    clean = '-' + clean;
  }

  if (!/^[+-]?(\d+(\.\d+)?|\.\d+)$/.test(clean)) {
    return NaN;
  }

  const num = Number(clean);
  return Number.isFinite(num) ? num : NaN;
}

const MONTH_ABBR: Record<string, number> = {
  jan: 1,
  feb: 2,
  mar: 3,
  apr: 4,
  may: 5,
  jun: 6,
  jul: 7,
  aug: 8,
  sep: 9,
  sept: 9,
  oct: 10,
  nov: 11,
  dec: 12,
};

function isValidYmd(year: number, month: number, day: number): boolean {
  if (year < 1970 || year > 2100 || month < 1 || month > 12 || day < 1 || day > 31) return false;
  const dt = new Date(Date.UTC(year, month - 1, day));
  return (
    dt.getUTCFullYear() === year &&
    dt.getUTCMonth() === month - 1 &&
    dt.getUTCDate() === day
  );
}

function fmtYmd(year: number, month: number, day: number): string {
  return `${String(year).padStart(4, '0')}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
}

export function parseErpDate(dateStr: string | undefined | null): string {
  if (!dateStr) return new Date().toISOString().split('T')[0];
  const s = dateStr.trim();
  if (!s) return new Date().toISOString().split('T')[0];

  const isoMatch = s.match(/^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[T\s].*)?$/);
  if (isoMatch) {
    const y = Number(isoMatch[1]);
    const m = Number(isoMatch[2]);
    const d = Number(isoMatch[3]);
    if (isValidYmd(y, m, d)) return fmtYmd(y, m, d);
  }

  const namedMatch = s.match(/^(\d{1,2})[-/\s.]([A-Za-z]{3,4})[-/\s.](\d{2,4})$/);
  if (namedMatch) {
    const d = Number(namedMatch[1]);
    const m = MONTH_ABBR[namedMatch[2].toLowerCase()];
    let y = Number(namedMatch[3]);
    if (y < 100) y += 2000;
    if (m && isValidYmd(y, m, d)) return fmtYmd(y, m, d);
  }

  const dmyMatch = s.match(/^(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})$/);
  if (dmyMatch) {
    const p1 = Number(dmyMatch[1]);
    const p2 = Number(dmyMatch[2]);
    let y = Number(dmyMatch[3]);
    if (y < 100) y += 2000;
    // Indian ERP default DD/MM/YYYY; fall back to MM/DD/YYYY only if p2 > 12
    const day = p2 > 12 ? p2 : p1;
    const month = p2 > 12 ? p1 : p2;
    if (isValidYmd(y, month, day)) return fmtYmd(y, month, day);
  }

  return s;
}

function computeAgeDaysBetween(lastMovementDate: string, auditDate?: string): number | null {
  const isoMatch = /^(\d{4})-(\d{2})-(\d{2})$/.exec(lastMovementDate.trim());
  if (!isoMatch) return null;
  const refIso = auditDate && /^\d{4}-\d{2}-\d{2}$/.test(auditDate.trim())
    ? auditDate.trim()
    : new Date().toISOString().split('T')[0];
  const moveMs = Date.parse(`${isoMatch[1]}-${isoMatch[2]}-${isoMatch[3]}T00:00:00Z`);
  const auditMs = Date.parse(`${refIso}T00:00:00Z`);
  if (Number.isNaN(moveMs) || Number.isNaN(auditMs)) return null;
  return Math.max(0, Math.floor((auditMs - moveMs) / 86_400_000));
}

export function normalizeErpStockRegister(
  rows: RawErpRow[],
  auditDate?: string
): NormalizationResult {
  const validRows: NormalizedErpRow[] = [];
  const quarantinedRows: QuarantinedRow[] = [];

  const resolved = resolveP1InventoryColumns(rows as Array<Record<string, unknown>>);

  for (let i = 0; i < rows.length; i++) {
    const raw = rows[i] || {};
    const mapped = resolved.mappedRows[i] || {};

    const rawSkuCandidate =
      raw.skuId ?? mapped.Part_ID ?? raw.Part_ID ?? raw.part_id ?? raw.sku_code ?? raw.sku;
    const skuId = stripOwaspFormulaPrefixes(rawSkuCandidate);

    if (!skuId) {
      quarantinedRows.push({
        rawRow: raw,
        reasonCode: 'MISSING_SKU',
        message: 'SKU identifier is missing or blank.',
      });
      continue;
    }

    const rawQtyCandidate =
      raw.stockQty ?? mapped.Closing_Stock_Qty ?? raw.Closing_Stock_Qty ?? raw.qty_on_hand;
    const stockQty = parseIndianNumber(rawQtyCandidate as string | number | undefined);
    if (isNaN(stockQty)) {
      quarantinedRows.push({
        rawRow: raw,
        reasonCode: 'NAN_FIELD',
        message: `stockQty '${String(rawQtyCandidate ?? '')}' parsed to NaN.`,
      });
      continue;
    }
    if (stockQty < 0) {
      quarantinedRows.push({
        rawRow: raw,
        reasonCode: 'NEGATIVE_QTY',
        message: `Negative stock quantity encountered: ${stockQty}`,
      });
      continue;
    }

    const rawCostCandidate =
      raw.unitCost ?? mapped.Unit_Cost_INR ?? raw.Unit_Cost_INR ?? raw.unit_cost_inr;
    const unitCost = parseIndianNumber(rawCostCandidate as string | number | undefined);
    if (isNaN(unitCost) || unitCost < 0) {
      quarantinedRows.push({
        rawRow: raw,
        reasonCode: 'INVALID_COST',
        message: `Unit cost '${String(rawCostCandidate ?? '')}' is invalid or negative.`,
      });
      continue;
    }

    const rawNrv = parseIndianNumber(raw.nrvFloorPrice);
    const nrvFloorPrice = isNaN(rawNrv) || rawNrv < 0 ? unitCost : rawNrv;

    const rawMoveCandidate =
      raw.lastMovementDate ??
      mapped.Last_Movement_Date ??
      raw.Last_Movement_Date ??
      raw.last_movement_date;
    // A blank movement date is treated as moved on the audit date, not on the
    // machine's current UTC date, so results do not depend on when they are run.
    const hasMoveDate =
      rawMoveCandidate !== undefined &&
      rawMoveCandidate !== null &&
      String(rawMoveCandidate).trim() !== '';
    const lastMovementDate = parseErpDate(hasMoveDate ? String(rawMoveCandidate) : auditDate);

    const parsedAge = parseIndianNumber(raw.ageDays);
    const computedAge = computeAgeDaysBetween(lastMovementDate, auditDate);
    const ageDays = !isNaN(parsedAge) && parsedAge >= 0 ? parsedAge : (computedAge ?? 0);

    const parsedLead = parseIndianNumber(raw.leadTimeDays);
    const leadTimeDays = isNaN(parsedLead) ? 0 : parsedLead;
    const parsedSafety = parseIndianNumber(raw.minSafetyQty);
    const minSafetyQty = isNaN(parsedSafety) ? 0 : parsedSafety;

    const criticalValue =
      raw.isCriticalSpare ??
      raw.isCriticalCncSpare ??
      mapped.Is_Reserve_Spare ??
      raw.Is_Reserve_Spare;
    const isCriticalSpare =
      CRITICAL_PROTECTED_SPARE_SKUS.has(skuId.toUpperCase()) ||
      criticalValue === true ||
      (typeof criticalValue === 'string' &&
        ['true', '1', 'yes', 'y'].includes(criticalValue.trim().toLowerCase()));

    const rawDescCandidate =
      raw.itemDescription ??
      raw.description ??
      mapped.Part_Description ??
      raw.Part_Description ??
      raw.item_name;
    const itemDescription = stripOwaspFormulaPrefixes(rawDescCandidate) || skuId;
    const category =
      stripOwaspFormulaPrefixes(raw.category ?? mapped.Category ?? raw.Category) || 'GENERAL';
    const totalBookValue = roundPaise(stockQty * unitCost);

    validRows.push({
      skuId,
      itemDescription,
      description: itemDescription,
      category,
      stockQty,
      unitCost,
      nrvFloorPrice,
      ageDays,
      lastMovementDate,
      uom: stripOwaspFormulaPrefixes(raw.uom) || 'Nos',
      isCriticalSpare,
      isCriticalCncSpare: isCriticalSpare,
      leadTimeDays,
      minSafetyQty,
      totalBookValue,
      totalValue: totalBookValue,
      ...(typeof raw.vendorHash === 'string' ? { vendorHash: raw.vendorHash } : {}),
    });
  }

  return { validRows, quarantinedRows };
}

export async function parseAndNormalizeDirtyErpCsv(
  csvText: string,
  auditDate: string,
  clientSalt: string = 'operationalyst-browser-salt'
): Promise<{
  headers: string[];
  strippedColumns: string[];
  vendorHashes: Array<{ rowIndex: number; column: string; vendorHash: string }>;
  normalization: NormalizationResult;
  p1: EngineP1Result;
}> {
  const { headers, rows } = parseRfc4180Csv(csvText);
  const stripRes = await stripVendorColumnsClientSideSha256(rows, clientSalt);
  const normalization = normalizeErpStockRegister(stripRes.sanitizedRows as RawErpRow[], auditDate);
  // Ages were resolved during normalization (explicit ageDays, else movement date vs
  // auditDate), so passing auditDate again would override an explicit ageDays.
  const p1 = runEngineP1DeadStockCaroAndAs2(normalization.validRows);
  return {
    headers,
    strippedColumns: stripRes.strippedColumns,
    vendorHashes: stripRes.vendorHashes,
    normalization,
    p1,
  };
}

export function runEngineP1DeadStockCaroAndAs2(
  rows: NormalizedErpRow[],
  auditDate?: string
): EngineP1Result {
  let totalInventoryValue = 0;
  let deadStockValueOver180d = 0;
  let slowMovingValue91to180d = 0;
  let scrapRecoveryPotential = 0;

  const as2Buckets = {
    b0to90: 0,
    b91to180: 0,
    b181to365: 0,
    bOver365: 0,
  };

  const criticalSpareRestockAlerts: EngineP1Result['criticalSpareRestockAlerts'] = [];
  let criticalCncSparesShieldedCount = 0;

  for (const item of rows) {
    const val = roundPaise(item.totalBookValue);
    totalInventoryValue = roundPaise(totalInventoryValue + val);

    const dynamicAge =
      auditDate && item.lastMovementDate
        ? computeAgeDaysBetween(item.lastMovementDate, auditDate)
        : null;
    const effectiveAgeDays = dynamicAge !== null ? dynamicAge : item.ageDays;

    if (effectiveAgeDays <= 90) {
      as2Buckets.b0to90 = roundPaise(as2Buckets.b0to90 + val);
    } else if (effectiveAgeDays <= 180) {
      as2Buckets.b91to180 = roundPaise(as2Buckets.b91to180 + val);
      slowMovingValue91to180d = roundPaise(slowMovingValue91to180d + val);
    } else if (effectiveAgeDays <= 365) {
      as2Buckets.b181to365 = roundPaise(as2Buckets.b181to365 + val);
      if (!item.isCriticalSpare) {
        deadStockValueOver180d = roundPaise(deadStockValueOver180d + val);
      }
    } else {
      as2Buckets.bOver365 = roundPaise(as2Buckets.bOver365 + val);
      if (!item.isCriticalSpare) {
        deadStockValueOver180d = roundPaise(deadStockValueOver180d + val);
      }
    }

    if (effectiveAgeDays > 180 && !item.isCriticalSpare) {
      scrapRecoveryPotential = roundPaise(scrapRecoveryPotential + item.stockQty * item.nrvFloorPrice);
    } else if (item.isCriticalSpare) {
      criticalCncSparesShieldedCount++;
    }

    const needsRestock = item.stockQty < item.minSafetyQty;
    const isLongLeadCritical = item.isCriticalSpare || item.leadTimeDays >= 60;
    if (isLongLeadCritical && needsRestock) {
      criticalSpareRestockAlerts.push({
        skuId: item.skuId,
        itemDescription: item.itemDescription,
        stockQty: item.stockQty,
        minSafetyQty: item.minSafetyQty,
        leadTimeDays: item.leadTimeDays,
      });
    }
  }

  // Percentages are taken on integer paise with half-up rounding, so binary
  // floating point cannot round a half-paise down (5.75 x 22% = 1.27, not 1.26).
  const deadStockPaise = Math.round(deadStockValueOver180d * 100);
  const percentOfPaiseHalfUp = (paise: number, pct: number) =>
    Math.floor((paise * pct + 50) / 100) / 100;
  const annualOdCarryingBurn22Pct = percentOfPaiseHalfUp(deadStockPaise, 22);
  const caroBankDpExposure75PctHaircut = percentOfPaiseHalfUp(deadStockPaise, 75);

  return {
    totalInventoryValue,
    deadStockValueOver180d,
    slowMovingValue91to180d,
    annualOdCarryingBurn22Pct,
    caroBankDpExposure75PctHaircut,
    as2Buckets,
    scrapRecoveryPotential,
    criticalCncSparesShieldedCount,
    criticalSpareRestockAlerts,
  };
}

export function runEngineP2DualGateOtif(orders: OtifDispatchRow[]): EngineP2Result {
  const totalOrders = orders.length;
  let gate1FactoryDelayCount = 0;
  let gate2TransitDelayCount = 0;
  let shortShippedCount = 0;
  let perfectOtifCount = 0;

  for (const order of orders) {
    const promised = new Date(order.promisedDate).getTime();
    const dispatched = new Date(order.factoryDispatchDate).getTime();
    const delivered = new Date(order.actualDeliveryDate).getTime();

    const factoryDelayed = dispatched > promised;
    const transitDelayed = delivered > promised && !factoryDelayed;
    const shortShipped = order.shippedQty < order.orderedQty;

    if (factoryDelayed) gate1FactoryDelayCount++;
    if (transitDelayed) gate2TransitDelayCount++;
    if (shortShipped) shortShippedCount++;

    if (!factoryDelayed && !transitDelayed && !shortShipped) {
      perfectOtifCount++;
    }
  }

  const trueOtifPct = totalOrders > 0 ? (perfectOtifCount / totalOrders) * 100 : 0;

  return {
    totalOrders,
    gate1FactoryDelayCount,
    gate2TransitDelayCount,
    shortShippedCount,
    perfectOtifCount,
    trueOtifPct,
  };
}

export function runEngineP3FreightAndDetentionAudit(shipments: FreightShipmentRow[]): EngineP3Result {
  let totalBilledFreight = 0;
  let totalContractedFreight = 0;
  let overbillingAmount = 0;
  let detentionChargesAllowed = 0;
  const seenLrKeys = new Set<string>();
  const duplicateLrs: string[] = [];

  for (const s of shipments) {
    const compositeKey = `${s.transporterCode.trim()}::${s.lrNumber.trim()}`;
    if (seenLrKeys.has(compositeKey)) {
      duplicateLrs.push(compositeKey);
    } else {
      seenLrKeys.add(compositeKey);
    }

    totalBilledFreight += s.billedRate;
    totalContractedFreight += s.contractedRate;

    if (s.billedRate > s.contractedRate) {
      overbillingAmount += s.billedRate - s.contractedRate;
    }

    const freeWindow = s.freeWindowHours ?? 24;
    const hourlyRate = s.detentionRatePerHour ?? 200;
    if (s.detentionHours > freeWindow) {
      detentionChargesAllowed += (s.detentionHours - freeWindow) * hourlyRate;
    }
  }

  const auditedPayableFreight = totalContractedFreight + detentionChargesAllowed;

  return {
    totalBilledFreight,
    totalContractedFreight,
    overbillingAmount,
    detentionChargesAllowed,
    duplicateLrs,
    auditedPayableFreight,
  };
}

export function runEngineP4BlindBinVariance(items: BlindBinRow[]): EngineP4Result {
  const totalItems = items.length;
  let matchedCount = 0;
  let recountRequiredCount = 0;
  let totalShrinkageQty = 0;
  let totalShrinkageValue = 0;
  let totalSurplusQty = 0;
  let totalSurplusValue = 0;

  for (const item of items) {
    if (item.pass1Count !== item.pass2Count) {
      recountRequiredCount++;
      continue;
    }

    const physicalCount = item.pass1Count;
    const diff = physicalCount - item.bookQty;

    if (diff === 0) {
      matchedCount++;
    } else if (diff < 0) {
      const shrinkQty = Math.abs(diff);
      totalShrinkageQty += shrinkQty;
      totalShrinkageValue += shrinkQty * item.unitCost;
    } else {
      totalSurplusQty += diff;
      totalSurplusValue += diff * item.unitCost;
    }
  }

  const netRupeeVariance = totalSurplusValue - totalShrinkageValue;

  return {
    totalItems,
    matchedCount,
    recountRequiredCount,
    totalShrinkageQty,
    totalShrinkageValue,
    totalSurplusQty,
    totalSurplusValue,
    netRupeeVariance,
  };
}
