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
- `post-render.sh` — Helm post-renderer that fixes the hardcoded AMF NGAP interface and WebUI init image, and gives the static-address NFs a `Recreate` update strategy (see below)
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
| AMF/UPF update strategy = `Recreate` | `post-render-strategy.py`, invoked by `post-render.sh` — a static macvlan address cannot be held by two pods at once, so the default `RollingUpdate` wedges every roll on `failed to set "n2" UP: address already in use` |

### N2/N3 addresses are scenario data, not chart data

One core is one NF set, so a scenario with **several cores** needs several
**distinct** AMF/UPF address pairs, and every radio that points at a core must
be configured with that core's address. The wrapper chart therefore ships **no
address defaults**: `multus.amf.{master,ipAdd,netmask}` and
`multus.upf.{master,ipAdd,netmask}` are required, and `helm template` fails with
a named error when they are missing rather than reusing another core's (or
another site's) address. The runner renders one block per core
(`runner/render/core.py`); the per-core MACs are derived from the address so a
recreated pod keeps the same IP↔MAC pair.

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

# 2. Install the wrapper (NADs are part of this release, no separate apply needed).
#    The N2/N3 addresses are REQUIRED -- the chart ships none, because each core
#    in a multi-core scenario has its own. A scenario deploy gets them from the
#    runner (`runner/render/core.py`); a hand install passes them here.
helm upgrade --install open5gs open5gs/ -n core --create-namespace \
  --post-renderer ./post-render.sh \
  --set multus.amf.master=ens18 --set multus.amf.ipAdd=172.21.6.94 --set multus.amf.netmask=22 \
  --set multus.upf.master=eno1  --set multus.upf.ipAdd=172.21.8.95 --set multus.upf.netmask=22 \
  --wait --wait-for-jobs --timeout 15m
```

From the repo root (`/home/k8s-admin/kauan/core-helm-charts`):

```bash
cd open5gs && ./build.sh
helm upgrade --install open5gs open5gs/open5gs -n core --create-namespace \
  --post-renderer open5gs/post-render.sh \
  --set multus.amf.master=ens18 --set multus.amf.ipAdd=172.21.6.94 --set multus.amf.netmask=22 \
  --set multus.upf.master=eno1  --set multus.upf.ipAdd=172.21.8.95 --set multus.upf.netmask=22 \
  --wait --wait-for-jobs --timeout 15m
