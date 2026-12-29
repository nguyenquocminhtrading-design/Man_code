"""Backend integration tests for DOF Export Document Audit."""

from io import BytesIO
from pathlib import Path

import openpyxl
import pymupdf
import pytest
from docx import Document
from PIL import Image
from fastapi import HTTPException
from fastapi.testclient import TestClient

from audit_engine import (
    _check_container_seal,
    _check_date_exact,
    _check_exact,
    _check_fuzzy,
    _check_group,
    _check_weight_totals,
    run_phase,
)
from parsers import (
    docx_parser,
    guess_doc_type,
    ocr,
    parse_document,
    parse_excel_document,
    pdf_parser,
)
from parsers.models import empty_extracted
from parsers.ocr import OCRUnavailableError
import main as main_mod
from main import app
from report_service import build_final_report
from standalone_launcher import _app_data_root


def test_fuzzy_checks_use_eighty_percent_threshold() -> None:
    fail_check = _check_fuzzy(
        "fuzzy-threshold-fail",
        "North Coast Wholesale Trading",
        "South Coast Retailing Trading",
        "Fuzzy threshold regression",
    )
    pass_check = _check_fuzzy(
        "fuzzy-threshold-pass",
        "Dan On Foods Corporation",
        "DAN ON FOODS CORP",
        "Fuzzy threshold pass",
    )

    assert fail_check["status"] == "FAIL"
    assert fail_check["độ_giống"] == "62.1%"
    assert pass_check["status"] == "PASS"


def test_phase_four_uses_shelf_life_instead_of_bbd() -> None:
    docs_by_type = {
        "contract_word": {
            "filename": "Report50001v10.docx",
            "filenames": ["Report50001v10.docx"],
            "extracted": {"manufacture_date": "2026-12-12", "quantity_cases": 3276},
        },
        "co_lot_list": {
            "filename": "BBD.xlsx; Shelf life.xlsx",
            "filenames": ["BBD.xlsx", "Shelf life.xlsx"],
            "extracted": {
                "manufacture_date": "2099-01-01",
                "best_before_date": "2100-01-01",
                "quantity_cases": 1,
            },
            "documents": [
                {
                    "filename": "BBD.xlsx",
                    "extracted": {
                        "manufacture_date": "2099-01-01",
                        "best_before_date": "2100-01-01",
                        "quantity_cases": 1,
                    },
                },
                {
                    "filename": "Shelf life.xlsx",
                    "extracted": {
                        "manufacture_date": "2026-12-12",
                        "quantity_cases": 3276,
                    },
                },
            ],
        },
    }

    checks, _ = run_phase(6, docs_by_type, {})
    checks_by_id = {check["id"]: check for check in checks}

    assert checks_by_id["6.1"]["status"] == "PASS"
    assert checks_by_id["6.1"]["giá_trị_A"] == "MFG=2026-12-12"
    assert checks_by_id["6.1"]["giá_trị_B"] == "MFG=2026-12-12"
    assert checks_by_id["6.1"]["source_file_2"] == "Shelf life.xlsx"
    assert checks_by_id["6.2"]["status"] == "PASS"
    assert checks_by_id["6.2"]["source_file_2"] == "Shelf life.xlsx"


def test_commercial_invoice_uses_labelled_date_number_container_and_seal() -> None:
    assert pdf_parser._normalize_invoice_date("Date: 14 DEC 2026") == "2026-12-14"
    assert pdf_parser._normalize_invoice_date("Date: DEC 14, 2026") == "2026-12-14"
    assert (
        pdf_parser._normalize_invoice_date("Invoice Date: 14/DEC/2026") == "2026-12-14"
    )
    assert pdf_parser._normalize_invoice_date("Date: DEC/14/2026") == "2026-12-14"
    data = empty_extracted()
    pdf_parser._parse_commercial_invoice(
        "Invoice No.: EX2612-98/MP3\n"
        "Date: 14 DEC 2026\n"
        "Cont No.: EITU9648997\n"
        "Seal No.: EMCHDP3215",
        data,
    )
    assert data["invoice_no"] == "EX2612-98/MP3"
    assert data["invoice_date"] == "2026-12-14"
    assert data["container_no"] == "EITU9648997"
    assert data["seal_no"] == "EMCHDP3215"


def test_report_does_not_parse_placeholder_seal_as_real_seal(tmp_path) -> None:
    report_path = tmp_path / "Report.docx"
    report = Document()
    report.add_paragraph("Seal No.: DESCRIPTION")
    report.save(report_path)

    data, status, _ = docx_parser.parse_docx_document("contract_word", report_path)
    assert status in {"OK", "PARSE_FALLBACK", "PARSE_PARTIAL"}
    assert not data["seal_no"]


def test_ocr_retries_at_350_dpi_when_first_pass_is_low_quality(monkeypatch) -> None:
    attempts: list[int] = []
    results = [("short", 25.0), ("Readable scanned document with many words", 82.0)]

    monkeypatch.setattr(ocr, "_configure_tesseract", lambda: "eng")

    def fake_ocr_pass(image, dpi: int, language: str, psm: int = 6) -> tuple[str, float]:
        attempts.append(dpi)
        return results.pop(0)

    monkeypatch.setattr(ocr, "_ocr_pass", fake_ocr_pass)
    text, dpi, confidence = ocr.ocr_image(Image.new("RGB", (20, 20)))

    assert attempts == [300, 350]
    assert text == "Readable scanned document with many words"
    assert dpi == 350
    assert confidence == 82.0


def test_scanned_image_reports_missing_local_ocr_engine(tmp_path, monkeypatch) -> None:
    image_path = tmp_path / "scan.png"
    Image.new("RGB", (20, 20)).save(image_path)

    def missing_engine(_image):
        raise OCRUnavailableError("Tesseract OCR chưa được cài.")

    monkeypatch.setattr(pdf_parser, "ocr_image", missing_engine)
    extracted, status, _ = pdf_parser.parse_image_document(
        "commercial_invoice", image_path
    )

    assert status == "PARSE_FALLBACK"
    assert any(
        "Tesseract OCR chưa được cài" in warning
        for warning in extracted["parse_warnings"]
    )


def test_docx_embedded_scan_is_sent_through_local_ocr(tmp_path, monkeypatch) -> None:
    image_buffer = BytesIO()
    Image.new("RGB", (20, 20)).save(image_buffer, format="PNG")
    document = Document()
    document.add_picture(BytesIO(image_buffer.getvalue()))
    docx_path = tmp_path / "report-scan.docx"
    document.save(docx_path)

    monkeypatch.setattr(
        docx_parser,
        "ocr_image",
        lambda _image: (
            "Manufacture Date: 2026-12-12\nBest Before Date: 2027-12-11",
            300,
            88.0,
        ),
    )
    extracted, status, raw_preview = docx_parser.parse_docx_document(
        "doc_report", docx_path
    )

    assert status == "OK"
    assert extracted["manufacture_date"] == "2026-12-12"
    assert extracted["best_before_date"] == "2027-12-11"
    assert "OCR ảnh nhúng 1" in extracted["parse_warnings"][0]
    assert "Manufacture Date" in raw_preview


def test_filename_classifier_suggests_known_types_and_leaves_unknown_names_unclassified() -> (
    None
):
    assert guess_doc_type("EX2612-98 PHYTO SAM.pdf") == "phyto"
    assert guess_doc_type("EX2612-110PHYTO SAM.pdf") == "phyto"
    assert guess_doc_type("Contract EX2612-98.xls") == "excel_inv_pl"
    assert guess_doc_type("IPO26102600008-Dan On Foods.pdf") == "po_customer"
    assert guess_doc_type("PO12345.pdf") == "po_customer"
    assert guess_doc_type("PHYTO123.pdf") == "phyto"
    assert guess_doc_type("VNDANON_SGN5649983.pdf") == "bol"
    assert guess_doc_type("unrecognized-document.pdf") is None


def test_standalone_app_data_defaults_to_electron_user_data_location(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.delenv("DOF_APP_DATA_DIR", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path))

    assert _app_data_root() == (tmp_path / "DOF Export Audit").resolve()


def test_batch_upload_uses_selected_types_and_returns_parsed_documents() -> None:
    docx_buffer = BytesIO()
    word = Document()
    word.add_paragraph("Manufacture Date: 2026-05-01")
    word.add_paragraph("Best Before Date: 2027-05-01")
    word.save(docx_buffer)

    workbook_buffer = BytesIO()
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Shelf Life List"
    sheet.append(["Product", "Manufacture Date", "Best Before Date", "Lot Number"])
    sheet.append(["Nuts", "2026-05-01", "2027-05-01", "LOT-123"])
    workbook.save(workbook_buffer)

    with TestClient(app) as client:
        created = client.post("/api/sessions", json={"title": "Batch upload test"})
        assert created.status_code == 200
        session_id = created.json()["session"]["id"]

        classification = client.post(
            "/api/classify-files",
            json={"filenames": ["NSX Report50001v10.docx", "unknown.pdf"]},
        )
        assert classification.status_code == 200
        assert classification.json()[0]["doc_type"] == "doc_report"
        assert classification.json()[1]["doc_type"] is None

        uploaded = client.post(
            f"/api/sessions/{session_id}/upload-batch",
            files=[
                ("doc_types", (None, "doc_report")),
                ("doc_types", (None, "co_lot_list")),
                (
                    "files",
                    (
                        "NSX Report50001v10.docx",
                        docx_buffer.getvalue(),
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    ),
                ),
                (
                    "files",
                    (
                        "Shelf life.xlsx",
                        workbook_buffer.getvalue(),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    ),
                ),
            ],
        )
        assert uploaded.status_code == 200, uploaded.text
        documents = {doc["filename"]: doc for doc in uploaded.json()["documents"]}
        assert documents["NSX Report50001v10.docx"]["doc_type"] == "doc_report"
        assert (
            documents["NSX Report50001v10.docx"]["extracted"]["manufacture_date"]
            == "2026-05-01"
        )
        assert documents["Shelf life.xlsx"]["doc_type"] == "co_lot_list"
        assert documents["Shelf life.xlsx"]["extracted"]["lot_numbers"] == ["LOT-123"]


