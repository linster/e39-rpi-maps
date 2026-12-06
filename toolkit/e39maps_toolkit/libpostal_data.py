"""Libpostal base dictionary data for address normalization.

Downloads and verifies the pinned base data tarball (~10 MB compressed, ~25 MB
unpacked: address_expansions, numex, transliteration) into the toolkit's cache,
unpacks it for build-time street normalization, and hands the archive to
build.py so it travels with the map release as a companion file.
"""

import hashlib
import time
import urllib.request
from pathlib import Path

from mapdata import libpostal, schema

DATA_VERSION = schema.LIBPOSTAL_DATA_VERSION
DATA_ASSET = "libpostal_data.tar.gz"
DATA_SHA256 = "d2ec50587bf3a7e46e18e5dcde32419134266f90774e3956f2c2f90d818ff9a1"
DATA_URL = f"https://github.com/openvenues/libpostal/releases/download/{DATA_VERSION}/{DATA_ASSET}"


def data_archive_path(cache_dir):
    """Where the cached base data archive is kept: beside the extract cache."""
    return Path(cache_dir).parent / "libpostal" / f"{DATA_VERSION}-{DATA_ASSET}"


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(4 << 20):
            h.update(chunk)
    return h.hexdigest()


def fetch_data(cache_dir, log=print, progress=None, cancelled=lambda: False,
               url=DATA_URL, sha256=DATA_SHA256):
    """Return (archive_path, DATA_VERSION), downloading and checking the pinned
    libpostal base data archive if not already cached."""
    path = data_archive_path(cache_dir)
    if path.exists() and _sha256(path) == sha256:
        return path, DATA_VERSION
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    log(f"Libpostal base data {DATA_VERSION}: downloading {url}")
    started = time.monotonic()
    request = urllib.request.Request(url, headers={"User-Agent": "e39maps-toolkit"})
    try:
        with urllib.request.urlopen(request, timeout=60) as resp, open(part, "wb") as out:
            size, done = int(resp.headers.get("Content-Length", 0)), 0
            while chunk := resp.read(1 << 20):
                if cancelled():
                    raise InterruptedError("cancelled")
                out.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, size)
        got = _sha256(part)
        if got != sha256:
            raise ValueError(f"{url}: SHA-256 mismatch ({got}, expected {sha256})")
        part.replace(path)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    log(f"  downloaded {path.stat().st_size / 1e6:.1f} MB in {time.monotonic() - started:.0f} s")
    return path, DATA_VERSION


def prepare(cache_dir, log=print, progress=None, cancelled=lambda: False):
    """Fetch the base data archive and configure mapdata.libpostal to use it
    (unpacked next to the archive). Returns (archive_path, DATA_VERSION)."""
    archive, version = fetch_data(cache_dir, log=log, progress=progress, cancelled=cancelled)
    unpacked_dir = archive.parent / f"{version}-data"
    unpacked = libpostal.unpack_archive(archive, dest_dir=unpacked_dir)
    if libpostal.configure(data_dir=unpacked):
        log(f"Libpostal base data {version} loaded ({unpacked})")
    else:
        log("WARNING: libpostal shared library not found; using built-in normalizer")
    return archive, version
