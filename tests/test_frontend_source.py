from pathlib import Path


def test_app_heading_has_no_mojibake() -> None:
    source = Path("app.py").read_text(encoding="utf-8")
    assert "🎓 EduPilot AI — Your Personal Tutor" in source
    assert "ð" not in source
    assert "â€" not in source
    assert "Ã" not in source