def test_original_preview_and_workbook_routes_are_session_scoped() -> None:
    with TestClient(app) as client:
        loaded = client.post("/api/sessions/load-sample")
        assert loaded.status_code == 200
        data = loaded.json()
        sid = data["session"]["id"]
        pdf = next(doc for doc in data["documents"] if doc["filename"].endswith(".pdf"))
        spreadsheet = next(
            doc for doc in data["documents"] if doc["filename"] == "BBD.xlsx"
        )
        legacy_spreadsheet = next(
            doc for doc in data["documents"] if doc["filename"].endswith(".xls")
        )

        preview = client.get(f"/api/sessions/{sid}/documents/{pdf['id']}/preview")
        assert preview.status_code == 200
        assert preview.headers["content-type"] == "application/pdf"
        assert "file_path" not in pdf
        assert (
            client.get(
                f"/api/sessions/not-this-session/documents/{pdf['id']}/preview"
            ).status_code
            == 404
        )

        modern = client.get(f"/api/sessions/{sid}/documents/{spreadsheet['id']}/sheets")
        assert modern.status_code == 200
        assert modern.json()["sheets"]
        assert modern.json()["sheets"][0]["rows"]

        legacy = client.get(
            f"/api/sessions/{sid}/documents/{legacy_spreadsheet['id']}/sheets"
        )
        assert legacy.status_code == 200
        assert legacy.json()["sheets"]
        assert legacy.json()["sheets"][0]["rows"]
        assert (
            client.get(
                f"/api/sessions/not-this-session/documents/{spreadsheet['id']}/sheets"
            ).status_code
            == 404
        )

        unsupported_preview = client.get(
            f"/api/sessions/{sid}/documents/{spreadsheet['id']}/preview"
        )
        assert unsupported_preview.status_code == 415


def test_full_active_phase_flow_on_sample_docs() -> None:
    with TestClient(app) as client:
        res = client.post("/api/sessions/load-sample")
        assert res.status_code == 200, res.text
        data = res.json()
        sid = data["session"]["id"]
        assert len(data["documents"]) == 9
        assert [phase["num"] for phase in data["phase_definitions"]] == list(range(1, 11))
        assert [phase["phase_num"] for phase in data["phases"]] == list(range(1, 11))

        docs = {doc["filename"]: doc for doc in data["documents"]}
        excel = next(doc for name, doc in docs.items() if name.endswith(".xls"))
        assert excel["extracted"]["total_amount"] == 253562.4
        assert excel["extracted"]["invoice_date"] == "2026-12-14"
        assert (
            docs["CO EX2612-98 MP3 RCEP.pdf"]["extracted"]["gross_weight_kg"]
            == 24732.96
        )
        phyto = docs["EX2612-98 PHYTO SAM.pdf"]["extracted"]
        assert phyto["net_weight_kg"] == 21621.6
        assert phyto["gross_weight_kg"] == 24732.96
        assert docs["CO EX2612-98 MP3 RCEP.pdf"]["extracted"]["lot_numbers"] == []
        assert (
            docs["Docs IPO26102600008.pdf"]["extracted"]["invoice_date"] == "2026-12-14"
        )
        assert (
            docs["Docs IPO26102600008.pdf"]["extracted"]["manufacture_date"]
            == "2026-12-12"
        )
        assert (
            docs["Docs IPO26102600008.pdf"]["extracted"]["best_before_date"]
            == "2027-12-11"
        )
        assert docs["Docs IPO26102600008.pdf"]["extracted"]["lot_numbers"] == [
            "63460903"
        ]
        assert docs["Docs IPO26102600008.pdf"]["extracted"]["net_weight_kg"] == 21621.6
        assert (
            docs["Docs IPO26102600008.pdf"]["extracted"]["gross_weight_kg"] == 24732.96
        )
        assert (
            docs["Docs IPO26102600008.pdf"]["extracted"]["container_no"]
            == "EITU9648997"
        )
        assert docs["Docs IPO26102600008.pdf"]["extracted"]["seal_no"] == "EMCHDP3215"
        bol = docs["VNDANONFO0_CNSAMSCLUB_SGN5649983_C.pdf"]["extracted"]
        assert bol["quantity_cases"] == 3276
        assert bol["gross_weight_kg"] == 24732.96
        po = docs["IPO26102600008-Dan On Foods Corporation - My Phuoc 3 Branch.pdf"][
            "extracted"
        ]
        assert po["commodity_name"]
        assert po["quantity_cases"] == 3276
        bbd = docs["BBD.xlsx"]["extracted"]
        assert bbd["manufacture_date"] == "2026-12-12"
        assert bbd["best_before_date"] == "2027-12-11"
        assert bbd["quantity_cases"] == 3276
        shelf_life = docs["Shelf life.xlsx"]["extracted"]
        assert shelf_life["lot_numbers"] == ["63460903"]
        assert shelf_life["manufacture_date"] == "2026-12-12"
        assert shelf_life["quantity_cases"] == 3276
        report = docs["Report50001v10.docx"]
        assert report["doc_type"] == "contract_word"
        assert report["parse_status"] == "OK"
        assert report["extracted"]["contract_no"] == "IPO26102600008"
        assert report["extracted"]["total_amount"] == 253562.4
        assert report["extracted"]["invoice_no"] == "EX2612-98/MP3"
        assert report["extracted"]["invoice_date"] == "2026-12-14"
        assert report["extracted"]["container_no"] == "EITU9648997"
        assert report["extracted"]["seal_no"] == "EMCHDP3215"
        assert report["extracted"]["manufacture_date"] == "2026-12-12"
        assert report["extracted"]["best_before_date"] == "2027-12-11"

        bad = client.post(f"/api/sessions/{sid}/phases/2/run")
        assert bad.status_code == 400
        assert client.post(f"/api/sessions/{sid}/phases/4/run").status_code == 400

        for p in list(range(1, 11)):
            r_run = client.post(f"/api/sessions/{sid}/phases/{p}/run")
            assert r_run.status_code == 200, f"Phase {p} run failed: {r_run.text}"
            phase_obj = next(x for x in r_run.json()["phases"] if x["phase_num"] == p)
            assert len(phase_obj["checks"]) >= 1
            for chk in phase_obj["checks"]:
                assert {
                    "id",
                    "status",
                    "giá_trị_A",
                    "giá_trị_B",
                    "độ_giống",
                    "bằng_chứng",
                    "hành_động",
                } <= chk.keys()
                assert "source_file_1" in chk
                assert "source_file_2" in chk
            for chk in phase_obj["checks"]:
                if chk["id"] != "8.1":
                    assert chk["status"] == "PASS", (
                        p,
                        chk["id"],
                        chk["status"],
                        chk["bằng_chứng"],
                    )
            if p == 1:
                checks = {chk["id"]: chk for chk in phase_obj["checks"]}
                assert checks["1.1"]["status"] == "PASS"
                assert "Thiếu: contract_word" not in checks["1.1"]["giá_trị_B"]
                assert checks["1.3"]["status"] == "PASS"
                assert checks["1.4"]["status"] == "PASS"
                assert checks["1.4"]["giá_trị_A"] == "IPO26102600008"
                assert checks["1.4"]["giá_trị_B"] == "IPO26102600008"
                assert checks["1.4"]["source_file_1"] == "Report50001v10.docx"
                assert (
                    checks["1.4"]["source_file_2"]
                    == "IPO26102600008-Dan On Foods Corporation - My Phuoc 3 Branch.pdf"
                )
            if p == 2:
                amount_check = next(
                    chk for chk in phase_obj["checks"] if chk["id"] == "2.4"
                )
                assert "253562.4" in amount_check["giá_trị_A"]
                assert "N.W." in amount_check["giá_trị_A"]
                date_check = next(
                    chk for chk in phase_obj["checks"] if chk["id"] == "2.5"
                )
                assert date_check["status"] == "PASS"
                assert date_check["source_file_1"].endswith(".xls")
                assert date_check["source_file_2"] == "Docs IPO26102600008.pdf"
            if p == 3:
                checks = {chk["id"]: chk for chk in phase_obj["checks"]}
                assert list(checks) == ["3.1", "3.2", "3.3", "3.4"]
                assert checks["3.1"]["source_file_1"] == "Docs IPO26102600008.pdf"
                assert (
                    checks["3.1"]["source_file_2"]
                    == "VNDANONFO0_CNSAMSCLUB_SGN5649983_C.pdf"
                )
                assert checks["3.1"]["status"] == "PASS"
            if p == 4:
                checks = {chk["id"]: chk for chk in phase_obj["checks"]}
                assert list(checks) == ["4.1", "4.2", "4.3", "4.4", "4.5", "4.6"]
                assert checks["4.1"]["source_file_1"].endswith(".xls")
                assert (
                    checks["4.1"]["source_file_2"]
                    == "VNDANONFO0_CNSAMSCLUB_SGN5649983_C.pdf"
                )
                assert checks["4.3"]["status"] == "PASS"
                assert "G.W." in checks["4.3"]["giá_trị_A"]
            if p == 5:
                checks = {chk["id"]: chk for chk in phase_obj["checks"]}
                assert list(checks) == ["5.1", "5.2", "5.3", "5.4"]
                assert checks["5.1"]["source_file_1"].endswith(".xls")
                assert checks["5.1"]["source_file_2"] == "EX2612-98 PHYTO SAM.pdf"
                assert checks["5.2"]["source_file_1"].endswith(".xls")
                assert checks["5.2"]["source_file_2"] == "EX2612-98 PHYTO SAM.pdf"
                assert checks["5.2"]["status"] in {"PASS", "FAIL", "THIẾU"}
            if p == 6:
                checks = {chk["id"]: chk for chk in phase_obj["checks"]}
                assert checks["6.1"]["status"] == "PASS"
                assert checks["6.1"]["source_file_1"] == "Report50001v10.docx"
                assert checks["6.1"]["source_file_2"] == "Shelf life.xlsx"
                assert "2026-12-12" in checks["6.1"]["giá_trị_A"]
                assert "2027-12-11" not in str(checks["6.1"])
                assert "BBD" not in str(checks["6.1"])
                assert checks["6.2"]["status"] == "PASS"
                assert checks["6.2"]["source_file_2"] == "Shelf life.xlsx"
                assert "Qty=3276" in checks["6.2"]["giá_trị_A"]
            if p == 7:
                checks = {chk["id"]: chk for chk in phase_obj["checks"]}
                assert list(checks) == ["7.1", "7.2"]
                assert checks["7.1"]["source_file_1"] == "Report50001v10.docx"
                assert checks["7.1"]["source_file_2"].endswith(".xls")
                assert checks["7.1"]["status"] == "PASS"
            if p == 8:
                checks = {chk["id"]: chk for chk in phase_obj["checks"]}
                assert list(checks) == ["8.1"]
                assert (
                    checks["8.1"]["source_file_1"]
                    == "IPO26102600008-Dan On Foods Corporation - My Phuoc 3 Branch.pdf"
                )
                assert checks["8.1"]["source_file_2"] == "EX2612-98 PHYTO SAM.pdf"
                assert (
                    checks["8.1"]["giá_trị_A"] == "Member Mark's Roasted Mix nut 1.1kg"
                )
                assert checks["8.1"]["status"] == "FAIL"
            if p == 9:
                checks = {chk["id"]: chk for chk in phase_obj["checks"]}
                assert list(checks) == ["9.1", "9.2", "9.3"]
                assert checks["9.1"]["source_file_1"] == "CO EX2612-98 MP3 RCEP.pdf"
                assert (
                    checks["9.1"]["source_file_2"]
                    == "VNDANONFO0_CNSAMSCLUB_SGN5649983_C.pdf"
                )
            if p == 10:
                checks = {chk["id"]: chk for chk in phase_obj["checks"]}
                assert list(checks) == ["10.1", "10.2", "10.3", "10.4", "10.5", "10.6"]
                assert checks["10.1"]["source_file_1"] == "CO EX2612-98 MP3 RCEP.pdf"
                assert checks["10.1"]["source_file_2"].endswith(".xls")
                assert checks["10.2"]["status"] in {"PASS", "FAIL", "THIẾU"}

            r_conf = client.post(f"/api/sessions/{sid}/phases/{p}/confirm")
            assert r_conf.status_code == 200

        rep = client.get(f"/api/sessions/{sid}/report")
        assert rep.status_code == 200
        rep_json = rep.json()
        assert rep_json["total_checks"] >= 15
        assert "rpa_suggestions" in rep_json

        xlsx = client.get(f"/api/sessions/{sid}/export-excel")
        assert xlsx.status_code == 200
        assert len(xlsx.content) > 1000
        exported = openpyxl.load_workbook(BytesIO(xlsx.content), read_only=True)
        headers = [cell.value for cell in exported.active[6]]
        assert "File chứng từ gốc" in headers
        assert "File đối chiếu" in headers
        assert "Giá trị A" not in headers


