"""Backend integration tests for DOF Export Document Audit (Phases 0-8)."""
from io import BytesIO

import openpyxl
from docx import Document
from PIL import Image
from fastapi.testclient import TestClient

from audit_engine import _check_fuzzy
from parsers import docx_parser, guess_doc_type, ocr, pdf_parser
from parsers.ocr import OCRUnavailableError
from main import app
from standalone_launcher import _app_data_root


def test_fuzzy_checks_use_fifty_percent_threshold() -> None:
    check = _check_fuzzy(
        "fuzzy-threshold",
        "North Coast Wholesale Trading",
        "South Coast Retailing Trading",
        "Fuzzy threshold regression",
    )

    assert check["status"] == "PASS"
    assert check["độ_giống"] == "62.1%"


def test_ocr_retries_at_350_dpi_when_first_pass_is_low_quality(monkeypatch) -> None:
    attempts: list[int] = []
    results = [("short", 25.0), ("Readable scanned document with many words", 82.0)]

    monkeypatch.setattr(ocr, "_configure_tesseract", lambda: "eng")

    def fake_ocr_pass(image, dpi: int, language: str) -> tuple[str, float]:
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
    extracted, status, _ = pdf_parser.parse_image_document("commercial_invoice", image_path)

    assert status == "PARSE_FALLBACK"
    assert any("Tesseract OCR chưa được cài" in warning for warning in extracted["parse_warnings"])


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
        lambda _image: ("Manufacture Date: 2026-12-12\nBest Before Date: 2027-12-11", 300, 88.0),
    )
    extracted, status, raw_preview = docx_parser.parse_docx_document("doc_report", docx_path)

    assert status == "OK"
    assert extracted["manufacture_date"] == "2026-12-12"
    assert extracted["best_before_date"] == "2027-12-11"
    assert "OCR ảnh nhúng 1" in extracted["parse_warnings"][0]
    assert "Manufacture Date" in raw_preview


def test_filename_classifier_suggests_known_types_and_leaves_unknown_names_unclassified() -> None:
    assert guess_doc_type("EX2612-98 PHYTO SAM.pdf") == "phyto"
    assert guess_doc_type("Contract EX2612-98.xls") == "excel_inv_pl"
    assert guess_doc_type("IPO26102600008-Dan On Foods.pdf") == "po_customer"
    assert guess_doc_type("PO12345.pdf") == "po_customer"
    assert guess_doc_type("PHYTO123.pdf") == "phyto"
    assert guess_doc_type("VNDANON_SGN5649983.pdf") == "bol"
    assert guess_doc_type("unrecognized-document.pdf") is None


