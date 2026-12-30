#!/bin/bash
# Run inside Ubuntu (WSL). Takes several hours the first time and several GB of disk.
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
sudo apt-get update
sudo apt-get install -y autoconf automake autopoint bison bzip2 cmake flex g++ g++-multilib gettext git gperf intltool \
  libc6-dev-i386 libgdk-pixbuf2.0-dev libltdl-dev libssl-dev libtool-bin libxml-parser-perl lzip make meson ninja-build \
  openssl p7zip-full patch perl pkg-config python3 python3-mako python3-setuptools ruby unzip wget xz-utils \
  imagemagick inkscape docbook-xsl xsltproc curl
cd ~
curl -fLO http://archive.ubuntu.com/ubuntu/pool/universe/m/mkvtoolnix/mkvtoolnix_104.0.orig.tar.xz
tar xf mkvtoolnix_104.0.orig.tar.xz
python3 "$HERE/patch.py" mkvtoolnix-104.0
cd mkvtoolnix-104.0
./packaging/windows/setup_cross_compilation_env.sh
export PATH="$PATH:$HOME/mxe/usr/bin"
rake -j"$(nproc)"
cp src/mkvtoolnix-gui/mkvtoolnix-gui.exe "$HERE/"
echo "Built: $HERE/mkvtoolnix-gui.exe"
