#!/usr/bin/env python3
"""Sumi's Linux desktop reader."""
import hashlib
import json
import os
import shutil
import sys
from time import time
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QLockFile, QRunnable, QSize, Qt, QThreadPool, QTimer, QObject, Signal
from PySide6.QtGui import QAction, QColor, QCursor, QGuiApplication, QIcon, QImageReader, QKeySequence, QPalette, QPixmap, QShortcut
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QMenu, QMessageBox, QPushButton, QScrollArea, QWidget, QVBoxLayout,
)

import backend
from appearance import Aero, BOOK_DATA, COVER_DATA, Shelf, style_sheet, sumi_icon


def label(text="", role=""):
    widget = QLabel(textFormat=Qt.TextFormat.PlainText, wordWrap=True, objectName=role)
    widget.setText(text)
    return widget


def button(text, callback, icon="", primary=False):
    widget = QPushButton(text)
    if icon:
        widget.setIcon(sumi_icon(icon))
    if primary:
        widget.setProperty("primary", True)
    widget.clicked.connect(callback)
    return widget


def add_row(widget, text, data):
    item = QListWidgetItem(text)
    item.setData(Qt.ItemDataRole.UserRole, data)
    widget.addItem(item)


def search_field(prompt):
    field = QLineEdit(placeholderText=prompt, clearButtonEnabled=True, frame=False)
    field.setAccessibleName(prompt)
    search = QAction(sumi_icon("edit-find"), prompt, field)
    field.addAction(search, QLineEdit.ActionPosition.LeadingPosition)
    return field


def panel(name="Glass"):
    widget = QWidget(objectName=name)
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(17, 15, 17, 15)
    layout.setSpacing(10)
    return widget, layout


def empty_state(icon, title, description):
    widget, layout = panel()
    layout.setContentsMargins(22, 24, 22, 24)
    graphic = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
    graphic.setPixmap(sumi_icon(icon).pixmap(38, 38))
    layout.addWidget(graphic)
    for text, role in [(title, "Section"), (description, "Muted")]:
        line = label(text, role)
        line.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(line)
    return widget


def book_state(item):
    if item.get("finished"):
        return "Completed"
    if item.get("last_read") or item.get("chapter") or item.get("page", 0):
        return "Reading"
    return "Unread"


