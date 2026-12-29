import os
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["TRAVEL_DEMO"] = "1"
import documents


def test_offline_pdf_contains_snapshot_version_and_freshness_notice():
    order = dict(
        code="DEMO123",
        title="Fixture",
        start="2027-01-10",
        nights=2,
        route="A — B",
        people=1,
        total=100,
        name="Test",
        seller="Demo",
        support="Local",
        supplier="",
        reference="",
        program="Walk",
        includes="Transfer",
        version=7,
        state="confirmed",
    )
    with patch.object(documents, "Paragraph", wraps=documents.Paragraph) as paragraph:
        pdf = documents.pdf(order, "voucher")
    texts = " ".join(call.args[0] for call in paragraph.call_args_list)
    assert pdf.startswith(b"%PDF")
    assert "Версия заявки: 7" in texts
    assert "UTC" in texts and "Сохранённый файл не обновляется" in texts
