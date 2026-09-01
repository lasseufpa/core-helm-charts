#!/usr/bin/env bash
#
# Materialize a COMPLETE Open5GS umbrella chart (subcharts + bitnami
# common/mongodb) into the wrapper's charts/ dir, WITHOUT modifying 5g-charts.
#
# Why: the 5g-charts repo ships the open5gs subcharts as siblings
# (file://../open5gs-amf) and the bitnami deps remotely, so `helm dependency
# build` on the wrapper alone only copies the umbrella (its own deps stay
# unresolved). We stage the umbrella + sibling subcharts, build the umbrella
# there, then drop the complete umbrella into open5gs/charts/open5gs.
# 5g-charts stays byte-for-byte untouched.
#
#   ./build.sh
#   helm install open5gs open5gs/ -n tp-net --post-renderer ./post-render.sh
#
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CHART_SRC="$DIR/5g-charts/charts"
STAGE="$DIR/.build/stage"
WRAPPER="$DIR/open5gs"

if [ ! -d "$CHART_SRC/open5gs" ]; then
  echo "ERROR: 5g-charts not found at $CHART_SRC (is 5g-charts cloned here and on the open5gs-2.0.8 tag?)" >&2
  exit 1
fi

echo "==> Staging 5g-charts open5gs charts (unchanged)..."
rm -rf "$DIR/.build"
mkdir -p "$STAGE"
cp -r "$CHART_SRC/open5gs" "$STAGE/"
for sub in open5gs-amf open5gs-ausf open5gs-bsf open5gs-hss open5gs-mme \
           open5gs-nrf open5gs-nssf open5gs-pcf open5gs-pcrf open5gs-sgwc \
           open5gs-sgwu open5gs-smf open5gs-udm open5gs-udr open5gs-upf \
           open5gs-webui; do
  cp -r "$CHART_SRC/$sub" "$STAGE/"
done

echo "==> Vendoring dependencies (bitnami common/mongodb fetched from repo)..."
helm dependency build "$STAGE/open5gs"

echo "==> Installing complete umbrella into wrapper charts/ ..."
rm -rf "$WRAPPER/charts"
mkdir -p "$WRAPPER/charts"
cp -r "$STAGE/open5gs" "$WRAPPER/charts/open5gs"

echo
echo "Wrapper is ready: $WRAPPER"
echo "Install:"
echo "  helm install open5gs \"$WRAPPER\" -n tp-net --post-renderer \"$DIR/post-render.sh\""

