/**
 * Free Diagnostic Sandbox engine (Tier 0), run entirely in the browser.
 *
 * This is a thin adapter over the canonical, tested pipeline in
 * operationalystCanonicalEngines.ts, so the sandbox and the rest of the product
 * read files the same way:
 *   - RFC-4180 CSV parsing (quoted "₹1,23,456.78" values survive)
 *   - Tally Prime / SAP / Busy header aliases (Part_ID, Closing_Stock_Qty, ...)
 *   - Indian comma, ₹ / INR / Rs. amount parsing
 *   - client-side SHA-256 vendor stripping (VND_<16-HEX>) before anything else
 *   - quarantine of blank SKUs, negative stock and invalid costs
 *   - SP-2210 and the 18 critical CNC/VMC spares always shielded
 *   - dead stock = strictly more than 180 days idle
 *
 * Nothing in this module leaves the browser. Authoritative workbook figures
 * still come from the Python Decimal engine (OP-11); this is the teaser view.
 */
import {
  CRITICAL_PROTECTED_SPARE_SKUS,
  normalizeErpStockRegister,
  parseRfc4180Csv,
  runEngineP1DeadStockCaroAndAs2,
  stripVendorColumnsClientSideSha256,
  type QuarantinedRow,
  type RawErpRow,
} from './operationalystCanonicalEngines';

export const DEAD_STOCK_THRESHOLD_DAYS = 180;

/** Hard cap from ERP sanitizer rule R4: anything above this is ghost stock. */
export const GHOST_STOCK_QTY_LIMIT = 1_000_000;

export interface InventoryRecord {
  sku: string;
  vendor: string;
  quantity: number;
  unitCost: number;
  lastMovedDaysAgo: number;
  isCriticalSpare: boolean;
  category?: string;
}

export interface DiagnosticResult {
  /** The date (IST, YYYY-MM-DD) the idle days were measured to. */
  audit_date: string;
  total_skus: number;
  total_book_value_inr: number;
  dead_stock_inr: number;
  annual_carrying_burn_inr: number;
  shielded_spares_count: number;
  shielded_spares_value: number;
  totalLeakValue: number;
  quarantined_rows: number;
  quarantine_reasons: Record<string, number>;
  stripped_vendor_columns: string[];
  slowMovingItems: Array<{
    sku: string;
    anonymizedVendor: string;
    quantity: number;
    holdingValue: number;
    daysInactive: number;
    isCriticalSpare: boolean;
  }>;
}

export interface ParsedInventory {
  auditDate: string;
  records: InventoryRecord[];
  quarantined: QuarantinedRow[];
  ghostStockRows: number;
  strippedVendorColumns: string[];
}

/**
 * Shorthand headers this sandbox has always accepted, mapped onto the raw keys
 * the canonical normalizer reads. Keys are compared lowercase with every
 * non-alphanumeric character removed, so "Unit Cost", "unit_cost" and
 * "UnitCost" all match. Vendor-like columns are renamed to vendor_name so the
 * SHA-256 stripper removes them.
 */
const SHORTHAND_HEADER_TO_RAW_KEY: Record<string, string> = {
  unitcost: 'unitCost',
  daysidle: 'ageDays',
  daysinactive: 'ageDays',
  idledays: 'ageDays',
  lastmoveddaysago: 'ageDays',
  lastmoveddays: 'ageDays',
  iscriticalspare: 'isCriticalSpare',
  criticalspare: 'isCriticalSpare',
  vendor: 'vendor_name',
  vendorname: 'vendor_name',
  supplier: 'supplier_name',
  suppliername: 'supplier_name',
};

function compactHeader(header: string): string {
  return header.toLowerCase().replace(/[^a-z0-9]/g, '');
}

