"""
Django settings for e39maps project.

Configuration is driven by environment variables so the same code runs in
development and on the (Yocto-built) Raspberry Pi image without editing files
at build time. See README.md for the deployment notes.

For more information on this file, see
https://docs.djangoproject.com/en/5.2/topics/settings/
"""

import glob
import os
from pathlib import Path
from urllib.parse import quote

from django.core.exceptions import ImproperlyConfigured

from mapdata import schema

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name, default=False):
    return os.environ.get(name, "1" if default else "0").lower() in {"1", "true", "yes", "on"}


def env_list(name, default=""):
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


# --- Core ---------------------------------------------------------------

DEBUG = env_bool("DJANGO_DEBUG", default=True)

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
secret_key_file = os.environ.get("DJANGO_SECRET_KEY_FILE")
if not SECRET_KEY and secret_key_file:
    try:
        SECRET_KEY = Path(secret_key_file).read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise ImproperlyConfigured(
            f"Could not read DJANGO_SECRET_KEY_FILE ({secret_key_file}): {exc}"
        ) from exc
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "django-insecure-dev-only-do-not-use-in-production"
    else:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set when DJANGO_DEBUG=0")

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]")

# A development admin account "user:password", created after migrate if it
# doesn't exist yet (core/dev_admin.py). Development defaults to
# admin:e39rpi; production gets none unless set; "" turns it off.
DEV_ADMIN = os.environ.get("DJANGO_DEV_ADMIN", "admin:e39rpi" if DEBUG else "")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

# Trust X-Forwarded-Proto when running behind a reverse proxy.
if env_bool("DJANGO_BEHIND_PROXY", default=False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Enable when the site is served over HTTPS (directly or via a proxy).
if env_bool("DJANGO_HTTPS", default=False):
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True


# --- Applications -------------------------------------------------------

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core",
    "mapdata",
    "pois",
    "api",
    "tiles",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

if not DEBUG:
    # Serves collected static files straight from the app process. Cheap on a
    # Raspberry Pi: no nginx (or extra process) required. In development,
    # Django's own staticfiles handler takes care of it.
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")

ROOT_URLCONF = "e39maps.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "e39maps.wsgi.application"


# --- Databases ----------------------------------------------------------
# Two SQLite databases (see e39maps/routers.py):
# - "default": writable state (users, admin, sessions, user-made POIs).
#   Survives map updates. WAL etc. are set per connection in e39maps/sqlite.py:
#   Django 5.0, the image's version, has no OPTIONS["init_command"].
# - "mapdata": the read-only map database built by the map toolkit, opened
#   in place and immutable (no writes, no -wal/-shm files next to it), so a
#   map update just replaces that one file.
#
# DJANGO_DB_PATH is the old name of DJANGO_STATE_DB_PATH, still accepted.

STATE_DB_PATH = os.environ.get(
    "DJANGO_STATE_DB_PATH", os.environ.get("DJANGO_DB_PATH", BASE_DIR / "db.sqlite3"))
MAP_DB_PATH = Path(os.environ.get(
    "DJANGO_MAP_DB_PATH", BASE_DIR.parent / "output" / "db" / "e39maps-osm.sqlite"))

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": STATE_DB_PATH,
        "OPTIONS": {"timeout": 20},
    },
    "mapdata": {
        "ENGINE": "django.db.backends.sqlite3",
        # Django opens SQLite with uri=True, so a file: URI works here.
        "NAME": f"file:{quote(str(MAP_DB_PATH))}?mode=ro&immutable=1",
    },
}

DATABASE_ROUTERS = ["e39maps.routers.MapDataRouter"]


# --- gRPC API for the HMI (api/, `manage.py run_grpc_server`) -------------

GRPC_BIND = os.environ.get("DJANGO_GRPC_BIND", "0.0.0.0:50051")
GRPC_MAX_WORKERS = int(os.environ.get("DJANGO_GRPC_MAX_WORKERS", "4"))

# Routing (api/routing.py, Valhalla): the routing tiles the map toolkit
# builds with the map database, and Valhalla's tile cache in MB (the tiles
# are memory-mapped; the cache holds decoded tiles).
# Default: beside the map database, under its installed name (the device,
# mapdata.schema.ROUTING_DEVICE_NAME) or else under the name the toolkit
# writes (output/db: e39maps-osm.routing.tar for e39maps-osm.sqlite).
_routing_default = MAP_DB_PATH.parent / schema.ROUTING_DEVICE_NAME
if not _routing_default.exists():
    _routing_default = MAP_DB_PATH.parent / schema.routing_name_for(MAP_DB_PATH.name)