def test_bol_parses_wrapped_seals_sailing_date_and_generic_vessel() -> None:
    sample_bol = (
        "DAN ON FOODS CORPORATION - MY PHUOC 3 BRANCH\n"
        "DATE OF RECEIPT OF CARGO\n"
        "HO CHI MINH CITY 18 DEC., 2026\n"
        "VESSEL & VOYAGE SAILING DATE\n"
        "EVER WARM 25 DEC., 2026\n"
        "HO CHI MINH CITY SHEKOU\n"
        "N/M\n"
        "EMCU1845294/ 6,552 CASE\n"
        "EMCDAE0295\n"
        "EGSU0231520/\n"
        "EMCDAE1855\n"
        "49465.920 KGS\n"
        "VOYAGE# 1771-019N\n"
    )
    data, status, _ = pdf_parser._parse_document_text(
        "bol", sample_bol, empty_extracted()
    )
    # Fixture has no grid label "PORT OF DISCHARGE"; parser no longer hardcodes SHEKOU.
    assert status == "PARSE_PARTIAL"
    assert data["container_no"] == "EMCU1845294; EGSU0231520"
    assert data["seal_no"] == "EMCDAE0295; EMCDAE1855"
    assert data["departure_date"] == "25/12/2026"
    assert data["vessel_name"] == "EVER WARM 1771-019N"


def test_report_docx_nested_table_sums_net_and_gross_totals() -> None:
    report_path = (
        Path(__file__).resolve().parents[2]
        / "SAM document"
        / "EX2612-119 MP3, IPO26110500057 SH"
        / "Report50001.docx"
    )
    if not report_path.is_file():
        pytest.skip("New SAM sample report is not available")
    data, status, _ = docx_parser.parse_docx_document("doc_report", report_path)
    assert status == "OK"
    assert data["quantity_cases"] == 2352
    assert data["net_weight_kg"] == 26577.6
    assert data["gross_weight_kg"] == 29400
    assert len(data["container_rows"]) == 2
    assert {
        row["container_no"] for row in data["container_rows"]
    } == {"EITU8011957", "EGSU8129264"}
    assert all(row["gross_weight_kg"] == 14700 for row in data["container_rows"])


def test_sam_phase_seven_compares_net_weight_only_and_phase_six_has_no_lot_check() -> None:
    base = empty_extracted()

    def doc(filename: str, **fields) -> dict:
        extracted = {**base, **fields}
        return {
            "filename": filename,
            "filenames": [filename],
            "extracted": extracted,
            "documents": [{"filename": filename, "extracted": extracted}],
        }

    def build_docs(report_net: float, report_gross: float) -> dict:
        return {
            "doc_report": doc(
                "Report50001.docx",
                manufacture_date="2026-12-18",
                quantity_cases=2352,
                net_weight_kg=report_net,
                gross_weight_kg=report_gross,
            ),
            "excel_inv_pl": doc(
                "Contract.xls",
                quantity_cases=2352,
                net_weight_kg=26577.6,
                gross_weight_kg=28812,
            ),
            "bol": doc(
                "BOL.pdf",
                quantity_cases=2352,
                gross_weight_kg=28812,
            ),
            "co_lot_list": doc(
                "BBD.xlsx",
                manufacture_date="2026-12-18",
                quantity_cases=2352,
            ),
        }

    checks, _ = run_phase(6, build_docs(26577.6, 29400), {"partner_id": "sam"})
    by_id = {check["id"]: check for check in checks}
    assert list(by_id) == ["6.1", "6.2", "6.3"]
    assert "6.4" not in by_id
    assert by_id["6.2"]["status"] == "PASS"

    # 7.1 only compares N.W.; a Report G.W. mismatch must not fail it.
    weight_checks, _ = run_phase(7, build_docs(26577.6, 29400), {"partner_id": "sam"})
    weight_by_id = {check["id"]: check for check in weight_checks}
    assert weight_by_id["7.1"]["status"] == "PASS"
    assert "N.W." in weight_by_id["7.1"]["giá_trị_A"]
    assert "G.W." not in weight_by_id["7.1"]["giá_trị_A"]
    assert "G.W." not in weight_by_id["7.1"]["bằng_chứng"]

    mismatch_checks, _ = run_phase(7, build_docs(26000, 28812), {"partner_id": "sam"})
    mismatch_by_id = {check["id"]: check for check in mismatch_checks}
    assert mismatch_by_id["7.1"]["status"] == "FAIL"
    assert "26577.6" in mismatch_by_id["7.1"]["giá_trị_B"]


def test_pdf_weight_columns_sum_multiple_rows_and_ignore_measurement() -> None:
    words = [
        (100, 100, 150, 110, "N.W.", 0, 0, 0),
        (155, 100, 200, 110, "(kg)", 0, 0, 1),
        (220, 100, 270, 110, "G.W.", 0, 0, 2),
        (275, 100, 310, 110, "(kg)", 0, 0, 3),
        (330, 100, 400, 110, "MEASUREMENT", 0, 0, 4),
        (20, 130, 70, 140, "ITEM1", 0, 0, 5),
        (110, 130, 150, 140, "1,000.00", 0, 0, 6),
        (225, 130, 270, 140, "1,200.00", 0, 0, 7),
        (335, 130, 385, 140, "10.000", 0, 0, 8),
        (20, 150, 70, 160, "ITEM2", 0, 0, 9),
        (110, 150, 150, 160, "2,000.00", 0, 0, 10),
        (225, 150, 270, 160, "2,400.00", 0, 0, 11),
        (335, 150, 385, 160, "20.000", 0, 0, 12),
    ]
    data = empty_extracted()
    pdf_parser._extract_weight_totals_from_pdf_words([words], data)
    assert data["net_weight_kg"] == 3000
    assert data["gross_weight_kg"] == 3600


def test_bol_new_sample_uses_total_gross_weight_not_row_noise() -> None:
    bol_path = (
        Path(__file__).resolve().parents[2]
        / "SAM document"
        / "EX2612-119 MP3, IPO26110500057 SH"
        / "VNDANONFO0_CNSAMSCLUB_SGN5658821_C.pdf"
    )
    if not bol_path.is_file():
        pytest.skip("New SAM sample BOL is not available")
    data, status, _ = pdf_parser.parse_pdf_document("bol", bol_path)
    assert status == "OK"
    assert data["container_no"] == "EITU8011957; EGSU8129264"
    assert data["seal_no"] == "EMCHDM6935; EMCHDM5425"
    assert data["gross_weight_kg"] == 28812
    assert data["net_weight_kg"] is None


