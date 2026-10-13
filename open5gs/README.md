# Open5GS

Helm chart + override values for deploying the Open5GS 5G Core (with 4G EPS components available but disabled by default).

## Structure

The Open5GS chart itself is **not** forked here. The pristine upstream lives in `5g-charts/` (git tag `open5gs-2.0.8`) and is used as a dependency by a small **wrapper chart** in `open5gs/` that adds our changes:

- `5g-charts/` — pristine Gradiant 5G charts repo (Open5GS umbrella chart at `charts/open5gs`), **never modified**
- `open5gs/` — the wrapper chart you `helm install`:
  - `Chart.yaml` — depends on `file://../5g-charts/charts/open5gs` (`~2.0.8`)
  - `values.yaml` — `multus` NAD params + the full deployment config nested under `open5gs:`
  - `templates/networkattachmentdefinition.yaml` — renders the AMF/UPF NADs (part of the release)
  - `charts/` — GENERATED complete umbrella (subcharts + bitnami deps), gitignored
- `post-render.sh` — Helm post-renderer that fixes the hardcoded AMF NGAP interface and WebUI init image (see below)
- `build.sh` — materializes the complete umbrella into `open5gs/charts/` without touching `5g-charts/`
- `.build/` — temporary staging, gitignored

### What our changes do vs. the 2.0.8 baseline

| Change | How it's applied |
|---|---|
| Multus `NetworkAttachmentDefinition` for AMF N2 and UPF N3 | `open5gs/templates/networkattachmentdefinition.yaml` (driven by `multus.*` in `open5gs/values.yaml`) |
| `k8s.v1.cni.cncf.io/networks` pod annotation | `open5gs.amf.podAnnotations` / `open5gs.upf.podAnnotations` in `open5gs/values.yaml` |
| AMF binds NGAP on `n2` (`ngap.dev`) | `post-render.sh` patches the rendered AMF configmap (the 2.0.8 chart hardcodes it; its `customOpen5gsConfig` path renders an invalid ConfigMap, so it is not used) |
| UPF binds N3 on `n3` (`gtpu.dev`) | `open5gs.upf.config.upf.gtpu.dev: n3` in `open5gs/values.yaml` (chart already supports it via values) |
| WebUI mongodb init image (`bitnami/mongodb:4.4.1…` → `bitnamilegacy/mongodb:5.0.10…`) | `post-render.sh` (hardcoded in the chart template) |

## How it works

The wrapper chart's `Chart.yaml` declares the pristine `open5gs` chart as a local dependency (`file://../5g-charts/charts/open5gs`). Helm, however, requires a chart's dependencies to be present in its `charts/` directory, and `helm dependency build` run on the wrapper alone would only package the umbrella — it does not recurse into the umbrella's own `file://` subchart dependencies (the 16 `open5gs-*` subcharts live as siblings in `5g-charts/charts/`).

So `build.sh` does the dependency resolution properly:

1. Stages `5g-charts/charts/open5gs` + its sibling subcharts into `.build/stage`.
2. Runs `helm dependency build` **on the staged umbrella**, which vendors all 16 subcharts and fetches bitnami `common`/`mongodb` from the repo.
3. Copies the resulting complete umbrella into `open5gs/charts/open5gs`.

`5g-charts/` is never modified — it stays byte-for-byte pristine and remains the single source of truth for the upstream chart.

> **When to re-run `build.sh`:** `open5gs/charts/` is a gitignored build artifact, so you only need to re-run `build.sh` when (1) `open5gs/charts/` is missing (fresh clone / clean workspace / deleted), or (2) you switch the `5g-charts/` checkout to a different tag to upgrade the base. Regular `helm install` / `helm upgrade` / `helm uninstall` cycles read the existing `open5gs/charts/` and do not require it.

## Install

Helm requires chart dependencies vendored into a `charts/` dir, which we refuse to create inside `5g-charts/`. `build.sh` stages the 5g-charts open5gs charts, runs `helm dependency build` there, and drops the complete umbrella into `open5gs/charts/` (5g-charts stays byte-for-byte untouched; bitnami `common`/`mongodb` are fetched from the repo).

