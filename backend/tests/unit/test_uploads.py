"""Upload validation used by evidence, ingestion and policy endpoints (extension allow-list,
size, magic bytes, binary-in-text)."""
from __future__ import annotations

import pytest

from app.services.policies import UploadError, validate_upload

EVIDENCE = {".pdf", ".docx", ".xlsx", ".png", ".jpg", ".txt", ".csv"}


@pytest.mark.parametrize("name,data", [
    ("a.pdf", b"%PDF-1.7\n..."),
    ("a.docx", b"PK\x03\x04rest"),
    ("a.xlsx", b"PK\x03\x04rest"),
    ("a.png", b"\x89PNG\r\n\x1a\nrest"),
    ("a.jpg", b"\xff\xd8\xffrest"),
    ("a.txt", b"plain text"),
    ("a.csv", b"col1,col2\n1,2\n"),
])
def test_accepts_matching_content(name, data):
    validate_upload(name, data, EVIDENCE)


@pytest.mark.parametrize("name,data,msg", [
    ("a.exe", b"MZ", "not allowed"),
    ("a.pdf", b"", "empty"),
    ("a.pdf", b"MZ\x90\x00 renamed executable", "does not match"),
    ("a.png", b"%PDF-1.7", "does not match"),
    ("a.xlsx", b"not a zip", "does not match"),
    ("a.txt", b"abc\x00\x01def", "binary"),
])
def test_rejects(name, data, msg):
    with pytest.raises(UploadError, match=msg):
        validate_upload(name, data, EVIDENCE)


def test_size_limit(monkeypatch):
    from app.services import policies
    monkeypatch.setattr(policies.settings, "max_upload_mb", 1)
    with pytest.raises(UploadError, match="limit"):
        validate_upload("a.txt", b"x" * (1024 * 1024 + 1), EVIDENCE)