def test_bbd_multiple_rows_are_summed_and_match_report_quantity(tmp_path) -> None:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Sheet4"
    for _ in range(5):
        sheet.append([])
    sheet.append(
        [
            None,
            None,
            "GACC Registration NO.",
            "WM SAP NO.",
            None,
            "Description of Goods",
            "Vendor Pack Sold",
            "Units Sold ",
            "Manufacture Date",
            None,
            None,
            "Best Before Date",
            None,
            None,
            "Lot/Batch",
        ]
    )
    sheet.append(
        [
            None,
            None,
            "",
            "",
            None,
            "",
            "",
            "",
            "YYYY",
            "MM",
            "DD",
            "YYYY",
            "MM",
            "DD",
            "",
        ]
    )
    for lot in ("63520601", "63520602"):
        sheet.append(
            [
                None,
                None,
                "",
                "",
                None,
                "Pistachios 1.13kg*10",
                "1,176.00",
                "11,760",
                "2026",
                "12",
                "18",
                "2027",
                "12",
                "17",
                lot,
            ]
        )
    sheet.append([None, None, "Date:", "23/DEC/2026"])
    path = tmp_path / "BBD.xlsx"
    workbook.save(path)

    data, status, _ = parse_excel_document("co_lot_list", path)
    assert status == "OK"
    assert data["quantity_cases"] == 2352
    assert data["lot_numbers"] == ["63520601", "63520602"]
    assert len(data["lot_rows"]) == 2
    assert {row["lot"] for row in data["lot_rows"]} == {"63520601", "63520602"}

    report_doc = {
        "filename": "Report50001.docx",
        "filenames": ["Report50001.docx"],
        "extracted": {
            "manufacture_date": "2026-12-18",
            "quantity_cases": 2352,
        },
    }
    bbd_doc = {
        "filename": "BBD.xlsx",
        "filenames": ["BBD.xlsx"],
        "extracted": data,
        "documents": [{"filename": "BBD.xlsx", "extracted": data}],
    }
    checks, _ = run_phase(
        6,
        {"doc_report": report_doc, "co_lot_list": bbd_doc},
        {"partner_id": "sam"},
    )
    checks_by_id = {check["id"]: check for check in checks}
    assert checks_by_id["6.2"]["status"] == "PASS"
    assert "Qty=2352" in checks_by_id["6.2"]["giá_trị_A"]
    assert "Qty=2352" in checks_by_id["6.2"]["giá_trị_B"]


def test_excel_pack_invoice_sums_cartons_rows_and_accepts_cartons_header(
    tmp_path,
) -> None:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Pack-Inv 1"
    sheet.append(["No.: EX2612-119/MP3"])
    sheet.append(["Contract No.:", "IPO26110500057"])
    sheet.append(
        [
            "No.",
            "Description of goods",
            None,
            None,
            "Number of cartons",
            "WEIGHT",
            None,
            "Unit Price",
            "Total Amount",
        ]
    )
    sheet.append(
        [None, None, None, None, None, "Net.W", "Gross.W", "USD/carton", "USD"]
    )
    for _ in range(2):
        sheet.append(
            [
                1,
                "Member's Mark Roasted and Salted Pistachios 1.13kg*10",
                "91080121-SAM-26",
                "10/1.13kg",
                1176,
                13288.8,
                14406,
                186,
                218736,
            ]
        )
    sheet.append(["Total", None, None, None, 2352, 26577.6, 28812, None, 437472])
    path = tmp_path / "Contract.xlsx"
    workbook.save(path)

    data, status, _ = parse_excel_document("excel_inv_pl", path)
    assert status == "OK"
    assert data["quantity_cases"] == 2352
    assert data["unit_price"] == 186
    assert data["total_amount"] == 437472
    assert data["net_weight_kg"] == 26577.6
    assert data["gross_weight_kg"] == 28812
    assert "Pistachios" in data["commodity_name"]


def test_multi_container_seal_pairs_are_extracted_and_compared_as_sets(
    tmp_path,
) -> None:
    words = [
        (56, 351, 110, 359, "EITU8011957", 0, 0, 0),
        (56, 363, 110, 371, "/EMCHDM6935", 0, 0, 1),
        (56, 374.6, 110, 382.6, "EGSU8129264", 0, 0, 2),
        (56, 386.3, 110, 394.3, "/EMCHDM5425", 0, 0, 3),
    ]
    word_data = empty_extracted()
    pdf_parser._extract_word_container_seal_pairs(words, word_data)
    assert word_data["container_no"] == "EITU8011957; EGSU8129264"
    assert word_data["seal_no"] == "EMCHDM6935; EMCHDM5425"
    assert word_data["container_seal_pairs"] == [
        {"container_no": "EITU8011957", "seal_no": "EMCHDM6935"},
        {"container_no": "EGSU8129264", "seal_no": "EMCHDM5425"},
    ]

    pdf_path = tmp_path / "BOL.pdf"
    pdf = pymupdf.open()
    page = pdf.new_page(width=612, height=792)
    for x, y, text in (
        (55, 287, "PLACE OF RECEIPT"),
        (173, 287, "PORT OF LOADING"),
        (291, 287, "PORT OF DISCHARGE"),
        (409, 287, "PLACE OF DELIVERY"),
        (56, 299, "HO CHI MINH CITY"),
        (174, 299, "HO CHI MINH CITY"),
        (292, 299, "SHANGHAI"),
        (410, 299, "SHANGHAI"),
        (56, 359, "EITU8011957"),
        (56, 371, "/EMCHDM6935"),
        (56, 382, "EGSU8129264"),
        (56, 394, "/EMCHDM5425"),
    ):
        page.insert_text((x, y), text, fontsize=6)
    pdf.save(pdf_path)
    pdf.close()

    parsed, status, _ = pdf_parser.parse_pdf_document("bol", pdf_path)
    assert status == "OK"
    assert parsed["port_of_discharge"] == "SHANGHAI"
    assert parsed["container_seal_pairs"] == [
        {"container_no": "EITU8011957", "seal_no": "EMCHDM6935"},
        {"container_no": "EGSU8129264", "seal_no": "EMCHDM5425"},
    ]

    doc_a = {
        **empty_extracted(),
        "container_no": "EGSU8129264; EITU8011957",
        "seal_no": "EMCHDM5425; EMCHDM6935",
        "container_seal_pairs": [
            {"container_no": "EGSU8129264", "seal_no": "EMCHDM5425"},
            {"container_no": "EITU8011957", "seal_no": "EMCHDM6935"},
        ],
    }
    doc_b = {
        **empty_extracted(),
        "container_no": "EITU8011957; EGSU8129264",
        "seal_no": "EMCHDM6935; EMCHDM5425",
        "container_seal_pairs": [
            {"container_no": "EITU8011957", "seal_no": "EMCHDM6935"},
            {"container_no": "EGSU8129264", "seal_no": "EMCHDM5425"},
        ],
    }
    check_pass = _check_container_seal("1.4", doc_a, doc_b, "test")
    assert check_pass["status"] == "PASS"

    swapped = {
        **doc_b,
        "container_seal_pairs": [
            {"container_no": "EITU8011957", "seal_no": "EMCHDM5425"},
            {"container_no": "EGSU8129264", "seal_no": "EMCHDM6935"},
        ],
    }
    check_fail = _check_container_seal("1.4", doc_a, swapped, "test")
    assert check_fail["status"] == "FAIL"
    assert "Seal" in check_fail["nguyên_nhân"]


def test_phyto_parses_relaxed_weights_and_fumigation_section_fallback() -> None:
    messy_scan_text = (
        "UNSALT X-FANCY MIX NUTS N.W; 21621.60 KGS, GWe\n"
        "3276 CARTONS\n"
        "Quantity: 3,276 CARTONS\n"
        "Gross weight: 24732.960 KGS\n"
        "PO#IPO26103000058\n"
    )
    data, status, _ = pdf_parser._parse_document_text(
        "phyto", messy_scan_text, empty_extracted()
    )
    assert status == "OK"
    assert data["net_weight_kg"] == 21621.6
    assert data["gross_weight_kg"] == 24732.96
    assert data["quantity_cases"] == 3276.0
    assert data["phyto_item_name"] == "UNSALT X-FANCY MIX NUTS"
    assert data["contract_no"] == "IPO26103000058"


def test_merge_documents_by_type_prefers_better_parse_status() -> None:
    ok_doc = {
        "filename": "EX2612-113 PHYTO SAM.pdf",
        "doc_type": "phyto",
        "parse_status": "OK",
        "extracted": {
            "net_weight_kg": 21621.6,
            "gross_weight_kg": 24732.96,
            "quantity_cases": 3276.0,
            "phyto_item_name": "UNSALT X-FANCY MIX NUTS",
        },
    }
    partial_doc = {
        "filename": "Phyto IPO26103000058.pdf",
        "doc_type": "phyto",
        "parse_status": "PARSE_PARTIAL",
        "extracted": {
            "net_weight_kg": 2162.6,
            "gross_weight_kg": None,
            "quantity_cases": 3276.0,
            "phyto_item_name": "UNSALT X-FANCY MIX NUT S",
        },
    }
    merged = main_mod._merge_documents_by_type([ok_doc, partial_doc])
    phyto = merged["phyto"]
    assert phyto["extracted"]["net_weight_kg"] == 21621.6
    assert phyto["extracted"]["gross_weight_kg"] == 24732.96
    assert phyto["extracted"]["phyto_item_name"] == "UNSALT X-FANCY MIX NUTS"

    # Even if the partial scan comes first, a later OK document overrides scalar fields.
    merged_reverse = main_mod._merge_documents_by_type([partial_doc, ok_doc])
    phyto_rev = merged_reverse["phyto"]
    assert phyto_rev["extracted"]["net_weight_kg"] == 21621.6
    assert phyto_rev["extracted"]["gross_weight_kg"] == 24732.96

    # A successful OCR scan with a misread N.W. must not override a native-text OK file.
    ocr_ok_doc = {
        "filename": "Phyto IPO26103000058.pdf",
        "doc_type": "phyto",
        "parse_status": "OK",
        "extracted": {
            "net_weight_kg": 21623.6,
            "gross_weight_kg": 24732.96,
            "parse_warnings": ["OCR trang 1: 350 DPI, độ tin cậy 62.0%."],
        },
    }
    merged_ocr_first = main_mod._merge_documents_by_type([ocr_ok_doc, ok_doc])
    assert merged_ocr_first["phyto"]["extracted"]["net_weight_kg"] == 21621.6


