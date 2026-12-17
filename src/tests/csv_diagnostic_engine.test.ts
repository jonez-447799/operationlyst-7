/**
 * Free Diagnostic Sandbox engine: regression tests for real Tally / SAP / Busy exports.
 * Expected amounts were computed with Python Decimal (ROUND_HALF_UP to paise).
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import {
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
