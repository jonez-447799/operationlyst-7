import React, { useState, useMemo } from 'react';
import * as XLSX from 'xlsx';
import { SampleAuditPage } from './commercial/SampleAuditPage';
import AuditPanel from './components/AuditPanel';
import {
  ShieldCheck,
  TrendingDown,
  FileSpreadsheet,
  Printer,
  Building2,
  CheckCircle2,
  AlertTriangle,
  FileText,
  Layers,
  Download,
  Upload,
  DollarSign,
  Calculator,
  RefreshCw,
  ArrowRight,
  Lock,
  ShieldAlert,
  Info,
  ExternalLink,
  ChevronRight,
  Sparkles,
  PhoneCall,
  Mail,
  X
} from 'lucide-react';

const FOUNDER_SIGNOFF = "Reviewed & Signed Off by C.JONES SNOWIN · Founder & Project Lead | Operationalyst (A Snowin Ventures Platform, Chennai) · B.Com (Loyola College) · MBA (Supply Chain & Finance) · Udyam MSME: UDYAM-TN-02-0444630 · 0% GST Bill of Supply · jonessnowin@operationalyst.com · +91 90805 40047";

interface BenchmarkSKU {
  code: string;
  desc: string;
  cat: 'RM' | 'WIP' | 'FG' | 'MRO';
  days: number;
  bookVal: number;
  nrvFloor: number;
  action: string;
  isSpare?: boolean;
}

const BENCHMARK_ITEMS: BenchmarkSKU[] = [
  { code: 'RM-SS316-FLG-4402', desc: 'Forged Flange Blank SS316 (RM)', cat: 'RM', days: 384, bookVal: 1480000, nrvFloor: 1140000, action: 'Mill Credit Swap (Q3 PO)' },
  { code: 'RM-EN353-CRB-112', desc: 'Case-Hardening Alloy Bar 65mm (RM)', cat: 'RM', days: 342, bookVal: 1290000, nrvFloor: 1020000, action: 'Dealer Buyback / Inter-Plant Transfer' },
  { code: 'RM-CUETP-BUS-309', desc: 'Electrolytic Copper Busbar Strip (RM)', cat: 'RM', days: 229, bookVal: 1185000, nrvFloor: 1090000, action: 'Spot Metal Index Liquidation' },
  { code: 'FG-ALU-HSG-910A', desc: 'Die-Cast Gearbox Cover Rev-A (FG)', cat: 'FG', days: 276, bookVal: 960000, nrvFloor: 385000, action: 'OEM ECN Obsolescence Claim + Remelt' },
  { code: 'WIP-EN24-SHF-208', desc: 'Turned Drive Shaft Batch #14 (WIP)', cat: 'WIP', days: 412, bookVal: 645000, nrvFloor: 597000, action: 'Re-Machine OD to Rev-B Active SKU' },
];

const SPARES_GUARD = [
  { code: 'MRO-SIEM-PLC-840D', desc: 'Sinumerik 840D sl NCU Control Card', days: 610, val: 540000, lead: '16w Import', status: 'SHIELDED — DO NOT SCRAP (₹4.5L/day loss avoided)' },
  { code: 'MRO-FANUC-SRV-09', desc: 'CNC Alpha Spindle Drive Module', days: 518, val: 485000, lead: '14w Import', status: 'SHIELDED — DO NOT SCRAP (₹4.2L/day loss avoided)' },
  { code: 'MRO-INDUCT-SCR-12', desc: 'Induction Hardening Thyristor Stack', days: 475, val: 312000, lead: '10w Lead', status: 'SHIELDED — DO NOT SCRAP' },
  { code: 'MRO-NSK-7018-CTY', desc: 'Matched Angular Spindle Bearing Pair', days: 392, val: 218000, lead: '8w Lead', status: 'SHIELDED — DO NOT SCRAP' },
];

const FREIGHT_LEAKS = [
  { corridor: 'FRT-HOS-ORG-L04', route: 'Hosur → Oragadam Inbound Milk-Run (9T FTL)', billed: 1820000, leak: 235000, fix: 'Reset 9T FTL Slab + 6-Hr Halting Cap' },
  { corridor: 'FRT-PUN-CHN-L09', route: 'Chakan (Pune) → Chennai Inbound', billed: 1640000, leak: 302000, fix: 'Match Billing to E-Way Bill Net Weight' },
  { corridor: 'FRT-AMB-SRP-L01', route: 'Ambattur → Sriperumbudur Shuttle', billed: 940000, leak: 216000, fix: 'Eliminate Empty-Return Trip Billing' },
  { corridor: 'FRT-ORG-PRT-L12', route: 'Oragadam → Ennore Port', billed: 890000, leak: 187000, fix: 'Recover Pre-Cutoff Weekend Detention' },
];

