FROM debian:bookworm-slim

# Install uv from the official Astral image
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# Install system dependencies for Qt6 + CLI search tools used by AI extensions
RUN apt-get update && export DEBIAN_FRONTEND=noninteractive \
    && apt-get -y install --no-install-recommends \
        ca-certificates \
        curl \
        git \
        openssh-client \
        ripgrep \
        fd-find \
        libegl1 \
        libgl1 \
        libglib2.0-0 \
        libdbus-1-3 \
        libfontconfig1 \
        libxkbcommon0 \
        libxkbcommon-x11-0 \
        libxcb-cursor0 \
        libxcb-icccm4 \
        libxcb-image0 \
        libxcb-keysyms1 \
        libxcb-randr0 \
        libxcb-render-util0 \
        libxcb-shape0 \
        libxcb-xinerama0 \
        libxcb-xfixes0 \
        libxcb-xkb1 \
        libwayland-client0 \
        libwayland-cursor0 \
        libwayland-egl1 \
        x11-apps \
        x11-utils \
        x11-xserver-utils \
        xauth \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Configure uv to store managed Python builds globally and copy files cleanly
ENV UV_PYTHON_INSTALL_DIR=/opt/python
ENV UV_LINK_MODE=copy

# Install Python 3.14 via uv
RUN uv python install 3.14