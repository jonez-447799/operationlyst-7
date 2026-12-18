import React from 'react';
import { Document, Page, Text, View, StyleSheet } from '@react-pdf/renderer';
import type { DiagnosticResult } from '../engines/csvDiagnosticEngine';

const styles = StyleSheet.create({
  page: {
    padding: 35,
    fontFamily: 'Helvetica',
    fontSize: 10,
    color: '#1a1a1a',
    backgroundColor: '#ffffff',
  },
  header: {
    marginBottom: 20,
    borderBottomWidth: 2,
    borderBottomColor: '#0f172a',
    paddingBottom: 10,
  },
  title: {
    fontSize: 22,
    fontWeight: 'bold',
    color: '#0f172a',
    textTransform: 'uppercase',
  },
  subtitle: {
    fontSize: 11,
    color: '#64748b',
    marginTop: 4,
  },
  section: {
    marginBottom: 20,
    padding: 12,
    backgroundColor: '#f8fafc',
    borderRadius: 4,
    borderWidth: 1,
    borderColor: '#e2e8f0',
  },
  sectionTitle: {
    fontSize: 14,
    fontWeight: 'bold',
    color: '#1e293b',
    marginBottom: 8,
    borderBottomWidth: 1,
    borderBottomColor: '#cbd5e1',
    paddingBottom: 4,
  },
  text: {
    fontSize: 10,
    lineHeight: 1.5,
    color: '#334155',
    marginBottom: 6,
  },
  bulletList: {
    marginLeft: 10,
    marginTop: 4,
  },
  bulletItem: {
    fontSize: 9.5,
    lineHeight: 1.4,
    color: '#475569',
    marginBottom: 4,
  },
  bold: {
    fontWeight: 'bold',
    color: '#0f172a',
  },
  pageNumber: {
    position: 'absolute',
    fontSize: 9,
    bottom: 40,
    left: 35,
    right: 35,
    textAlign: 'center',
    color: '#94a3b8',
  },
  footerSignoff: {
    marginTop: 30,
    borderTopWidth: 1,
    borderTopColor: '#cbd5e1',
    paddingTop: 12,
  },
  footerText: {
    fontSize: 9,
    color: '#475569',
    lineHeight: 1.4,
  },
  footerHighlight: {
    fontSize: 9.5,
    fontWeight: 'bold',
    color: '#0f172a',
  },
});

const tableStyles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    borderBottomWidth: 0.5,
    borderBottomColor: '#cbd5e1',
    paddingVertical: 4,
  },
  headRow: {
    flexDirection: 'row',
    borderBottomWidth: 1,
    borderBottomColor: '#0f172a',
    paddingVertical: 4,
  },
  label: { flex: 3, fontSize: 9.5 },
  value: { flex: 2, fontSize: 9.5, textAlign: 'right', fontFamily: 'Helvetica-Bold' },
  cellSku: { flex: 3, fontSize: 9 },
  cellNum: { flex: 2, fontSize: 9, textAlign: 'right' },
  note: { fontSize: 8.5, color: '#475569', marginTop: 6, lineHeight: 1.4 },
});