def test_phase_three_uses_fifty_percent_fuzzy_threshold_and_override() -> None:
    docs_by_type = {
        "excel_inv_pl": {
            "filename": "Contract.xls",
            "filenames": ["Contract.xls"],
            "extracted": {
                "port_of_loading": "HO CHI MINH CITY",
                "destination": "SHEKOU",
                "port_of_discharge": "SHEKOU",
                "po_no": "IPO1",
            },
        },
        "bol": {
            "filename": "BOL.pdf",
            "filenames": ["BOL.pdf"],
            "extracted": {
                "port_of_loading": "HO CHI MINH CITY",
                "destination": "SHEKOU CHINA",
                "port_of_discharge": "SHEKOU",
                "place_of_delivery": "SHEKOU",
            },
        },
        "phyto": {
            "filename": "Phyto.pdf",
            "filenames": ["Phyto.pdf"],
            "extracted": {"port_of_discharge": "SHEKOU, CHINA"},
        },
        "po_customer": {
            "filename": "IPO.pdf",
            "filenames": ["IPO.pdf"],
            "extracted": {"po_no": "IPO1"},
        },
    }
    checks_default, _ = run_phase(5, docs_by_type, {})
    chk_5_1 = next(c for c in checks_default if c["id"] == "5.1")
    assert chk_5_1["status"] == "PASS"

    mismatch_docs = {
        **docs_by_type,
        "phyto": {
            "filename": "Phyto.pdf",
            "filenames": ["Phyto.pdf"],
            "extracted": {"port_of_discharge": "NINGBO"},
        },
    }
    checks_mismatch, _ = run_phase(
        5, mismatch_docs, {}, fuzzy_threshold=50.0
    )
    chk_5_1_mismatch = next(c for c in checks_mismatch if c["id"] == "5.1")
    assert chk_5_1_mismatch["status"] == "FAIL"


def test_fuzzy_numeric_guard_and_weight_tolerance_rounding() -> None:
    fail = _check_fuzzy(
        "fuzzy-num",
        "DAN ON FOODS - MY PHUOC 3 BRANCH",
        "DAN ON FOODS - MY PHUOC 4 BRANCH",
        "numeric guard",
        80.0,
    )
    assert fail["status"] == "FAIL"
    assert "token số" in fail["nguyên_nhân"]

    exact = _check_fuzzy(
        "fuzzy-equal-num",
        "DAN ON FOODS - MY PHUOC 3 BRANCH",
        "DAN ON FOODS - MY PHUOC 3 BRANCH",
        "numeric guard pass",
        80.0,
    )
    assert exact["status"] == "PASS"

    # 0.01 kg must now fail; 0.00 must pass.
    weight_fail = _check_weight_totals(
        "w-fail",
        [("G.W.", [("A", 24732.96), ("B", 24732.95)])],
        "weight test",
    )
    assert weight_fail["status"] == "FAIL"
    weight_pass = _check_weight_totals(
        "w-pass",
        [("G.W.", [("A", 24732.96), ("B", 24732.96)])],
        "weight test",
    )
    assert weight_pass["status"] == "PASS"


def test_phase_four_supports_single_file_report_or_shelf_life() -> None:
    excel_doc = {
        "filename": "Contract.xls",
        "filenames": ["Contract.xls"],
        "extracted": {"quantity_cases": 3276},
    }
    report_only = {
        "excel_inv_pl": excel_doc,
        "doc_report": {
            "filename": "Report50001v10.docx",
            "filenames": ["Report50001v10.docx"],
            "extracted": {"manufacture_date": "2026-12-12", "quantity_cases": 3276},
        },
    }
    checks_rep, _ = run_phase(6, report_only, {})
    assert {c["id"]: c["status"] for c in checks_rep} == {"6.1": "PASS", "6.2": "PASS"}
    assert "Chế độ 1 file (Report)" in checks_rep[0]["bằng_chứng"]

    shelf_only = {
        "excel_inv_pl": excel_doc,
        "co_lot_list": {
            "filename": "Shelf life.xlsx",
            "filenames": ["Shelf life.xlsx"],
            "documents": [
                {
                    "filename": "Shelf life.xlsx",
                    "extracted": {
                        "manufacture_date": "2026-12-12",
                        "quantity_cases": 3276,
                    },
                }
            ],
        },
    }
    checks_shelf, _ = run_phase(6, shelf_only, {})
    assert {c["id"]: c["status"] for c in checks_shelf} == {
        "6.1": "PASS",
        "6.2": "PASS",
    }
    assert "Chế độ 1 file (Shelf Life)" in checks_shelf[0]["bằng_chứng"]


def test_partner_workflows_sample_end_to_end() -> None:
    client = TestClient(app)
    partners = {
        partner["id"]: partner for partner in client.get("/api/partners").json()
    }
    assert partners["dan_d_food"]["name"] == "LONDON DRUG"
    assert partners["dan_d_food"]["short_name"] == "LONDON DRUG"

    for partner_id, expected_phases in (
        ("dollarama", [1, 2, 3, 4, 5, 6, 7, 8]),
        ("dan_d_food", [1, 2, 3, 4, 5, 6, 7]),
        ("loblaw", [1, 2, 3, 4, 5]),
    ):
        r = client.post(f"/api/sessions/load-sample?partner_id={partner_id}")
        assert r.status_code == 200, f"{partner_id}: {r.text}"
        detail = r.json()
        sid = detail["session"]["id"]
        assert detail["partner_id"] == partner_id
        assert [p["num"] for p in detail["phase_definitions"]] == expected_phases

        checks_by_phase: dict[int, dict[str, dict]] = {}
        for p in expected_phases:
            r_run = client.post(f"/api/sessions/{sid}/phases/{p}/run")
            assert r_run.status_code == 200
            phase_obj = next(
                item for item in r_run.json()["phases"] if item["phase_num"] == p
            )
            checks_by_phase[p] = {check["id"]: check for check in phase_obj["checks"]}
            r_conf = client.post(f"/api/sessions/{sid}/phases/{p}/confirm")
            assert r_conf.status_code == 200

        if partner_id == "dollarama":
            contract = next(
                doc for doc in detail["documents"] if doc["doc_type"] == "contract_word"
            )["extracted"]
            assert contract["quantity_cases"] == 3635
            assert contract["total_amount"] == 133745.04
            assert set(contract["po_numbers"]) == {"4510559492", "4510559493"}
            bol = next(doc for doc in detail["documents"] if doc["doc_type"] == "bol")[
                "extracted"
            ]
            assert bol["container_no"] == "ONEU6102705"
            assert bol["seal_no"] == "VN33536AW"
            invoice = next(
                doc
                for doc in detail["documents"]
                if doc["doc_type"] == "commercial_invoice"
            )["extracted"]
            assert invoice["seal_no"] == "VN33536AW"
            assert invoice["etd"] == "2026-11-29"
            pkl_xls = next(
                doc
                for doc in detail["documents"]
                if doc["filename"] == "PKL EX2611-33 Dollarama.xls"
            )["extracted"]
            assert pkl_xls["applicant"] == "DOLLARAMA L.P."
            assert set(checks_by_phase[1]) == {"1.1", "1.2", "1.3", "1.4", "1.5", "1.6"}
            assert checks_by_phase[2]["2.1"]["status"] == "PASS"
            assert checks_by_phase[2]["2.2"]["status"] == "PASS"
            assert checks_by_phase[2]["2.3"]["status"] == "PASS"
            assert "Qty=3635" in checks_by_phase[2]["2.3"]["giá_trị_A"]
            assert checks_by_phase[2]["2.4"]["status"] == "PASS"
            assert checks_by_phase[3]["3.1"]["status"] == "PASS"
            assert (
                "PO# (2 chiều)=4510559492, 4510559493"
                in checks_by_phase[3]["3.1"]["giá_trị_A"]
            )
            assert checks_by_phase[5]["5.1"]["status"] == "PASS"
            assert "SEAL=VN33536AW" in checks_by_phase[5]["5.1"]["giá_trị_A"]
            assert "6.1" in checks_by_phase[6]
            assert "7.1" in checks_by_phase[7]
            assert "8.1" in checks_by_phase[8]

        elif partner_id == "dan_d_food":
            assert "LONDON DRUG" in detail["session"]["title"]
            telex = next(
                doc
                for doc in detail["documents"]
                if doc["filename"] == "TELEX HBL#VAN112605278.pdf"
            )["extracted"]
            assert telex["container_no"] == "MSGU6169576"
            assert telex["seal_no"] == "FX49763067"
            assert set(telex["po_numbers"]) == {"310845"}
            assert telex["quantity_cases"] == 2702
            assert telex["gross_weight_kg"] == 17077.9
            assert telex["vessel_name"] == "MSC ROMA V.UK648A"
            assert telex["on_board_date"] == "2026-11-28"
            pkl = next(
                doc
                for doc in detail["documents"]
                if doc["filename"] == "PKL EX2611-34.pdf"
            )["extracted"]
            assert pkl["quantity_cases"] == 2702
            assert pkl["gross_weight_kg"] == 17077.9
            assert set(checks_by_phase[1]) == {
                "1.1",
                "1.2",
                "1.3",
                "1.4",
                "1.5",
                "1.6",
                "1.7",
            }
            assert "Total=" not in checks_by_phase[2]["2.2"]["giá_trị_A"]
            assert checks_by_phase[3]["3.1"]["status"] == "PASS"
            assert "310845" in checks_by_phase[3]["3.1"]["source_file_1"]
            assert "303549" not in checks_by_phase[3]["3.1"]["source_file_1"]
            composite = checks_by_phase[5]["5.3"]
            assert "Seal No=FX49763067" in composite["giá_trị_A"]
            assert "PO Number=310845" in composite["giá_trị_A"]
            assert "Ocean Vessel=MSC ROMA UK647A" in composite["giá_trị_A"]
            assert "Quantity=2702" in composite["giá_trị_A"]
            assert composite["status"] == "FAIL"
            assert "Ocean Vessel: lệch" in composite["bằng_chứng"]
            assert checks_by_phase[5]["5.1"]["status"] == "PASS"
            assert checks_by_phase[5]["5.2"]["status"] == "PASS"
            assert "6.1" in checks_by_phase[6]
            assert "7.1" in checks_by_phase[7]

        elif partner_id == "loblaw":
            contract = next(
                doc for doc in detail["documents"] if doc["doc_type"] == "contract_word"
            )["extracted"]
            assert contract["quantity_cases"] == 2112
            assert contract["total_amount"] == 160512
            assert contract["gross_weight_kg"] == 18458.88
            p_inv = next(
                doc for doc in detail["documents"] if doc["doc_type"] == "excel_inv_pl"
            )["extracted"]
            assert p_inv["gross_weight_kg"] == 18458.88
            assert p_inv["net_weight_kg"] == 15341.57
            assert p_inv["total_amount"] == 160512
            assert p_inv["etd"] == "2026-12-11"
            fcr = next(doc for doc in detail["documents"] if doc["doc_type"] == "bol")[
                "extracted"
            ]
            assert fcr["container_no"] == "HMMU6802071"
            assert fcr["seal_no"] == "26H2099756"
            assert fcr["quantity_cases"] == 2112
            assert fcr["gross_weight_kg"] == 18458.88
            assert fcr["vessel_name"] == "ONE MILLAU 0048E"
            assert fcr["means_of_transport"] == "ONE MILLAU 0048E"
            assert fcr["on_board_date"] == "2026-12-11"
            assert set(fcr["po_numbers"]) == {"488665675635261002"}
            assert set(checks_by_phase[1]) == {
                "1.1",
                "1.2",
                "1.3",
                "1.4",
                "1.5",
                "1.6",
                "1.7",
                "1.8",
            }
            assert checks_by_phase[1]["1.4"]["status"] == "PASS"
            assert checks_by_phase[2]["2.1"]["status"] == "PASS"
            assert set(checks_by_phase[3]) == {"3.1"}
            p3 = checks_by_phase[3]["3.1"]
            assert p3["status"] == "PASS"
            assert "PO# (2 chiều)=488665675635261002" in p3["giá_trị_A"]
            assert "Means of Transport=ONE MILLAU 0048E" in p3["giá_trị_A"]
            assert "Gross Weight=18458.88" in p3["giá_trị_A"]
            assert "ETD ↔ Onboard=2026-12-11" in p3["giá_trị_A"]
            p4 = checks_by_phase[4]["4.2"]
            assert p4["status"] == "PASS"
            assert "Qty=2112" in p4["giá_trị_A"]
            assert "Gross Weight=18458.88" in p4["giá_trị_A"]
            assert "Means of Transport=ONE MILLAU 0048E" in p4["giá_trị_A"]
            assert "ETD ↔ Onboard=2026-12-11" in p4["giá_trị_A"]
            assert "5.1" in checks_by_phase[5]

        rep = client.get(f"/api/sessions/{sid}/report")
        assert rep.status_code == 200
        assert rep.json()["total_checks"] >= len(expected_phases) * 2

        xlsx = client.get(f"/api/sessions/{sid}/export-excel")
        assert xlsx.status_code == 200
        assert len(xlsx.content) > 1000


