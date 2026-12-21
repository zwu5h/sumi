"""Storage and the Sumi Source API v1 client for Linux."""
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / "build" / "runtime.cjs"
SOURCE_ID = re.compile(r"[A-Za-z0-9._-]{1,100}\Z")
DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]*\Z")


def run(**command):
    result = subprocess.run(
        ["node", str(RUNTIME)], input=json.dumps(command).encode(),
        capture_output=True, timeout=40, check=False,
    )
    if result.returncode:
        raise ValueError(result.stderr.decode(errors="replace") or "Source runtime stopped.")
    return result.stdout


def https_host(url):
    if not isinstance(url, str) or len(url) > 16384:
        raise ValueError("Expected a public HTTPS URL.")
    parts = urlsplit(url)
    host = parts.hostname or ""
    if (parts.scheme != "https" or parts.username is not None or parts.password is not None
            or parts.port not in (None, 443) or not DOMAIN.fullmatch(host)
            or host.rsplit(".", 1)[-1] in
            {"local", "localhost", "internal", "lan", "home", "test", "invalid", "example", "onion", "arpa"}):
        raise ValueError("Expected a public HTTPS URL.")
    return host


def download(url, limit, hosts=None, referer=None):
    https_host(url)
    return run(method="download", url=url, hosts=hosts, limit=limit, referer=referer)


def repository(url):
    index = json.loads(download(url, 500_000))
    if (not isinstance(index, dict) or index.get("schemaVersion") != 1
            or not text(index.get("name"), 120)
            or not isinstance(index.get("extensions"), list) or len(index["extensions"]) > 100):
        raise ValueError("Unsupported Sumi repository index.")
    seen = set()
    for entry in index["extensions"]:
        if not isinstance(entry, dict):
            raise ValueError("Invalid source manifest.")
        ident = entry.get("id")
        hosts = entry.get("hosts")
        if (entry.get("apiVersion") != 1 or not isinstance(ident, str) or not SOURCE_ID.fullmatch(ident)
                or ident in seen or not isinstance(hosts, list) or not 1 <= len(hosts) <= 20
                or not all(isinstance(host, str) for host in hosts) or len(set(hosts)) != len(hosts)
                or not all(text(entry.get(key), 120) for key in ("name", "version", "author"))
                or not re.fullmatch(r"[a-fA-F0-9]{64}", str(entry.get("sha256")))):
            raise ValueError("Invalid or duplicate source manifest.")
        seen.add(ident)
        for host in hosts:
            domain = host.removeprefix("*.")
            if not DOMAIN.fullmatch(domain):
                raise ValueError("Invalid source host permission.")
            https_host("https://" + domain)
        website = https_host(entry.get("website"))
        https_host(entry.get("script"))
        referer = entry.get("imageReferer")
        if referer is not None:
            if https_host(referer) != website:
                raise ValueError("Invalid image referer.")
            parsed = urlsplit(referer)
            if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
                raise ValueError("Invalid image referer.")
    return index


def install(url, manifest):
    data = download(manifest["script"], 1_000_000)
    if hashlib.sha256(data).hexdigest() != manifest["sha256"].lower():
        raise ValueError("The downloaded script does not match the repository checksum.")
    source = {"repository": url, "manifest": manifest, "code": data.decode("utf-8")}
    call(source, "validate")
    return source


def text(value, limit):
    return isinstance(value, str) and 0 < len(value) <= limit


def records(data, required, limit):
    if not isinstance(data, list) or len(data) > limit:
        raise ValueError("The source returned an invalid list.")
    seen = set()
    for item in data:
        if (not isinstance(item, dict) or not text(item.get("id"), 500)
                or item["id"] in seen or not text(item.get("title"), 500)
                or any(not isinstance(item.get(key), str) for key in required)):
            raise ValueError("The source returned an invalid or duplicate entry.")
        seen.add(item["id"])
    return data


def call(source, method, **value):
    input_data = {"allowNSFW": "true", **value}
    response = json.loads(run(method=method, input=input_data, code=source["code"],
                              hosts=source["manifest"]["hosts"]))
    if method == "search":
        if isinstance(response, list):
            response = {"titles": response, "nextPage": None}
        if not isinstance(response, dict):
            raise ValueError("Invalid catalog response.")
        records(response.get("titles"), ("author", "genre", "synopsis"), 200)
        cursor = response.get("nextPage")
        if cursor is not None and (not text(cursor, 500) or cursor == value.get("page")):
            raise ValueError("Invalid catalog cursor.")
    elif method == "chapters":
        records(response, ("credit",), 10000)
    elif method == "pages":
        if not isinstance(response, list) or not 1 <= len(response) <= 500:
            raise ValueError("No readable pages were returned.")
        for url in response:
            https_host(url)
    elif method == "filters" and not isinstance(response, dict):
        raise ValueError("Invalid catalog filters.")
    return response


def image(source, url):
    manifest = source["manifest"]
    return download(url, 20_000_000, manifest["hosts"], manifest.get("imageReferer"))


class Store:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / "library.json"
        if self.path.is_file():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        else:
            self.data = {"library": {}, "sources": {}, "repositories": {}, "theme": "System"}

    def save(self):
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.directory,
                                         delete=False) as file:
            temporary = Path(file.name)
            try:
                json.dump(self.data, file, ensure_ascii=False)
                file.flush()
                temporary.replace(self.path)
            finally:
                temporary.unlink(missing_ok=True)

    def import_pdf(self, path):
        ident = uuid.uuid4().hex
        name = f"{ident}.pdf"
        destination = self.directory / name
        try:
            shutil.copyfile(path, destination)
            self.data["library"][ident] = {"title": Path(path).stem, "pdf": name, "page": 0}
            self.save()
        except BaseException:
            self.data["library"].pop(ident, None)
            destination.unlink(missing_ok=True)
            raise
        return ident

    def remove(self, ident):
        item = self.data["library"].pop(ident)
        try:
            self.save()
        except BaseException:
            self.data["library"][ident] = item
            raise
        if "pdf" in item:
            (self.directory / item["pdf"]).unlink(missing_ok=True)
