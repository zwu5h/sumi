# Sumi for Linux

Sumi for Linux is a desktop manga and PDF reader. Version 0.1.1 is a preview.

## Install

You need Python 3.10 or later with PySide6 (including Qt PDF), Node.js 22 or later, and a graphical Linux desktop. The release archive contains the built JavaScript runtime. It does not depend on npm at run time.

On Fedora with Node.js 22 or later already in PATH:

```sh
sudo dnf install python3-pyside6
```

On other distributions, install the distribution's Qt and Node.js dependencies. If PySide6 is unavailable from the distribution, install it in a Python virtual environment:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install PySide6
export SUMI_PYTHON="$PWD/.venv/bin/python"
```

Download the tarball and `SHA256SUMS.txt` from the [Linux release](https://github.com/zwu5h/sumi/releases/tag/linux-v0.1.1). In the download directory:

```sh
sha256sum -c SHA256SUMS.txt
tar -xzf sumi-linux-0.1.1.tar.gz
cd sumi-linux-0.1.1
./sumi
```

## Read on Linux

The sidebar follows the iOS app's Library, Discover, Updates, Downloads and Settings. It collapses to icons in narrower windows and hides while reading. Use Ctrl+1 through Ctrl+5 to switch sections, Ctrl+F to search the library, Ctrl+O to import a PDF, and F11 to toggle fullscreen.

- **Library → Import PDF** copies a PDF into your library for offline reading. The PDF reader supports single-page and continuous modes, zoom, and automatic resume.
- **Sources → Add repository** accepts a Sumi Source API v1 HTTPS index. For example, use `https://raw.githubusercontent.com/zwu5h/sumi/main/extensions/mangadex/repository.json` for the public MangaDex index. Open the index, review the extension's hosts and author, then install it.
- **Discover** opens a source catalog with search, pagination and source-provided filters. Open a title, then a chapter. **Save to library** enables chapter and page resume. Left and Right keys turn pages according to the reader's direction setting.
- **Updates** opens the latest chapter list for a saved online title. **Downloads** shows your imported PDFs. **Settings** includes appearance, reading direction and PDF layout.
- Data is stored locally in `$XDG_DATA_HOME/sumi` (defaults to `~/.local/share/sumi`). Back up that directory with Sumi closed.
- The preview uses its own desktop library. iOS library migration, multiple profiles, automatic sync and continuous mode for online chapters are unavailable. Online pages need a connection.

Extensions run in a separate QuickJS process with no direct file or network APIs. Sumi checks the script checksum before installation and restricts HTTPS requests and redirects to approved public hosts. Each action has execution and request limits. Extension servers receive requests such as searches and chapter IDs. See [the Source API](https://github.com/zwu5h/sumi/blob/main/docs/sources.md) for the shared format.

## Build from source

From the repository root, with the run-time requirements above and npm:

```sh
npm --prefix linux ci
npm --prefix linux run build
./linux/launch.sh
```

Run the desktop smoke checks with `QT_QPA_PLATFORM=offscreen python3 linux/smoke_test.py`. Build the release archive and SHA-256 checksum with `./linux/package.sh`. Output defaults to `linux/build/dist/`.

Linux releases use separate `linux-v*` tags. The Linux workflow runs tests, packages the archive, and publishes it as a GitHub preview when the Linux version file changes on main.