def logo_path():
    packed = backend.ROOT / "sumi-logo.png"
    return packed if packed.is_file() else backend.ROOT.parent / "Sources/Sumi/Resources/sumi-logo.png"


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
        self.covers = {}
        self.cover_jobs = 0
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(4)
        self.setWindowTitle("Sumi")
        self.setMinimumSize(720, 550)
        self.resize(1120, 790)
        self.canvas = Aero()
        outer = QHBoxLayout(self.canvas)
        outer.setContentsMargins(20, 20, 24, 20)
        outer.setSpacing(24)
        self.sidebar, sidebar = panel("SideRail")
        sidebar.setContentsMargins(12, 15, 12, 12)
        sidebar.setSpacing(6)
        self.brand = label("Sumi", "Brand")
        brand_row = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(QIcon(str(logo_path())).pixmap(40, 40))
        brand_row.addWidget(logo)
        brand_row.addWidget(self.brand, 1)
        sidebar.addLayout(brand_row)
        sidebar.addSpacing(15)
        self.nav = {}
        self.nav_group = QButtonGroup(self)
        for index, (name, icon, navigate) in enumerate((
            ("Library", "bookmarks", self.library),
            ("Discover", "edit-find", self.discover),
            ("Updates", "view-history", self.updates),
            ("Downloads", "folder-download", self.downloads),
            ("Settings", "preferences-system", self.settings),
        ), start=1):
            entry = button(name, navigate, icon)
            entry.setCheckable(True)
            entry.setProperty("nav", True)
            entry.setToolTip(f"{name} (Ctrl+{index})")
            entry.setAccessibleName(name)
            entry.setIconSize(QSize(20, 20))
            self.nav_group.addButton(entry)
            self.nav[name] = entry
            sidebar.addWidget(entry)
            QShortcut(QKeySequence(f"Ctrl+{index}"), self).activated.connect(navigate)
        sidebar.addStretch()
        QShortcut(QKeySequence("F11"), self).activated.connect(self.fullscreen)
        outer.addWidget(self.sidebar)
        self.content = QWidget()
        outer.addWidget(self.content, 1)
        self.setCentralWidget(self.canvas)
        QGuiApplication.styleHints().colorSchemeChanged.connect(self.apply_theme)
        self.theme(self.store.data["theme"])
        self.library()

    def fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = event.size().width() < 875
        self.sidebar.setFixedWidth(66 if compact else 192)
        self.brand.setVisible(not compact)
        for name, entry in self.nav.items():
            entry.setText("" if compact else name)

    def theme(self, value):
        schemes = {"System": Qt.ColorScheme.Unknown, "Light": Qt.ColorScheme.Light, "Dark": Qt.ColorScheme.Dark}
        if self.store.data["theme"] != value:
            self.store.data["theme"] = value
            self.store.save()
        QGuiApplication.styleHints().setColorScheme(schemes[value])
        self.apply_theme()

    def apply_theme(self, _=None):
        mode = self.store.data["theme"]
        dark = mode == "Dark" or (mode == "System" and
                                  QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark)
        self.canvas.dark = dark
        self.setStyleSheet(style_sheet(dark))
        self.canvas.update()

    def close_pdf(self):
        if self.pdf_reader:
            self.pdf_reader.close()
            self.pdf_reader = None

    def closeEvent(self, event):
        self.close_pdf()
        self.screen += 1
        self.pool.clear()
        super().closeEvent(event)

    def view(self, title, back=None, *, tab=None, reader=False):
        self.close_pdf()
        self.screen += 1
        self.statusBar().clearMessage()
        self.sidebar.setVisible(not reader)
        if tab:
            self.nav[tab].setChecked(True)
        replacement = QWidget()
        self.centralWidget().layout().replaceWidget(self.content, replacement)
        self.content.hide()
        self.content.deleteLater()
        self.content = replacement
        frame = QHBoxLayout(replacement)
        frame.setContentsMargins(0, 0, 0, 0)
        body = QWidget()
        if not reader:
            body.setMaximumWidth(1100)
        frame.addStretch()
        frame.addWidget(body, 10)
        frame.addStretch()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(13)
        header = QHBoxLayout()
        if back:
            control = button("Back", back, "go-previous")
            header.addWidget(control)
            QShortcut(QKeySequence("Esc"), replacement).activated.connect(back)
        header.addWidget(label(title, "Section" if reader else "PageTitle"), 1)
        layout.addLayout(header)
        return layout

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
        view = self.view("Library", tab="Library")
        controls = QHBoxLayout()
        search = search_field("Search collection")
        controls.addWidget(search, 1)
        order = QComboBox()
        order.setAccessibleName("Library sort order")
        order.addItems(["Recently added", "Title A–Z", "Title Z–A"])
        controls.addWidget(order)
        controls.addWidget(button("Import PDF…", self.import_pdf, "list-add", primary=True))
        view.addLayout(controls)
        QShortcut(QKeySequence("Ctrl+F"), self.content).activated.connect(search.setFocus)
        QShortcut(QKeySequence("Ctrl+O"), self.content).activated.connect(self.import_pdf)

        feature, feature_layout = panel()
        entries = self.store.data["library"]
        if entries:
            recent, book = max(reversed(entries.items()), key=lambda pair: pair[1].get("last_read", 0))
            feature_row = QHBoxLayout()
            icon = QLabel()
            icon.setPixmap(QIcon(str(logo_path())).pixmap(53, 53))
            feature_row.addWidget(icon)
            title = QVBoxLayout()
            state = book_state(book)
            action = {"Reading": "Continue reading", "Completed": "Completed", "Unread": "Start reading"}[state]
            title.addWidget(label(action, "Accent"))
            title.addWidget(label(book["title"], "Section"))
            feature_row.addLayout(title, 1)
            feature_row.addWidget(button("Open", lambda: self.open_saved(recent), "go-next", primary=True))
            feature_layout.addLayout(feature_row)
        view.addWidget(feature)

        bar = QHBoxLayout()
        selection = QButtonGroup(self.content)
        for index, name in enumerate(("All", "Reading", "Unread", "Completed")):
            control = button(name, lambda: None)
            control.setCheckable(True)
            selection.addButton(control, index)
            bar.addWidget(control)
        selection.button(0).setChecked(True)
        bar.addStretch()
        count = label("", "Muted")
        bar.addWidget(count)
        view.addLayout(bar)
        listing = Shelf(lambda: self.canvas.dark)
        listing.setAccessibleName("Library covers")
        view.addWidget(listing, 1)
        blank = empty_state("bookmarks", "No titles", "Import a PDF or save a title from Discover.")
        no_matches = empty_state("edit-find", "No matches", "Try another search or reading filter.")
        view.addWidget(blank)
        view.addWidget(no_matches)
        air = QWidget()
        view.addWidget(air, 1)
        self.load_visible_covers(listing)

        def update():
            listing.clear()
            ordered = list(reversed(entries.items()))
            if order.currentIndex() > 0:
                ordered.sort(key=lambda pair: pair[1]["title"].casefold(), reverse=order.currentIndex() == 2)
            query = search.text().casefold().strip()
            filter_text = selection.checkedButton().text()
            for ident, item in ordered:
                matches = query in item["title"].casefold() or query in item.get("author", "").casefold()
                if matches and (filter_text == "All" or filter_text == book_state(item)):
                    listing.add_book(item, ident)
            total = listing.count()
            count.setText(f"{total} {'title' if total == 1 else 'titles'}")
            listing.setVisible(total > 0)
            blank.setVisible(not entries)
            no_matches.setVisible(bool(entries) and not total)
            air.setVisible(not total)
            feature.setVisible(bool(entries) and not query and filter_text == "All")
            listing.visible_changed.emit()

        def context_menu(position):
            selection = listing.itemAt(position)
            if selection:
                self.saved_menu(selection)

        search.textChanged.connect(update)
        selection.idClicked.connect(update)
        order.currentIndexChanged.connect(update)
        listing.itemActivated.connect(lambda item: self.open_saved(item.data(Qt.ItemDataRole.UserRole)))
        listing.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        listing.customContextMenuRequested.connect(context_menu)
        update()

    def saved_menu(self, item, back=None):
        menu = QMenu(self)
        menu.addAction(sumi_icon("document-open"), "Open",
                       lambda: self.open_saved(item.data(Qt.ItemDataRole.UserRole), back))
        menu.addAction(sumi_icon("edit-delete"), "Remove from library",
                       lambda: self.remove_title(item, back))
        menu.exec(QCursor.pos())

    def load_visible_covers(self, shelf, source=None):
        timer = QTimer(shelf, interval=200)
        children = self.store.data["sources"]

        def load():
            if not shelf.isVisible() or shelf.count() == 0:
                return
            viewport = shelf.viewport().rect()
            for index in range(shelf.count()):
                item = shelf.item(index)
                if item.data(COVER_DATA) is not None or not viewport.intersects(shelf.visualItemRect(item)):
                    continue
                book = item.data(BOOK_DATA)
                pdf = book.get("pdf")
                url = book.get("cover")
                entry = source or children.get(book.get("sourceID"))
                if not pdf and (not entry or not url):
                    continue
                key = ("pdf", pdf) if pdf else (entry["manifest"]["id"], url)
                if key in self.covers:
                    cover = self.covers[key]
                    if cover is not None:
                        item.setData(COVER_DATA, cover)
                    continue
                if pdf:
                    cover = self.pdf_cover(pdf)
                    self.remember_cover(key, cover)
                    if cover is not None:
                        item.setData(COVER_DATA, cover)
                    return
                if self.cover_jobs >= 2:
                    return
                self.covers[key] = None
                self.cover_jobs += 1
                job = Job(lambda entry=entry, url=url: decode_image(entry, url, thumbnail=True))
                self.jobs.add(job)

                def finish(image, error, job=job, key=key):
                    self.cover_jobs -= 1
                    self.jobs.discard(job)
                    self.remember_cover(key, QPixmap.fromImage(image) if not error else None)

                job.signals.finished.connect(finish)
                self.pool.start(job, -1)

        shelf.visible_changed.connect(load)
        timer.timeout.connect(load)
        timer.start()

    def remember_cover(self, key, cover):
        self.covers.pop(key, None)
        self.covers[key] = cover
        if len(self.covers) > 96:
            self.covers.pop(next(iter(self.covers)))

    def pdf_cover(self, filename):
        document = QPdfDocument(self)
        try:
            if document.load(str(self.store.directory / filename)) != QPdfDocument.Error.None_:
                return None
            if document.pageCount() == 0:
                return None
            points = document.pagePointSize(0)
            if points.isEmpty():
                return None
            size = QSize(round(points.width()), round(points.height()))
            size.scale(320, 460, Qt.AspectRatioMode.KeepAspectRatio)
            return QPixmap.fromImage(document.render(0, size))
        finally:
            document.close()
            document.deleteLater()

    def updates(self):
        self.collection("Updates", "view-history", "No saved manga",
                        "Save manga from Discover to find their chapters here.", online=True)

    def downloads(self):
        self.collection("Downloads", "folder-download", "No downloads",
                        "Import PDFs in Library to read them offline.", online=False)

    def collection(self, title, icon, empty, hint, *, online):
        back = self.updates if online else self.downloads
        view = self.view(title, tab=title)
        entries = [(ident, item) for ident, item in self.store.data["library"].items()
                   if ("pdf" not in item) == online]
        if not entries:
            view.addWidget(empty_state(icon, empty, hint))
            view.addStretch()
            return
        if online:
            view.addWidget(label("Open a saved title to refresh its chapter list.", "Muted"))
        listing = Shelf(lambda: self.canvas.dark)
        listing.setAccessibleName(title)
        for ident, item in reversed(entries):
            listing.add_book(item, ident)
        listing.itemActivated.connect(lambda item: self.open_saved(item.data(Qt.ItemDataRole.UserRole), back))
        listing.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        listing.customContextMenuRequested.connect(
            lambda pos: listing.itemAt(pos) and self.saved_menu(listing.itemAt(pos), back))
        view.addWidget(listing, 1)
        self.load_visible_covers(listing)

    def settings(self):
        view = self.view("Settings", tab="Settings")
        sources, rows = panel()
        rows.addWidget(button("Sources & repositories", lambda: self.sources(self.settings), "network-server"))
        view.addWidget(sources)
        view.addWidget(label("Appearance", "Section"))
        glass, rows = panel()
        choices = QHBoxLayout()
        tones = QButtonGroup(glass)
        for value, icon in (("Light", "weather-clear"), ("Dark", "weather-clear-night"),
                            ("System", "preferences-desktop-theme")):
            choice = button(value, lambda _, value=value: self.theme(value), icon)
            choice.setCheckable(True)
            choice.setChecked(self.store.data["theme"] == value)
            tones.addButton(choice)
            choices.addWidget(choice, 1)
        rows.addLayout(choices)
        view.addWidget(glass)
        view.addWidget(label("Reading", "Section"))
        glass, rows = panel()
        for key, title, items in (
            ("pdf_layout", "PDF layout", ["Single page", "Continuous"]),
            ("direction", "Online reading direction", ["Left to right", "Right to left"]),
        ):
            row = QHBoxLayout()
            row.addWidget(label(title), 1)
            picker = QComboBox()
            picker.setAccessibleName(title)
            picker.addItems(items)
            picker.setCurrentIndex(self.store.data.get(key, 0))
            picker.currentIndexChanged.connect(lambda index, key=key: self.set_preference(key, index))
            row.addWidget(picker)
            rows.addLayout(row)
        view.addWidget(glass)
        view.addStretch()

    def set_preference(self, key, value):
        self.store.data[key] = value
        self.store.save()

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

    def remove_title(self, selection, back=None):
        if selection and QMessageBox.question(self, "Remove title", "Remove this title and its saved position?") == QMessageBox.StandardButton.Yes:
            try:
                self.store.remove(selection.data(Qt.ItemDataRole.UserRole))
                (back or self.library)()
            except OSError as error:
                self.error(error)

    def open_saved(self, ident, back=None):
        back = back or self.library
        item = self.store.data["library"][ident]
        if "pdf" in item:
            self.pdf_reader = PDFReader(self.view(item["title"], back, reader=True), self.store, item, self.canvas.dark)
            if not self.pdf_reader.open():
                self.error("Cannot open the imported PDF.")
                back()
        else:
            source = self.store.data["sources"].get(item["sourceID"])
            if not source:
                self.error("Reinstall the source to read this title.")
                return
            self.title_page(source, item, back)

    def sources(self, back=None):
        view = self.view("Sources & repositories", back)
        view.addWidget(button("Add repository…", lambda: self.add_repository(back), "list-add", primary=True),
                       alignment=Qt.AlignmentFlag.AlignLeft)
        view.addWidget(label("Repositories", "Section"))
        repos = self.store.data["repositories"]
        installed = self.store.data["sources"]
        listing = QListWidget(objectName="Rows")
        listing.setAccessibleName("Repositories")
        for url, index in repos.items():
            add_row(listing, f'{index["name"]}  ·  {url}', url)
        listing.itemActivated.connect(lambda item: self.extension_list(item.data(Qt.ItemDataRole.UserRole), back))
        view.addWidget(listing, 1)
        view.addWidget(button("Open selected repository", lambda: listing.currentItem() and
                              self.extension_list(listing.currentItem().data(Qt.ItemDataRole.UserRole), back)))
        view.addWidget(label("Installed extensions", "Section"))
        active = QListWidget(objectName="Rows")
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
                self.sources(back)

        view.addWidget(button("Uninstall selected", uninstall))

    def add_repository(self, back):
        url, accepted = QInputDialog.getText(self, "Add repository", "HTTPS URL of repository.json")
        if accepted and url.strip():
            self.refresh_repository(url.strip(), back)

    def refresh_repository(self, url, back):
        def loaded(index):
            self.store.data["repositories"][url] = index
            self.store.save()
            self.extension_list(url, back)

        self.async_run(lambda: backend.repository(url), loaded, "Downloading repository…")

    def extension_list(self, url, back):
        index = self.store.data["repositories"][url]
        view = self.view(index["name"], lambda: self.sources(back))
        view.addWidget(label(url))
        controls = QHBoxLayout()
        controls.addWidget(button("Refresh index", lambda: self.refresh_repository(url, back)))

        def remove():
            if QMessageBox.question(self, "Remove repository", "Remove this repository and its installed extensions?") != QMessageBox.StandardButton.Yes:
                return
            del self.store.data["repositories"][url]
            installed = self.store.data["sources"]
            for ident in [key for key, entry in installed.items() if entry["repository"] == url]:
                del installed[ident]
            self.store.save()
            self.sources(back)

        controls.addWidget(button("Remove repository", remove))
        controls.addStretch()
        view.addLayout(controls)
        listing = QListWidget(objectName="Rows")
        installed = self.store.data["sources"]
        for manifest in index["extensions"]:
            current = installed.get(manifest["id"])
            status = f'  ·  Installed {current["manifest"]["version"]}' if current else ""
            add_row(listing, f'{manifest["name"]}  ·  {manifest["version"]}{status}', manifest)
        listing.itemActivated.connect(lambda item: self.install_source(url, item.data(Qt.ItemDataRole.UserRole), back))
        view.addWidget(listing)
        view.addWidget(button("Review selected extension", lambda: listing.currentItem() and
                              self.install_source(url, listing.currentItem().data(Qt.ItemDataRole.UserRole), back)))

    def install_source(self, url, manifest, back):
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
            self.extension_list(url, back)

        self.async_run(lambda: backend.install(url, manifest), installed, "Checking extension…")

    def discover(self):
        view = self.view("Discover", tab="Discover")
        row = QHBoxLayout()
        query = search_field("Search sources")
        row.addWidget(query, 1)
        row.addWidget(button("Manage sources", lambda: self.sources(self.discover), "network-server", primary=True))
        view.addLayout(row)
        sources = self.store.data["sources"]
        if not sources:
            view.addWidget(empty_state("network-server", "No sources", "Add a source to browse and save manga."))
            query.setEnabled(False)
            view.addStretch()
            return
        listing = QListWidget(objectName="Rows")
        listing.setAccessibleName("Installed sources")
        view.addWidget(listing, 1)
        listing.itemActivated.connect(lambda item: self.catalog(item.data(Qt.ItemDataRole.UserRole)))

        def filter_sources():
            listing.clear()
            for source in sources.values():
                name = source["manifest"]["name"]
                if query.text().casefold().strip() in name.casefold():
                    add_row(listing, name, source)
                    listing.item(listing.count() - 1).setIcon(sumi_icon("book"))
        query.textChanged.connect(filter_sources)
        filter_sources()

    def catalog(self, source, initial_query="", selection=None):
        view = self.view(source["manifest"]["name"], self.discover)
        query = search_field("Search titles")
        query.setText(initial_query)
        controls = QHBoxLayout()
        controls.addWidget(query, 1)
        listing = Shelf(lambda: self.canvas.dark)
        listing.setAccessibleName("Catalog covers")
        self.load_visible_covers(listing, source)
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
                        listing.add_book(entry, entry)
                cursor = result.get("nextPage")
                next_button.setEnabled(bool(cursor))
                catalog_count.setText(f"{listing.count()} {'title' if listing.count() == 1 else 'titles'}")
                listing.visible_changed.emit()

            self.async_run(lambda: backend.call(source, "search", **params), finished, "Searching…",
                           lambda: next_button.setEnabled(bool(cursor) and more),
                           current=lambda: request == request_id)

        def filter_dialog():
            def show(filters):
                selected = choose_filters(self, filters, options)
                if selected is not None:
                    self.catalog(source, query.text().strip(), selected)

            self.async_run(lambda: backend.call(source, "filters"), show, "Loading filters…")

        controls.addWidget(button("Search", lambda: load(), "edit-find", primary=True))
        controls.addWidget(button("Filters…", filter_dialog, "view-filter"))
        query.returnPressed.connect(load)
        listing.itemActivated.connect(lambda item: self.title_page(
            source, item.data(Qt.ItemDataRole.UserRole),
            lambda: self.catalog(source, current_query, options)))
        view.addLayout(controls)
        footer = QHBoxLayout()
        catalog_count = label("", "Muted")
        footer.addWidget(catalog_count)
        footer.addStretch()
        view.addWidget(listing, 1)
        next_button = button("Load more", lambda: load(True))
        footer.addWidget(next_button)
        view.addLayout(footer)
        load()

    def title_page(self, source, item, back):
        view = self.view(item["title"], back)
        ident = item["id"]
        source_id = source["manifest"]["id"]
        key = hashlib.sha256(json.dumps([source_id, ident]).encode()).hexdigest()
        library = self.store.data["library"]
        synopsis = item.get("synopsis")
        detail, header = panel()
        info = QHBoxLayout()
        thumbnail = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        thumbnail.setFixedSize(87, 120)
        thumbnail.setPixmap(sumi_icon("book").pixmap(45, 45))
        info.addWidget(thumbnail)
        facts = QVBoxLayout()
        facts.addWidget(label(item.get("genre") or source["manifest"]["name"], "Accent"))
        if item.get("author"):
            facts.addWidget(label(item["author"], "Muted"))
        if synopsis:
            summary = QScrollArea(widgetResizable=True, objectName="Summary")
            summary.setMaximumHeight(84)
            summary.viewport().setObjectName("SummaryViewport")
            summary.viewport().setAutoFillBackground(False)
            description = label(synopsis, "Muted")
            summary.setWidget(description)
            description.setAutoFillBackground(False)
            facts.addWidget(summary, 1)
        info.addLayout(facts, 1)
        header.addLayout(info)
        view.addWidget(detail)
        cover_url = item.get("cover")
        if cover_url:
            cover = self.covers.get((source["manifest"]["id"], cover_url))
            if cover is not None and not cover.isNull():
                thumbnail.setPixmap(cover.scaled(thumbnail.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                                 Qt.TransformationMode.SmoothTransformation))
        listing = QListWidget(objectName="Rows")
        resume = button("Continue reading", lambda: open_chapter(resume_index), "go-next", primary=True)
        resume.setEnabled(False)
        save_button = button("Saved in library" if key in library else "Save to library", lambda: save(), "bookmark-new")
        save_button.setEnabled(key not in library)
        row = QHBoxLayout()
        row.addWidget(save_button)
        row.addWidget(resume)
        row.addStretch()
        view.addLayout(row)
        view.addWidget(label("Chapters", "Section"))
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
                                  lambda: self.title_page(source, item, back),
                                  rtl=bool(self.store.data.get("direction", 0)))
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
    def __init__(self, view, store, item, dark):
        self.store = store
        self.item = item
        self.view = QPdfView(objectName="Reader")
        palette = self.view.palette()
        paper_background = QColor("#0e1c2a" if dark else "#d7eaf1")
        for role in (QPalette.ColorRole.Dark, QPalette.ColorRole.Mid, QPalette.ColorRole.Base):
            palette.setColor(role, paper_background)
        self.view.setPalette(palette)
        self.document = QPdfDocument(self.view)
        self.view.setDocument(self.document)
        self.view.setZoomMode(QPdfView.ZoomMode.FitInView)
        self.nav = self.view.pageNavigator()
        self.counter = label()
        bar, bar_layout = panel("ReaderBar")
        controls = QHBoxLayout()
        controls.addWidget(button("Previous page", lambda: self.step(-1), "go-previous"))
        controls.addWidget(self.counter)
        controls.addWidget(button("Next page", lambda: self.step(1), "go-next"))
        controls.addStretch()
        mode = QComboBox()
        mode.setAccessibleName("Page layout")
        mode.addItems(["Single page", "Continuous"])
        mode.setCurrentIndex(self.store.data.get("pdf_layout", 0))
        self.view.setPageMode(QPdfView.PageMode.MultiPage if mode.currentIndex() else QPdfView.PageMode.SinglePage)
        mode.currentIndexChanged.connect(lambda index: self.view.setPageMode(
            QPdfView.PageMode.MultiPage if index else QPdfView.PageMode.SinglePage))
        zoom = QComboBox()
        zoom.setAccessibleName("Zoom")
        zoom.addItems(["Fit page", "Fit width", "100%", "150%", "200%"])
        zoom.currentIndexChanged.connect(self.zoom)
        controls.addWidget(mode)
        controls.addWidget(zoom)
        bar_layout.addLayout(controls)
        view.addWidget(self.view, 1)
        view.addWidget(bar)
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
        self.item.update(page=page, last_page=page, page_count=self.document.pageCount(),
                         last_read=time(), finished=page + 1 == self.document.pageCount())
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


