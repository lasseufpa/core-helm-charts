#!/usr/bin/env bash
# Helm post-renderer: applies small changes that cannot be expressed via chart
# values, keeping the pristine 5g-charts unmodified.
#
# Changes applied here:
#   1. AMF configmap: bind NGAP on the multus 'n2' interface (dev: "eth0" -> "n2").
#      The 2.0.8 chart hardcodes ngap dev and its `customOpen5gsConfig` path
#      renders an invalid ConfigMap, so this is patched on the rendered output.
#   2. WebUI init container image: the 2.0.8 chart hardcodes
#      `bitnami/mongodb:4.4.1-debian-10-r39` (no longer pullable), rewritten to
#      the legacy image used by the rest of the deployment.
#   3. Update strategy of the two NFs that own a STATIC macvlan address (AMF N2,
#      UPF N3): `Recreate`, never `RollingUpdate`. A static address cannot be
#      held by two pods at once, so the default (create-then-remove) wedges the
#      rollout on `failed to set "n2" UP: address already in use` and the
#      Deployment never finishes rolling. See post-render-strategy.py.
#
# Usage (see README):
#   helm install open5gs ... --post-renderer ./post-render.sh
set -o pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"

perl -0pe '
  # 1) AMF: NGAP on the multus n2 interface
  s/(ngap:\n\s*- dev: )"eth0"/${1}"n2"/g;
  # 2) WebUI init container mongodb image
  s{image:[ \t]*bitnami/mongodb:4\.4\.1-debian-10-r39}{image: docker.io/bitnamilegacy/mongodb:5.0.10-debian-11-r3}g;
' | python3 "${DIR}/post-render-strategy.py"