def test_standalone_app_data_defaults_to_electron_user_data_location(tmp_path, monkeypatch) -> None:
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
            json={"filenames": ["Report50001v10.docx", "unknown.pdf"]},
        )
        assert classification.status_code == 200
        assert classification.json()[0]["doc_type"] == "doc_report"
        assert classification.json()[1]["doc_type"] is None

        uploaded = client.post(
            f"/api/sessions/{session_id}/upload-batch",
            files=[
                ("doc_types", (None, "doc_report")),
                ("doc_types", (None, "co_lot_list")),
                ("files", ("Report50001v10.docx", docx_buffer.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
                ("files", ("Shelf life.xlsx", workbook_buffer.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
            ],
        )
        assert uploaded.status_code == 200, uploaded.text
        documents = {doc["filename"]: doc for doc in uploaded.json()["documents"]}
        assert documents["Report50001v10.docx"]["doc_type"] == "doc_report"
        assert documents["Report50001v10.docx"]["extracted"]["manufacture_date"] == "2026-05-01"
        assert documents["Shelf life.xlsx"]["doc_type"] == "co_lot_list"
        assert documents["Shelf life.xlsx"]["extracted"]["lot_numbers"] == ["LOT-123"]


def test_original_preview_and_workbook_routes_are_session_scoped() -> None:
    with TestClient(app) as client:
        loaded = client.post("/api/sessions/load-sample")
        assert loaded.status_code == 200
        data = loaded.json()
        sid = data["session"]["id"]
        pdf = next(doc for doc in data["documents"] if doc["filename"].endswith(".pdf"))
        spreadsheet = next(doc for doc in data["documents"] if doc["filename"] == "BBD.xlsx")
        legacy_spreadsheet = next(doc for doc in data["documents"] if doc["filename"].endswith(".xls"))

        preview = client.get(f"/api/sessions/{sid}/documents/{pdf['id']}/preview")
        assert preview.status_code == 200
        assert preview.headers["content-type"] == "application/pdf"
        assert "file_path" not in pdf
        assert client.get(f"/api/sessions/not-this-session/documents/{pdf['id']}/preview").status_code == 404

        modern = client.get(f"/api/sessions/{sid}/documents/{spreadsheet['id']}/sheets")
        assert modern.status_code == 200
        assert modern.json()["sheets"]
        assert modern.json()["sheets"][0]["rows"]

        legacy = client.get(f"/api/sessions/{sid}/documents/{legacy_spreadsheet['id']}/sheets")
        assert legacy.status_code == 200
        assert legacy.json()["sheets"]
        assert legacy.json()["sheets"][0]["rows"]
        assert client.get(
            f"/api/sessions/not-this-session/documents/{spreadsheet['id']}/sheets"
        ).status_code == 404

        unsupported_preview = client.get(f"/api/sessions/{sid}/documents/{spreadsheet['id']}/preview")
        assert unsupported_preview.status_code == 415


def test_full_phase_0_to_8_on_sample_docs() -> None:
    with TestClient(app) as client:
        res = client.post("/api/sessions/load-sample")
        assert res.status_code == 200, res.text
        data = res.json()
        sid = data["session"]["id"]
        assert len(data["documents"]) == 9

        docs = {doc["filename"]: doc for doc in data["documents"]}
        excel = next(doc for name, doc in docs.items() if name.endswith(".xls"))
        assert excel["extracted"]["total_amount"] == 253562.40000000002
        assert docs["CO EX2612-98 MP3 RCEP.pdf"]["extracted"]["gross_weight_kg"] == 24732.96
        phyto = docs["EX2612-98 PHYTO SAM.pdf"]["extracted"]
        assert phyto["net_weight_kg"] == 21621.6
        assert phyto["gross_weight_kg"] == 24732.96
        assert docs["CO EX2612-98 MP3 RCEP.pdf"]["extracted"]["lot_numbers"] == []
        bol = docs["VNDANONFO0_CNSAMSCLUB_SGN5649983_C.pdf"]["extracted"]
        assert bol["quantity_cases"] == 3276
        assert bol["gross_weight_kg"] == 24732.96
        po = docs["IPO26102600008-Dan On Foods Corporation - My Phuoc 3 Branch.pdf"]["extracted"]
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
        assert report["parse_status"] == "OK"
        assert report["extracted"]["manufacture_date"] == "2026-12-12"
        assert report["extracted"]["best_before_date"] == "2027-12-11"

        # Sequential enforcement: cannot run phase 1 before confirming phase 0
        bad = client.post(f"/api/sessions/{sid}/phases/1/run")
        assert bad.status_code == 400

        for p in range(9):
            r_run = client.post(f"/api/sessions/{sid}/phases/{p}/run")
            assert r_run.status_code == 200, f"Phase {p} run failed: {r_run.text}"
            phase_obj = next(x for x in r_run.json()["phases"] if x["phase_num"] == p)
            assert len(phase_obj["checks"]) >= 2
            for chk in phase_obj["checks"]:
                assert {"id", "status", "giá_trị_A", "giá_trị_B", "độ_giống", "bằng_chứng", "hành_động"} <= chk.keys()
                assert "source_file_1" in chk
                assert "source_file_2" in chk
            if p == 0:
                assert phase_obj["checks"][0]["status"] == "PASS"
                assert "Thiếu: contract_word" not in phase_obj["checks"][0]["giá_trị_B"]
                assert phase_obj["checks"][2]["status"] == "THIẾU"
            if p == 2:
                amount_check = next(chk for chk in phase_obj["checks"] if chk["id"] == "2.4")
                assert "253562.4" in amount_check["giá_trị_A"]
            if p == 4:
                checks = {chk["id"]: chk for chk in phase_obj["checks"]}
                assert checks["4.1"]["status"] == "THIẾU"
                assert checks["4.3"]["status"] == "PASS"
            if p == 6:
                checks = {chk["id"]: chk for chk in phase_obj["checks"]}
                assert checks["6.3"]["status"] == "PASS"
                assert "2026-12-12" in checks["6.3"]["giá_trị_A"]
                assert "2027-12-11" in checks["6.3"]["giá_trị_A"]
                assert checks["6.4"]["status"] == "PASS"
                assert "63460903" in checks["6.4"]["giá_trị_A"]
                assert checks["6.4"]["source_file_1"] == "BBD.xlsx"
                assert checks["6.4"]["source_file_2"] == "Shelf life.xlsx"
            if p == 8:
                checks = {chk["id"]: chk for chk in phase_obj["checks"]}
                assert checks["8.1"]["status"] == "THIẾU"
                assert checks["8.2"]["status"] == "THIẾU"
                assert checks["8.3"]["status"] == "THIẾU"

            r_conf = client.post(f"/api/sessions/{sid}/phases/{p}/confirm")
            assert r_conf.status_code == 200

        rep = client.get(f"/api/sessions/{sid}/report")
        assert rep.status_code == 200
        rep_json = rep.json()
        assert rep_json["total_checks"] > 20
        assert "rpa_suggestions" in rep_json

        xlsx = client.get(f"/api/sessions/{sid}/export-excel")
        assert xlsx.status_code == 200
        assert len(xlsx.content) > 1000
        exported = openpyxl.load_workbook(BytesIO(xlsx.content), read_only=True)
        headers = [cell.value for cell in exported.active[5]]
        assert "File chứng từ gốc" in headers
        assert "File đối chiếu" in headers
        assert "Giá trị A" not in headers