def test_composite_group_checks_strict_dates_and_bidirectional_po() -> None:
    ok = _check_group(
        "group-ok",
        [
            {
                "label": "PO# (2 chiều)",
                "a": ["488665675635261002"],
                "b": ["488665675635261002"],
                "mode": "set",
            },
            {
                "label": "ETD ↔ Onboard",
                "a": "2026-12-11",
                "b": "11-Dec-26",
                "mode": "date",
            },
        ],
        "Composite pass",
    )
    assert ok["status"] == "PASS"
    assert "PO# (2 chiều)=488665675635261002" in ok["giá_trị_A"]

    fail = _check_group(
        "group-fail",
        [
            {
                "label": "PO# (2 chiều)",
                "a": ["488665675635261002"],
                "b": ["488665675635261002", "488665675635261003"],
                "mode": "set",
            },
            {
                "label": "ETD ↔ Onboard",
                "a": "2026-12-11",
                "b": "2026-12-12",
                "mode": "date",
            },
        ],
        "Composite mismatch",
    )
    assert fail["status"] == "FAIL"
    assert "PO# (2 chiều): lệch" in fail["bằng_chứng"]
    assert "ETD ↔ Onboard: lệch" in fail["bằng_chứng"]


def test_excel_preview_returns_full_workbook_without_truncation(tmp_path) -> None:
    from parsers.excel_parser import read_excel_preview

    workbook_path = tmp_path / "large-preview.xlsx"
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "FullData"
    row_count = 1501
    column_count = 81
    rows = [
        [f"R{row_index}C{column_index}" for column_index in range(1, column_count + 1)]
        for row_index in range(1, row_count + 1)
    ]
    for row in rows:
        sheet.append(row)
    workbook.save(workbook_path)

    preview = read_excel_preview(workbook_path)
    loaded_rows = preview["sheets"][0]["rows"]
    assert len(loaded_rows) == row_count
    assert len(loaded_rows[0]) == column_count
    assert len(loaded_rows[-1]) == column_count
    assert loaded_rows[-1][-1] == f"R{row_count}C{column_count}"
    assert preview["truncated"] is False
    assert preview["row_limit"] is None
    assert preview["column_limit"] is None


def test_tiff_preview_exposes_all_pages(tmp_path, monkeypatch) -> None:
    import main

    first = Image.new("RGB", (12, 12), color=(255, 0, 0))
    second = Image.new("RGB", (12, 12), color=(0, 0, 255))
    tiff_path = tmp_path / "multi-page.tiff"
    first.save(tiff_path, format="TIFF", save_all=True, append_images=[second])
    monkeypatch.setattr(
        main,
        "_get_document_path",
        lambda _session_id, _document_id: (
            {"filename": "multi-page.tiff"},
            tiff_path,
        ),
    )

    page_one = main.preview_document("session", 1, page=1)
    page_two = main.preview_document("session", 1, page=2)
    assert page_one.status_code == 200
    assert page_one.headers["X-Page-Count"] == "2"
    assert page_two.status_code == 200
    assert page_two.headers["X-Page-Count"] == "2"
    assert page_one.body != page_two.body

    with pytest.raises(HTTPException) as exc_info:
        main.preview_document("session", 1, page=3)
    assert exc_info.value.status_code == 404


def test_missing_ipo_bol_invoice_still_allows_all_partners() -> None:
    client = TestClient(app)
    optional_keys = {"po_customer", "bol", "commercial_invoice"}
    partners = client.get("/api/partners").json()
    for partner in partners:
        doc_types = {item["key"]: item for item in partner["doc_types"]}
        for key in optional_keys & doc_types.keys():
            assert doc_types[key]["required"] == "false", (partner["id"], key)

    for partner_id, phases in (
        ("sam", list(range(1, 11))),
        ("dollarama", [1, 2, 3, 4, 5, 6, 7, 8]),
        ("dan_d_food", [1, 2, 3, 4, 5, 6, 7]),
        ("loblaw", [1, 2, 3, 4, 5]),
    ):
        created = client.post(
            "/api/sessions",
            json={
                "title": f"missing docs {partner_id}",
                "source_of_truth": {"partner_id": partner_id},
            },
        )
        assert created.status_code == 200
        sid = created.json()["session"]["id"]

        for phase_num in phases:
            run = client.post(f"/api/sessions/{sid}/phases/{phase_num}/run")
            assert run.status_code == 200, (partner_id, phase_num, run.text)
            phase_obj = next(
                item for item in run.json()["phases"] if item["phase_num"] == phase_num
            )
            assert phase_obj["checks"]
            confirm = client.post(f"/api/sessions/{sid}/phases/{phase_num}/confirm")
            assert confirm.status_code == 200, (partner_id, phase_num, confirm.text)

        assert client.get(f"/api/sessions/{sid}/report").status_code == 200
        assert client.get(f"/api/sessions/{sid}/export-excel").status_code == 200


def test_final_report_pass_rate_excludes_missing_and_na_checks() -> None:
    session = {"id": "score-session", "title": "Score test", "po_number": "PO1", "contract_no": "C1"}
    phases = [
        {
            "phase_num": 1,
            "phase_name": "P1",
            "checks": [
                {"id": "1.1", "status": "PASS", "rủi_ro": "Thấp"},
                {"id": "1.2", "status": "PASS", "rủi_ro": "Thấp"},
                {"id": "1.3", "status": "FAIL", "rủi_ro": "Cao"},
                {"id": "1.4", "status": "THIẾU", "rủi_ro": "Trung bình"},
                {"id": "1.5", "status": "NA", "rủi_ro": "Thấp"},
            ],
        }
    ]
    report = build_final_report(session, phases)
    assert report["total_checks"] == 5
    assert report["scoreable_total"] == 3
    assert report["passed"] == 2
    assert report["failed_count"] == 1
    assert report["missing_count"] == 1
    assert report["na_count"] == 1
    assert report["pass_rate"] == 66.7
    assert report["completeness_rate"] == 60.0
    assert report["overall_status"] == "INCOMPLETE"
    assert report["unconfirmed_phases"] == [1]

    phases_without_missing = [
        {
            "phase_num": 1,
            "phase_name": "P1",
            "confirmed": 1,
            "checks": [
                {"id": "1.1", "status": "PASS", "rủi_ro": "Thấp"},
                {"id": "1.2", "status": "PASS", "rủi_ro": "Thấp"},
                {"id": "1.3", "status": "FAIL", "rủi_ro": "Cao"},
            ],
        }
    ]
    report_without_missing = build_final_report(session, phases_without_missing)
    assert report_without_missing["pass_rate"] == report["pass_rate"]
    assert report_without_missing["overall_status"] == "REVIEW"


