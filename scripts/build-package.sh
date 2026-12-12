#!/bin/sh
set -eu
umask 022

root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
package=nelko-pm230-cups-driver
version=0.1.0
stage="$root/build/$package"
output="$root/dist/${package}_${version}_all.deb"

rm -rf "$stage"
mkdir -p "$stage/DEBIAN" \
  "$stage/usr/lib/cups/filter" \
  "$stage/usr/lib/cups/backend" \
  "$stage/usr/lib/nelko-pm230" \
  "$stage/usr/share/ppd/nelko" \
  "$stage/usr/share/doc/$package"

cp "$root/packaging/deb/control" "$stage/DEBIAN/control"
cp -a "$root/nelko_ipp" "$stage/usr/lib/nelko-pm230/"
mkdir -p "$stage/usr/lib/nelko-pm230/nelko/discovery"
for source in __init__.py job.py port.py raster.py tspl.py; do
  cp "$root/vendor/nelko-pm230-driver/src/nelko/$source" \
    "$stage/usr/lib/nelko-pm230/nelko/"
done
for source in __init__.py linux.py; do
  cp "$root/vendor/nelko-pm230-driver/src/nelko/discovery/$source" \
    "$stage/usr/lib/nelko-pm230/nelko/discovery/"
done
find "$stage/usr/lib/nelko-pm230" -type d -name __pycache__ \
  -prune -exec rm -rf {} +
install -m 0555 "$root/cups/filter/nelko-pm230-filter" \
  "$stage/usr/lib/cups/filter/"
install -m 0555 "$root/cups/backend/nelko-pm230" \
  "$stage/usr/lib/cups/backend/"
install -m 0644 "$root/cups/ppd/nelko-pm230.ppd" \
  "$stage/usr/share/ppd/nelko/"
install -m 0644 "$root/LICENSE" "$stage/usr/share/doc/$package/LICENSE"
install -m 0644 "$root/vendor/nelko-pm230-driver/LICENSE" \
  "$stage/usr/share/doc/$package/upstream-LICENSE"

mkdir -p "$root/dist"
dpkg-deb --build --root-owner-group "$stage" "$output"
