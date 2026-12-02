import fitz

from conftest import TEST_PASSWORD
from app.config import settings


def _make_sample_pdf_bytes(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    return doc.tobytes()


def _login(client):
    res = client.post(
        "/api/auth/login",
        json={"email": "ankitraj727706@gmail.com", "password": TEST_PASSWORD},
    )
    assert res.status_code == 200


def test_resume_upload_rejects_non_pdf_and_oversized_files(client, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path))
    monkeypatch.setattr(settings, "max_resume_size_mb", 1)
    _login(client)

    bad_magic = client.post(
        "/api/resumes/upload",
        files={"file": ("fake.pdf", b"NOT_A_PDF_HEADER", "application/pdf")},
        data={"version_name": "Bad File", "category": "backend"},
    )
    assert bad_magic.status_code == 400

    oversized = client.post(
        "/api/resumes/upload",
        files={"file": ("big.pdf", b"%PDF-1.4\n" + b"0" * (1024 * 1024 + 50), "application/pdf")},
        data={"version_name": "Too Big", "category": "backend"},
    )
    assert oversized.status_code == 413


def test_resume_upload_parses_skills_stores_uuid_and_switches_default(client, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path))
    _login(client)

    pdf1 = _make_sample_pdf_bytes("Ankit Raj\nSkills: Java, Spring Boot, PostgreSQL, REST APIs, Git")
    pdf2 = _make_sample_pdf_bytes("Ankit Raj\nSkills: Python, FastAPI, React.js, TypeScript")

    r1 = client.post(
        "/api/resumes/upload",
        files={"file": ("../../etc/Ankit_Java.pdf", pdf1, "application/pdf")},
        data={"version_name": "Java Backend v1", "category": "backend", "is_default": "false"},
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["is_default"] is True
    assert d1["stored_filename"] != "Ankit_Java.pdf"
    assert d1["stored_filename"].endswith(".pdf")
    assert "Java" in d1["extracted_skills"]
    assert "Spring Boot" in d1["extracted_skills"]

    r2 = client.post(
        "/api/resumes/upload",
        files={"file": ("Ankit_AI_Python.pdf", pdf2, "application/pdf")},
        data={"version_name": "Python AI v2", "category": "ai", "is_default": "true"},
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["is_default"] is True
    assert "FastAPI" in d2["extracted_skills"]

    # First resume must no longer be default
    listed = client.get("/api/resumes").json()["items"]
    assert len(listed) == 2
    by_id = {item["id"]: item for item in listed}
    assert by_id[d1["id"]]["is_default"] is False
    assert by_id[d2["id"]]["is_default"] is True

    # Download endpoint returns valid PDF bytes
    dl = client.get(f"/api/resumes/{d2['id']}/download")
    assert dl.status_code == 200
    assert dl.content.startswith(b"%PDF-")

    # Even if local disk file is wiped (e.g. serverless cold start), DB fallback serves PDF
    stored_file = tmp_path / "resumes" / d2["stored_filename"]
    assert stored_file.exists()
    stored_file.unlink()
    dl_fallback = client.get(f"/api/resumes/{d2['id']}/download")
    assert dl_fallback.status_code == 200
    assert dl_fallback.content.startswith(b"%PDF-")

    # Profile primary_source_of_truth switched to resume
    prof = client.get("/api/profile").json()
    assert prof["primary_source_of_truth"] == "resume"
