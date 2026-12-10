#!/usr/bin/env bash
# Helm post-renderer: applies small changes that cannot be expressed via chart
# values, keeping the pristine 5g-charts unmodified.
#
# Changes applied here:
#   1. AMF configmap: bind NGAP on the N2 NAD (the 2.0.8 chart hardcodes
#      `dev: "eth0"`, which is the pod interface).  The 2.0.8 chart cannot
#      express this through values (its `customOpen5gsConfig` path renders an
#      invalid ConfigMap), so it is patched on the rendered output.
#      The socket must live on the SAME address the radios dial: with a wildcard
#      bind the AMF accepted the association but then failed to match it when the
#      next NAS message arrived (`amf_state_operational: Assertion 'gnb'`),
#      restarting the core under a registered UE.  A wildcard is only needed when
#      the radios arrive through a Service, which this runner no longer builds.
#   2. GTP-U is deliberately NOT rewritten: the radios never dial the UPF, they
#      are handed its GTP-U address inside the PDU session from whatever the UPF
#      bound to, so `0.0.0.0` there would advertise an unroutable address.  It
#      keeps binding the `n3` NAD (see runner/render/core.py).
#   3. WebUI init container image: the 2.0.8 chart hardcodes
#      `bitnami/mongodb:4.4.1-debian-10-r39` (no longer pullable), rewritten to
#      the legacy image used by the rest of the deployment.
#   4. Update strategy of the two NFs that own a STATIC macvlan address (AMF N2,
#      UPF N3) in core-L2 mode: `Recreate`, never `RollingUpdate`. A static
#      address cannot be
#      held by two pods at once, so the default (create-then-remove) wedges the
#      rollout on `failed to set "n2" UP: address already in use` and the
#      Deployment never finishes rolling. See post-render-strategy.py.
#
# Usage (see README):
#   helm install open5gs ... --post-renderer ./post-render.sh
set -o pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"

perl -0pe '
  # 1) AMF: NGAP on the N2 NAD (see the header)
  s/ngap:\n(\s*)- dev: "eth0"/ngap:\n${1}- dev: "n2"/g;
  # 2) WebUI init container mongodb image
  s{image:[ \t]*bitnami/mongodb:4\.4\.1-debian-10-r39}{image: docker.io/bitnamilegacy/mongodb:5.0.10-debian-11-r3}g;
' | python3 "${DIR}/post-render-strategy.py"
