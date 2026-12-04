#!/bin/sh
# Usage: driver-tests/run.sh /path/to/libsigrok (configured, with config.h)
set -e
SR=${1:?path to the libsigrok tree}
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=$(mktemp -d)
trap 'rm -rf "$OUT"' EXIT
python3 -B "$HERE/gen_cases.py" > "$OUT/cases.txt"
# The dependency include paths libsigrok's configure found (hidapi, libftdi, ...).
DEPS=$(sed -n 's/^LIBSIGROK_CFLAGS = //p' "$SR/Makefile")
cc -std=c11 -Wall -Wextra -O2 -I"$SR" -I"$SR/include" -I"$SR/src" -I"$SR/src/hardware/hantek-6xx4" \
	$DEPS \
	-o "$OUT/test_protocol" "$HERE/test_protocol.c" "$SR/src/hardware/hantek-6xx4/protocol.c" \
	$(pkg-config --libs glib-2.0 libusb-1.0) -lm
"$OUT/test_protocol" "$OUT/cases.txt"
