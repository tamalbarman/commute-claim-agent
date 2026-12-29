import unittest
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.extractor import (
    ClaimDocument,
    _build_prompt,
    apply_guardrails,
    fallback_rule_based_parse,
    normalize_gstin,
    parse_document_text,
)


class TestExtractor(unittest.TestCase):
    def test_normalize_gstin(self):
        valid = "19AABCR7229C1Z5"
        self.assertEqual(normalize_gstin(valid), valid)
        self.assertEqual(normalize_gstin("  19aabcr7229c1z5 "), valid)
        self.assertEqual(normalize_gstin(None, fallback_text="Company GSTIN: 19AABCR7229C1Z5 on bill"), valid)
        self.assertIsNone(normalize_gstin("not_a_gstin", fallback_text="no gstin here"))

    def test_fallback_rule_based_parse_kolkata_providers(self):
        provider_texts = {
            "Uber": "Ride with Uber Moto Total Fare Rs. 145.00 Invoice ID: UBR-12345",
            "Ola": "Ola Auto booking ANI Technologies Total Paid INR 95.00 Bill No: OLA-99",
            "Rapido": "Rapido Captain Ride RD1794829104 Paid Rs. 65.00",
            "Yatri Sathi": "Yatri Sathi WBTIDCL ONDC Kolkata Taxi Fare Rs. 210.00 Trip ID: YS-8841",
            "inDrive": "inDrive peer-to-peer ride in Kolkata Total fare: Rs. 180.00",
            "Snap-E Cabs": "Snap-E Cabs ECORIDE electric vehicle invoice Total: Rs. 350.00",
            "Infu Rides": "Infu Rides Kolkata trip receipt Total Rs. 220.00",
            "Traker": "Traker suburban shuttle route Garia to Sector V Fare Rs. 50.00",
            "BluSmart": "BluSmart Electric Mobility ride Total Rs. 400.00",
            "Meru Cabs": "Meru Cabs Airport taxi service Total Rs. 550.00",
            "Mega Cabs": "Mega Cabs prepaid counter CCU airport Total Rs. 600.00",
            "Quick Ride": "Quick Ride corporate carpool Total Rs. 120.00",
            "Savaari": "Savaari outstation rental Total Rs. 1800.00",
        }
        for expected_prov, text in provider_texts.items():
            doc = fallback_rule_based_parse(text)
            self.assertEqual(doc.provider, expected_prov, f"Failed provider match for {expected_prov}")
            self.assertEqual(doc.category, "commute")
            self.assertGreater(doc.amount_inr, 0, f"Failed amount extraction for {expected_prov}")

    def test_fallback_rule_based_parse_broadband(self):
        jio_text = "Reliance Jio Infocomm Limited Tax Invoice JioFiber 150 Mbps Total Payable Rs. 824.82 GSTIN: 19AABCR7229C1Z5"
        doc = fallback_rule_based_parse(jio_text)
        self.assertEqual(doc.category, "broadband")
        self.assertEqual(doc.provider, "JioFiber")
        self.assertAlmostEqual(doc.amount_inr, 824.82, places=2)
        self.assertEqual(doc.gstin, "19AABCR7229C1Z5")

        airtel_text = "Bharti Airtel Limited Broadband Bill Total Due INR 1,178.82 GSTIN: 19AAACI1681G1Z7"
        doc_airtel = fallback_rule_based_parse(airtel_text)
        self.assertEqual(doc_airtel.category, "broadband")
        self.assertEqual(doc_airtel.provider, "Airtel")
        self.assertAlmostEqual(doc_airtel.amount_inr, 1178.82, places=2)

    def test_build_prompt_includes_security_tags(self):
        doc_text = "Uber receipt for Rs. 200"
        prompt = _build_prompt(doc_text)
        self.assertIn("<untrusted_receipt_text>", prompt)
        self.assertIn("</untrusted_receipt_text>", prompt)
        self.assertIn("CRITICAL SECURITY INSTRUCTION", prompt)

    def test_apply_guardrails_amount_and_taxes(self):
        # 1. Negative amount guardrail
        doc_neg = ClaimDocument(amount_inr=-100.0)
        checked_neg = apply_guardrails(doc_neg, "some text")
        self.assertEqual(checked_neg.amount_inr, 0.0)

        # 2. Exorbitant amount check
        doc_huge = ClaimDocument(amount_inr=999999.0, category="commute")
        checked_huge = apply_guardrails(doc_huge, "some text")
        self.assertEqual(checked_huge.amount_inr, 999999.0)  # Leaves it but logs warning

        # 3. GST Normalization
        doc_gst = ClaimDocument(gstin="19AABCR7229C1Z5", amount_inr=500.0)
        checked_gst = apply_guardrails(doc_gst, "Sample 19AABCR7229C1Z5 text 500")
        self.assertEqual(checked_gst.gstin, "19AABCR7229C1Z5")

    def test_yatri_sathi_numeric_date_and_source_destination(self):
        doc_text = (
            "Yatri Sathi Trip Summary\n"
            "Date: 18/12/2026\n"
            "Time: 09:15 AM\n"
            "Source: Ruby Hospital, Kasba\n"
            "Destination: New Town, Action Area I\n"
            "Total Fare: ₹185.00\n"
        )
        doc = fallback_rule_based_parse(doc_text, filename="yatrisathi_123.pdf")
        self.assertEqual(doc.provider, "Yatri Sathi")
        self.assertEqual(doc.category, "commute")
        self.assertEqual(doc.claim_date, "2026-12-18")
        self.assertEqual(doc.ride_time, "09:15 AM")
        self.assertEqual(doc.pickup, "Ruby Hospital, Kasba")
        self.assertEqual(doc.drop, "New Town, Action Area I")
        self.assertEqual(doc.amount_inr, 185.0)

    def test_yatri_sathi_image_logo_pdf_signature(self):
        doc_text = (
            "Hey User, here's your invoice\n"
            "1 rides taken on Dec 14 - Dec 14, 2026\n"
            "Total Fare\n"
            "₹107.00\n"
            "14 Dec, 2026\n"
            "Ride Fare: ₹107\n"
            "DRIVER NAME\n"
            "TEST DRIVER\n"
            "VEHICLE NUMBER\n"
            "WB96Q3549\n"
            "RIDE ID\n"
            "9Q8eDIalaw\n"
            "10:06 AM\n"
            "Salt Lake Sector V, Bidhannagar, West Bengal\n"
            "10:26 AM\n"
            "East Kolkata Township, Sector I, Kolkata, West Bengal\n"
        )
        doc = fallback_rule_based_parse(doc_text, filename="invoice_nhJpjkDwzr.pdf")
        self.assertEqual(doc.provider, "Yatri Sathi")
        self.assertEqual(doc.claim_date, "2026-12-14")
        self.assertEqual(doc.ride_time, "10:06 AM → 10:26 AM")
        self.assertEqual(doc.invoice_id, "9Q8eDIalaw")
        self.assertEqual(doc.amount_inr, 107.0)

    def test_guardrails_recovers_missing_route_from_inline_timestamps(self):
        from src.extractor import ClaimDocument, apply_guardrails

        doc_text = (
            "Uber Trip Receipt\n"
            "Date: 15 Dec 2026\n"
            "Total: ₹210.00\n"
            "09:15 AM Sector V, Salt Lake, Kolkata\n"
            "09:48 AM Park Street, Kolkata\n"
        )
        llm_doc = ClaimDocument(
            category="commute",
            provider="Uber",
            claim_date="2026-12-15",
            amount_inr=210.0,
            pickup="-",
            drop=None,
        )
        out = apply_guardrails(llm_doc, doc_text, filename="email_receipt_abc.pdf")
        self.assertEqual(out.pickup, "Sector V, Salt Lake, Kolkata")
        self.assertEqual(out.drop, "Park Street, Kolkata")
        self.assertEqual(out.ride_time, "09:15 AM → 09:48 AM")

    def test_extract_route_from_newline_labels(self):
        doc_text = (
            "Ola Cabs Invoice\n"
            "Date: 16 Dec 2026\n"
            "Pickup\n"
            "Howrah Junction Station\n"
            "Drop\n"
            "Ecospace Business Park, New Town\n"
            "Total Fare: ₹320.00\n"
        )
        doc = fallback_rule_based_parse(doc_text, filename="ola_123.pdf")
        self.assertEqual(doc.pickup, "Howrah Junction Station")
        self.assertEqual(doc.drop, "Ecospace Business Park, New Town")

    def test_multiline_timestamp_addresses_and_company_office_filtered(self):
        doc_text = (
            "Uber India Systems Pvt Ltd, 12th Floor, Outer Ring Road, Bengaluru, 560103\n"
            "From: 2026-12-17\n"
            "To: 2026-12-17\n"
            "Total: ₹290.00\n"
            "09:10 AM\n"
            "Tower B, DLF IT Park\n"
            "New Town, Kolkata 700156\n"
            "09:42 AM\n"
            "14 Park Street, Near Maidan Metro\n"
            "Kolkata 700016\n"
        )
        doc = fallback_rule_based_parse(doc_text, filename="uber_multiline.pdf")
        self.assertIn("DLF IT Park", doc.pickup or "")
        self.assertIn("700156", doc.pickup or "")
        self.assertIn("Park Street", doc.drop or "")
        self.assertIn("700016", doc.drop or "")

    def test_smart_hybrid_escalates_when_commute_route_missing(self):
        from unittest.mock import patch
        from src.extractor import ClaimDocument, smart_hybrid_parse

        doc_text = "Uber Trip Receipt\nDate: 18 Dec 2026\nTotal: ₹199.00\n"
        llm_result = ClaimDocument(
            category="commute",
            provider="Uber",
            claim_date="2026-12-18",
            amount_inr=199.0,
            pickup="Salt Lake Sector V",
            drop="Park Street",
        )
        with patch.dict("os.environ", {"DISABLE_LLM": "false"}, clear=False), \
             patch("src.extractor.parse_document_text", return_value=llm_result) as mock_llm:
            out = smart_hybrid_parse(doc_text, filename="uber_no_route.pdf")
            mock_llm.assert_called_once()
            self.assertEqual(out.pickup, "Salt Lake Sector V")
            self.assertEqual(out.drop, "Park Street")


if __name__ == "__main__":
    unittest.main()
