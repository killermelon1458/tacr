#!/bin/sh
# Copy benchmark sources and the built Kotlin distribution to a remote host (default: gateway).
# The remote layout is ~/tacr-bench/repo/benchmarks; results stay local to each host until collected.
set -eu
REMOTE=${1:-gateway}
HERE=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
ssh -o BatchMode=yes "$REMOTE" 'mkdir -p ~/tacr-bench/repo/benchmarks/kotlin/build'
rsync -a --delete --exclude build --exclude .gradle --exclude .kotlin --exclude results --exclude __pycache__ \
  "$HERE/" "$REMOTE:tacr-bench/repo/benchmarks/"
rsync -a --delete "$HERE/kotlin/build/install/" "$REMOTE:tacr-bench/repo/benchmarks/kotlin/build/install/"
ssh -o BatchMode=yes "$REMOTE" 'sha256sum ~/tacr-bench/repo/benchmarks/kotlin/build/install/tacr-bench/lib/tacr-kotlin-0.1.0-alpha.2.jar'