export default function App() {
  const pathnameLower = typeof window !== 'undefined'
    ? window.location.pathname.toLowerCase()
    : '';
  const explicitParam = typeof window !== 'undefined'
    ? new URLSearchParams(window.location.search).get('view')?.toLowerCase()
    : null;
  const isDedicatedAuditRoute =
    pathnameLower === '/audit' || explicitParam === 'sample-audit';

  if (isDedicatedAuditRoute) {
    return (
      <SampleAuditPage
        onBackToHome={() => {
          window.location.href = '/';
        }}
        onOpenPlatform={() => {
          window.location.href = '/?view=platform';
        }}
      />
    );
  }

  const [activeNav, setActiveNav] = useState<'overview' | 'sandbox' | 'brief' | 'pricing'>('overview');
  const [activeTab, setActiveTab] = useState<string>('01_Exec_Health');
  const [showModal, setShowModal] = useState<boolean>(false);

  const formatINR = (val: number) => {
    return new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(val);
  };

  const handleDownloadXLSX = () => {
    const wb = XLSX.utils.book_new();

    // 01_Exec_Health
    const sheet1Data = [
      ['Metric', 'Value (INR)', 'Notes'],
      ['Reconciled Book Stock', 68500000, '1,420 SKUs across RM, WIP, FG, MRO'],
      ['Gross Idle Stock (>180 Days)', 14250000, '20.8% of Total Book Stock'],
      ['Shielded CNC/VMC Spares', 2450000, '18 Critical Spares Protected'],
      ['Actionable Cash-Trap Stock', 11800000, '₹74,35,000 Immediate NRV/Swap Floor'],
      ['Annual Carrying Burn (22%/Yr)', 2596000, '₹2.16L/mo silent bleed'],
      ['Bank Drawing Power Haircut Risk', 8850000, 'at 75% advance rate under CARO 3(ii)(b)'],
      ['90-Day Freight Overbilling Leak', 940000, 'Annualized leak across 4 key corridors'],
      ['Blocked Auto-Replenishment Open POs', 1950000, 'Min-Max rules reset in ERP']
    ];
    const ws1 = XLSX.utils.aoa_to_sheet(sheet1Data);
    XLSX.utils.book_append_sheet(wb, ws1, '01_Exec_Health');

    // 02_Idle_180d_Hitlist
    const sheet2Data = [
      ['SKU Code', 'Description', 'Category', 'Days Idle', 'Book Value (INR)', 'NRV Floor (INR)', 'Recommended Action'],
      ['RM-SS316-FLG-4402', 'Forged Flange Blank SS316 (RM)', 'RM', 384, 1480000, 1140000, 'Mill Credit Swap (Q3 PO)'],
      ['RM-EN353-CRB-112', 'Case-Hardening Alloy Bar 65mm (RM)', 'RM', 342, 1290000, 1020000, 'Dealer Buyback / Inter-Plant Transfer'],
      ['RM-CUETP-BUS-309', 'Electrolytic Copper Busbar Strip (RM)', 'RM', 229, 1185000, 1090000, 'Spot Metal Index Liquidation'],
      ['FG-ALU-HSG-910A', 'Die-Cast Gearbox Cover Rev-A (FG)', 'FG', 276, 960000, 385000, 'OEM ECN Obsolescence Claim + Remelt'],
      ['WIP-EN24-SHF-208', 'Turned Drive Shaft Batch #14 (WIP)', 'WIP', 412, 645000, 597000, 'Re-Machine OD to Rev-B Active SKU']
    ];
    const ws2 = XLSX.utils.aoa_to_sheet(sheet2Data);
    XLSX.utils.book_append_sheet(wb, ws2, '02_Idle_180d_Hitlist');

    // 03_CARO_Bank_DP
    const sheet3Data = [
      ['Class', 'Physical Value (INR)', 'Book Value (INR)', 'Discrepancy %', 'CARO 10% Compliance'],
      ['Raw Materials (RM)', 34100000, 35000000, '2.57%', 'COMPLIANT (<10%)'],
      ['Work-In-Progress (WIP)', 15510000, 16000000, '3.06%', 'COMPLIANT (<10%)'],
      ['Finished Goods (FG)', 12750000, 13000000, '1.92%', 'COMPLIANT (<10%)'],
      ['MRO & Spares', 4425000, 4500000, '1.67%', 'COMPLIANT (<10%)'],
      ['Total / Bank DP Haircut Risk', 66785000, 68500000, '2.50%', 'DP Risk: ₹88,50,000 at 75% Advance']
    ];
    const ws3 = XLSX.utils.aoa_to_sheet(sheet3Data);
    XLSX.utils.book_append_sheet(wb, ws3, '03_CARO_Bank_DP');

    // 04_AS2_NRV_Ageing
    const sheet4Data = [
      ['Ageing Bucket', 'Book Value (INR)', 'NRV Value (INR)', 'AS-2 Write-Down (INR)', 'Audit Remarks'],
      ['0–90 Days Active', 41800000, 41800000, 0, 'Valued at Cost'],
      ['91–180 Days Slow-Moving', 12450000, 12450000, 0, 'Monitored'],
      ['181–365 Days Idle', 8650000, 6920000, 1730000, 'Lower of Cost or NRV'],
      ['365+ Days Obsolete', 3150000, 0, 3150000, 'Full Provision Write-Down'],
      ['365+ Days Shielded Spares', 2450000, 2450000, 0, 'Quarantined Breakdown Spares'],
      ['Total AS-2 Valuation', 68500000, 63605000, 4895000, 'Total AS-2 Write-Down: ₹48,95,000']
    ];
    const ws4 = XLSX.utils.aoa_to_sheet(sheet4Data);
    XLSX.utils.book_append_sheet(wb, ws4, '04_AS2_NRV_Ageing');

    // 05_Freight_Audit
    const sheet5Data = [
      ['Corridor ID', 'Route Description', '90d Billed (INR)', 'Annualized Leak (INR)', 'Corrective Audit Fix'],
      ['FRT-HOS-ORG-L04', 'Hosur → Oragadam Inbound Milk-Run (9T FTL)', 1820000, 235000, 'Reset 9T FTL Slab + 6-Hr Halting Cap'],
      ['FRT-PUN-CHN-L09', 'Chakan (Pune) → Chennai Inbound', 1640000, 302000, 'Match Billing to E-Way Bill Net Weight'],
      ['FRT-AMB-SRP-L01', 'Ambattur → Sriperumbudur Shuttle', 940000, 216000, 'Eliminate Empty-Return Trip Billing'],
      ['FRT-ORG-PRT-L12', 'Oragadam → Ennore Port', 890000, 187000, 'Recover Pre-Cutoff Weekend Detention']
    ];
    const ws5 = XLSX.utils.aoa_to_sheet(sheet5Data);
    XLSX.utils.book_append_sheet(wb, ws5, '05_Freight_Audit');

    // 06_Spares_Guard
    const sheet6Data = [
      ['Spare Code', 'Description', 'Days Idle', 'Value (INR)', 'Lead Time', 'Shield Status'],
      ['MRO-SIEM-PLC-840D', 'Sinumerik 840D sl NCU Control Card', 610, 540000, '16w Import', 'SHIELDED — DO NOT SCRAP (₹4.5L/day loss avoided)'],
      ['MRO-FANUC-SRV-09', 'CNC Alpha Spindle Drive Module', 518, 485000, '14w Import', 'SHIELDED — DO NOT SCRAP (₹4.2L/day loss avoided)'],
      ['MRO-INDUCT-SCR-12', 'Induction Hardening Thyristor Stack', 475, 312000, '10w Lead', 'SHIELDED — DO NOT SCRAP'],
      ['MRO-NSK-7018-CTY', 'Matched Angular Spindle Bearing Pair', 392, 218000, '8w Lead', 'SHIELDED — DO NOT SCRAP']
    ];
    const ws6 = XLSX.utils.aoa_to_sheet(sheet6Data);
    XLSX.utils.book_append_sheet(wb, ws6, '06_Spares_Guard');

    // 07_Reorder_Cap
    const sheet7Data = [
      ['SKU Code', 'Description', 'ERP Status', 'Open PO Qty', 'PO Value (INR)', 'Action Taken'],
      ['RM-SS316-FLG-4402', 'Forged Flange Blank SS316', 'Auto-Replenish Active', 250, 750000, 'BLOCKED — Min-Max Reset to Zero'],
      ['RM-EN353-CRB-112', 'Case-Hardening Alloy Bar 65mm', 'Auto-Replenish Active', 180, 620000, 'BLOCKED — Min-Max Reset to Zero'],
      ['FG-ALU-HSG-910A', 'Die-Cast Gearbox Cover Rev-A', 'Auto-Replenish Active', 400, 580000, 'BLOCKED — EOQ Suspended'],
      ['Total Blocked Open POs', 'Across 14 Dead SKUs', 'Min-Max Reset', 830, 1950000, '₹19,50,000 Cash Bleed Prevented']
    ];
    const ws7 = XLSX.utils.aoa_to_sheet(sheet7Data);
    XLSX.utils.book_append_sheet(wb, ws7, '07_Reorder_Cap');

    // 08_Audit_Trail
    const sheet8Data = [
      ['Step', 'Protocol / Control', 'Status', 'Verification Hash / Details'],
      ['1', 'Client-side SHA-256 Vendor Stripping', 'COMPLETED', 'SHA-256 Digest generated before network transmit'],
      ['2', 'Duplicate SKU Merge', 'COMPLETED', '48 Duplicate SKU records merged across plant registers'],
      ['3', 'Ind AS 2 Overhead Exclusion', 'COMPLETED', 'Idle-shift unabsorbed fixed overheads excluded'],
      ['4', '7-Day Cryptographic Purge SLA', 'SCHEDULED', 'Raw data purged within 7 days of sign-off']
    ];
    const ws8 = XLSX.utils.aoa_to_sheet(sheet8Data);
    XLSX.utils.book_append_sheet(wb, ws8, '08_Audit_Trail');

    XLSX.writeFile(wb, 'Operationalyst_8Sheet_Benchmark_6.85Cr.xlsx');
  };

  return (
    <div className="min-h-screen bg-[#070B14] text-[#F1F5F9] bg-technical-grid font-sans">
      {/* Header */}
      <header className="border-b border-slate-800 bg-[#0B0F19]/90 backdrop-blur sticky top-0 z-40">
        <div className="max-w-7xl mx-auto px-4 py-3 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center space-x-3">
            <div className="bg-amber-500 text-slate-950 p-2 rounded font-bold text-xl">O</div>
            <div>
              <div className="flex items-center space-x-2">
                <span className="font-extrabold text-lg tracking-wider text-white">OPERATIONALYST</span>
                <span className="text-xs px-2 py-0.5 rounded bg-slate-800 text-amber-400 border border-amber-500/30">A Snowin Ventures Platform</span>
              </div>
              <div className="text-xs text-slate-400">
                Founder: <span className="text-slate-200 font-semibold">C.JONES SNOWIN</span> · Udyam MSME: <span className="text-amber-300">UDYAM-TN-02-0444630</span>
              </div>
            </div>
          </div>

          <nav className="flex items-center space-x-1 bg-slate-900/80 p-1 rounded-lg border border-slate-800">
            <button
              onClick={() => setActiveNav('overview')}
              className={`px-3 py-1.5 rounded-md text-xs font-semibold transition ${activeNav === 'overview' ? 'bg-amber-500 text-slate-950 shadow' : 'text-slate-300 hover:text-white'}`}
            >
              Overview
            </button>
            <button
              onClick={() => setActiveNav('sandbox')}
              className={`px-3 py-1.5 rounded-md text-xs font-semibold transition ${activeNav === 'sandbox' ? 'bg-amber-500 text-slate-950 shadow' : 'text-slate-300 hover:text-white'}`}
            >
              CSV Sandbox
            </button>
            <button
              onClick={() => setActiveNav('brief')}
              className={`px-3 py-1.5 rounded-md text-xs font-semibold transition ${activeNav === 'brief' ? 'bg-amber-500 text-slate-950 shadow' : 'text-slate-300 hover:text-white'}`}
            >
              Sample 2-Page A4 Brief
            </button>
            <button
              onClick={() => setActiveNav('pricing')}
              className={`px-3 py-1.5 rounded-md text-xs font-semibold transition ${activeNav === 'pricing' ? 'bg-amber-500 text-slate-950 shadow' : 'text-slate-300 hover:text-white'}`}
            >
              Pricing & Rules
            </button>
          </nav>

          <button
            onClick={() => setShowModal(true)}
            className="bg-amber-500 hover:bg-amber-400 text-slate-950 font-bold px-4 py-2 rounded-lg text-xs flex items-center space-x-2 transition shadow-lg shadow-amber-500/20"
          >
            <span>Request 48-Hr Audit →</span>
          </button>
        </div>
      </header>

      {/* Founding Pilot Banner */}
      <div className="bg-gradient-to-r from-amber-500/20 via-amber-500/10 to-amber-500/20 border-b border-amber-500/30 px-4 py-2 text-center text-xs text-amber-200">
        <span className="font-bold text-amber-400 uppercase tracking-wide mr-2">Stage 2 — Founding Plant Reference Slot (2 Slots Only):</span>
        ₹0 Fee exclusively for discrete manufacturers in Chennai / Ambattur / Sriperumbudur / Oragadam / Hosur holding ₹5 Cr+ book stock, in exchange for a signed 3-line CFO / Plant Head benchmark quote once ₹10,00,000+ in recoverable stock & freight leaks are verified.
      </div>

      {/* Main Views */}
      <main className="max-w-7xl mx-auto px-4 py-8">
        {activeNav === 'overview' && (
          <div className="space-y-8">
            {/* Hero Section */}
            <div className="bg-slate-900/60 border border-slate-800 p-8 rounded-2xl relative overflow-hidden">
              <div className="max-w-3xl space-y-4">
                <div className="inline-flex items-center space-x-2 px-3 py-1 rounded-full bg-slate-800 text-amber-400 border border-amber-500/30 text-xs font-mono">
                  <Lock className="w-3.5 h-3.5" />
                  <span>Tally Prime · SAP · Busy · Excel — Zero ERP Login · Client-Side SHA-256 Vendor Stripping</span>
                </div>
                <h1 className="text-3xl md:text-5xl font-extrabold text-white tracking-tight leading-tight">
                  Unlock ₹50L–₹1.5Cr trapped in factory stock & freight leaks in 48 hours.
                </h1>
                <p className="text-slate-300 text-sm md:text-base leading-relaxed">
                  Export 6 standard columns from Tally Prime, SAP, or Busy — zero ERP login, zero vendor names shared. Receive an 8-Sheet Statutory & Cash-Release Workbook and a 2-Page Printable Boardroom MD/CFO Brief isolating 180+ day cash traps, Bank Drawing Power (DP) risks, and freight overbilling while shielding critical CNC/VMC breakdown spares.
                </p>
                <div className="flex flex-wrap items-center gap-4 pt-2">
                  <button
                    onClick={() => setShowModal(true)}
                    className="bg-amber-500 hover:bg-amber-400 text-slate-950 font-extrabold px-6 py-3 rounded-xl text-sm flex items-center space-x-2 transition shadow-lg shadow-amber-500/20"
                  >
                    <span>Request 48-Hr Audit (₹0 Teaser First) →</span>
                  </button>
                  <button
                    onClick={handleDownloadXLSX}
                    className="bg-slate-800 hover:bg-slate-700 text-white font-semibold px-6 py-3 rounded-xl text-sm border border-slate-700 flex items-center space-x-2 transition"
                  >
                    <Download className="w-4 h-4 text-amber-400" />
                    <span>Download Sample 8-Sheet .XLSX ↓</span>
                  </button>
                </div>
              </div>

              {/* 3-Pillar Proof Bar */}
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mt-8 pt-6 border-t border-slate-800">
                <div className="bg-slate-950/60 p-4 rounded-xl border border-slate-800">
                  <div className="text-xs text-amber-400 font-mono font-semibold">Zero-ERP Schema</div>
                  <div className="text-sm font-bold text-white">Client-side SHA-256 vendor stripping</div>
                </div>
                <div className="bg-slate-950/60 p-4 rounded-xl border border-slate-800">
                  <div className="text-xs text-amber-400 font-mono font-semibold">22% / Yr Burn</div>
                  <div className="text-sm font-bold text-white">CC/OD interest + rack space quantified</div>
                </div>
                <div className="bg-slate-950/60 p-4 rounded-xl border border-slate-800">
                  <div className="text-xs text-amber-400 font-mono font-semibold">₹10,00,000 SLA</div>
                  <div className="text-sm font-bold text-white">Verifiable leak on ₹5 Cr+ stock or ₹0 fee</div>
                </div>
              </div>
              <div className="text-right text-xs text-slate-400 mt-2 italic">
                Verified by C.JONES SNOWIN
              </div>
            </div>

            {/* Upgraded Benchmark Header & Top KPI Strip */}
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <h2 className="text-xs font-mono tracking-wider text-amber-400 uppercase font-extrabold">
                  8-Sheet .XLSX + 2-Page A4 PDF ENGINEERING BENCHMARK · 1,420-SKU CHENNAI–ORAGADAM–HOSUR CNC REGISTER
                </h2>
                <button
                  onClick={handleDownloadXLSX}
                  className="text-xs bg-amber-500/10 text-amber-400 border border-amber-500/30 px-3 py-1.5 rounded-lg flex items-center space-x-1.5 hover:bg-amber-500/20 transition font-mono"
                >
                  <Download className="w-3.5 h-3.5" />
                  <span>Download Operationalyst_8Sheet_Benchmark_6.85Cr.xlsx</span>
                </button>
              </div>

              {/* 7 KPI Cards */}
              <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-7 gap-3">
                <div className="bg-slate-900/80 p-3 rounded-xl border border-slate-800">
                  <div className="text-[10px] text-slate-400 font-mono uppercase">Reconciled Book</div>
                  <div className="text-lg font-extrabold text-white">₹6.85 Cr</div>
                  <div className="text-[10px] text-slate-500">1,420 SKUs (RM/WIP/FG/MRO)</div>
                </div>
                <div className="bg-slate-900/80 p-3 rounded-xl border border-slate-800">
                  <div className="text-[10px] text-slate-400 font-mono uppercase">Gross Idle (&gt;180d)</div>
                  <div className="text-lg font-extrabold text-amber-400">₹1.425 Cr</div>
                  <div className="text-[10px] text-amber-500/80">20.8% of book stock</div>
                </div>
                <div className="bg-slate-900/80 p-3 rounded-xl border border-slate-800">
                  <div className="text-[10px] text-slate-400 font-mono uppercase">Shielded Spares</div>
                  <div className="text-lg font-extrabold text-amber-400">₹24.50L</div>
                  <div className="text-[10px] text-amber-500/80">18 Critical Spares Protected</div>
                </div>
                <div className="bg-slate-900/80 p-3 rounded-xl border border-slate-800">
                  <div className="text-[10px] text-slate-400 font-mono uppercase">Actionable Cash Trap</div>
                  <div className="text-lg font-extrabold text-amber-300">₹1.18 Cr</div>
                  <div className="text-[10px] text-slate-400">₹74.35L Immediate Floor</div>
                </div>
                <div className="bg-slate-900/80 p-3 rounded-xl border border-slate-800">
                  <div className="text-[10px] text-slate-400 font-mono uppercase">Annual Carry Burn</div>
                  <div className="text-lg font-extrabold text-rose-400">₹25.96L/yr</div>
                  <div className="text-[10px] text-rose-400/80">₹2.16L/mo 22% silent bleed</div>
                </div>
                <div className="bg-slate-900/80 p-3 rounded-xl border border-slate-800">
                  <div className="text-[10px] text-slate-400 font-mono uppercase">Bank DP Risk</div>
                  <div className="text-lg font-extrabold text-purple-400">₹88.50L</div>
                  <div className="text-[10px] text-purple-400/80">CARO 3(ii)(b) 75% advance</div>
                </div>
                <div className="bg-slate-900/80 p-3 rounded-xl border border-slate-800">
                  <div className="text-[10px] text-slate-400 font-mono uppercase">90-Day Freight Leak</div>
                  <div className="text-lg font-extrabold text-sky-400">₹9.40L/yr</div>
                  <div className="text-[10px] text-sky-400/80">4 Corridors Audit</div>
                </div>
              </div>
            </div>

            {/* 8 Workbook Interactive Tabs */}
            <div className="bg-slate-900/60 border border-slate-800 rounded-2xl overflow-hidden">
              <div className="flex flex-wrap border-b border-slate-800 bg-slate-950/80 p-2 gap-1 overflow-x-auto">
                {[
                  { id: '01_Exec_Health', label: '01_Exec_Health' },
                  { id: '02_Idle_180d_Hitlist', label: '02_Idle_180d_Hitlist' },
                  { id: '03_CARO_Bank_DP', label: '03_CARO_Bank_DP' },
                  { id: '04_AS2_NRV_Ageing', label: '04_AS2_NRV_Ageing' },
                  { id: '05_Freight_Audit', label: '05_Freight_Audit' },
                  { id: '06_Spares_Guard', label: '06_Spares_Guard' },
                  { id: '07_Reorder_Cap', label: '07_Reorder_Cap' },
                  { id: '08_Audit_Trail', label: '08_Audit_Trail' }
                ].map((tab) => (
                  <button
                    key={tab.id}
                    onClick={() => setActiveTab(tab.id)}
                    className={`px-3 py-2 rounded-lg text-xs font-mono font-semibold transition ${activeTab === tab.id ? 'bg-amber-500 text-slate-950 font-bold' : 'text-slate-400 hover:text-white hover:bg-slate-800'}`}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>

              <div className="p-6">
                {activeTab === '01_Exec_Health' && (
                  <div className="space-y-6">
                    <h3 className="text-sm font-mono text-amber-400 font-bold uppercase">01_Exec_Health · Master Executive Dashboard</h3>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                      <div className="bg-slate-950/80 p-5 rounded-xl border border-slate-800 space-y-3">
                        <div className="text-xs font-mono text-slate-400 uppercase">Capital Recovery Summary</div>
                        <div className="flex justify-between items-center py-1 border-b border-slate-800">
                          <span className="text-sm text-slate-300">Reconciled Book Stock</span>
                          <span className="font-bold text-white font-mono">₹6,85,00,000</span>
                        </div>
                        <div className="flex justify-between items-center py-1 border-b border-slate-800">
                          <span className="text-sm text-slate-300">Actionable Cash-Trap Stock</span>
                          <span className="font-bold text-amber-400 font-mono">₹1,18,00,000</span>
                        </div>
                        <div className="flex justify-between items-center py-1 border-b border-slate-800">
                          <span className="text-sm text-slate-300">Immediate NRV / Swap Floor</span>
                          <span className="font-bold text-amber-400 font-mono">₹74,35,000</span>
                        </div>
                        <div className="flex justify-between items-center py-1">
                          <span className="text-sm text-slate-300">Blocked Open POs</span>
                          <span className="font-bold text-purple-400 font-mono">₹19,50,000</span>
                        </div>
                      </div>

                      <div className="bg-slate-950/80 p-5 rounded-xl border border-slate-800 space-y-3">
                        <div className="text-xs font-mono text-slate-400 uppercase">Silent Bleed & Risk Exposure</div>
                        <div className="flex justify-between items-center py-1 border-b border-slate-800">
                          <span className="text-sm text-slate-300">22%/Yr Carrying OD Burn</span>
                          <span className="font-bold text-rose-400 font-mono">₹25,96,000/yr (₹2.16L/mo)</span>
                        </div>
                        <div className="flex justify-between items-center py-1 border-b border-slate-800">
                          <span className="text-sm text-slate-300">CARO 3(ii)(b) Bank DP Haircut Risk</span>
                          <span className="font-bold text-purple-400 font-mono">₹88,50,000</span>
                        </div>
                        <div className="flex justify-between items-center py-1 border-b border-slate-800">
                          <span className="text-sm text-slate-300">90-Day Freight Audit Leak</span>
                          <span className="font-bold text-sky-400 font-mono">₹9,40,000/yr</span>
                        </div>
                        <div className="flex justify-between items-center py-1">
                          <span className="text-sm text-slate-300">Critical Spares Protected</span>
                          <span className="font-bold text-amber-400 font-mono">₹24,50,000 (18 Spares)</span>
                        </div>
                      </div>
                    </div>
                  </div>
                )}

                {activeTab === '02_Idle_180d_Hitlist' && (
                  <div className="space-y-4">
                    <h3 className="text-sm font-mono text-amber-400 font-bold uppercase">02_Idle_180d_Hitlist · Ranked SKU Cash-Release Queue</h3>
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs border-collapse">
                        <thead>
                          <tr className="border-b border-slate-800 bg-slate-950 text-slate-400 font-mono">
                            <th className="p-3">SKU Code</th>
                            <th className="p-3">Description</th>
                            <th className="p-3">Category</th>
                            <th className="p-3">Days Idle</th>
                            <th className="p-3">Book Value</th>
                            <th className="p-3">NRV Floor</th>
                            <th className="p-3">Recommended Action</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800/60 font-mono">
                          {BENCHMARK_ITEMS.map((item, idx) => (
                            <tr key={idx} className="hover:bg-slate-800/30">
                              <td className="p-3 font-bold text-amber-300">{item.code}</td>
                              <td className="p-3 text-slate-200">{item.desc}</td>
                              <td className="p-3 text-slate-400">{item.cat}</td>
                              <td className="p-3 text-rose-400 font-bold">{item.days}d</td>
                              <td className="p-3 text-slate-200">{formatINR(item.bookVal)}</td>
                              <td className="p-3 text-amber-400 font-bold">{formatINR(item.nrvFloor)}</td>
                              <td className="p-3 text-slate-300 font-sans">{item.action}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                {activeTab === '03_CARO_Bank_DP' && (
                  <div className="space-y-4">
                    <h3 className="text-sm font-mono text-amber-400 font-bold uppercase">03_CARO_Bank_DP · CARO 2020 Clause 3(ii)(a) & 3(ii)(b) Reconciliation</h3>
                    <div className="bg-slate-950/80 p-5 rounded-xl border border-slate-800 space-y-4">
                      <div className="text-xs text-slate-300 leading-relaxed">
                        <strong className="text-amber-400">Clause 3(ii)(a):</strong> Class-wise physical discrepancy check (RM 2.57%, WIP 3.06%, FG 1.92%, MRO 1.67%) — all within statutory &lt;10% threshold.<br/>
                        <strong className="text-amber-400">Clause 3(ii)(b):</strong> Quarterly Bank Drawing Power reconciliation on ₹5 Cr+ working capital limits. Identifies <span className="text-purple-400 font-bold font-mono">₹88,50,000</span> DP haircut risk at 75% advance rate.
                      </div>
                    </div>
                  </div>
                )}

                {activeTab === '04_AS2_NRV_Ageing' && (
                  <div className="space-y-4">
                    <h3 className="text-sm font-mono text-amber-400 font-bold uppercase">04_AS2_NRV_Ageing · Ind AS 2 / AS-2 Lower of Cost or NRV Schedule</h3>
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs font-mono">
                        <thead>
                          <tr className="border-b border-slate-800 bg-slate-950 text-slate-400">
                            <th className="p-3">Ageing Bucket</th>
                            <th className="p-3">Book Value</th>
                            <th className="p-3">NRV Valuation</th>
                            <th className="p-3">AS-2 Write-Down</th>
                            <th className="p-3">Audit Remarks</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800/60">
                          <tr><td className="p-3">0–90 Days Active</td><td className="p-3">₹4,18,00,000</td><td className="p-3">₹4,18,00,000</td><td className="p-3 text-slate-500">₹0</td><td className="p-3 text-slate-400 font-sans">Valued at Cost</td></tr>
                          <tr><td className="p-3">91–180 Days Slow-Moving</td><td className="p-3">₹1,24,50,000</td><td className="p-3">₹1,24,50,000</td><td className="p-3 text-slate-500">₹0</td><td className="p-3 text-slate-400 font-sans">Monitored</td></tr>
                          <tr><td className="p-3">181–365 Days Idle</td><td className="p-3">₹86,50,000</td><td className="p-3">₹69,20,000</td><td className="p-3 text-rose-400">₹17,30,000</td><td className="p-3 text-slate-400 font-sans">Lower of Cost or NRV</td></tr>
                          <tr><td className="p-3">365+ Days Obsolete</td><td className="p-3">₹31,50,000</td><td className="p-3">₹0</td><td className="p-3 text-rose-400 font-bold">₹31,50,000</td><td className="p-3 text-slate-400 font-sans">Full Provision Write-Down</td></tr>
                          <tr><td className="p-3 text-amber-400">365+ Days Shielded Spares</td><td className="p-3">₹24,50,000</td><td className="p-3 text-amber-400">₹24,50,000</td><td className="p-3 text-amber-400">₹0</td><td className="p-3 text-amber-400 font-sans">Quarantined Breakdown Spares</td></tr>
                        </tbody>
                      </table>
                    </div>
                    <div className="p-3 bg-amber-500/10 border border-amber-500/30 rounded-lg text-xs font-mono text-amber-300">
                      Total AS-2 Net Write-Down: ₹48,95,000 · Zero blanket percentage violations.
                    </div>
                  </div>
                )}

                {activeTab === '05_Freight_Audit' && (
                  <div className="space-y-4">
                    <h3 className="text-sm font-mono text-amber-400 font-bold uppercase">05_Freight_Audit · 90-Day Corridor Freight & Detention Audit</h3>
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs font-mono">
                        <thead>
                          <tr className="border-b border-slate-800 bg-slate-950 text-slate-400">
                            <th className="p-3">Corridor ID</th>
                            <th className="p-3">Route Description</th>
                            <th className="p-3">90d Billed</th>
                            <th className="p-3">Annualized Leak</th>
                            <th className="p-3">Corrective Audit Fix</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800/60">
                          {FREIGHT_LEAKS.map((f, i) => (
                            <tr key={i}>
                              <td className="p-3 text-amber-300 font-bold">{f.corridor}</td>
                              <td className="p-3 text-slate-200 font-sans">{f.route}</td>
                              <td className="p-3 text-slate-300">{formatINR(f.billed)}</td>
                              <td className="p-3 text-rose-400 font-bold">{formatINR(f.leak)}</td>
                              <td className="p-3 text-slate-300 font-sans">{f.fix}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                {activeTab === '06_Spares_Guard' && (
                  <div className="space-y-4">
                    <h3 className="text-sm font-mono text-amber-400 font-bold uppercase">06_Spares_Guard · Critical CNC/VMC Breakdown Spares Quarantined</h3>
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs font-mono">
                        <thead>
                          <tr className="border-b border-slate-800 bg-slate-950 text-slate-400">
                            <th className="p-3">Spare Code</th>
                            <th className="p-3">Description</th>
                            <th className="p-3">Days Idle</th>
                            <th className="p-3">Value</th>
                            <th className="p-3">Lead Time</th>
                            <th className="p-3">Shield Status</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800/60">
                          {SPARES_GUARD.map((s, i) => (
                            <tr key={i}>
                              <td className="p-3 text-amber-400 font-bold">{s.code}</td>
                              <td className="p-3 text-slate-200 font-sans">{s.desc}</td>
                              <td className="p-3 text-slate-400">{s.days}d</td>
                              <td className="p-3 text-slate-200">{formatINR(s.val)}</td>
                              <td className="p-3 text-amber-400">{s.lead}</td>
                              <td className="p-3 text-amber-400 font-bold">{s.status}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                {activeTab === '07_Reorder_Cap' && (
                  <div className="space-y-4">
                    <h3 className="text-sm font-mono text-amber-400 font-bold uppercase">07_Reorder_Cap · ERP Min-Max & EOQ Reset Rules</h3>
                    <div className="p-4 bg-slate-950/80 rounded-xl border border-slate-800 text-xs space-y-2">
                      <div className="text-slate-300 font-sans">
                        Blocks <span className="text-amber-400 font-mono font-bold">₹19,50,000</span> in open auto-replenishment POs for dead SKUs in Tally Prime / SAP across 14 dead SKU lines.
                      </div>
                    </div>
                  </div>
                )}

                {activeTab === '08_Audit_Trail' && (
                  <div className="space-y-4">
                    <h3 className="text-sm font-mono text-amber-400 font-bold uppercase">08_Audit_Trail · Cryptographic Verification & Data Purge SLA</h3>
                    <div className="p-4 bg-slate-950/80 rounded-xl border border-slate-800 text-xs space-y-2 font-mono">
                      <div className="text-slate-300">· Client-Side SHA-256 Vendor Stripping Log Verified</div>
                      <div className="text-slate-300">· 48 Duplicate SKU Merges Standardized</div>
                      <div className="text-slate-300">· Ind AS 2 Idle-Shift Overhead Exclusions Applied</div>
                      <div className="text-amber-400">· 7-Day Cryptographic Data Purge SLA Active</div>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </div>
        )}

        {/* Kept mounted (only hidden) so a finished diagnostic survives switching tabs. */}
        <div className={activeNav === 'sandbox' ? 'space-y-6' : 'hidden'}>
          <h2 className="text-xl font-bold text-white">Free Diagnostic Sandbox</h2>
          <div className="text-xs text-slate-300 leading-relaxed max-w-3xl">
            Test your stock CSV in complete privacy. Parsing, SHA-256 vendor anonymization and the dead-stock query all run inside your browser; nothing is uploaded. Critical CNC/VMC breakdown spares (including SP-2210) are always shielded from the idle-stock hitlist.
          </div>
          <AuditPanel />
        </div>

        {activeNav === 'brief' && (
          <div className="space-y-6">
            <div className="flex justify-between items-center no-print">
              <h2 className="text-xl font-bold text-white">Sample 2-Page A4 Boardroom Brief View</h2>
              <button
                onClick={() => window.print()}
                className="bg-amber-500 text-slate-950 font-bold px-4 py-2 rounded-lg text-xs flex items-center space-x-2 shadow"
              >
                <Printer className="w-4 h-4" />
                <span>Print / Save 2-Page A4 PDF</span>
              </button>
            </div>

            {/* Page 1 */}
            <div className="print-a4-page bg-[#FAF7F2] text-slate-900 p-8 rounded-xl shadow-xl space-y-6 text-xs border border-slate-300 font-sans">
              <div className="border-b-2 border-slate-900 pb-4 flex justify-between items-start">
                <div>
                  <h1 className="text-xl font-extrabold tracking-tight text-slate-900">OPERATIONALYST BOARDROOM BRIEF</h1>
                  <p className="text-[10px] text-slate-600 font-mono">48-Hr Factory Stock & Freight Audit · 1,420-SKU Industrial Register</p>
                </div>
                <div className="text-right text-[10px] text-slate-700 font-mono">
                  <div>Page 1 of 2</div>
                  <div>Udyam: UDYAM-TN-02-0444630</div>
                </div>
              </div>

              <div className="grid grid-cols-3 gap-4 font-mono text-center">
                <div className="bg-white p-3 rounded border border-slate-300">
                  <div className="text-[9px] text-slate-500 uppercase">Reconciled Stock</div>
                  <div className="text-base font-bold text-slate-900">₹6,85,00,000</div>
                </div>
                <div className="bg-white p-3 rounded border border-slate-300">
                  <div className="text-[9px] text-slate-500 uppercase">Actionable Cash Trap</div>
                  <div className="text-base font-bold text-amber-700">₹1,18,00,000</div>
                </div>
                <div className="bg-white p-3 rounded border border-slate-300">
                  <div className="text-[9px] text-slate-500 uppercase">Annual Carrying Burn</div>
                  <div className="text-base font-bold text-rose-700">₹25,96,000/yr</div>
                </div>
              </div>

              <div className="space-y-2">
                <h3 className="font-bold font-mono text-slate-900 text-xs border-b border-slate-300 pb-1">1. Statutory CARO 2020 Clause 3(ii)(a) & 3(ii)(b) Executive Summary</h3>
                <p className="text-slate-700 leading-relaxed">
                  Class-wise physical discrepancy check yields RM 2.57%, WIP 3.06%, FG 1.92%, MRO 1.67% (&lt;10% compliant). Quarterly Bank Drawing Power reconciliation flags ₹88,50,000 DP haircut risk under CARO 3(ii)(b) at 75% advance rate.
                </p>
              </div>

              <div className="space-y-2">
                <h3 className="font-bold font-mono text-slate-900 text-xs border-b border-slate-300 pb-1">2. Ind AS 2 / AS-2 Lower of Cost or NRV Schedule</h3>
                <p className="text-slate-700 leading-relaxed">
                  Item-by-item NRV valuation isolates ₹48,95,000 total AS-2 write-down requirement while fully preserving ₹24,50,000 in critical CNC/VMC breakdown spares.
                </p>
              </div>
            </div>

            <div className="print-page-break"></div>

            {/* Page 2 */}
            <div className="print-a4-page bg-[#FAF7F2] text-slate-900 p-8 rounded-xl shadow-xl space-y-6 text-xs border border-slate-300 font-sans mt-6">
              <div className="border-b-2 border-slate-900 pb-4 flex justify-between items-start">
                <div>
                  <h1 className="text-xl font-extrabold tracking-tight text-slate-900">OPERATIONALYST ACTION PLAN</h1>
                  <p className="text-[10px] text-slate-600 font-mono">Freight, Spares & ERP Reorder Controls</p>
                </div>
                <div className="text-right text-[10px] text-slate-700 font-mono">
                  <div>Page 2 of 2</div>
                </div>
              </div>

              <div className="space-y-2">
                <h3 className="font-bold font-mono text-slate-900 text-xs border-b border-slate-300 pb-1">3. 90-Day Freight Corridor Audit</h3>
                <p className="text-slate-700 leading-relaxed">
                  Identified ₹9,40,000/yr in annualized freight overbilling and halting leaks across 4 major industrial transit corridors.
                </p>
              </div>

              <div className="space-y-2">
                <h3 className="font-bold font-mono text-slate-900 text-xs border-b border-slate-300 pb-1">4. CNC Spares Shield & ERP Reorder Reset</h3>
                <p className="text-slate-700 leading-relaxed">
                  18 Critical CNC/VMC breakdown spares (₹24,50,000) quarantined from scrap. Suspended ₹19,50,000 in open auto-replenishment POs in ERP.
                </p>
              </div>

              <div className="pt-8 border-t border-slate-400 text-[10px] text-slate-700 leading-relaxed font-mono">
                {FOUNDER_SIGNOFF}
              </div>
            </div>
          </div>
        )}

        {activeNav === 'pricing' && (
          <div className="space-y-8">
            <div className="text-center max-w-2xl mx-auto space-y-2">
              <h2 className="text-2xl font-extrabold text-white">4-Stage Commercial Ladder & Ironclad SLA</h2>
              <p className="text-xs text-slate-400">Transparent MSME pricing backed by 10x Leak Identification Guarantee</p>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-4 gap-6">
              <div className="bg-slate-900/80 p-6 rounded-2xl border border-slate-800 space-y-4">
                <div className="text-xs font-mono text-amber-400 font-bold uppercase">Stage 1</div>
                <h3 className="text-base font-bold text-white">Instant In-Browser CSV Diagnostic</h3>
                <div className="text-2xl font-extrabold text-white">₹0</div>
                <p className="text-xs text-slate-400 leading-relaxed">Up to 500 anonymized rows with client-side SHA-256 vendor stripping.</p>
              </div>

              <div className="bg-slate-900/80 p-6 rounded-2xl border border-amber-500/50 relative space-y-4">
                <div className="absolute top-3 right-3 bg-amber-500 text-slate-950 text-[10px] font-bold px-2 py-0.5 rounded">2 Slots</div>
                <div className="text-xs font-mono text-amber-400 font-bold uppercase">Stage 2</div>
                <h3 className="text-base font-bold text-white">Founding Plant Reference Slot</h3>
                <div className="text-2xl font-extrabold text-amber-400">₹0 Fee</div>
                <p className="text-xs text-slate-400 leading-relaxed">Exclusively for discrete manufacturers in Chennai / Ambattur / Sriperumbudur / Oragadam / Hosur holding ₹5 Cr+ stock, in exchange for a signed 3-line CFO quote once ₹10L+ leaks are verified.</p>
              </div>

              <div className="bg-slate-900/80 p-6 rounded-2xl border border-slate-800 space-y-4">
                <div className="text-xs font-mono text-amber-400 font-bold uppercase">Stage 3</div>
                <h3 className="text-base font-bold text-white">Standard 48-Hr Audit</h3>
                <div className="text-2xl font-extrabold text-white">₹14,999 Fixed</div>
                <p className="text-xs text-slate-400 leading-relaxed">0% GST Bill of Supply. Backed by 10x Leak Identification Guarantee (at least ₹5L–₹10L verified leak or ₹0 fee).</p>
              </div>

              <div className="bg-slate-900/80 p-6 rounded-2xl border border-slate-800 space-y-4">
                <div className="text-xs font-mono text-amber-400 font-bold uppercase">Stage 4</div>
                <h3 className="text-base font-bold text-white">Monthly Control Tower</h3>
                <div className="text-2xl font-extrabold text-white">₹24,999 / mo</div>
                <p className="text-xs text-slate-400 leading-relaxed">0% GST Bill of Supply</p>
              </div>
            </div>

            <div className="p-6 bg-slate-950/80 rounded-2xl border border-slate-800 text-xs text-slate-400 leading-relaxed font-mono">
              {FOUNDER_SIGNOFF}
            </div>
          </div>
        )}
      </main>

      {/* Footer */}
      <footer className="border-t border-slate-800 bg-[#0B0F19] py-8 mt-12 text-xs text-slate-400">
        <div className="max-w-7xl mx-auto px-4 space-y-4">
          <div className="flex flex-wrap justify-between items-center gap-4">
            <div>
              <div className="font-bold text-white">OPERATIONALYST</div>
              <div>A Snowin Ventures Platform, Chennai</div>
            </div>
            <div className="text-right font-mono text-[11px]">
              <div>Udyam MSME: UDYAM-TN-02-0444630</div>
              <div>0% GST Bill of Supply</div>
            </div>
          </div>
          <div className="border-t border-slate-800/60 pt-4 font-mono text-[11px] text-slate-500">
            {FOUNDER_SIGNOFF}
          </div>
        </div>
      </footer>

      {/* Request Audit Modal */}
      {showModal && (
        <div className="fixed inset-0 bg-slate-950/80 backdrop-blur-sm flex items-center justify-center p-4 z-50">
          <div className="bg-slate-900 border border-slate-800 p-6 rounded-2xl max-w-md w-full space-y-4 relative">
            <button
              onClick={() => setShowModal(false)}
              className="absolute top-4 right-4 text-slate-400 hover:text-white"
            >
              <X className="w-5 h-5" />
            </button>
            <h3 className="text-lg font-bold text-white">Request 48-Hr Audit / Founding Slot</h3>
            <p className="text-xs text-slate-300 leading-relaxed">
              Contact C.JONES SNOWIN directly to reserve a Founding Plant Reference Slot (₹0 Fee for ₹5 Cr+ stock plants) or schedule a Core 48-Hr Audit.
            </p>
            <div className="space-y-3 pt-2 font-mono text-xs">
              <a
                href="mailto:jonessnowin@operationalyst.com"
                className="flex items-center space-x-3 p-3 rounded-xl bg-slate-950 border border-slate-800 text-amber-400 hover:bg-slate-800 transition"
              >
                <Mail className="w-4 h-4" />
                <span>jonessnowin@operationalyst.com</span>
              </a>
              <a
                href="https://wa.me/919080540047"
                target="_blank"
                rel="noreferrer"
                className="flex items-center space-x-3 p-3 rounded-xl bg-slate-950 border border-slate-800 text-amber-400 hover:bg-slate-800 transition"
              >
                <PhoneCall className="w-4 h-4" />
                <span>WhatsApp / Call: +91 90805 40047</span>
              </a>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
