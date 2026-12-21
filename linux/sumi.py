#!/usr/bin/env python3
"""Sumi's Linux desktop reader."""
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QLockFile, QRunnable, QSize, Qt, QThreadPool, QTimer, QObject, Signal
from PySide6.QtGui import QGuiApplication, QIcon, QImageReader, QKeySequence, QPixmap, QShortcut
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QMessageBox, QPushButton, QScrollArea, QWidget, QVBoxLayout,
)

import backend


def label(text=""):
    widget = QLabel(textFormat=Qt.TextFormat.PlainText, wordWrap=True)
    widget.setText(text)
    return widget


def button(text, callback):
    widget = QPushButton(text)
    widget.clicked.connect(callback)
    return widget


def add_row(widget, text, data):
    item = QListWidgetItem(text)
    item.setData(Qt.ItemDataRole.UserRole, data)
    widget.addItem(item)


class Job(QRunnable):
    class Signals(QObject):
        finished = Signal(object, object)

    def __init__(self, action):
        super().__init__()
        self.action = action
        self.signals = self.Signals()

    def run(self):
        try:
            self.signals.finished.emit(self.action(), None)
        except Exception as error:
            self.signals.finished.emit(None, str(error))


class Window(QMainWindow):
    def __init__(self, store):
        super().__init__()
        self.store = store
        self.screen = 0
        self.pdf_reader = None
        self.jobs = set()
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(4)
        self.setWindowTitle("Sumi")
        self.resize(1060, 800)
        container = QWidget()
        outer = QVBoxLayout(container)
        nav = QHBoxLayout()
        nav.addWidget(button("Library", self.library))
        nav.addWidget(button("Discover", self.discover))
        nav.addWidget(button("Sources", self.sources))
        nav.addStretch()
        theme = QComboBox()
        theme.addItems(["System", "Light", "Dark"])
        theme.setAccessibleName("Color theme")
        theme.setCurrentText(self.store.data["theme"])
        theme.currentTextChanged.connect(self.theme)
        nav.addWidget(theme)
        outer.addLayout(nav)
        self.content = QWidget()
        outer.addWidget(self.content, 1)
        self.setCentralWidget(container)
        self.theme(theme.currentText())
        self.library()

    def theme(self, value):
        schemes = {"System": Qt.ColorScheme.Unknown, "Light": Qt.ColorScheme.Light, "Dark": Qt.ColorScheme.Dark}
        QGuiApplication.styleHints().setColorScheme(schemes[value])
        if self.store.data["theme"] != value:
            self.store.data["theme"] = value
            self.store.save()

    def close_pdf(self):
        if self.pdf_reader:
            self.pdf_reader.close()
            self.pdf_reader = None

    def closeEvent(self, event):
        self.close_pdf()
        self.screen += 1
        self.pool.clear()
        super().closeEvent(event)

    def view(self, title, back=None):
        self.close_pdf()
        self.screen += 1
        self.statusBar().clearMessage()
        replacement = QWidget()
        self.centralWidget().layout().replaceWidget(self.content, replacement)
        self.content.hide()
        self.content.deleteLater()
        self.content = replacement
        panel = QVBoxLayout(replacement)
        if back:
            control = button("Back", back)
            panel.addWidget(control, alignment=Qt.AlignmentFlag.AlignLeft)
        heading = label(title)
        heading.setStyleSheet("font-size: 24px; font-weight: 600;")
        panel.addWidget(heading)
        return panel

    def async_run(self, action, callback, status=None, failed=None, current=None):
        screen = self.screen
        job = Job(action)
        self.jobs.add(job)
        if status:
            self.statusBar().showMessage(status)

        def finish(result, error):
            self.jobs.discard(job)
            if screen != self.screen or (current and not current()):
                return
            self.statusBar().clearMessage()
            if error:
                if failed:
                    failed()
                self.error(error)
                return
            try:
                callback(result)
            except (OSError, ValueError, TypeError, KeyError) as failure:
                self.error(str(failure))

        job.signals.finished.connect(finish)
        self.pool.start(job)

    def error(self, message):
        box = QMessageBox(QMessageBox.Icon.Warning, "Sumi", str(message), parent=self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.exec()

    def library(self):
        view = self.view("Library")
        controls = QHBoxLayout()
        controls.addWidget(button("Import PDF…", self.import_pdf))
        search = QLineEdit(placeholderText="Find in library")
        search.setAccessibleName("Find in library")
        controls.addWidget(search, 1)
        order = QComboBox()
        order.setAccessibleName("Library sort order")
        order.addItems(["Title A–Z", "Title Z–A", "Recently added"])
        controls.addWidget(order)
        listing = QListWidget()
        remove = button("Remove selected", lambda: self.remove_title(listing.currentItem()))
        controls.addWidget(remove)
        view.addLayout(controls)
        view.addWidget(listing, 1)
        entries = self.store.data["library"]

        def update():
            listing.clear()
            ordered = list(entries.items())
            if order.currentIndex() == 2:
                ordered.reverse()
            else:
                ordered.sort(key=lambda pair: pair[1]["title"].casefold(), reverse=order.currentIndex() == 1)
            for ident, item in ordered:
                if search.text().casefold() in item["title"].casefold():
                    kind = "PDF" if "pdf" in item else item.get("author") or "Online"
                    add_row(listing, f'{item["title"]}  ·  {kind}', ident)

        search.textChanged.connect(update)
        order.currentIndexChanged.connect(update)
        listing.itemActivated.connect(lambda item: self.open_saved(item.data(Qt.ItemDataRole.UserRole)))
        view.addWidget(button("Open selected", lambda: listing.currentItem() and
                              self.open_saved(listing.currentItem().data(Qt.ItemDataRole.UserRole))))
        if not entries:
            view.addWidget(label("Import a PDF or save a title from Discover."))
        update()

    def import_pdf(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import PDF", filter="PDF files (*.pdf *.PDF)")
        if not path:
            return
        pdf = QPdfDocument(self)
        result = pdf.load(path)
        valid = result == QPdfDocument.Error.None_ and pdf.pageCount() > 0
        pdf.close()
        pdf.deleteLater()
        if not valid:
            self.error("Sumi could not open this PDF. Check that the file is readable and unlocked.")
            return
        try:
            self.open_saved(self.store.import_pdf(path))
        except OSError as error:
            self.error(error)

    def remove_title(self, selection):
        if selection and QMessageBox.question(self, "Remove title", "Remove this title and its saved position?") == QMessageBox.StandardButton.Yes:
            try:
                self.store.remove(selection.data(Qt.ItemDataRole.UserRole))
                self.library()
            except OSError as error:
                self.error(error)

    def open_saved(self, ident):
        item = self.store.data["library"][ident]
        if "pdf" in item:
            self.pdf_reader = PDFReader(self.view(item["title"], self.library), self.store, item)
            if not self.pdf_reader.open():
                self.error("Cannot open the imported PDF.")
                self.library()
        else:
            source = self.store.data["sources"].get(item["sourceID"])
            if not source:
                self.error("Reinstall the source to read this title.")
                return
            self.title_page(source, item, self.library)

    def sources(self):
        view = self.view("Sources & repositories")
        view.addWidget(button("Add repository…", self.add_repository))
        repos = self.store.data["repositories"]
        installed = self.store.data["sources"]
        listing = QListWidget()
        listing.setAccessibleName("Repositories")
        for url, index in repos.items():
            add_row(listing, f'{index["name"]}  ·  {url}', url)
        listing.itemActivated.connect(lambda item: self.extension_list(item.data(Qt.ItemDataRole.UserRole)))
        view.addWidget(listing, 1)
        view.addWidget(button("Open selected repository", lambda: listing.currentItem() and
                              self.extension_list(listing.currentItem().data(Qt.ItemDataRole.UserRole))))
        view.addWidget(label("Installed extensions"))
        active = QListWidget()
        active.setAccessibleName("Installed extensions")
        for ident, entry in installed.items():
            manifest = entry["manifest"]
            add_row(active, f'{manifest["name"]}  ·  {manifest["version"]}', ident)
        view.addWidget(active, 1)

        def uninstall():
            if active.currentItem() and QMessageBox.question(
                self, "Remove extension", "Remove this extension? Saved titles and positions are kept."
            ) == QMessageBox.StandardButton.Yes:
                del installed[active.currentItem().data(Qt.ItemDataRole.UserRole)]
                self.store.save()
                self.sources()

        view.addWidget(button("Uninstall selected", uninstall))

    def add_repository(self):
        url, accepted = QInputDialog.getText(self, "Add repository", "HTTPS URL of repository.json")
        if accepted and url.strip():
            self.refresh_repository(url.strip())

    def refresh_repository(self, url):
        def loaded(index):
            self.store.data["repositories"][url] = index
            self.store.save()
            self.extension_list(url)

        self.async_run(lambda: backend.repository(url), loaded, "Downloading repository…")

    def extension_list(self, url):
        index = self.store.data["repositories"][url]
        view = self.view(index["name"], self.sources)
        view.addWidget(label(url))
        controls = QHBoxLayout()
        controls.addWidget(button("Refresh index", lambda: self.refresh_repository(url)))

        def remove():
            if QMessageBox.question(self, "Remove repository", "Remove this repository and its installed extensions?") != QMessageBox.StandardButton.Yes:
                return
            del self.store.data["repositories"][url]
            installed = self.store.data["sources"]
            for ident in [key for key, entry in installed.items() if entry["repository"] == url]:
                del installed[ident]
            self.store.save()
            self.sources()

        controls.addWidget(button("Remove repository", remove))
        controls.addStretch()
        view.addLayout(controls)
        listing = QListWidget()
        installed = self.store.data["sources"]
        for manifest in index["extensions"]:
            current = installed.get(manifest["id"])
            status = f'  ·  Installed {current["manifest"]["version"]}' if current else ""
            add_row(listing, f'{manifest["name"]}  ·  {manifest["version"]}{status}', manifest)
        listing.itemActivated.connect(lambda item: self.install_source(url, item.data(Qt.ItemDataRole.UserRole)))
        view.addWidget(listing)
        view.addWidget(button("Review selected extension", lambda: listing.currentItem() and
                              self.install_source(url, listing.currentItem().data(Qt.ItemDataRole.UserRole))))

    def install_source(self, url, manifest):
        existing = self.store.data["sources"].get(manifest["id"])
        if existing and existing["repository"] != url:
            self.error("A different repository already provides the installed extension with this ID.")
            return
        hosts = "\n".join(manifest["hosts"])
        details = f'{manifest["name"]} {manifest["version"]}\nAuthor: {manifest["author"]}\n\nRepository: {url}\n\nAllowed hosts:\n{hosts}'
        if manifest.get("imageReferer"):
            details += f'\n\nImage referer: {manifest["imageReferer"]}'
        prompt = QMessageBox(QMessageBox.Icon.Question, "Trust and install extension?", details,
                             QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, self)
        prompt.setTextFormat(Qt.TextFormat.PlainText)
        prompt.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if prompt.exec() != QMessageBox.StandardButton.Yes:
            return

        def installed(entry):
            current = self.store.data["sources"].get(manifest["id"])
            if current and current["repository"] != url:
                raise ValueError("A different repository already provides this source.")
            self.store.data["sources"][manifest["id"]] = entry
            self.store.save()
            self.extension_list(url)

        self.async_run(lambda: backend.install(url, manifest), installed, "Checking extension…")

    def discover(self):
        view = self.view("Discover")
        sources = self.store.data["sources"]
        if not sources:
            view.addWidget(label("Install an extension from Sources to browse its catalog."))
        for source in sources.values():
            view.addWidget(button(source["manifest"]["name"], lambda _, entry=source: self.catalog(entry)))
        view.addStretch()

    def catalog(self, source, initial_query="", selection=None):
        view = self.view(source["manifest"]["name"], self.discover)
        query = QLineEdit(initial_query, placeholderText="Search titles")
        query.setAccessibleName("Search titles")
        controls = QHBoxLayout()
        controls.addWidget(query, 1)
        listing = QListWidget()
        cursor = None
        current_query = initial_query
        options = selection or {}
        request_id = 0

        def load(more=False):
            nonlocal request_id, current_query
            request_id += 1
            request = request_id
            if not more:
                current_query = query.text().strip()
            page = cursor if more else "1"
            next_button.setEnabled(False)
            params = {"query": current_query, "page": page, "tags": "[]", "excludedTags": "[]",
                      "status": "", "sort": "", "tagMode": "AND", "filters": "{}", **options}

            def finished(result):
                nonlocal cursor
                if request != request_id:
                    return
                if not more:
                    listing.clear()
                existing = {listing.item(i).data(Qt.ItemDataRole.UserRole)["id"] for i in range(listing.count())}
                for entry in result["titles"]:
                    if entry["id"] not in existing:
                        add_row(listing, entry["title"], entry)
                cursor = result.get("nextPage")
                next_button.setEnabled(bool(cursor))
                self.statusBar().showMessage(f"{listing.count()} titles")

            self.async_run(lambda: backend.call(source, "search", **params), finished, "Searching…",
                           lambda: next_button.setEnabled(bool(cursor) and more),
                           current=lambda: request == request_id)

        def filter_dialog():
            def show(filters):
                selected = choose_filters(self, filters, options)
                if selected is not None:
                    self.catalog(source, query.text().strip(), selected)

            self.async_run(lambda: backend.call(source, "filters"), show, "Loading filters…")

        controls.addWidget(button("Search", lambda: load()))
        controls.addWidget(button("Filters…", filter_dialog))
        query.returnPressed.connect(load)
        listing.itemActivated.connect(lambda item: self.title_page(
            source, item.data(Qt.ItemDataRole.UserRole),
            lambda: self.catalog(source, current_query, options)))
        view.addLayout(controls)
        view.addWidget(listing, 1)
        next_button = button("Load more", lambda: load(True))
        view.addWidget(next_button)
        load()

    def title_page(self, source, item, back):
        view = self.view(item["title"], back)
        ident = item["id"]
        source_id = source["manifest"]["id"]
        key = hashlib.sha256(json.dumps([source_id, ident]).encode()).hexdigest()
        library = self.store.data["library"]
        synopsis = item.get("synopsis")
        if item.get("author"):
            view.addWidget(label(item["author"]))
        if synopsis:
            summary = QScrollArea(widgetResizable=True)
            summary.setMaximumHeight(120)
            summary.setWidget(label(synopsis))
            view.addWidget(summary)
        listing = QListWidget()
        resume = button("Resume", lambda: open_chapter(resume_index))
        resume.setEnabled(False)
        save_button = button("Saved in library" if key in library else "Save to library", lambda: save())
        save_button.setEnabled(key not in library)
        row = QHBoxLayout()
        row.addWidget(save_button)
        row.addWidget(resume)
        row.addStretch()
        view.addLayout(row)
        view.addWidget(listing, 1)
        resume_index = None
        chapters = []

        def save():
            library.setdefault(key, {**item, "sourceID": source_id, "positions": {}})
            self.store.save()
            save_button.setText("Saved in library")
            save_button.setEnabled(False)

        def open_chapter(index):
            if not chapters:
                return
            reader = OnlineReader(self, source, ident, chapters, index, library.get(key),
                                  lambda: self.title_page(source, item, back))
            reader.open()

        def display(entries):
            nonlocal chapters, resume_index
            chapters = entries
            if not entries:
                view.addWidget(label("This source returned no chapters."))
                return
            last = library.get(key, {}).get("chapter")
            for index in range(len(chapters) - 1, -1, -1):
                chapter = chapters[index]
                credit = f'  ·  {chapter["credit"]}' if chapter["credit"] else ""
                add_row(listing, chapter["title"] + credit, index)
                if chapter["id"] == last:
                    resume_index = index
            resume.setEnabled(resume_index is not None)
            listing.itemActivated.connect(lambda row: open_chapter(row.data(Qt.ItemDataRole.UserRole)))

        self.async_run(lambda: backend.call(source, "chapters", mangaID=ident), display, "Loading chapters…")


def choose_filters(window, filters, selection):
    dialog = QDialog(window)
    dialog.setWindowTitle("Catalog filters")
    dialog.resize(500, 530)
    layout = QVBoxLayout(dialog)
    scroll = QScrollArea(widgetResizable=True)
    layout.addWidget(scroll, 1)
    panel = QWidget()
    scroll.setWidget(panel)
    form = QFormLayout(panel)
    fields = {}

    def menu(key, title, values, current):
        if not values:
            return
        control = QComboBox()
        control.addItem("Source default", "")
        for option in values:
            control.addItem(option["name"], option["id"])
        control.setCurrentIndex(max(0, control.findData(current)))
        form.addRow(title, control)
        fields[key] = control.currentData

    def multiple(key, title, values, selected):
        if not values:
            return
        control = QListWidget()
        control.setMaximumHeight(150)
        control.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        for option in values:
            add_row(control, option["name"], option["id"])
            control.item(control.count() - 1).setSelected(option["id"] in selected)
        form.addRow(title, control)
        fields[key] = lambda: [item.data(Qt.ItemDataRole.UserRole) for item in control.selectedItems()]

    menu("status", "Status", filters.get("statuses", []), selection.get("status", ""))
    menu("sort", "Sort", filters.get("sortOrders", []), selection.get("sort", ""))
    tags = filters.get("tags", [])
    multiple("tags", "Tags", tags, json.loads(selection.get("tags", "[]")))
    if filters.get("supportsExcludedTags"):
        multiple("excludedTags", "Exclude tags", tags, json.loads(selection.get("excludedTags", "[]")))
    if tags:
        modes = filters.get("tagModes", ["AND", "OR"])
        menu("tagMode", "Match tags", [{"id": k, "name": {"AND": "All", "OR": "Any"}.get(k, k)}
                                      for k in modes], selection.get("tagMode", ""))
    group_values = json.loads(selection.get("filters", "{}"))
    group_keys = {}
    for group in filters.get("groups", []):
        key = "group:" + group["id"]
        current = group_values.get(group["id"], [])
        values = group.get("options", [])
        group_keys[key] = bool(values)
        if not values:
            edit = QLineEdit(current if isinstance(current, str) else "")
            form.addRow(group["name"], edit)
            fields[key] = edit.text
        elif group.get("multiple"):
            multiple(key, group["name"], values, current)
        else:
            menu(key, group["name"], values, current[0] if current else "")
    if not fields:
        form.addRow(label("This source provides no catalog filters."))
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    clear = buttons.addButton("Clear filters", QDialogButtonBox.ButtonRole.ResetRole)
    clear.clicked.connect(lambda: dialog.done(2))
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    result = dialog.exec()
    if result == 2:
        return {}
    if result != QDialog.DialogCode.Accepted:
        return None
    values = {key: get() for key, get in fields.items()}
    picks = {}
    for key, is_choice in group_keys.items():
        value = values.pop(key)
        if value:
            picks[key.removeprefix("group:")] = [value] if is_choice and isinstance(value, str) else value
    values["filters"] = json.dumps(picks)
    for key in ("tags", "excludedTags"):
        values[key] = json.dumps(values.get(key, []))
    values["tagMode"] = values.get("tagMode") or "AND"
    return values


def shortcuts(widget, previous, following):
    for key, action in [("Left", previous), ("Right", following), ("PgUp", previous), ("PgDown", following)]:
        shortcut = QShortcut(QKeySequence(key), widget)
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shortcut.activated.connect(action)


class PDFReader:
    def __init__(self, view, store, item):
        self.store = store
        self.item = item
        self.view = QPdfView()
        self.document = QPdfDocument(self.view)
        self.view.setDocument(self.document)
        self.view.setZoomMode(QPdfView.ZoomMode.FitInView)
        self.nav = self.view.pageNavigator()
        self.counter = label()
        controls = QHBoxLayout()
        controls.addWidget(button("Previous page", lambda: self.step(-1)))
        controls.addWidget(self.counter)
        controls.addWidget(button("Next page", lambda: self.step(1)))
        controls.addStretch()
        mode = QComboBox()
        mode.setAccessibleName("Page layout")
        mode.addItems(["Single page", "Continuous"])
        mode.currentIndexChanged.connect(lambda index: self.view.setPageMode(
            QPdfView.PageMode.MultiPage if index else QPdfView.PageMode.SinglePage))
        zoom = QComboBox()
        zoom.setAccessibleName("Zoom")
        zoom.addItems(["Fit page", "Fit width", "100%", "150%", "200%"])
        zoom.currentIndexChanged.connect(self.zoom)
        controls.addWidget(mode)
        controls.addWidget(zoom)
        view.addLayout(controls)
        view.addWidget(self.view, 1)
        shortcuts(self.view, lambda: self.step(-1), lambda: self.step(1))
        self.view.setFocus()

    def open(self):
        if self.document.load(str(self.store.directory / self.item["pdf"])) != QPdfDocument.Error.None_:
            return False
        page = min(self.item["page"], self.document.pageCount() - 1)
        self.nav.jump(page, self.nav.currentLocation(), self.view.zoomFactor())
        self.nav.currentPageChanged.connect(self.save)
        self.save(page)
        return True

    def close(self):
        self.view.setDocument(None)
        self.document.close()

    def save(self, page):
        if self.document.pageCount() == 0:
            return
        self.counter.setText(f"{page + 1} / {self.document.pageCount()}")
        if self.item["page"] != page:
            self.item["page"] = page
            self.store.save()

    def step(self, delta):
        page = self.nav.currentPage() + delta
        if 0 <= page < self.document.pageCount():
            self.nav.jump(page, self.nav.currentLocation(), self.view.zoomFactor())

    def zoom(self, index):
        if index < 2:
            self.view.setZoomMode((QPdfView.ZoomMode.FitInView, QPdfView.ZoomMode.FitToWidth)[index])
        else:
            self.view.setZoomMode(QPdfView.ZoomMode.Custom)
            self.view.setZoomFactor((1.0, 1.5, 2.0)[index - 2])


def decode_image(source, url):
    data = backend.image(source, url)
    buffer = QBuffer()
    buffer.setData(data)
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    image_size = reader.size()
    pixels = image_size.width() * image_size.height()
    if not image_size.isValid() or pixels <= 0:
        raise ValueError("The server did not return a readable page image.")
    if pixels > 32_000_000 or image_size.width() > 2800:
        scale = min((32_000_000 / pixels) ** .5, 2800 / image_size.width())
        reader.setScaledSize(QSize(max(1, int(image_size.width() * scale)),
                                  max(1, int(image_size.height() * scale))))
    image = reader.read()
    if image.isNull():
        raise ValueError(reader.errorString())
    return image


class OnlineReader:
    def __init__(self, window, source, manga, chapters, chapter_index, saved, back, rtl=False, zoom=0):
        self.window, self.source, self.manga = window, source, manga
        self.chapters, self.chapter_index, self.saved, self.back = chapters, chapter_index, saved, back
        self.chapter = chapters[chapter_index]
        self.pages = []
        self.page = 0
        self.image = None
        self.rtl = rtl
        self.initial_zoom = zoom

    def open(self):
        view = self.window.view(self.chapter["title"], self.back)
        row = QHBoxLayout()
        previous = button("Previous chapter", lambda: self.open_chapter(-1))
        previous.setEnabled(self.chapter_index > 0)
        following = button("Next chapter", lambda: self.open_chapter(1))
        following.setEnabled(self.chapter_index + 1 < len(self.chapters))
        row.addWidget(previous)
        row.addWidget(button("Previous page", lambda: self.go(self.page - 1)))
        self.counter = label()
        row.addWidget(self.counter)
        row.addWidget(button("Next page", lambda: self.go(self.page + 1)))
        row.addWidget(following)
        row.addWidget(button("Retry", lambda: self.go(self.page)))
        self.zoom = QComboBox()
        self.zoom.setAccessibleName("Page zoom")
        self.zoom.addItems(["Fit width", "Fit page", "100%", "150%", "200%"])
        self.zoom.setCurrentIndex(self.initial_zoom)
        self.zoom.currentIndexChanged.connect(self.display)
        row.addWidget(self.zoom)
        direction = QComboBox()
        direction.setAccessibleName("Reading direction")
        direction.addItems(["Left to right", "Right to left"])
        direction.setCurrentIndex(int(self.rtl))
        direction.currentIndexChanged.connect(lambda index: setattr(self, "rtl", bool(index)))
        row.addWidget(direction)
        view.addLayout(row)
        self.scroll = QScrollArea(widgetResizable=True)
        self.picture = QLabel(alignment=Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.picture.setTextFormat(Qt.TextFormat.PlainText)
        self.scroll.setWidget(self.picture)
        view.addWidget(self.scroll, 1)
        shortcuts(self.scroll, lambda: self.go(self.page + (1 if self.rtl else -1)),
                  lambda: self.go(self.page + (-1 if self.rtl else 1)))
        self.scroll.setFocus()
        self.resize_timer = QTimer(self.scroll, interval=200)
        self.resize_timer.timeout.connect(self.resize_if_needed)
        self.last_size = QSize()
        self.resize_timer.start()

        def opened(pages):
            self.pages = pages
            position = (self.saved or {}).get("positions", {}).get(self.chapter["id"], 0)
            self.go(min(position, len(pages) - 1))

        self.window.async_run(lambda: backend.call(self.source, "pages", mangaID=self.manga,
                                                   chapterID=self.chapter["id"]), opened, "Loading page list…")

    def resize_if_needed(self):
        size = self.scroll.viewport().size()
        if size != self.last_size:
            self.last_size = size
            self.display()

    def open_chapter(self, step):
        OnlineReader(self.window, self.source, self.manga, self.chapters, self.chapter_index + step,
                     self.saved, self.back, self.rtl, self.zoom.currentIndex()).open()

    def go(self, page):
        if not 0 <= page < len(self.pages):
            return
        self.page = page
        self.image = None
        self.picture.setText("Loading page…")
        self.picture.setMinimumSize(0, 0)
        self.counter.setText(f"{page + 1} / {len(self.pages)}")
        self.scroll.verticalScrollBar().setValue(0)

        def loaded(image):
            if page != self.page:
                return
            self.image = image
            self.display()
            if self.saved is not None:
                self.saved.setdefault("positions", {})[self.chapter["id"]] = page
                self.saved["chapter"] = self.chapter["id"]
                self.window.store.save()

        def failed():
            if page == self.page:
                self.picture.setText("Page unavailable. Use Retry to load it again.")

        self.window.async_run(lambda: decode_image(self.source, self.pages[page]), loaded,
                              "Downloading page…", failed, current=lambda: page == self.page)

    def display(self):
        if self.image is None:
            return
        viewport = self.scroll.viewport()
        zoom = self.zoom.currentIndex()
        if zoom == 0:
            width = max(1, self.scroll.maximumViewportSize().width() -
                        self.scroll.verticalScrollBar().sizeHint().width())
            scale = width / self.image.width()
        elif zoom == 1:
            scale = min(viewport.width() / self.image.width(), viewport.height() / self.image.height())
        else:
            scale = (1.0, 1.5, 2.0)[zoom - 2]
        size = QSize(max(1, int(self.image.width() * scale)), max(1, int(self.image.height() * scale)))
        if size.width() * size.height() > 32_000_000:
            shrink = (32_000_000 / (size.width() * size.height())) ** .5
            size = QSize(max(1, int(size.width() * shrink)), max(1, int(size.height() * shrink)))
        self.picture.setMinimumSize(size)
        pixmap = QPixmap.fromImage(self.image)
        self.picture.setPixmap(pixmap.scaled(size, Qt.AspectRatioMode.KeepAspectRatio,
                                             Qt.TransformationMode.SmoothTransformation))


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Sumi")
    app.setDesktopFileName("com.sumi.reader")
    logo = backend.ROOT / "sumi-logo.png"
    if not logo.exists():
        logo = backend.ROOT.parent / "Sources/Sumi/Resources/sumi-logo.png"
    app.setWindowIcon(QIcon(str(logo)))
    if not shutil.which("node") or not backend.RUNTIME.is_file():
        QMessageBox.critical(None, "Sumi", "Install Node.js and build the runtime with npm ci and npm run build.")
        return 1
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "sumi"
    data.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(data / "library.lock"))
    if not lock.tryLock(0):
        QMessageBox.information(None, "Sumi", "Sumi is already open.")
        return 1
    try:
        window = Window(backend.Store(data))
        window.show()
        return app.exec()
    except (OSError, ValueError, KeyError) as error:
        QMessageBox.critical(None, "Could not open Sumi", str(error))
        return 1


if __name__ == "__main__":
    sys.exit(main())