```

## Uninstall

Remove the release — deployments, services, the chart-managed `open5gs-mongodb` PVC, **and the Multus NADs** (they are part of the release):

```bash
helm uninstall open5gs -n core
```

> **Note:** `helm uninstall` deletes the `open5gs-mongodb` PVC created by the chart, so MongoDB data is wiped. If you want to keep the data across re-installs, the PVC must be protected (e.g., add `helm.sh/resource-policy: keep` to the mongodb persistence annotations) or backed up before uninstalling.

## Network slicing (SST 1/2/3)

The deployment serves three slices — SST 1, 2 and 3 — all with the **default SD**
("no SD" = `0xffffff`), which is what the gNB/UEs use. The S-NSSAIs must agree in
all of these places:

| Where | What |
| --- | --- |
| `open5gs.amf.config.plmnList[].s_nssai` | S-NSSAIs the AMF serves (`amf.plmn_support`) |
| `open5gs.nssf.config.nsiList` | One NSI per S-NSSAI (`nssf.nsi`) |
| `subscriberJob.slices` | S-NSSAIs each subscriber is subscribed to |
| `ran-helm-charts/ocudu-gnb/values.yaml` | `tai_slice_support_list` and `cell_cfg.slicing` (non-O1) / `o1Config` (O1) |

Each `subscriberJob.slices` entry is provisioned as one `slice[]` document with
its own copy of the subscriber's DNN session (Open5GS looks the session up by
S-NSSAI + DNN). Exactly one entry must set `default_indicator: true`; the Job
fails fast otherwise. A per-subscriber `slices` list replaces the default for
that IMSI and follows the same rules.

### Per-subscriber overrides

`subscriberJob.slices` is the **default** subscription, provisioned to the
subscribers generated from `range`. Those are insert-only, so they keep that
subscription once created.

An entry under `subscriberJob.individualSubscribers` may instead declare its own
`slices` and `dnns` lists. Such a subscriber is **reconciled** on every Job run:
the Job `$set`s its `slice` array, so re-running `helm upgrade` after editing
`values.yaml` is all that is needed to move it to another slice (a new Job is
created because the Job name is a hash of the `subscriberJob` values).
Everything else — credentials, SQN, AMBR and the session list of an existing
IMSI — remains `$setOnInsert`-only, and subscribers *without* an explicit list
are never modified once they exist.

Keep the default data DNN **first** in every subscriber: when a UE omits the DNN
IE the AMF substitutes the first subscribed session name (`gmm-handler.c`, the
branch taken when the DNN is not present), so the first entry defines the session
such a UE obtains. For the same reason, seeing a DNN in the SMF log is not proof
that the UE asked for it.

Beware the misleading name of the 5GMM cause 27 warning
`DNN Not Supported OR Not Subscribed in the Slice`: Open5GS raises it from
`src/amf/gmm-handler.c` (`gmm_handle_ul_nas_transport`) both when **no
subscribed slice S-NSSAI matches the requested one** (the comparison covers SST
*and* SD, and a slice entry without `sd` carries the default SD `0xffffff`) and
when a matching slice has **no session with the requested DNN**. A UE can hit it
for a slice it is not subscribed to *or* for a DNN that slice does not carry.

Only **accepted** requests are logged, and the AMF does not log the DNN of a
rejected one, so a cause 27 loop has to be diagnosed indirectly: subscribe the
candidate S-NSSAI/DNN temporarily, read the accepted-session line
(`UE SUPI[...] DNN[...] S-NSSAI[...]`), then narrow the subscription back to what
is actually needed.

A DNN subscribed here also needs an entry in `open5gs.smf.config.subnetList`:
**the SMF advertises exactly the DNNs of its own subnet list to the NRF**, so
without one the AMF accepts the session and then cannot discover an SMF for that
DNN (`(NF discover) No [nsmf-pdusession]`). One subnet serves exactly one DNN, so
every DNN needs its own pool (see below).

For any other IMSI that is already in the DB and has no explicit list, update it
by hand — this **writes** to the live subscriber DB (check the count first):

```bash
# read-only: how many existing subscribers lack SST 2/3
kubectl -n core exec deploy/open5gs-mongodb -- mongosh "mongodb://localhost/open5gs" \
  --quiet --eval 'print(db.subscribers.countDocuments({"slice.sst": {$nin: [2, 3]}}))'