function remapShorthandHeaders(rows: Array<Record<string, string>>): {
  rows: Array<Record<string, string>>;
  originalHeaderByKey: Map<string, string>;
} {
  const originalHeaderByKey = new Map<string, string>();
  const remapped = rows.map((row) => {
    const out: Record<string, string> = {};
    for (const [key, value] of Object.entries(row)) {
      const compact = compactHeader(key);
      // Only pseudonyms generated in this browser may reach the result, so a
      // pre-filled vendorHash column (which could hold a real name) is dropped.
      if (compact === 'vendorhash') continue;
      const target = SHORTHAND_HEADER_TO_RAW_KEY[compact];
      if (!target) {
        out[key] = value;
        continue;
      }
      // When several columns map to one field (e.g. Unit_Cost and UnitCost),
      // the first populated one wins and a blank one never overwrites it.
      if (String(value ?? '').trim() === '') continue;
      const existing = out[target];
      if (existing !== undefined && String(existing).trim() !== '') continue;
      out[target] = value;
      originalHeaderByKey.set(target, key);
    }
    return out;
  });
  return { rows: remapped, originalHeaderByKey };
}

/** Today's date in India (YYYY-MM-DD), used as the audit date. */
export function todayIsoIst(now: Date = new Date()): string {
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Kolkata',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(now);
}

function toPaise(inr: number): number {
  return Math.round(inr * 100);
}

/** Splits a finite number into exact decimal digits and scale, e.g. 1.005 -> 1005n, 3. */
function exactDecimal(n: number): { digits: bigint; scale: number } | null {
  // String(n) is the shortest exact form, possibly in exponent notation ("1e-7").
  const m = /^(-?)(\d+)(?:\.(\d+))?(?:e([+-]?\d+))?$/i.exec(String(n));
  if (!m) return null;
  const frac = m[3] ?? '';
  let digits = BigInt(`${m[1]}${m[2]}${frac}`);
  let scale = frac.length - Number(m[4] ?? 0);
  if (scale < 0) {
    digits *= 10n ** BigInt(-scale);
    scale = 0;
  }
  return { digits, scale };
}

/**
 * quantity x unit cost in paise, multiplied exactly in decimal and rounded
 * half-up (as Python Decimal ROUND_HALF_UP does), so 1 x 1.005 = 101 paise.
 */
export function lineValuePaise(quantity: number, unitCost: number): number {
  const q = exactDecimal(quantity);
  const c = exactDecimal(unitCost);
  if (!q || !c) return toPaise(quantity * unitCost);
  const numerator = q.digits * c.digits * 100n;
  const denominator = 10n ** BigInt(q.scale + c.scale);
  const negative = numerator < 0n;
  const magnitude = negative ? -numerator : numerator;
  const rounded = (magnitude * 2n + denominator) / (denominator * 2n);
  return Number(negative ? -rounded : rounded);
}

function fromPaise(paise: number): number {
  return paise / 100;
}

/**
 * Parses an ERP stock export, strips vendor PII in-browser and quarantines bad rows.
 */
export async function parseInventoryCsv(
  csvText: string,
  auditDate: string = todayIsoIst()
): Promise<ParsedInventory> {
  const { rows } = parseRfc4180Csv(csvText);
  const remapped = remapShorthandHeaders(rows);
  const stripped = await stripVendorColumnsClientSideSha256(remapped.rows);
  const { validRows, quarantinedRows } = normalizeErpStockRegister(
    stripped.sanitizedRows as RawErpRow[],
    auditDate
  );

  const records: InventoryRecord[] = [];
  let ghostStockRows = 0;
  for (const row of validRows) {
    if (row.stockQty > GHOST_STOCK_QTY_LIMIT) {
      ghostStockRows += 1;
      continue;
    }
    records.push({
      sku: row.skuId.toUpperCase(),
      vendor: row.vendorHash ?? 'VND_UNSPECIFIED',
      quantity: row.stockQty,
      unitCost: row.unitCost,
      lastMovedDaysAgo: row.ageDays,
      isCriticalSpare: row.isCriticalSpare,
      category: row.category,
    });
  }

  return {
    auditDate,
    records,
    quarantined: quarantinedRows,
    ghostStockRows,
    strippedVendorColumns: stripped.strippedColumns.map(
      (column) => remapped.originalHeaderByKey.get(column) ?? column
    ),
  };
}