def decode_image(source, url, *, thumbnail=False):
    data = backend.image(source, url)
    buffer = QBuffer()
    buffer.setData(data)
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    image_size = reader.size()
    pixels = image_size.width() * image_size.height()
    if not image_size.isValid() or pixels <= 0:
        raise ValueError("The server did not return a readable page image.")
    if thumbnail:
        image_size.scale(400, 560, Qt.AspectRatioMode.KeepAspectRatio)
        reader.setScaledSize(image_size)
    elif pixels > 32_000_000 or image_size.width() > 2800:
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
        view = self.window.view(self.chapter["title"], self.back, reader=True)
        bar, bar_layout = panel("ReaderBar")
        row = QHBoxLayout()
        previous = button("Previous chapter", lambda: self.open_chapter(-1), "go-first")
        previous.setEnabled(self.chapter_index > 0)
        following = button("Next chapter", lambda: self.open_chapter(1), "go-last")
        following.setEnabled(self.chapter_index + 1 < len(self.chapters))
        row.addWidget(previous)
        row.addStretch()
        row.addWidget(button("Previous page", lambda: self.go(self.page - 1), "go-previous"))
        self.counter = label("", "Accent")
        row.addWidget(self.counter)
        row.addWidget(button("Next page", lambda: self.go(self.page + 1), "go-next"))
        row.addStretch()
        row.addWidget(following)
        self.zoom = QComboBox()
        self.zoom.setAccessibleName("Page zoom")
        self.zoom.addItems(["Fit width", "Fit page", "100%", "150%", "200%"])
        self.zoom.setCurrentIndex(self.initial_zoom)
        self.zoom.currentIndexChanged.connect(self.display)
        direction = QComboBox()
        direction.setAccessibleName("Reading direction")
        direction.addItems(["Left to right", "Right to left"])
        direction.setCurrentIndex(int(self.rtl))
        direction.currentIndexChanged.connect(lambda index: setattr(self, "rtl", bool(index)))
        tools = QHBoxLayout()
        tools.addWidget(self.zoom)
        tools.addWidget(direction)
        tools.addStretch()
        view.itemAt(0).layout().addLayout(tools)
        bar_layout.addLayout(row)
        self.scroll = QScrollArea(widgetResizable=True, objectName="Reader")
        self.picture = QLabel(alignment=Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.picture.setTextFormat(Qt.TextFormat.PlainText)
        self.scroll.setWidget(self.picture)
        view.addWidget(self.scroll, 1)
        self.retry = button("Retry", lambda: self.go(self.page), "view-refresh")
        self.retry.hide()
        bar_layout.addWidget(self.retry, alignment=Qt.AlignmentFlag.AlignHCenter)
        view.addWidget(bar)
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
        self.retry.hide()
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
                self.saved.update(chapter=self.chapter["id"], last_page=page, page_count=len(self.pages),
                                  last_read=time(), finished=self.chapter_index + 1 == len(self.chapters)
                                  and page + 1 == len(self.pages))
                self.window.store.save()

        def failed():
            if page == self.page:
                self.picture.setText("Page unavailable.")
                self.retry.show()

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
    app.setWindowIcon(QIcon(str(logo_path())))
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
