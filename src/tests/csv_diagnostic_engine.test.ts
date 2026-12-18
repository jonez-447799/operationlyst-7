/**
 * Free Diagnostic Sandbox engine: regression tests for real Tally / SAP / Busy exports.
 * Expected amounts were computed with Python Decimal (ROUND_HALF_UP to paise).
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  lineValuePaise,
  parseInventoryCsv,
  runCsvDiagnostic,
  todayIsoIst,
} from '../engines/csvDiagnosticEngine';

const AUDIT_DATE = '2026-12-17';

const CANONICAL_TALLY_EXPORT = [
  'Part_ID,Part_Description,Closing_Stock_Qty,Unit_Cost_INR,Last_Movement_Date',
  'BRG-6205,Deep groove bearing,10,"1,23,456.78",01/01/2026',
  'HYD-SEAL-KIT,Seal kit,4,"₹4,500",2026-12-01',
  'SP-2210,Spindle drawbar assembly,1,"Rs. 2,50,000",15-Mar-2024',
  'mro-fanuc-srv-09,Servo amplifier,2,"75,000.50",01/06/2025',
  'EXACT-180D,Boundary item,1,1000,2026-06-20',
  'IDLE-181D,Boundary item,1,1000,2026-06-19',
].join('\n');

test('Indian comma, ₹ and Rs. amounts are parsed at full value, not truncated to ₹1 or ₹0', async () => {
  const res = await runCsvDiagnostic(CANONICAL_TALLY_EXPORT, AUDIT_DATE);
  assert.equal(res.total_skus, 6);
  assert.equal(res.total_book_value_inr, 1654568.8);
  assert.equal(res.quarantined_rows, 0);
});

test('dead stock is strictly more than 180 days idle (180 is not dead, 181 is)', async () => {
  const res = await runCsvDiagnostic(CANONICAL_TALLY_EXPORT, AUDIT_DATE);
  const deadSkus = res.slowMovingItems.map((i) => i.sku);
  assert.deepEqual(deadSkus, ['BRG-6205', 'IDLE-181D']);
  assert.equal(res.dead_stock_inr, 1235567.8);
  assert.equal(res.annual_carrying_burn_inr, 271824.92);
});

test('SP-2210 and named CNC/VMC spares are shielded even when the file does not flag them', async () => {
  const res = await runCsvDiagnostic(CANONICAL_TALLY_EXPORT, AUDIT_DATE);
  assert.equal(res.shielded_spares_count, 2);
  assert.equal(res.shielded_spares_value, 400001);
  for (const item of res.slowMovingItems) {
    assert.notEqual(item.sku, 'SP-2210');
    assert.notEqual(item.sku, 'MRO-FANUC-SRV-09');
  }
});

test('shorthand sandbox headers still work and a DaysIdle column is not overridden', async () => {
  const csv = [
    'SKU,Vendor,Qty,UnitCost,DaysIdle,IsCriticalSpare',
    'A-1,Sri Murugan Traders,5,200,400,no',
    'A-2,Sri Murugan Traders,3,"1,000",90,no',
    'SP-2210,Lakshmi Engineering Works,1,5000,900,no',
    'A-3,Kaveri Hydraulics,2,100,181,yes',
  ].join('\n');
  const res = await runCsvDiagnostic(csv, AUDIT_DATE);
  assert.equal(res.total_skus, 4);
  assert.equal(res.dead_stock_inr, 1000);
  assert.deepEqual(res.slowMovingItems.map((i) => i.sku), ['A-1']);
  assert.equal(res.shielded_spares_count, 2);
});

test('vendor names are replaced by VND_<16-HEX> hashes and never appear in the result', async () => {
  const csv = [
    'SKU,Vendor,Qty,UnitCost,DaysIdle',
    'A-1,Sri Murugan Traders,5,200,400',
  ].join('\n');
  const parsed = await parseInventoryCsv(csv, AUDIT_DATE);
  assert.match(parsed.records[0].vendor, /^VND_[0-9A-F]{16}$/);
  assert.deepEqual(parsed.strippedVendorColumns, ['Vendor']);
  const res = await runCsvDiagnostic(csv, AUDIT_DATE);
  assert.ok(!JSON.stringify(res).includes('Murugan'));
});

test('blank SKUs, negative stock, negative cost and ghost stock are quarantined, not summed', async () => {
  const csv = [
    'Part_ID,Closing_Stock_Qty,Unit_Cost_INR,Last_Movement_Date',
    ',5,100,2025-01-01',
    'NEG-QTY,-5,100,2025-01-01',
    'NEG-COST,5,-100,2025-01-01',
    'GHOST-1,5000000,1,2025-01-01',
    'OK-1,1,100,2025-01-01',
  ].join('\n');
  const res = await runCsvDiagnostic(csv, AUDIT_DATE);
  assert.equal(res.total_skus, 1);
  assert.equal(res.total_book_value_inr, 100);
  assert.equal(res.quarantined_rows, 4);
  assert.deepEqual(res.quarantine_reasons, {
    MISSING_SKU: 1,
    NEGATIVE_QTY: 1,
    INVALID_COST: 1,
    GHOST_STOCK: 1,
  });
});

test('audit date defaults to the calendar date in India, not UTC', () => {
  assert.equal(todayIsoIst(new Date('2026-12-17T20:00:00Z')), '2026-12-18');
  assert.equal(todayIsoIst(new Date('2026-12-17T10:00:00Z')), '2026-12-17');
});

test('line values are exact to the paise with half-up rounding, matching Python Decimal', () => {
  assert.equal(lineValuePaise(1, 1.005), 101);
  assert.equal(lineValuePaise(3, 0.335), 101);
  assert.equal(lineValuePaise(2, 0.0025), 1);
  assert.equal(lineValuePaise(7, 123456.785), 86419750);
});

test('a half-paise line is rounded up in the totals, not down', async () => {
  const res = await runCsvDiagnostic('SKU,Qty,UnitCost,DaysIdle\nA-1,1,1.005,10\n', AUDIT_DATE);
  assert.equal(res.total_book_value_inr, 1.01);
});

test('a blank alias column never overwrites a populated one, in either header order', async () => {
  for (const csv of [
    'SKU,Qty,DaysIdle,Unit_Cost,UnitCost\nA-1,1,181,100,\n',
    'SKU,Qty,DaysIdle,UnitCost,Unit_Cost\nA-1,1,181,,100\n',
  ]) {
    const res = await runCsvDiagnostic(csv, AUDIT_DATE);
    assert.equal(res.total_skus, 1);
    assert.equal(res.quarantined_rows, 0);
    assert.equal(res.dead_stock_inr, 100);
  }
});

test('a pre-filled vendorHash column is dropped, never passed through as a pseudonym', async () => {
  const parsed = await parseInventoryCsv(
    'SKU,Qty,UnitCost,DaysIdle,vendorHash\nA-1,1,100,200,Sri Murugan Traders\n',
    AUDIT_DATE
  );
  assert.equal(parsed.records[0].vendor, 'VND_UNSPECIFIED');
  const res = await runCsvDiagnostic(
    'SKU,Qty,UnitCost,DaysIdle,vendorHash\nA-1,1,100,200,Sri Murugan Traders\n',
    AUDIT_DATE
  );
  assert.ok(!JSON.stringify(res).includes('Murugan'));
});

test('a blank movement date counts as moved on the audit date, whenever the code runs', async () => {
  const csv = 'Part_ID,Closing_Stock_Qty,Unit_Cost_INR,Last_Movement_Date\nA-1,1,100,\n';
  for (const auditDate of ['2025-01-01', '2030-06-30']) {
    const res = await runCsvDiagnostic(csv, auditDate);
    assert.equal(res.total_skus, 1);
    assert.equal(res.dead_stock_inr, 0);
  }
});

test('a malformed "Rs..50" cost is quarantined as invalid, not read as 0.50', async () => {
  const res = await runCsvDiagnostic('SKU,Qty,UnitCost,DaysIdle\nA-1,1,Rs..50,200\nA-2,1,Rs. 50,200\n', AUDIT_DATE);
  assert.equal(res.total_skus, 1);
  assert.deepEqual(res.quarantine_reasons, { INVALID_COST: 1 });
  assert.equal(res.dead_stock_inr, 50);
});

test('the result carries the audit date it was computed for', async () => {
  const res = await runCsvDiagnostic(CANONICAL_TALLY_EXPORT, AUDIT_DATE);
  assert.equal(res.audit_date, AUDIT_DATE);
});

test('exponent-form inputs get the same exact half-up paise as their decimal equivalents', () => {
  assert.equal(lineValuePaise(0.0000001, 2250000), 23);
  assert.equal(lineValuePaise(0.000001, 225000), 23);
  assert.equal(lineValuePaise(1.5e-7, 1500000), 23);
});

test('22% carrying burn is rounded half-up on paise (5.75 -> 1.27, not 1.26)', async () => {
  const res = await runCsvDiagnostic('SKU,Qty,UnitCost,DaysIdle\nA-1,1,5.75,181\n', AUDIT_DATE);
  assert.equal(res.dead_stock_inr, 5.75);
  assert.equal(res.annual_carrying_burn_inr, 1.27);
});

test('"Rs/-" suffix and bracketed rupee amounts are read in full', async () => {
  const res = await runCsvDiagnostic(
    'SKU,Qty,UnitCost,DaysIdle\nA-1,1,250000 Rs/-,200\nA-2,1,"2,50,000 Rs.",200\n',
    AUDIT_DATE
  );
  assert.equal(res.quarantined_rows, 0);
  assert.equal(res.dead_stock_inr, 500000);
});

test('canonical CSV path keeps an explicit ageDays instead of re-ageing it from the audit date', async () => {
  const { parseAndNormalizeDirtyErpCsv } = await import('../engines/operationalystCanonicalEngines');
  const res = await parseAndNormalizeDirtyErpCsv(
    'Part_ID,Closing_Stock_Qty,Unit_Cost_INR,Last_Movement_Date,ageDays\nA-1,1,100,,400\n',
    AUDIT_DATE
  );
  assert.equal(res.p1.deadStockValueOver180d, 100);
});

test('currency markers, brackets and "/-" are accepted in any order', async () => {
  const res = await runCsvDiagnostic(
    'SKU,Qty,UnitCost,DaysIdle\nA-1,1,250000/- Rs,200\nA-2,1,250000/- INR,200\nA-3,1,"₹(1,000)",200\n',
    AUDIT_DATE
  );
  // A-3 is a negative cost (accounting brackets) and must be quarantined, not summed.
  assert.equal(res.total_skus, 2);
  assert.equal(res.dead_stock_inr, 500000);
  assert.deepEqual(res.quarantine_reasons, { INVALID_COST: 1 });
});
