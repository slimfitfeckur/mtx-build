#!/usr/bin/env bash
# Builds mkvtoolnix-gui.exe (Windows) on Ubuntu 24.04. Keep the two Python files beside this one.
set -euo pipefail
ROOT="$(dirname "$(readlink -f "$0")")"
cd "$ROOT"

VERSION=104.0
SRC="mkvtoolnix-$VERSION"
export LOGFILE="${LOGFILE:-$ROOT/build.log}"
SUDO=""
[ "$(id -u)" -eq 0 ] || SUDO=sudo

$SUDO apt-get update
$SUDO apt-get install -y \
  autoconf automake autopoint bison bzip2 cmake flex g++ g++-multilib gettext git gperf intltool libc6-dev-i386 \
  libgdk-pixbuf-2.0-dev libltdl-dev libssl-dev libtool-bin libxml-parser-perl lzip make meson ninja-build openssl \
  p7zip-full patch perl pkg-config python3 python-is-python3 python3-mako python3-setuptools ruby rake unzip wget \
  xz-utils imagemagick inkscape docbook-xsl xsltproc curl \
  libgl-dev libgl1-mesa-dev libegl1-mesa-dev libopengl-dev llvm-18-dev libclang-18-dev libclang-cpp18-dev clang-18

rm -rf "$SRC"
curl -fsSLO "http://archive.ubuntu.com/ubuntu/pool/universe/m/mkvtoolnix/mkvtoolnix_$VERSION.orig.tar.xz"
tar xf "mkvtoolnix_$VERSION.orig.tar.xz"
python3 patch.py "$SRC"

# Keep the saved MXE files, and skip Git commands that cannot work on a downloaded archive.
sed -i -e 's#git reset --hard origin/master#true#' -e '/git submodule/d' \
  "$SRC/packaging/windows/setup_cross_compilation_env.sh"

# Point Qt at LLVM 18. This file exists only once MXE has been downloaded.
QTTOOLS="$HOME/mxe/src/qt/qt6/qt6-qttools.mk"
LLVM=/usr/lib/llvm-18/lib/cmake
if [ -f "$QTTOOLS" ] && ! grep -q DClang_DIR "$QTTOOLS"; then
  sed -i "s|qdoc}=ON|qdoc}=ON -DLLVM_DIR=$LLVM/llvm -DClang_DIR=$LLVM/clang|" "$QTTOOLS"
fi

cd "$SRC"
./packaging/windows/setup_cross_compilation_env.sh

# The setup script carries on when configure fails, so check here.
if [ ! -f build-config ]; then
  tail -n 40 "$LOGFILE"
  echo "MKVToolNix configuration failed." >&2
  exit 1
fi

export PATH="$PATH:$HOME/mxe/usr/bin"
rake -j2 2>&1 | tee -a "$LOGFILE"
cp src/mkvtoolnix-gui/mkvtoolnix-gui.exe "$ROOT/"
echo "Built $ROOT/mkvtoolnix-gui.exe"