```

```bash
# read-write: add the missing slices, cloning the subscriber's default session
kubectl -n core exec deploy/open5gs-mongodb -- mongosh "mongodb://localhost/open5gs" --quiet --eval '
db.subscribers.find({"slice.sst": {$nin: [2, 3]}}).forEach(function (subscriber) {
  const base = subscriber.slice.find((s) => s.default_indicator === true) || subscriber.slice[0];
  [2, 3].forEach(function (sst) {
    if (subscriber.slice.some((s) => s.sst === sst)) return;
    subscriber.slice.push({
      sst: sst,
      default_indicator: false,
      session: base.session.map((session) => Object.assign({}, session, {_id: new ObjectId()})),
      _id: new ObjectId()
    });
  });
  db.subscribers.updateOne({_id: subscriber._id}, {$set: {slice: subscriber.slice}});
});'
```

One IP pool per **DNN**, not per slice: `oai-1` uses `10.45.0.0/16` and `ims`
uses `10.46.0.0/16`, both listed in `open5gs.smf.config.subnetList` and
`open5gs.upf.config.subnetList`. One `addr` cannot serve two DNNs, and a missing
entry makes the session fail (see above). In the UPF each subnet needs its
**own device** — `ogstun` and `ogstun2` — because the chart's entrypoint rejects
a repeated `createDev` device ("already exists … set `createDev: false`"), which
makes the container exit 1. To split the pools per *slice* instead, add
`sst`/`sd` to the same entries with a distinct `addr` each.

## Notes

- **MongoDB storage**: The chart's `mongodb` subchart (architecture `standalone`) creates its own `PersistentVolumeClaim` named `<release>-mongodb` with `storageClassName: local-path` and `8Gi`. No external PVC/PV manifests are required — do not apply `mongodb-pvc-local-path.yaml` or `open5gs-pv-pvc.yaml` from the old repo.
- **Subscribers**: The wrapper's `subscriberJob` values contain an explicit list
  of subscribers plus a compact `range` (`startImsi` + `count`). The wrapper
  renders a Kubernetes Job that waits for MongoDB and submits the subscribers
  in one ordered bulk write; the pristine `5g-charts` dependency is not
  modified. The write inserts only missing IMSIs and leaves existing subscriber
  credentials and SQN unchanged — the exception is the `slice` array of the
  subscribers that declare an explicit `slices` list, which is reconciled on
  every run. A hash of the Job configuration is part of its name, so a
  subscriber configuration change creates a new reconciliation Job.
  Use `--wait --wait-for-jobs` so Helm only returns after registration finishes.
  Every subscriber is provisioned with the S-NSSAIs listed in
  `subscriberJob.slices` — see [Network slicing](#network-slicing-sst-123) for
  the consistency rules and for extending already-provisioned subscribers.
- **Networking**: the wrapper renders static-IP Multus networks for the AMF N2 and UPF N3 (addresses configured in `open5gs/values.yaml` under `multus.*`); the values reference them via `podAnnotations` and the N2/N3 interface config.
- **UE data plane (NAT)**: UEs get IPv4s from the UE-IP pool (DNN and pool are configured in the SMF/UPF `values.yaml`), and the UPF NATs them out via `ogstun`→`eth0` (`enableNAT: true`) — the `ims` pool uses its own `ogstun2`. For **downlink** (internet replies) to reach the UE, the RAN must advertise a reachable N3 `ext_addr` (not `0.0.0.0`) — see `ran-helm-charts/ocudu-gnb/README.md` (“N2/N3 overrides”).
- **Restarting a core NF changes its pod IP — restart the dependants too.** The
  NFs cache the peers they discovered, so after `kubectl rollout restart` of one
  NF the others keep dialling the *old* address and you get a mix of
  `Failed to connect to <ip> port 7777: No route to host` (SBI, e.g. AMF→SMF) and
  `Retry to association with peer <ip>:8805 failed` (PFCP, SMF→UPF) — the latter
  aborts every new session immediately after creation, so sessions appear and
  vanish. Restart in dependency order — **UPF, then SMF, then AMF/NSSF** — or
  restart the whole set. Diagnose with
  `kubectl -n core get pods -o custom-columns=NAME:.metadata.name,IP:.status.podIP`
  and `kubectl -n core logs deploy/open5gs-amf | grep "No route to host"`.
- **UE simulators may need a nudge after a core restart.** A UE simulator can
  keep reporting its PDU session as active with the address it held before the
  restart, so it never re-establishes the session the core lost: the UEs keep
  re-registering while the SMF/UPF hold no session for them. Restart the UE pods
  (or deregister the UEs) to restore the user plane.
- **Network mode (Mininet vs direct)**: the core supports the same two topologies as the gNB NAD files in `ran-helm-charts/ocudu-gnb/`, selected with `multus.mode` in `open5gs/values.yaml`:
  - `mininet` (default): the AMF/UPF NADs add routes to the Mininet subnets (defined in `multus.mininetRoutes`) — used with `ocudu-nads-mininet.yaml`.
  - `direct`: no Mininet routes — the gNB sits directly on the core subnets — used with `ocudu-nads.yaml`.
  To switch: set `multus.mode` (or `helm upgrade ... --set multus.mode=direct`), then recreate the AMF/UPF pods so the CNI reapplies the interfaces: `kubectl rollout restart deploy/open5gs-amf deploy/open5gs-upf -n core`.
- **Upgrading the base**: to move to a newer 5g-charts tag, checkout the tag in `5g-charts/`, re-run `./build.sh`, and re-verify the overrides in `open5gs/values.yaml` still match.
