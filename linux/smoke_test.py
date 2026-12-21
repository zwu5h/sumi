"""Exercise the Linux app with a temporary library and a bounded source runtime."""
import os
import tempfile
from pathlib import Path

from PySide6.QtCore import QMarginsF
from PySide6.QtGui import QPageLayout, QPageSize, QPainter, QPdfWriter
from PySide6.QtWidgets import QApplication

import backend
from appearance import Shelf
from sumi import Window


def create_pdf(path):
    writer = QPdfWriter(str(path))
    writer.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A5),
                                    QPageLayout.Orientation.Portrait, QMarginsF()))
    painter = QPainter(writer)
    painter.drawText(100, 100, "Page One")
    writer.newPage()
    painter.drawText(100, 100, "Page Two")
    painter.end()


def test_pdf(app):
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        path = root / "Two pages.pdf"
        create_pdf(path)
        store = backend.Store(root / "data")
        ident = store.import_pdf(path)
        path.unlink()
        item = store.data["library"][ident]
        window = Window(store)
        window.resize(760, 590)
        window.show()
        app.processEvents()
        assert window.nav["Library"].isChecked()
        assert all(not control.icon().isNull() for control in window.nav.values())
        window.nav["Downloads"].click()
        assert window.nav["Downloads"].isChecked()
        shelf = window.content.findChild(Shelf)
        assert shelf is not None and shelf.count() == 1
        window.open_saved(ident)
        assert not window.sidebar.isVisible()
        reader = window.pdf_reader
        app.processEvents()
        assert reader.document.pageCount() == 2
        reader.step(1)
        app.processEvents()
        assert backend.Store(store.directory).data["library"][ident]["page"] == 1
        window.open_saved(ident)
        assert window.pdf_reader.nav.currentPage() == 1
        window.library()
        store.remove(ident)
        assert not (store.directory / item["pdf"]).exists()
        window.close()


def test_source():
    fixture = {
        "manifest": {"hosts": ["example.com"]},
        "code": """
        const source = {
          async search({query, page}) {
            if (typeof process !== 'undefined' || typeof fetch !== 'undefined') throw Error('Host API leak');
            const title = new DOMParser().parseFromString('<p>Fixture</p>', 'text/html').querySelector('p').textContent;
            const url = new URL('https://example.com/catalog');
            url.searchParams.set('q', query);
            return {titles: [{id: 'title', title, author: '', synopsis: url.search, genre: ''}],
                    nextPage: page === '1' ? '2' : null};
          },
          async chapters() { return [{id: 'chapter', title: 'Chapter 1', credit: ''}]; },
          async pages() { return ['https://example.com/page.png']; },
          async filters(_, api) { return api.request('https://other.invalid/catalog'); }
        };
        """,
    }
    assert backend.call(fixture, "validate")
    result = backend.call(fixture, "search", query="Sumi /", page="1")
    assert result["titles"][0]["title"] == "Fixture"
    assert result["titles"][0]["synopsis"] == "?q=Sumi+%2F"
    assert result["nextPage"] == "2"
    assert backend.call(fixture, "search", query="Sumi /", page="2")["nextPage"] is None
    assert backend.call(fixture, "chapters", mangaID="title")[0]["id"] == "chapter"
    assert backend.call(fixture, "pages", mangaID="title", chapterID="chapter") == ["https://example.com/page.png"]
    try:
        backend.call(fixture, "filters")
    except ValueError as error:
        assert "HTTPS host" in str(error)
    else:
        raise AssertionError("Extension request to an invalid host succeeded.")


if __name__ == "__main__":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication([])
    test_pdf(app)
    test_source()
    print("Sumi Linux smoke checks passed.")
