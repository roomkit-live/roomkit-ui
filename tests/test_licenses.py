"""Every model and library the app offers or carries is shown with its terms."""

import json
from pathlib import Path

import shiboken6

from roomkit_ui import third_party
from roomkit_ui.model_licenses import MODEL_LICENSES
from roomkit_ui.widgets.settings import about_page, models_widgets
from roomkit_ui.widgets.settings.licenses_dialog import LicensesDialog
from roomkit_ui.widgets.settings.model_library import model_groups
from roomkit_ui.widgets.settings.models_widgets import _ModelRow

ROOT = Path(__file__).resolve().parent.parent


def test_every_model_of_the_library_has_its_terms():
    assert {m.id for g in model_groups() for m in g.models} == set(MODEL_LICENSES)


def test_a_model_shows_its_terms_before_its_download(qapp, monkeypatch):
    vad = next(m for g in model_groups() for m in g.models if m.id == "ten-vad")
    row = _ModelRow(vad)
    opened = []
    monkeypatch.setattr(
        models_widgets.QDesktopServices, "openUrl", lambda url: opened.append(url.toString())
    )
    assert "Apache-2.0 with conditions" in row.terms.link.text()
    assert row.terms.condition.text() == MODEL_LICENSES[vad.id].condition
    row.terms.link.click()
    assert opened == [MODEL_LICENSES[vad.id].url]
    shiboken6.delete(row)


def test_every_installed_package_has_a_notice():
    notices = {n.name: n for n in third_party.collect()}
    assert all(n.license and n.text for n in notices.values())
    assert "GNU LESSER GENERAL PUBLIC LICENSE" in notices["PySide6_Essentials"].text
    assert "GNU GENERAL PUBLIC LICENSE" in notices["eSpeak NG (in sherpa-onnx)"].text
    assert "roomkit-ui" not in notices


def test_a_built_app_reads_the_notices_written_for_it(tmp_path, monkeypatch):
    path = tmp_path / "third_party.json"
    count = third_party.write(path)
    assert len(json.loads(path.read_text(encoding="utf-8"))) == count
    expected = third_party.collect()
    monkeypatch.setattr(third_party, "BUNDLED", path)
    monkeypatch.setattr(third_party, "collect", list)
    assert third_party.notices() == expected


def test_the_builds_collect_the_notices_before_they_package():
    for path in ("scripts/build_app.sh", ".github/workflows/build.yml"):
        text = (ROOT / path).read_text()
        assert text.index("scripts/write_notices.py") < text.index("uv run pyinstaller")


def test_about_opens_the_models_and_third_party_licenses(qapp, monkeypatch):
    page = about_page._AboutPage()
    assert page.model_licenses.content.isHidden()
    page.model_licenses.button.click()
    assert not page.model_licenses.content.isHidden()
    opened = []
    monkeypatch.setattr(LicensesDialog, "exec", lambda dialog: opened.append(dialog))
    page.third_party.click()
    dialog = opened[0]
    dialog.names.setCurrentRow(1)
    notice = third_party.notices()[1]
    assert dialog.text.toPlainText().startswith(notice.license)
    shiboken6.delete(page)