def test_missing_co_and_phyto_flags_only_and_allows_all_phases() -> None:
    client = TestClient(app)
    expected_missing_checks = {
        "sam": {"5.1", "5.2", "8.1", "9.1", "10.1", "10.2"},
        "dollarama": {"8.1", "8.2"},
        "dan_d_food": {"7.1", "7.2"},
        "loblaw": set(),
    }
    for partner_id, expected_missing in expected_missing_checks.items():
        loaded = client.post(f"/api/sessions/load-sample?partner_id={partner_id}")
        assert loaded.status_code == 200
        detail = loaded.json()
        sid = detail["session"]["id"]
        for doc in detail["documents"]:
            if doc["doc_type"] in {"co", "phyto"}:
                deleted = client.delete(f"/api/sessions/{sid}/documents/{doc['id']}")
                assert deleted.status_code == 200

        checks_by_id: dict[str, dict] = {}
        for phase in detail["phase_definitions"]:
            phase_num = phase["num"]
            ran = client.post(f"/api/sessions/{sid}/phases/{phase_num}/run")
            assert ran.status_code == 200, (partner_id, phase_num, ran.text)
            phase_obj = next(
                item for item in ran.json()["phases"] if item["phase_num"] == phase_num
            )
            assert phase_obj["checks"]
            for check in phase_obj["checks"]:
                checks_by_id[check["id"]] = check
            assert (
                client.post(f"/api/sessions/{sid}/phases/{phase_num}/confirm").status_code
                == 200
            )

        for check_id in expected_missing:
            assert checks_by_id[check_id]["status"] == "THIẾU", (partner_id, check_id)

        report = client.get(f"/api/sessions/{sid}/report").json()
        scoreable = report["passed"] + report["failed_count"]
        expected_rate = round(report["passed"] / scoreable * 100.0, 1) if scoreable else 0.0
        assert report["pass_rate"] == expected_rate
        assert report["scoreable_total"] == scoreable


def test_role_rotation_uses_equivalent_files_but_never_self_compares() -> None:
    base = empty_extracted()

    def doc(filename: str, **fields) -> dict:
        extracted = {**base, **fields}
        return {
            "filename": filename,
            "filenames": [filename],
            "extracted": extracted,
        }

    # SAM (strict fixed pair): thiếu Commercial Invoice thì cặp Excel ↔ Invoice phải THIẾU,
    # không được xoay sang Report/Excel để tự so với chính mình.
    sam_docs = {
        "contract_word": doc(
            "Report50001v10.docx",
            contract_no="IPO1",
            invoice_date="2026-12-14",
        ),
        "excel_inv_pl": doc(
            "Contract.xls",
            contract_no="IPO1",
            invoice_date="2026-12-14",
            shipper="DAN ON",
            consignee="SAM",
            commodity_name="MIX NUT",
            quantity_cases=3276,
            total_amount=253562.4,
        ),
    }
    checks, _ = run_phase(2, sam_docs, {"partner_id": "sam"})
    by_id = {check["id"]: check for check in checks}
    assert by_id["2.5"]["status"] == "THIẾU"
    assert by_id["2.5"]["source_file_1"].endswith(".xls")
    assert by_id["2.5"]["source_file_2"].startswith("Thiếu file:")
    for check_id in ("2.7", "2.8", "2.9"):
        assert by_id[check_id]["status"] == "THIẾU"

    # Partner (Phương án A strict pair): thiếu Packing List PDF thì cặp Packing List ↔ Telex HBL phải THIẾU.
    partner_docs = {
        "contract_word": doc("Contract.xls", contract_no="C1", po_no="PO1"),
        "commercial_invoice": doc(
            "INV.pdf",
            invoice_no="EX1",
            container_no="EITU9648997",
            seal_no="EMCHDP3215",
            quantity_cases=2702,
            gross_weight_kg=17077.9,
        ),
        "bol": doc(
            "HBL.pdf",
            invoice_no="EX1",
            container_no="EITU9648997",
            seal_no="EMCHDP3215",
            quantity_cases=2702,
            gross_weight_kg=17077.9,
        ),
    }
    partner_checks, _ = run_phase(
        5, partner_docs, {"partner_id": "dan_d_food"}
    )
    partner_by_id = {check["id"]: check for check in partner_checks}
    assert partner_by_id["5.1"]["status"] == "THIẾU"
    assert partner_by_id["5.2"]["status"] == "THIẾU"
    assert partner_by_id["5.3"]["status"] == "THIẾU"
    assert partner_by_id["5.1"]["source_file_1"].startswith("Thiếu file:")

    # Chỉ có 1 file duy nhất cho cả 2 vai trò: phải là THIẾU, không được tự so với chính nó.
    single_excel = {
        "excel_inv_pl": doc(
            "Only.xls",
            contract_no="IPO1",
            invoice_no="EX1",
            invoice_date="2026-12-14",
            shipper="DAN ON",
            consignee="SAM",
            commodity_name="MIX NUT",
            quantity_cases=3276,
            total_amount=253562.4,
        )
    }
    single_checks, _ = run_phase(2, single_excel, {"partner_id": "sam"})
    assert all(check["status"] == "THIẾU" for check in single_checks)

    single_bol = {
        "bol": doc(
            "BOL.pdf",
            container_no="EITU9648997",
            seal_no="EMCHDP3215",
            quantity_cases=2702,
            gross_weight_kg=17077.9,
        )
    }
    single_partner_checks, _ = run_phase(
        4, single_bol, {"partner_id": "loblaw"}
    )
    assert all(check["status"] == "THIẾU" for check in single_partner_checks)


def test_canonical_multifile_po_matching_for_london_drug() -> None:
    base = empty_extracted()

    def doc(filename: str, **fields) -> dict:
        return {
            "filename": filename,
            "filenames": [filename],
            "extracted": {**base, **fields},
        }

    docs_by_type = {
        "contract_word": doc(
            "Contract EX2611-34.xls",
            po_no="310845",
            po_numbers=["310845"],
        ),
        "po_customer": {
            "filename": "PO#303549.pdf; PO#310845.pdf",
            "filenames": ["PO#303549.pdf", "PO#310845.pdf"],
            "extracted": {**base, "po_no": "303549", "po_numbers": ["303549", "310845"]},
            "documents": [
                doc("PO#303549.pdf", po_no="303549", po_numbers=["303549"]),
                doc("PO#310845.pdf", po_no="310845", po_numbers=["310845"]),
            ],
        },
    }
    checks, _ = run_phase(3, docs_by_type, {"partner_id": "dan_d_food"})
    by_id = {c["id"]: c for c in checks}
    assert by_id["3.1"]["status"] == "PASS"
    assert by_id["3.1"]["source_file_1"] == "PO#310845.pdf"
    assert by_id["3.1"]["source_file_2"] == "Contract EX2611-34.xls"


