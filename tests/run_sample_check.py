import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.extractor import parse_document_text
from src.reporter import filter_and_dedupe_claims, write_claim_reports

SAMPLES = {
    "jiofiber_sample.txt": """
    RELIANCE JIO INFOCOMM LIMITED - TAX INVOICE
    GSTIN: 19AABCR7229C1Z5   HSN/SAC: 998422
    Invoice No: JIO/WB/2611/008412   Invoice Date: 05 Nov 2026
    Account ID: 298410056123   Billing Period: 01 Nov 2026 to 30 Nov 2026
    Plan: JioFiber 150 Mbps Unlimited
    Total Amount Payable: Rs. 824.82
    """,
    "airtel_fiber_sample.txt": """
    BHARTI AIRTEL LIMITED - BROADBAND TAX INVOICE
    GSTIN: 19AAACI1681G1Z7   SAC: 998422
    Bill Number: AIR-KOL-2026-44910   Bill Date: 07 Nov 2026
    Service ID: 03340192834   Billing Period: 03 Nov 2026 - 02 Dec 2026
    Airtel Xstream Fiber 200 Mbps
    Total Due: INR 1,178.82
    """,
    "uber_sample.txt": """
    UBER INDIA SYSTEMS PVT. LTD. - TAX INVOICE
    GSTIN: 19AAKCU3380B1Z6
    Invoice ID: INV-UBR-20261114-772
    Trip Date: 14 Nov 2026
    Pickup: Salt Lake Sector V, Kolkata
    Drop: Dalhousie, Kolkata
    Total Fare Paid: Rs. 245.50
    """,
}

if __name__ == "__main__":
    records = []
    for name, content in SAMPLES.items():
        doc = parse_document_text(content)
        row = doc.model_dump()
        row["source_file"] = name
        row["file_hash"] = name
        records.append(row)
        print(name, "->", row)

    from datetime import date
    cleaned = filter_and_dedupe_claims(records, date(2026, 11, 1), date(2026, 11, 30))
    csv_file, xlsx_file = write_claim_reports(cleaned, date(2026, 11, 1), date(2026, 11, 30), Path("claims/sample_test"))
    print("Generated:", csv_file, xlsx_file)