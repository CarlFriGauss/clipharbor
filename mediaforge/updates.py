"""Stage official Windows release updates; never alter a running installation."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import threading
import time
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request

REPOSITORY = "CarlFriGauss/clipharbor"
RELEASES = f"https://api.github.com/repos/{REPOSITORY}/releases"
LOG = logging.getLogger(__name__)
ALLOWED_HOSTS = {"api.github.com", "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}
CHECK_INTERVAL = 24 * 60 * 60


def version_tuple(text):
    if not isinstance(text, str) or not re.fullmatch(r"\d+\.\d+\.\d+", text):
        raise ValueError("Invalid release version")
    return tuple(map(int, text.split(".")))


def valid_url(url):
    parsed = urlsplit(url)
    return (parsed.scheme == "https" and parsed.hostname in ALLOWED_HOSTS
            and not parsed.username and not parsed.password and parsed.port in (None, 443))


class OfficialRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not valid_url(newurl):
            raise ValueError("Unexpected update redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


@dataclass(frozen=True)
class ReleaseAsset:
    version: str
    name: str
    url: str
    size: int
    sha256: str


def parse_asset(release):
    version = release.get("tag_name", "")
    if not isinstance(version, str) or not version.startswith("v"):
        raise ValueError("Release tag must be vMAJOR.MINOR.PATCH")
    version = version[1:]
    version_tuple(version)
    if release.get("draft") is not False or release.get("prerelease") is not False:
        raise ValueError("Only published stable releases qualify")
    name = f"ClipHarbor-Setup-{version}-win-x64.exe"
    matches = [a for a in release.get("assets", []) if a.get("name") == name]
    if len(matches) != 1:
        raise ValueError("No unique matching release installer")
    asset = matches[0]
    digest = asset.get("digest")
    size = asset.get("size")
    url = f"https://github.com/{REPOSITORY}/releases/download/v{version}/{name}"
    if asset.get("browser_download_url") != url or asset.get("state") != "uploaded":
        raise ValueError("Installer is not the expected official release asset")
    if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError("Official release must supply a SHA-256 digest")
    if type(size) is not int or size <= 0:
        raise ValueError("Invalid release file size")
    return ReleaseAsset(version, name, url, size, digest[7:])


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verified(path, asset):
    return path.is_file() and path.stat().st_size == asset.size and checksum(path) == asset.sha256


class UpdateManager:
    def __init__(self, root, current_version, opener=None):
        self.root = Path(root) / "updates"
        self.root.mkdir(parents=True, exist_ok=True)
        self.current_version = current_version
        self.opener = opener or build_opener(OfficialRedirect())
        self._lock = threading.RLock()
        self._thread = None
        self._pending = None
        self._message = "Checks official stable releases once a day; installs only on normal quit."
        self._enabled = not (self.root / "disabled").exists()

    def status(self):
        with self._lock:
            return {"available": True, "enabled": self._enabled,
                    "pending": self._pending.version if self._pending and self._enabled else None,
                    "message": self._message}

    def set_enabled(self, enabled):
        with self._lock:
            if enabled:
                (self.root / "disabled").unlink(missing_ok=True)
            else:
                (self.root / "disabled").touch()
            self._enabled = enabled
        if enabled:
            self.start()

    def start(self):
        with self._lock:
            if not self._enabled or (self._thread and self._thread.is_alive()):
                return
            self._thread = threading.Thread(target=self._check, name="clipharbor-updates", daemon=True)
            self._thread.start()

    def _open(self, url, timeout=20):
        if not valid_url(url):
            raise ValueError("Unexpected update source")
        return self.opener.open(Request(url, headers={
            "User-Agent": f"ClipHarbor/{self.current_version}",
            "Accept": "application/vnd.github+json" if url.startswith(RELEASES) else "application/octet-stream"
        }), timeout=timeout)

    def _release(self, suffix):
        with self._open(f"{RELEASES}/{suffix}") as response:
            data = response.read(2_000_001)
        if len(data) > 2_000_000:
            raise ValueError("Release metadata too large")
        return parse_asset(json.loads(data))

    def _stage(self, asset):
        path = self.root / asset.name
        if verified(path, asset):
            return path
        partial = path.with_suffix(".partial")
        digest = hashlib.sha256()
        total = 0
        try:
            with self._open(asset.url, timeout=60) as response, partial.open("wb") as stream:
                while block := response.read(1024 * 1024):
                    with self._lock:
                        if not self._enabled:
                            raise RuntimeError("Automatic updates disabled")
                    total += len(block)
                    if total > asset.size:
                        raise ValueError("Installer exceeds published size")
                    stream.write(block)
                    digest.update(block)
            if total != asset.size or digest.hexdigest() != asset.sha256:
                raise ValueError("Installer failed integrity verification")
            partial.replace(path)
        finally:
            partial.unlink(missing_ok=True)
        return path

    def _check(self):
        try:
            marker = self.root / "last-current-check"
            if marker.exists() and 0 <= time.time() - marker.stat().st_mtime < CHECK_INTERVAL:
                return
            latest = self._release("latest")
            if version_tuple(latest.version) <= version_tuple(self.current_version):
                marker.touch()
                return
            # Keep the exact current release installer before installing a newer one.
            previous = self._release(f"tags/v{self.current_version}")
            if previous.version != self.current_version:
                raise ValueError("Rollback release version mismatch")
            self._stage(previous)
            self._stage(latest)
            with self._lock:
                if self._enabled:
                    self._pending = latest
                    self._message = f"Version {latest.version} is ready and will install after a normal quit."
        except Exception as error:
            LOG.info("Automatic update unavailable: %s", error)
            with self._lock:
                self._message = "Update check could not complete; ClipHarbor continues normally."

    def install_after_exit(self, install_dir):
        """Start the verified installer after the current process has exited."""
        with self._lock:
            asset = self._pending if self._enabled else None
        if asset is None:
            return False
        path = self.root / asset.name
        try:
            if not verified(path, asset):
                raise ValueError("Staged installer integrity check failed")
            # No shell interpolation of untrusted data. Paths remain local, quoted,
            # and the installer is rehashed after the app has closed.
            def psquote(value):
                return "'" + str(value).replace("'", "''") + "'"
            script = (
                f"Wait-Process -Id {os.getpid()} -ErrorAction SilentlyContinue; "
                f"$p={psquote(path)}; "
                f"if ((Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash -ne '{asset.sha256}') {{exit 1}}; "
                f"$a=@('/SILENT','/NORESTART','/NOCLOSEAPPLICATIONS',{psquote('/DIR="' + str(install_dir) + '"')}); "
                "Start-Process -FilePath $p -ArgumentList $a -Wait; "
            )
            powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            subprocess.Popen([str(powershell), "-NoProfile", "-NonInteractive", "-Command", script],
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return True
        except Exception:
            LOG.exception("Could not launch verified update installer")
            return False