def test_stale_session_resets_when_profile_version_changes() -> None:
    import json
    from database import get_connection

    client = TestClient(app)
    created = client.post(
        "/api/sessions",
        json={
            "title": "stale profile test",
            "source_of_truth": {"partner_id": "dollarama"},
        },
    )
    assert created.status_code == 200
    detail = created.json()
    sid = detail["session"]["id"]
    assert detail["default_thresholds"]["4"] == 50.0 or detail["default_thresholds"][4] == 50.0

    # Simulate an older session with stale profile_version and confirmed phase.
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE audit_sessions
            SET source_of_truth_json = ?, current_phase = 5, status = 'DONE'
            WHERE id = ?
            """,
            (json.dumps({"partner_id": "dollarama", "profile_version": "legacy"}), sid),
        )
        conn.execute(
            "UPDATE phase_results SET confirmed = 1, status = 'PASS' WHERE session_id = ?",
            (sid,),
        )

    refreshed = client.get(f"/api/sessions/{sid}")
    assert refreshed.status_code == 200
    refreshed_data = refreshed.json()
    assert refreshed_data["session"]["current_phase"] == 1
    assert refreshed_data["session"]["status"] == "IN_PROGRESS"
    assert len(refreshed_data["phases"]) == 8
    assert all(p["confirmed"] == 0 for p in refreshed_data["phases"])


def test_report_docx_reconstructs_split_runs_and_prefers_declared_total(
    tmp_path,
) -> None:
    sample_report = (
        Path(__file__).resolve().parents[2]
        / "SAM document"
        / "EX2612-119 MP3, IPO26110500057 SH"
        / "Report50001.docx"
    )
    if sample_report.is_file():
        data, status, _ = docx_parser.parse_docx_document(
            "contract_word", sample_report
        )
        assert status == "OK"
        assert data["contract_no"] == "IPO26110500057"
        assert data["po_no"] == "IPO26110500057"
        assert data["invoice_no"] == "EX2612-119/MP3"
        assert data["invoice_date"] == "2026-12-23"
        assert data["contract_date"] == "05/NOV/2026"
        assert data["quantity_cases"] == 2352
        assert data["net_weight_kg"] == 26577.6
        assert data["gross_weight_kg"] == 29400

    # Synthetic multi-container report: 2 identical rows (no container column),
    # split runs in TOTAL cells, and TOTAL intentionally differing from row sum.
    report = Document()
    report.add_paragraph("CONTRACT No:IPO26110500046")
    report.add_paragraph("Date:05/NOV/2026")
    table = report.add_table(rows=4, cols=4)
    headers = ["DESCRIPTION", "QUANTITY CASE", "N.W. (KG)", "G.W. (KG)"]
    for index, header in enumerate(headers):
        table.cell(0, index).text = header
    for row_index in (1, 2):
        values = [
            "Member's Mark Roasted and Salted Pistachios 1.13kg*10",
            "1,176.00",
            "13,288.80",
            "14,406.00",
        ]
        for col_index, value in enumerate(values):
            table.cell(row_index, col_index).text = value
    table.cell(3, 0).text = "TOTAL"
    table.cell(3, 1).text = "2,352.00"
    table.cell(3, 2).text = "26,600.00"
    total_gross = table.cell(3, 3)
    total_gross.text = ""
    total_gross.paragraphs[0].add_run("28")
    total_gross.paragraphs[0].add_run(",812.00")
    report_path = tmp_path / "Report-multi-container.docx"
    report.save(report_path)

    parsed, parse_status, _ = docx_parser.parse_docx_document(
        "contract_word", report_path
    )
    assert parse_status == "OK"
    assert parsed["contract_no"] == "IPO26110500046"
    assert parsed["quantity_cases"] == 2352
    # Declared TOTAL wins over summing the two identical rows.
    assert parsed["net_weight_kg"] == 26600
    # Split runs "28" + ",812.00" must be parsed as 28,812.00 (not 28.0).
    assert parsed["gross_weight_kg"] == 28812
    assert any("TOTAL lệch" in warning for warning in parsed["parse_warnings"])


def test_excel_prefers_declared_total_row_over_row_sum(tmp_path) -> None:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Pack-Inv 1"
    sheet.append(["No.: EX2612-119/MP3"])
    sheet.append(["Contract No.:", "IPO 26110500057"])
    sheet.append(
        [
            "No.",
            "Description of goods",
            None,
            None,
            "Number of cartons",
            "WEIGHT",
            None,
            "Unit Price",
            "Total Amount",
        ]
    )
    sheet.append(
        [None, None, None, None, None, "Net.W", "Gross.W", "USD/carton", "USD"]
    )
    for _ in range(2):
        sheet.append(
            [
                1,
                "Member's Mark Roasted and Salted Pistachios 1.13kg*10",
                None,
                "10/1.13kg",
                1176,
                13288.8,
                14406,
                186,
                218736,
            ]
        )
    # Declared total differs from row sum on gross weight.
    sheet.append(["Total", None, None, None, 2352, 26577.6, 28900, None, 437472])
    path = tmp_path / "Contract-total.xlsx"
    workbook.save(path)
    data, status, _ = parse_excel_document("excel_inv_pl", path)
    assert status == "PARSE_PARTIAL"
    assert data["contract_no"] == "IPO26110500057"
    assert data["quantity_cases"] == 2352
    assert data["net_weight_kg"] == 26577.6
    assert data["gross_weight_kg"] == 28900
    assert data["total_amount"] == 437472
    assert any("Dòng TOTAL lệch" in warning for warning in data["parse_warnings"])


def test_phyto_noisy_ocr_weights_and_scanned_sample_are_read_correctly() -> None:
    noisy = (
        "UNSART X-FANCY MIX NUTS N.WWi 21621.60 KGS, owe .\n"
        "24732.96 KGS\n"
        "3276 CARTONS\n"
        "PO#IPO26103000058\n"
    )
    data, status, _ = pdf_parser._parse_document_text(
        "phyto", noisy, empty_extracted()
    )
    assert status == "OK"
    assert data["net_weight_kg"] == 21621.6
    assert data["gross_weight_kg"] == 24732.96
    assert data["quantity_cases"] == 3276
    assert data["contract_no"] == "IPO26103000058"

    scan_path = (
        Path(__file__).resolve().parents[2]
        / "Test"
        / "EX2612-113 MP3, IPO26103000058 ok"
        / "Phyto IPO26103000058.pdf"
    )
    if not scan_path.is_file():
        pytest.skip("Scanned phyto sample is not available")
    scanned, scan_status, _ = pdf_parser.parse_pdf_document("phyto", scan_path)
    if any("Tesseract" in warning or "OCR" in warning and "chưa" in warning for warning in scanned["parse_warnings"]):
        pytest.skip("Local Tesseract OCR is not available")
    assert scan_status == "OK"
    assert scanned["net_weight_kg"] == 21621.6
    assert scanned["gross_weight_kg"] == 24732.96


def test_bol_package_column_extracts_quantity_without_unit_word() -> None:
    words = [
        (134.8, 328.6, 162.9, 338.0, "NUMBER", 0, 0, 0),
        (164.7, 328.6, 178.4, 338.0, "AND", 0, 0, 1),
        (180.2, 328.6, 195.6, 338.0, "KIND", 0, 0, 2),
        (197.4, 328.6, 206.4, 338.0, "OF", 0, 0, 3),
        (208.2, 328.6, 243.9, 338.0, "PACKAGES", 0, 0, 4),
        (247.6, 328.6, 291.9, 338.0, "DESCRIPTION", 0, 0, 5),
        (293.7, 328.6, 302.7, 338.0, "OF", 0, 0, 6),
        (304.5, 328.6, 328.6, 338.0, "GOODS", 0, 0, 7),
        (411.1, 328.6, 434.5, 338.0, "GROSS", 0, 0, 8),
        (436.3, 328.6, 462.5, 338.0, "WEIGHT", 0, 0, 9),
        (139.7, 363.0, 164.3, 371.0, "2,352", 0, 0, 10),
        (252.8, 363.0, 272.6, 371.0, "2352", 0, 0, 11),
    ]
    data = empty_extracted()
    pdf_parser._extract_package_quantity_from_pdf_words(words, data)
    assert data["quantity_cases"] == 2352

    # Text fallback must not override an already detected quantity.
    pdf_parser._parse_bol(
        "NUMBER AND KIND OF PACKAGES\n2,352\nPORT OF DISCHARGE: SHANGHAI\n",
        data,
    )
    assert data["quantity_cases"] == 2352


def test_date_formats_and_ipo_spacing_are_accepted() -> None:
    date_check = _check_date_exact("t-date", "05/NOV/2026", "11/05/2026", "test")
    assert date_check["status"] == "PASS"
    assert date_check["giá_trị_A"].endswith("2026-11-05")
    assert date_check["giá_trị_B"].endswith("2026-11-05")
    assert _check_date_exact("t-date-2", "05/NOV/2026", "05/11/2026", "test")["status"] == "PASS"
    assert _check_date_exact("t-date-3", "05/NOV/2026", "12/05/2026", "test")["status"] == "FAIL"

    exact_check = _check_exact("t-ipo", "IPO 26110500046", "IPO26110500046", "test")
    assert exact_check["status"] == "PASS"


def test_ex2612_119_audit_flow_fixes_contract_no_dates_weights_and_bol_qty() -> None:
    folder = (
        Path(__file__).resolve().parents[2]
        / "SAM document"
        / "EX2612-119 MP3, IPO26110500057 SH"
    )
    if not folder.is_dir():
        pytest.skip("EX2612-119 sample is not available")
    documents = []
    for file_path in sorted(folder.iterdir()):
        if not file_path.is_file():
            continue
        doc_type = guess_doc_type(file_path.name, "sam")
        extracted, parse_status, _ = parse_document(doc_type, file_path)
        documents.append(
            {
                "filename": file_path.name,
                "doc_type": doc_type,
                "parse_status": parse_status,
                "extracted": extracted,
            }
        )
    merged = main_mod._merge_documents_by_type(documents)
    report = merged["contract_word"]["extracted"]
    assert report["contract_no"] == "IPO26110500057"
    assert report["invoice_no"] == "EX2612-119/MP3"
    assert merged["bol"]["extracted"]["quantity_cases"] == 2352

    def phase_checks(phase_num: int) -> dict[str, dict]:
        checks, _ = run_phase(phase_num, merged, {"partner_id": "sam"})
        return {check["id"]: check for check in checks}

    p1 = phase_checks(1)
    assert p1["1.4"]["status"] == "PASS"
    assert p1["1.6"]["status"] == "PASS"

    p2 = phase_checks(2)
    assert p2["2.4"]["status"] == "PASS"
    assert "G.W." not in p2["2.4"]["giá_trị_A"]
    assert p2["2.6"]["status"] == "PASS"

    p4 = phase_checks(4)
    assert p4["4.5"]["status"] == "PASS"
    assert "Qty=2352" in p4["4.5"]["giá_trị_A"]
    assert "Qty=2352" in p4["4.5"]["giá_trị_B"]

    p6 = phase_checks(6)
    assert list(p6) == ["6.1", "6.2", "6.3"]

    p7 = phase_checks(7)
    assert p7["7.1"]["status"] == "PASS"
    assert "G.W." not in p7["7.1"]["giá_trị_A"]
    assert "G.W." not in p7["7.1"]["bằng_chứng"]
    assert p7["7.2"]["status"] == "PASS"

    p8 = phase_checks(8)
    assert list(p8) == ["8.1"]


def test_ocr_boxes_endpoint_returns_cached_normalized_boxes(monkeypatch) -> None:
    calls: list[int] = []

    def fake_ocr_boxes(image, dpi=350, psm=4, source_dpi=None):
        calls.append(dpi)
        return {
            "width": image.width,
            "height": image.height,
            "lines": [
                {
                    "text": "2,352",
                    "words": [
                        {
                            "text": "2,352",
                            "x0": 0.1,
                            "y0": 0.2,
                            "x1": 0.2,
                            "y1": 0.25,
                        }
                    ],
                }
            ],
        }

    monkeypatch.setattr(main_mod, "ocr_image_boxes", fake_ocr_boxes)
    main_mod._OCR_BOX_CACHE.clear()
    with TestClient(app) as client:
        loaded = client.post("/api/sessions/load-sample")
        assert loaded.status_code == 200
        data = loaded.json()
        sid = data["session"]["id"]
        pdf = next(doc for doc in data["documents"] if doc["filename"].endswith(".pdf"))
        first = client.get(
            f"/api/sessions/{sid}/documents/{pdf['id']}/ocr-boxes?page=1"
        )
        assert first.status_code == 200, first.text
        body = first.json()
        assert body["page"] == 1
        assert body["page_count"] >= 1
        assert body["lines"][0]["words"][0]["text"] == "2,352"
        second = client.get(
            f"/api/sessions/{sid}/documents/{pdf['id']}/ocr-boxes?page=1"
        )
        assert second.status_code == 200
        assert len(calls) == 1  # cached after first OCR pass
        invalid = client.get(
            f"/api/sessions/{sid}/documents/{pdf['id']}/ocr-boxes?page=999"
        )
        assert invalid.status_code == 404