/** Built-in PDF fonts have no rupee glyph, so amounts print as "INR 12,34,567.80". */
export function formatInrForPdf(amount: number): string {
  return `INR ${amount.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export interface CfoBriefPdfProps {
  plantName: string;
  auditDate: string;
  result: DiagnosticResult;
  /** Name of the uploaded file the figures came from. */
  sourceFileName?: string;
  /** Optional estimate typed in by the visitor; 0 means not assessed. */
  freightCorridorLeakInr?: number;
}

const MetricRow: React.FC<{ label: string; value: string }> = ({ label, value }) => (
  <View style={tableStyles.row}>
    <Text style={tableStyles.label}>{label}</Text>
    <Text style={tableStyles.value}>{value}</Text>
  </View>
);

export const CfoBriefPdf: React.FC<CfoBriefPdfProps> = ({
  plantName,
  auditDate,
  result,
  sourceFileName,
  freightCorridorLeakInr = 0,
}) => {
  const topIdle = result.slowMovingItems.slice(0, 12);
  return (
    <Document title={`Operationalyst Diagnostic Brief - ${plantName}`} author="Snowin Ventures">
      {/* Page 1: the numbers from the uploaded stock register */}
      <Page size="A4" style={styles.page}>
        <View style={styles.header}>
          <Text style={styles.title}>Operationalyst Diagnostic Brief</Text>
          <Text style={styles.subtitle}>
            {plantName} · Audit date {auditDate} · Page 1 of 2
          </Text>
          {sourceFileName ? (
            <Text style={styles.subtitle}>Source file: {sourceFileName}</Text>
          ) : null}
        </View>

        <View style={styles.section}>
          <Text style={styles.sectionTitle}>1. Stock Register Summary</Text>
          <MetricRow label="SKUs checked" value={result.total_skus.toLocaleString('en-IN')} />
          <MetricRow label="Book value checked" value={formatInrForPdf(result.total_book_value_inr)} />
          <MetricRow
            label="Dead stock (idle more than 180 days, spares excluded)"
            value={formatInrForPdf(result.dead_stock_inr)}
          />
          <MetricRow
            label="Annual carrying burn on dead stock (22%/yr)"
            value={formatInrForPdf(result.annual_carrying_burn_inr)}
          />
          <MetricRow
            label={`Critical CNC/VMC spares shielded (${result.shielded_spares_count})`}
            value={formatInrForPdf(result.shielded_spares_value)}
          />
          {freightCorridorLeakInr > 0 && (
            <MetricRow
              label="90-day freight corridor leak (your estimate, not audited)"
              value={formatInrForPdf(freightCorridorLeakInr)}
            />
          )}
          {result.quarantined_rows > 0 && (
            <Text style={tableStyles.note}>
              {result.quarantined_rows} row(s) were quarantined and excluded from these totals (
              {Object.entries(result.quarantine_reasons)
                .map(([reason, count]) => `${reason.replace(/_/g, ' ').toLowerCase()} x${count}`)
                .join(', ')}
              ).
            </Text>
          )}
        </View>

        <View style={styles.section}>
          <Text style={styles.sectionTitle}>2. Largest Idle Items (top {topIdle.length})</Text>
          {topIdle.length === 0 ? (
            <Text style={styles.text}>No non-spare item has been idle for more than 180 days.</Text>
          ) : (
            <View>
              <View style={tableStyles.headRow}>
                <Text style={tableStyles.cellSku}>SKU</Text>
                <Text style={tableStyles.cellNum}>Qty</Text>
                <Text style={tableStyles.cellNum}>Days idle</Text>
                <Text style={tableStyles.cellNum}>Book value</Text>
              </View>
              {topIdle.map((item) => (
                <View style={tableStyles.row} key={item.sku}>
                  <Text style={tableStyles.cellSku}>{item.sku}</Text>
                  <Text style={tableStyles.cellNum}>{item.quantity.toLocaleString('en-IN')}</Text>
                  <Text style={tableStyles.cellNum}>{item.daysInactive}</Text>
                  <Text style={tableStyles.cellNum}>{formatInrForPdf(item.holdingValue)}</Text>
                </View>
              ))}
            </View>
          )}
        </View>

        <Text style={styles.pageNumber}>Page 1 of 2 · Operationalyst Diagnostic Brief</Text>
      </Page>

      {/* Page 2: how the figures were produced, and next steps */}
      <Page size="A4" style={styles.page}>
        <View style={styles.header}>
          <Text style={styles.title}>Operationalyst Diagnostic Brief</Text>
          <Text style={styles.subtitle}>Method, Spares Shield & Next Steps · Page 2 of 2</Text>
        </View>

        <View style={styles.section}>
          <Text style={styles.sectionTitle}>3. Critical Spares Shield</Text>
          <Text style={styles.text}>
            SP-2210 and the 18 critical CNC/VMC breakdown spares are always kept off the idle-stock
            hitlist, whether or not your file flags them, so a scrap or liquidation drive never removes
            a part that would stop a machine.
          </Text>
        </View>

        <View style={styles.section}>
          <Text style={styles.sectionTitle}>4. How These Figures Were Produced</Text>
          <View style={styles.bulletList}>
            <Text style={styles.bulletItem}>
              • Computed in your browser from the uploaded stock register. The file was not uploaded.
            </Text>
            <Text style={styles.bulletItem}>
              • Vendor and supplier columns were replaced by one-way SHA-256 hashes before any calculation
              {result.stripped_vendor_columns.length > 0
                ? ` (${result.stripped_vendor_columns.join(', ')}).`
                : '.'}
            </Text>
            <Text style={styles.bulletItem}>
              • Idle days come from Last_Movement_Date measured to the audit date (or a DaysIdle column).
            </Text>
            <Text style={styles.bulletItem}>
              • Rows with a blank SKU, negative stock, invalid cost or more than 10,00,000 units are quarantined.
            </Text>
          </View>
        </View>

        <View style={styles.section}>
          <Text style={styles.sectionTitle}>5. Next Step: 48-Hour Verified Audit</Text>
          <Text style={styles.text}>
            This free diagnostic is indicative. The 48-hour audit re-computes every figure in the
            fixed-point Decimal engine and adds CARO 2020 bank drawing-power exposure, AS-2 / Ind AS 2
            ageing, freight rate-card and Section 43B(h) MSME payables checks in an 8-tab workbook.
          </Text>
        </View>

        <View style={styles.footerSignoff}>
          <Text style={styles.footerText}>
            Generated automatically by the Operationalyst sandbox. Verified audits are reviewed and
            signed by:
          </Text>
          <Text style={styles.footerHighlight}>C.JONES SNOWIN</Text>
          <Text style={styles.footerText}>Founder & Project Lead, Snowin Ventures</Text>
          <Text style={styles.footerText}>UDYAM Registration: UDYAM-TN-02-0444630</Text>
          <Text style={styles.footerText}>Tax Status: 0% GST Bill of Supply</Text>
        </View>

        <Text style={styles.pageNumber}>Page 2 of 2 · Operationalyst Diagnostic Brief</Text>
      </Page>
    </Document>
  );
};

export default CfoBriefPdf;
