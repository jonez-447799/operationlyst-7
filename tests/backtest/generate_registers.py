"""Synthetic plant stock-register generator with exact Decimal ground truth.

Every value is synthetic. Supplier names are generic ("Supplier 0042 Pvt Ltd").
Ground truth is computed here, independently of the engines, with Decimal.
Output is deterministic (fixed seeds and audit date), so a nightly run that
disagrees with the truth files means the engine changed, not the data.

    python -m tests.backtest.generate_registers <out_dir>
"""
import csv, json, random, sys
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

OUT = Path(".")
AUDIT = date(2026, 12, 19)
PROTECTED = ["SP-2210", "MRO-SIEM-PLC-840D", "MRO-FANUC-SRV-09", "MRO-INDUCT-SCR-12", "MRO-NSK-7018-CTY",
             "MRO-REX-PV7-HYD", "MRO-MAZAK-SPN-01", "MRO-HAAS-ENC-02", "MRO-DMG-ATC-03", "MRO-MITS-DRV-04",
             "MRO-HEID-SCL-05", "MRO-THK-BLS-06", "MRO-BOSCH-PROP-07", "MRO-FAG-7214-08", "MRO-OMRON-SAF-10",
             "MRO-ABB-VFD-11", "MRO-SMC-PNEU-13", "MRO-REN-PRB-14", "MRO-SCHUNK-CHK-15"]
CATS = ["BEARING", "FASTENER", "HYDRAULIC", "CASTING", "FORGING", "TOOLING", "ELECTRICAL", "PACKING", "RAW-STEEL"]
STRESS = False
P = lambda x: x.quantize(Decimal("0.01"), ROUND_HALF_UP)

def indian(d: Decimal) -> str:
    s = f"{d:.2f}"; neg = s.startswith("-"); s = s.lstrip("-")
    whole, frac = s.split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while len(head) > 2: parts.insert(0, head[-2:]); head = head[:-2]
        if head: parts.insert(0, head)
        whole = ",".join(parts + [tail])
    return ("-" if neg else "") + whole + "." + frac

DIALECTS = {
    # name: (headers for sku, desc, qty, cost, date, vendor), qty fmt, cost fmt, date fmt
    "canonical": (["Part_ID", "Part_Description", "Closing_Stock_Qty", "Unit_Cost_INR", "Last_Movement_Date", "Vendor_Name"],
                  lambda q: str(q), lambda c: str(c), lambda d: d.isoformat()),
    "tally": (["Item Code", "Particulars", "Closing Balance", "Rate", "Last Voucher Date", "Supplier Name"],
              lambda q: f"{q} Nos", lambda c: "Rs. " + indian(c), lambda d: d.strftime("%d-%b-%Y")),
    "sap": (["MATNR", "MAKTX", "LABST", "VERPR", "BUDAT", "Vendor_Name"],
            lambda q: str(q), lambda c: str(c), lambda d: d.strftime("%d.%m.%Y")),
    "busy": (["Item Code", "Item Name", "Qty", "Rate", "Last Txn Date", "Supplier Name"],
             lambda q: str(q), lambda c: "₹" + indian(c), lambda d: d.strftime("%d/%m/%Y")),
}

