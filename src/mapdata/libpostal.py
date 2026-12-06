"""Thin ctypes binding to libpostal's address normalizer (expand_address).

Uses only libpostal's base dictionary data (~10 MB compressed, ~25 MB unpacked:
address_expansions, numex, transliteration) and passes explicit languages so
the 95 MB language classifier and 1.8 GB parser models are never loaded. This
keeps the memory footprint small enough for both Raspberry Pi 4 and Pi Zero.

Plain Python (standard library only): shared by the map toolkit (build time)
and the Django/gRPC backend (query time).
"""

import atexit
import ctypes
import ctypes.util
import hashlib
import logging
import os
import shutil
import tarfile
import tempfile
import threading
from pathlib import Path

log = logging.getLogger(__name__)

# Address component bitmask (from libpostal.h).
ADDRESS_NONE = 0
ADDRESS_ANY = 1 << 0
ADDRESS_NAME = 1 << 1
ADDRESS_HOUSE_NUMBER = 1 << 2
ADDRESS_STREET = 1 << 3
ADDRESS_UNIT = 1 << 4
ADDRESS_LEVEL = 1 << 5
ADDRESS_STAIRCASE = 1 << 6
ADDRESS_ENTRANCE = 1 << 7
ADDRESS_CATEGORY = 1 << 8
ADDRESS_NEAR = 1 << 9
ADDRESS_TOPONYM = 1 << 13
ADDRESS_POSTAL_CODE = 1 << 14
ADDRESS_PO_BOX = 1 << 15
ADDRESS_ALL = (1 << 16) - 1

DEFAULT_LANGUAGES = ("en", "fr")


class _NormalizeOptions(ctypes.Structure):
    _fields_ = [
        ("languages", ctypes.POINTER(ctypes.c_char_p)),
        ("num_languages", ctypes.c_size_t),
        ("address_components", ctypes.c_uint16),
        ("latin_ascii", ctypes.c_bool),
        ("transliterate", ctypes.c_bool),
        ("strip_accents", ctypes.c_bool),
        ("decompose", ctypes.c_bool),
        ("lowercase", ctypes.c_bool),
        ("trim_string", ctypes.c_bool),
        ("drop_parentheticals", ctypes.c_bool),
        ("replace_numeric_hyphens", ctypes.c_bool),
        ("delete_numeric_hyphens", ctypes.c_bool),
        ("split_alpha_from_numeric", ctypes.c_bool),
        ("replace_word_hyphens", ctypes.c_bool),
        ("delete_word_hyphens", ctypes.c_bool),
        ("delete_final_periods", ctypes.c_bool),
        ("delete_acronym_periods", ctypes.c_bool),
        ("drop_english_possessives", ctypes.c_bool),
        ("delete_apostrophes", ctypes.c_bool),
        ("expand_numex", ctypes.c_bool),
        ("roman_numerals", ctypes.c_bool),
    ]


_lock = threading.Lock()
_lib = None
_data_dir = None
_atexit_registered = False


def has_data(path):
    """True when path is an unpacked libpostal base data directory."""
    if not path:
        return False
    p = Path(path)
    return (p / "address_expansions" / "address_dictionary.dat").is_file()


def _load_library():
    global _lib
    if _lib is not None:
        return _lib
    candidates = []
    env_lib = os.environ.get("LIBPOSTAL_LIBRARY")
    if env_lib:
        candidates.append(env_lib)
    candidates.extend(("libpostal.so.1", "libpostal.so"))
    found = ctypes.util.find_library("postal")
    if found and found not in candidates:
        candidates.append(found)
    for name in candidates:
        try:
            lib = ctypes.CDLL(name)
        except OSError:
            continue
        lib.libpostal_setup_datadir.argtypes = [ctypes.c_char_p]
        lib.libpostal_setup_datadir.restype = ctypes.c_bool
        lib.libpostal_teardown.argtypes = []
        lib.libpostal_teardown.restype = None
        lib.libpostal_get_default_options.argtypes = []
        lib.libpostal_get_default_options.restype = _NormalizeOptions
        lib.libpostal_expand_address.argtypes = [
            ctypes.c_char_p, _NormalizeOptions, ctypes.POINTER(ctypes.c_size_t),
        ]
        lib.libpostal_expand_address.restype = ctypes.POINTER(ctypes.c_char_p)
        lib.libpostal_expand_address_root.argtypes = [
            ctypes.c_char_p, _NormalizeOptions, ctypes.POINTER(ctypes.c_size_t),
        ]
        lib.libpostal_expand_address_root.restype = ctypes.POINTER(ctypes.c_char_p)
        lib.libpostal_expansion_array_destroy.argtypes = [
            ctypes.POINTER(ctypes.c_char_p), ctypes.c_size_t,
        ]
        lib.libpostal_expansion_array_destroy.restype = None
        _lib = lib
        return _lib
    return None