```bash
# 1. Vendor the complete umbrella into open5gs/charts/ (5g-charts NOT modified)
./build.sh

# 2. Install the wrapper (NADs are part of this release, no separate apply needed)
helm upgrade --install open5gs open5gs/ -n core --create-namespace \
  --post-renderer ./post-render.sh \
  --wait --wait-for-jobs --timeout 15m
```

From the repo root (`/home/k8s-admin/kauan/core-helm-charts`):

```bash
cd open5gs && ./build.sh
helm upgrade --install open5gs open5gs/open5gs -n core --create-namespace \
  --post-renderer open5gs/post-render.sh \
  --wait --wait-for-jobs --timeout 15m
```

## Uninstall

Remove the release — deployments, services, the chart-managed `open5gs-mongodb` PVC, **and the Multus NADs** (they are part of the release):

```bash
helm uninstall open5gs -n core
```

> **Note:** `helm uninstall` deletes the `open5gs-mongodb` PVC created by the chart, so MongoDB data is wiped. If you want to keep the data across re-installs, the PVC must be protected (e.g., add `helm.sh/resource-policy: keep` to the mongodb persistence annotations) or backed up before uninstalling.

## Notes

- **MongoDB storage**: The chart's `mongodb` subchart (architecture `standalone`) creates its own `PersistentVolumeClaim` named `<release>-mongodb` with `storageClassName: local-path` and `8Gi`. No external PVC/PV manifests are required — do not apply `mongodb-pvc-local-path.yaml` or `open5gs-pv-pvc.yaml` from the old repo.
- **Subscribers**: The wrapper's `subscriberJob` values contain the four
  original subscribers plus a compact range (`startImsi` + `count`) for the
  360 UERANSIM subscribers (`001010000000200`–`001010000000559`). The wrapper
  renders a Kubernetes Job that waits for MongoDB and submits the subscribers
  in one ordered bulk write; the pristine `5g-charts` dependency is not
  modified. The write inserts only missing IMSIs and leaves existing subscriber
  credentials and SQN unchanged. A hash of the Job configuration is part of its
  name, so a subscriber configuration change creates a new reconciliation Job.
  Use `--wait --wait-for-jobs` so Helm only returns after registration finishes.
- **Networking**: the wrapper renders static-IP Multus networks for the AMF N2 and UPF N3 (addresses configured in `open5gs/values.yaml` under `multus.*`); the values reference them via `podAnnotations` and the N2/N3 interface config.
- **UE data plane (NAT)**: UEs get IPv4s from the UE-IP pool (DNN and pool are configured in the SMF/UPF `values.yaml`), and the UPF NATs them out via `ogstun`→`eth0` (`enableNAT: true`). For **downlink** (internet replies) to reach the UE, the RAN must advertise a reachable N3 `ext_addr` (not `0.0.0.0`) — see `ran-helm-charts/ocudu-gnb/README.md` (“N2/N3 overrides”).
- **Network mode (Mininet vs direct)**: the core supports the same two topologies as the gNB NAD files in `ran-helm-charts/ocudu-gnb/`, selected with `multus.mode` in `open5gs/values.yaml`:
  - `mininet` (default): the AMF/UPF NADs add routes to the Mininet subnets (defined in `multus.mininetRoutes`) — used with `ocudu-nads-mininet.yaml`.
  - `direct`: no Mininet routes — the gNB sits directly on the core subnets — used with `ocudu-nads.yaml`.
  To switch: set `multus.mode` (or `helm upgrade ... --set multus.mode=direct`), then recreate the AMF/UPF pods so the CNI reapplies the interfaces: `kubectl rollout restart deploy/open5gs-amf deploy/open5gs-upf -n core`.
- **Upgrading the base**: to move to a newer 5g-charts tag, checkout the tag in `5g-charts/`, re-run `./build.sh`, and re-verify the overrides in `open5gs/values.yaml` still match.
