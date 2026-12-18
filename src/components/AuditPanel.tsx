import React, { useState, useEffect } from 'react';
import { PDFDownloadLink } from '@react-pdf/renderer';
import { CfoBriefPdf } from './CfoBriefPdf';
import { runCsvDiagnostic, todayIsoIst, DiagnosticResult } from '../engines/csvDiagnosticEngine';

/** A result together with the file and labels it was produced from. */
interface BoundDiagnostic {
  result: DiagnosticResult;
  plantName: string;
  fileName: string;
}

const describeQuarantine = (reasons: Record<string, number>) =>
  Object.entries(reasons)
    .map(([reason, count]) => `${reason.replace(/_/g, ' ').toLowerCase()} ×${count}`)
    .join(', ');

const formatInr = (amount: number) =>
  `₹${amount.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

export const AuditPanel: React.FC = () => {
  const [plantName, setPlantName] = useState<string>('Chennai Plant 01');
  const [freightLeak, setFreightLeak] = useState<number>(0);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [analysis, setAnalysis] = useState<BoundDiagnostic | null>(null);
  const diagnosticResult = analysis?.result ?? null;

  useEffect(() => {
    const apiUrl = import.meta.env.VITE_FREIGHT_API_URL;
    if (apiUrl) {
      fetch(`${apiUrl}/health`)
        .then((res) => res.json())
        .then((data) => {
          if (data && data.status === 'ok') {
            console.log('Freight API service healthy:', data);
          }
        })
        .catch((err) => {
          console.warn('Freight API fetch skipped/failed, using fallback:', err);
        });
    }
  }, []);

  const handleFileUpload = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const input = event.target;
    const file = input.files?.[0];
    if (!file) return;

    // A new upload replaces the previous result, so a rejected file can never
    // leave an earlier brief downloadable as if it were current.
    setLoading(true);
    setError(null);
    setAnalysis(null);
    const boundPlantName = plantName.trim() || 'Unnamed plant';

    try {
      const text = await file.text();
      const res = await runCsvDiagnostic(text, todayIsoIst());
      if (res.total_skus === 0) {
        throw new Error(
          res.quarantined_rows > 0
            ? `No usable rows: all ${res.quarantined_rows} rows were quarantined (${describeQuarantine(res.quarantine_reasons)}).`
            : 'No stock rows found. Check that the file has a header row and the columns listed above.'
        );
      }
      setAnalysis({ result: res, plantName: boundPlantName, fileName: file.name });
    } catch (err: any) {
      console.error(err);
      setError(err?.message || 'Failed to process CSV diagnostic.');
    } finally {
      setLoading(false);
      // Let the same file be chosen again after it has been corrected.
      input.value = '';
    }
  };

  return (
    <div className="w-full max-w-4xl mx-auto p-6 bg-black text-[#F8FAFC] border border-[#F59E0B]/30 rounded-xl shadow-2xl space-y-6">
      <div className="border-b border-[#F59E0B]/20 pb-4">
        <h2 className="text-2xl font-bold tracking-tight text-[#F59E0B]">
          In-Browser CSV Diagnostic & Freight Corridor Audit
        </h2>
        <p className="text-sm text-[#F8FAFC]/70 mt-1">
          SHA-256 client-side vendor anonymization · runs entirely in your browser
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div>
          <label className="block text-xs font-semibold uppercase tracking-wider text-[#F8FAFC]/80 mb-2">
            Plant Name / Facility ID
          </label>
          <input
            type="text"
            value={plantName}
            onChange={(e) => setPlantName(e.target.value)}
            className="w-full bg-[#121212] border border-[#F59E0B]/40 rounded px-3 py-2 text-[#F8FAFC] focus:outline-none focus:border-[#F59E0B]"
            placeholder="e.g., Hosur Unit 2"
          />
        </div>
        <div>
          <label className="block text-xs font-semibold uppercase tracking-wider text-[#F8FAFC]/80 mb-2">
            90-Day Freight Leak Estimate (INR, optional)
          </label>
          <input
            type="number"
            value={freightLeak}
            onChange={(e) => setFreightLeak(Number(e.target.value) || 0)}
            className="w-full bg-[#121212] border border-[#F59E0B]/40 rounded px-3 py-2 text-[#F8FAFC] focus:outline-none focus:border-[#F59E0B]"
            placeholder="0 = not assessed"
          />
        </div>
      </div>

      <div className="border border-dashed border-[#F59E0B]/50 rounded-lg p-6 text-center bg-[#121212]/50 focus-within:ring-2 focus-within:ring-[#F59E0B] focus-within:ring-offset-2 focus-within:ring-offset-black">
        <label className="cursor-pointer inline-flex flex-col items-center justify-center space-y-2">
          <span className="text-sm font-medium text-[#F59E0B]">
            {loading ? 'Running in-browser diagnostic...' : 'Upload Stock Register CSV (Tally / SAP / Busy)'}
          </span>
          <span className="text-xs text-[#F8FAFC]/60">
            Columns: Part_ID, Part_Description, Closing_Stock_Qty, Unit_Cost_INR, Last_Movement_Date (or SKU, Qty, UnitCost, DaysIdle). Vendor columns are hashed before processing.
          </span>
          <input
            type="file"
            accept=".csv"
            onChange={handleFileUpload}
            disabled={loading}
            className="sr-only"
          />
        </label>
      </div>

      {error && (
        <div className="p-3 bg-red-950/80 border border-red-500/50 rounded text-red-200 text-sm">
          {error}
        </div>
      )}

      {diagnosticResult && (
        <div className="space-y-4 bg-[#121212] p-5 rounded-lg border border-[#F59E0B]/30">
          <h3 className="text-lg font-semibold text-[#F59E0B]">Diagnostic Summary</h3>
          <div className="text-xs text-[#F8FAFC]/70">
            {analysis?.plantName} · {analysis?.fileName} · audit date {diagnosticResult.audit_date}
            {analysis && (plantName.trim() || 'Unnamed plant') !== analysis.plantName && (
              <span className="block text-[#F59E0B] mt-1">
                Plant name changed since this analysis. Upload the file again to use the new name in the brief.
              </span>
            )}
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 text-center">
            <div className="p-3 bg-black rounded border border-[#F8FAFC]/10">
              <div className="text-2xl font-bold text-[#F8FAFC]">{diagnosticResult.total_skus}</div>
              <div className="text-xs text-[#F8FAFC]/70 uppercase mt-1">Total SKUs Checked</div>
            </div>
            <div className="p-3 bg-black rounded border border-[#F8FAFC]/10">
              <div className="text-2xl font-bold text-[#F59E0B]">
                {diagnosticResult.shielded_spares_count}
              </div>
              <div className="text-xs text-[#F8FAFC]/70 uppercase mt-1">Shielded Spares</div>
            </div>
            <div className="p-3 bg-black rounded border border-[#F8FAFC]/10">
              <div className="text-2xl font-bold text-[#F59E0B]">
                {formatInr(diagnosticResult.dead_stock_inr)}
              </div>
              <div className="text-xs text-[#F8FAFC]/70 uppercase mt-1">Dead Stock &gt;180d (INR)</div>
            </div>
          </div>
          <div className="text-xs text-[#F8FAFC]/70 space-y-1">
            <div>
              Book value checked: {formatInr(diagnosticResult.total_book_value_inr)} · Carrying burn on
              dead stock (22%/yr): {formatInr(diagnosticResult.annual_carrying_burn_inr)}
            </div>
            {diagnosticResult.quarantined_rows > 0 && (
              <div className="text-[#F59E0B]">
                {diagnosticResult.quarantined_rows} row(s) quarantined and excluded:{' '}
                {describeQuarantine(diagnosticResult.quarantine_reasons)}
              </div>
            )}
          </div>

          <div className="pt-4 flex justify-end">
            <PDFDownloadLink
              document={
                <CfoBriefPdf
                  plantName={analysis?.plantName ?? plantName}
                  auditDate={diagnosticResult.audit_date}
                  sourceFileName={analysis?.fileName}
                  result={diagnosticResult}
                  freightCorridorLeakInr={freightLeak}
                />
              }
              fileName={`CFO_Brief_${(analysis?.plantName ?? plantName).replace(/[^A-Za-z0-9]+/g, '_')}_${diagnosticResult.audit_date}.pdf`}
              className="px-4 py-2 bg-[#F59E0B] hover:bg-[#F59E0B]/80 text-black font-semibold text-sm rounded shadow transition-colors"
            >
              {({ loading: pdfLoading }) =>
                pdfLoading ? 'Generating CFO Brief PDF...' : 'Download CFO Brief PDF'
              }
            </PDFDownloadLink>
          </div>
        </div>
      )}
    </div>
  );
};

export default AuditPanel;