def make(seed: int, n: int, dialect: str, anomalies: bool = True, stress: bool = False):
    global STRESS; STRESS = stress
    rnd = random.Random(seed)
    rows, truth_rows = [], []
    for i in range(n):
        sku = f"{rnd.choice(CATS)[:4]}-{seed:02d}{i:05d}"
        qty = Decimal(rnd.choices([rnd.randint(1, 20), rnd.randint(20, 200), rnd.randint(200, 2000)], [7, 2.5, 0.5])[0]) if not STRESS else \
              Decimal(rnd.choice([rnd.randint(1, 50), rnd.randint(50, 2000), rnd.randint(2000, 40000)]))
        cost = P(Decimal(rnd.choices([rnd.randint(500, 50_000), rnd.randint(50_000, 500_000), rnd.randint(500_000, 5_000_000)], [6, 3.5, 0.5])[0]) / Decimal(100)) if not STRESS else \
               P(Decimal(rnd.randint(150, 9_000_000)) / Decimal(100))
        age = rnd.choice([rnd.randint(0, 90), rnd.randint(91, 180), rnd.randint(181, 365), rnd.randint(366, 1500)])
        rows.append(dict(sku=sku, desc=f"{rnd.choice(CATS).title()} item {i}", qty=qty, cost=cost,
                         date=AUDIT - timedelta(days=age), vendor=f"Supplier {rnd.randint(1, 400):04d} Pvt Ltd", kind="valid"))
    for j, sp in enumerate(PROTECTED):  # protected spares, deliberately old
        rows.append(dict(sku=sp, desc=f"Critical CNC/VMC spare {j}", qty=Decimal(rnd.randint(1, 6)),
                         cost=P(Decimal(rnd.randint(2_000_000, 40_000_000)) / Decimal(100)),
                         date=AUDIT - timedelta(days=rnd.randint(400, 1400)), vendor="Supplier 0001 Pvt Ltd", kind="valid"))
    if anomalies:
        for k in range(max(5, n // 100)):
            t = ["blank_sku", "neg_qty", "neg_cost", "ghost_qty", "typo_amount"][k % 5]
            r = dict(sku=f"ANOM-{seed:02d}{k:04d}", desc=f"Anomaly {t}", qty=Decimal(10), cost=Decimal("100.00"),
                     date=AUDIT - timedelta(days=400), vendor="Supplier 0002 Pvt Ltd", kind=t)
            if t == "blank_sku": r["sku"] = ""
            if t == "neg_qty": r["qty"] = Decimal(-25)
            if t == "neg_cost": r["cost"] = Decimal("-100.00")
            if t == "ghost_qty": r["qty"] = Decimal(5_000_000)
            rows.append(r)
    rnd.shuffle(rows)

    hdr, fq, fc, fd = DIALECTS[dialect]
    path = OUT / f"{dialect}_s{seed}_n{n}{'_stress' if stress else ''}.csv"
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(hdr)
        for r in rows:
            cost_txt = "Rs..50" if r["kind"] == "typo_amount" else fc(r["cost"])
            w.writerow([r["sku"], r["desc"], fq(r["qty"]), cost_txt, fd(r["date"]), r["vendor"]])

    valid = [r for r in rows if r["kind"] == "valid"]
    total = sum((P(r["qty"] * r["cost"]) for r in valid), Decimal("0"))
    dead = sum((P(r["qty"] * r["cost"]) for r in valid
                if r["sku"] not in PROTECTED and (AUDIT - r["date"]).days > 180), Decimal("0"))
    shield = sum((P(r["qty"] * r["cost"]) for r in valid if r["sku"] in PROTECTED), Decimal("0"))
    truth = dict(file=path.name, dialect=dialect, rows=len(rows), valid=len(valid), quarantine=len(rows) - len(valid),
                 total_book=str(P(total)), dead_stock=str(P(dead)), burn_22=str(P(dead * Decimal("0.22"))),
                 dp_75=str(P(dead * Decimal("0.75"))), shielded=str(P(shield)), protected_count=len(PROTECTED),
                 vendor_names=sorted({r["vendor"] for r in rows}))
    (OUT / (path.stem + ".truth.json")).write_text(json.dumps(truth, indent=1))
    return truth

def generate(out_dir: Path) -> list[dict]:
    global OUT
    OUT = Path(out_dir); OUT.mkdir(parents=True, exist_ok=True)
    summary = []
    for dialect in DIALECTS:
        for seed in range(1, 6):
            summary.append(make(seed, 1420, dialect))
    for n in (10_000, 100_000):
        summary.append(make(99, n, "canonical"))
    summary.append(make(77, 100_000, "canonical", stress=True))
    return summary


if __name__ == "__main__":
    s = generate(Path(sys.argv[1]))
    print(f"generated {len(s)} files, {sum(t['rows'] for t in s):,} rows")