def _file_tag(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()[:16]


def unpack_archive(archive_path, dest_dir=None):
    """Unpack a libpostal base data .tar.gz archive safely and return the
    unpacked directory. Reuses an already-unpacked directory when dest_dir is
    not given (keyed by the archive's SHA-256)."""
    archive_path = Path(archive_path)
    if dest_dir is None:
        cache_base = Path(os.environ.get("XDG_CACHE_HOME") or tempfile.gettempdir()) / "e39maps-libpostal"
        dest = cache_base / _file_tag(archive_path)
    else:
        dest = Path(dest_dir)
    if has_data(dest):
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".{dest.name}.", dir=dest.parent))
    try:
        with tarfile.open(archive_path, "r:gz") as tf:
            root = tmp.resolve()
            for member in tf.getmembers():
                if not (member.isfile() or member.isdir()):
                    continue
                target = (tmp / member.name).resolve()
                if target != root and root not in target.parents:
                    raise ValueError(f"unsafe path in libpostal archive: {member.name}")
            tf.extractall(tmp, filter="data")
        if not has_data(tmp):
            raise ValueError(f"{archive_path} doesn't contain libpostal base data")
        if dest.exists():
            shutil.rmtree(dest)
        os.replace(tmp, dest)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return dest


def configure(data_dir=None, archive=None):
    """Initialize libpostal's base data from data_dir (unpacked), else archive
    (.tar.gz, unpacked into cache), else LIBPOSTAL_DATA_DIR. Returns True when
    libpostal is ready to use, False if the library or data isn't available."""
    global _data_dir, _atexit_registered
    target = None
    if data_dir and has_data(data_dir):
        target = Path(data_dir).resolve()
    elif archive and Path(archive).is_file():
        target = unpack_archive(archive).resolve()
    else:
        env_dir = os.environ.get("LIBPOSTAL_DATA_DIR")
        if env_dir and has_data(env_dir):
            target = Path(env_dir).resolve()
    if target is None:
        return False

    with _lock:
        if _data_dir == target and _lib is not None:
            return True
        lib = _load_library()
        if lib is None:
            log.warning("libpostal shared library not found; falling back to built-in normalizer")
            return False
        if _data_dir is not None:
            lib.libpostal_teardown()
            _data_dir = None
        if not lib.libpostal_setup_datadir(os.fsencode(str(target))):
            log.warning("libpostal_setup_datadir(%s) failed", target)
            return False
        _data_dir = target
        if not _atexit_registered:
            atexit.register(teardown)
            _atexit_registered = True
        return True


def teardown():
    global _data_dir
    with _lock:
        if _lib is not None and _data_dir is not None:
            _lib.libpostal_teardown()
            _data_dir = None


def data_dir():
    return _data_dir


def available():
    """True when libpostal is initialized (lazily configures from
    LIBPOSTAL_DATA_DIR if set)."""
    if _data_dir is not None and _lib is not None:
        return True
    env_dir = os.environ.get("LIBPOSTAL_DATA_DIR")
    if env_dir and has_data(env_dir):
        return configure(data_dir=env_dir)
    return False


def expand(text, languages=DEFAULT_LANGUAGES, components=ADDRESS_STREET, root=False,
           delete_word_hyphens=False, replace_word_hyphens=True):
    """Return libpostal's normalized expansions for text (deduplicated, order
    kept). Raises RuntimeError if libpostal isn't configured."""
    if not text or not text.strip():
        return []
    if not available():
        raise RuntimeError("libpostal isn't configured")
    encoded = text.encode("utf-8")
    lang_bytes = [lang.encode("ascii") for lang in languages]
    lang_arr = (ctypes.c_char_p * len(lang_bytes))(*lang_bytes)

    with _lock:
        if _lib is None or _data_dir is None:
            raise RuntimeError("libpostal isn't configured")
        opts = _lib.libpostal_get_default_options()
        opts.languages = lang_arr
        opts.num_languages = len(lang_bytes)
        opts.address_components = components
        opts.replace_word_hyphens = replace_word_hyphens
        opts.delete_word_hyphens = delete_word_hyphens
        n = ctypes.c_size_t(0)
        fn = _lib.libpostal_expand_address_root if root else _lib.libpostal_expand_address
        ptr = fn(encoded, opts, ctypes.byref(n))
        if not ptr:
            return []
        try:
            seen = set()
            out = []
            for i in range(n.value):
                s = ptr[i].decode("utf-8", errors="replace").strip()
                if s and s not in seen:
                    seen.add(s)
                    out.append(s)
            return out
        finally:
            _lib.libpostal_expansion_array_destroy(ptr, n)