ROUTING_TILES_PATH = Path(os.environ.get("DJANGO_ROUTING_TILES_PATH", _routing_default))
ROUTING_CACHE_MB = int(os.environ.get("DJANGO_ROUTING_CACHE_MB", "64"))

# Address normalization (mapdata/libpostal.py): unpacked libpostal base
# dictionary directory next to the map database (installed by e39maps-data
# and e39maps-mapdb), or the .tar.gz archive beside MAP_DB_PATH in local dev.
LIBPOSTAL_DATA_DIR = Path(os.environ.get(
    "DJANGO_LIBPOSTAL_DATA_DIR", MAP_DB_PATH.parent / "libpostal"))
LIBPOSTAL_ARCHIVE_PATH = Path(os.environ.get(
    "DJANGO_LIBPOSTAL_ARCHIVE_PATH", MAP_DB_PATH.parent / "e39maps-libpostal.tar.gz"))

# Map tiles (tiles/, /tiles/<z>/<x>/<y>.png): a pre-rendered MBTiles file
# (with the map, later), else the on-device cache, else the upstream server.
# DJANGO_TILE_UPSTREAM_URL="" = offline (MBTiles and cache only). OSM's tile
# policy asks for at most 2 connections and caching for at least 7 days.
# A glob: the offline tiles come in several files (each under 2 GiB, the
# size limit of a GitHub release asset).
# Default, like the routing tiles: the installed names (e39maps-tiles-01...)
# or else the toolkit's (e39maps-osm.tiles-01... for e39maps-osm.sqlite).
_tiles_default = str(MAP_DB_PATH.parent / schema.TILES_DEVICE_PATTERN.replace("{:02d}", "*"))
if not glob.glob(_tiles_default):
    _tiles_default = str(MAP_DB_PATH.parent / schema.tiles_name_for(MAP_DB_PATH.name, 0).replace("-00.", "-*."))
TILES_MBTILES_PATH = os.environ.get("DJANGO_TILES_MBTILES_PATH", _tiles_default)
TILE_CACHE_DIR = Path(os.environ.get("DJANGO_TILE_CACHE_DIR", BASE_DIR.parent / "output" / "tile-cache"))
TILE_UPSTREAM_URL = os.environ.get("DJANGO_TILE_UPSTREAM_URL", "https://tile.openstreetmap.org/{z}/{x}/{y}.png")
TILE_UPSTREAM_CONNECTIONS = int(os.environ.get("DJANGO_TILE_UPSTREAM_CONNECTIONS", "2"))
TILE_UPSTREAM_TIMEOUT = float(os.environ.get("DJANGO_TILE_UPSTREAM_TIMEOUT", "10"))
TILE_CACHE_MAX_AGE = int(os.environ.get("DJANGO_TILE_CACHE_MAX_AGE", str(7 * 24 * 3600)))
# Size limit of the tile cache, kept by `manage.py prune_tile_cache` (a
# timer on the device): the oldest-fetched tiles go first.
TILE_CACHE_MAX_MB = int(os.environ.get("DJANGO_TILE_CACHE_MAX_MB", "1024"))
TILE_CLIENT_MAX_AGE = 24 * 3600


# --- Logging ----------------------------------------------------------------
# Everything to stderr, which systemd puts in the journal. Django's default
# only prints to the console with DEBUG on and mails errors otherwise, so on
# the device (DEBUG off, no mail) warnings like "Forbidden (CSRF ...)" and
# even 500 tracebacks went nowhere.

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "plain": {"format": "{levelname} {name}: {message}", "style": "{"},
    },
    "handlers": {
        "stderr": {"class": "logging.StreamHandler", "formatter": "plain"},
    },
    "root": {"handlers": ["stderr"], "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO")},
    "loggers": {
        # Replaces Django's default handlers for "django" (debug-only console,
        # mail_admins); django.server (runserver's request lines) keeps its own.
        "django": {"handlers": ["stderr"], "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO"),
                   "propagate": False},
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# --- Authentication -----------------------------------------------------

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]


# --- Internationalization ----------------------------------------------

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True


# --- Static files -------------------------------------------------------
# `manage.py collectstatic` writes here; WhiteNoise serves it in production.
# Point this at a writable location on the device if the app dir is read-only
# (e.g. /var/lib/e39maps/static).

STATIC_URL = "static/"
STATIC_ROOT = os.environ.get("DJANGO_STATIC_ROOT", BASE_DIR / "staticfiles")

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEBUG
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        ),
    },
}
