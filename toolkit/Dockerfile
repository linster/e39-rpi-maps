# The map toolkit's runtime, pinned: Python 3.12, Tk, ssh, pyosmium,
# pyvalhalla at the versions in requirements.txt (Valhalla frozen to the
# backend's and the image's version), and libpostal (shared library only;
# base dictionary data is downloaded/cached by libpostal_data.py and bundled
# with each map release). The toolkit's code isn't copied in:
# map-toolkit-container.sh mounts the repository, so edits need no rebuild;
# only a change to requirements.txt or this file does (the image tag is a
# hash of both).
#
# Works with podman and docker; built and run by toolkit/map-toolkit-container.sh.

# Build libpostal's shared library only (no data download, no CLI/training tools).
FROM docker.io/library/python:3.12-slim-bookworm AS libpostal-builder
ARG LIBPOSTAL_REV=25099c506612b34b23b1bfe286ca6321fcf06f35
RUN apt-get -o Acquire::Retries=5 update \
 && apt-get install -y --no-install-recommends \
        build-essential autoconf automake libtool pkg-config curl ca-certificates \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /tmp/libpostal
RUN curl -fsSL "https://github.com/openvenues/libpostal/archive/${LIBPOSTAL_REV}.tar.gz" \
    | tar -xz --strip-components=1 \
 && ./bootstrap.sh \
 && EXTRA=""; case "$(uname -m)" in aarch64|arm64) EXTRA="--disable-sse2" ;; esac \
 && ./configure --disable-data-download --disable-static --prefix=/usr/local $EXTRA \
 && make -C src -j"$(nproc)" libpostal.la \
 && make -C src install-libLTLIBRARIES DESTDIR=/out

# Debian bookworm: glibc 2.36, new enough for pyvalhalla's manylinux_2_28
# wheel; Python 3.12 for its cp312 wheel.
FROM docker.io/library/python:3.12-slim-bookworm

COPY --from=libpostal-builder /out/usr/local/lib/libpostal.so* /usr/local/lib/
RUN ldconfig

# tk: the Tcl/Tk libraries for tkinter (the window); fonts for it;
# openssh-client + sshpass: live swap over ssh/scp (root has an empty
# password on development images); git: the toolkit records the maps repo's
# version in the map database; osmium-tool: clips and merges the extracts
# for the raster tile renderer's import.
RUN apt-get -o Acquire::Retries=5 update \
 && apt-get install -y --no-install-recommends tk fonts-dejavu-core openssh-client sshpass git osmium-tool \
 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /opt/e39maps-toolkit/requirements.txt
RUN pip install --no-cache-dir -r /opt/e39maps-toolkit/requirements.txt \
 && python -c "import ctypes, valhalla, osmium, shapely, tkinter; ctypes.CDLL('libpostal.so.1'); print('pyvalhalla', valhalla.__version__, 'shapely', shapely.__version__, 'libpostal ok')"

# The mounted repository is owned by the host user, not by whoever runs in
# the container: let git read it anyway.
RUN git config --system --add safe.directory '*'

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT ["python", "-m", "e39maps_toolkit"]