/** Backwards-compatible helper: parsed, anonymized records only. */
export async function parseAndAnonymizeCsv(
  csvText: string,
  auditDate: string = todayIsoIst()
): Promise<InventoryRecord[]> {
  return (await parseInventoryCsv(csvText, auditDate)).records;
}

/**
 * Pure summary of parsed records. Critical spares are shielded whether or not
 * the uploaded file flags them, and their value never counts as dead stock.
 */
export function summarizeInventory(
  parsed: Pick<ParsedInventory, 'records'> &
    Partial<
      Pick<ParsedInventory, 'auditDate' | 'quarantined' | 'ghostStockRows' | 'strippedVendorColumns'>
    >
): DiagnosticResult {
  const { records } = parsed;

  const normalized = records.map((r) => {
    const isCriticalSpare =
      r.isCriticalSpare || CRITICAL_PROTECTED_SPARE_SKUS.has(r.sku.toUpperCase());
    const lineValue = fromPaise(lineValuePaise(r.quantity, r.unitCost));
    return {
      skuId: r.sku,
      itemDescription: r.sku,
      description: r.sku,
      category: r.category ?? 'GENERAL',
      stockQty: r.quantity,
      unitCost: r.unitCost,
      nrvFloorPrice: r.unitCost,
      ageDays: r.lastMovedDaysAgo,
      lastMovementDate: '',
      uom: 'Nos',
      isCriticalSpare,
      isCriticalCncSpare: isCriticalSpare,
      leadTimeDays: 0,
      minSafetyQty: 0,
      totalBookValue: lineValue,
      totalValue: lineValue,
    };
  });

  // Ages were resolved once during normalization (DaysIdle column or
  // Last_Movement_Date vs audit date), so no audit date is passed here.
  const p1 = runEngineP1DeadStockCaroAndAs2(normalized);

  let shieldedPaise = 0;
  const slowMovingItems: DiagnosticResult['slowMovingItems'] = [];
  normalized.forEach((row, i) => {
    if (row.isCriticalSpare) {
      shieldedPaise += toPaise(row.totalBookValue);
    } else if (row.ageDays > DEAD_STOCK_THRESHOLD_DAYS) {
      slowMovingItems.push({
        sku: row.skuId,
        anonymizedVendor: records[i].vendor,
        quantity: row.stockQty,
        holdingValue: row.totalBookValue,
        daysInactive: row.ageDays,
        isCriticalSpare: false,
      });
    }
  });
  slowMovingItems.sort((a, b) => b.holdingValue - a.holdingValue || a.sku.localeCompare(b.sku));

  const quarantineReasons: Record<string, number> = {};
  for (const q of parsed.quarantined ?? []) {
    quarantineReasons[q.reasonCode] = (quarantineReasons[q.reasonCode] ?? 0) + 1;
  }
  if (parsed.ghostStockRows) {
    quarantineReasons.GHOST_STOCK = parsed.ghostStockRows;
  }

  return {
    audit_date: parsed.auditDate ?? todayIsoIst(),
    total_skus: records.length,
    total_book_value_inr: p1.totalInventoryValue,
    dead_stock_inr: p1.deadStockValueOver180d,
    annual_carrying_burn_inr: p1.annualOdCarryingBurn22Pct,
    shielded_spares_count: p1.criticalCncSparesShieldedCount,
    shielded_spares_value: fromPaise(shieldedPaise),
    totalLeakValue: p1.deadStockValueOver180d,
    quarantined_rows: (parsed.quarantined?.length ?? 0) + (parsed.ghostStockRows ?? 0),
    quarantine_reasons: quarantineReasons,
    stripped_vendor_columns: parsed.strippedVendorColumns ?? [],
    slowMovingItems,
  };
}

/** One call from raw CSV text to the sandbox diagnostic. */
export async function runCsvDiagnostic(
  csvText: string,
  auditDate: string = todayIsoIst()
): Promise<DiagnosticResult> {
  return summarizeInventory(await parseInventoryCsv(csvText, auditDate));
}
