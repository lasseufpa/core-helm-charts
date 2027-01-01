# Core Helm Charts

Helm charts and tooling for deploying the 5G Core on Kubernetes. Currently this
repo covers **Open5GS** (`open5gs/`); the OAI 5G Core (`oai-5g-core/`) is not
covered here yet.

## Structure

- `open5gs/` — Open5GS 5G Core (5G SA, MongoDB, subscriber provisioning, Multus N2/N3):
  - `open5gs/open5gs/` — the **wrapper chart** you `helm install` (adds the Multus NADs + our config on top of the pristine upstream)
  - `open5gs/5g-charts/` — the **pristine Gradiant 5G charts** repo (tag `open5gs-2.0.8`), used as the base, **never modified**
  - `open5gs/build.sh` — vendors the complete chart + dependencies into `open5gs/open5gs/charts/`
  - `open5gs/post-render.sh` — Helm post-renderer (patches the AMF NGAP interface and the WebUI init image, and sets the static-address NFs to `Recreate`)
  - `open5gs/open5gs/values.yaml` — deployment configuration (network functions, subscribers, Multus mode). It carries **no** NAD addresses: `multus.{amf,upf}.{master,ipAdd,netmask,mac}` are required, because each core in a multi-core scenario needs its own.

See [`open5gs/README.md`](open5gs/README.md) for full details on the wrapper design.

---

## Deploy Open5GS (5G Core)

### Prerequisites

- `helm` (v3) and `kubectl`
- Multus CNI installed (used for the AMF N2 / UPF N3 static-IP interfaces)
- Target namespace exists (`core` in the examples)

### Install

```bash
# 1) Vendor the complete umbrella into open5gs/open5gs/charts/ (5g-charts untouched)
cd open5gs && ./build.sh && cd ..

# 2) Install the core (NADs are part of the release)
# The chart ships no NAD addresses (one address per core, so a multi-core
# scenario has several). The runner renders them; a hand install passes them:
helm install open5gs open5gs/open5gs -n core --post-renderer open5gs/post-render.sh \
  --set multus.amf.master=ens18 --set multus.amf.ipAdd=172.21.6.94 --set multus.amf.netmask=22 \
  --set multus.upf.master=eno1  --set multus.upf.ipAdd=172.21.8.95 --set multus.upf.netmask=22
```

From inside `open5gs/`:

```bash
./build.sh
helm install open5gs open5gs -n core --post-renderer ./post-render.sh \
  --set multus.amf.master=ens18 --set multus.amf.ipAdd=172.21.6.94 --set multus.amf.netmask=22 \
  --set multus.upf.master=eno1  --set multus.upf.ipAdd=172.21.8.95 --set multus.upf.netmask=22
```

> `build.sh` only needs to be re-run when `open5gs/open5gs/charts/` is missing
> (fresh clone / clean) or after switching the `5g-charts` tag. Regular
> `install`/`upgrade`/`uninstall` cycles do not need it.

### Network mode: Mininet vs direct

The core supports the same two topologies as the gNB (`ran-helm-charts/ocudu-gnb/`),
selected with `multus.mode` in `open5gs/open5gs/values.yaml`:

| Mode | Routes added to AMF/UPF NADs | gNB NAD |
|---|---|---|
| `mininet` | routes to the Mininet subnets, one per radio that reaches the core through the fabric (`multus.mininetRoutes`, rendered from the scenario) | `ocudu-nads-mininet.yaml` |
| `direct` (chart default) | none | `ocudu-nads.yaml` |

Switch mode on a running deployment:

```bash
helm upgrade open5gs open5gs/open5gs -n core --post-renderer open5gs/post-render.sh \
  --reuse-values --set multus.mode=direct
kubectl rollout restart deploy/open5gs-amf deploy/open5gs-upf -n core   # re-apply interfaces
```

A NAD change only reaches a pod when that pod is recreated, which is why the
AMF and UPF use the `Recreate` strategy (see `open5gs/post-render.sh`): a
generated `macvlan` address can only be owned by one pod at a time, so a
rolling replacement would fail on `address already in use`.

### Verify

```bash
kubectl get pods -n core -o wide                          # open5gs-* Running
kubectl get network-attachment-definitions -n core        # open5gs-amf-n2 / open5gs-upf-n3
kubectl exec -n core deploy/open5gs-amf -- ip addr        # n2 interface present
kubectl exec -n core deploy/open5gs-upf -- ip addr        # n3 interface present
kubectl logs -n core deploy/open5gs-amf --tail=50         # N2/NGAP started
```

The WebUI is exposed as a NodePort (default `30002`): `http://<node>:30002`.

### UE connectivity (data plane)

Registered UEs get an IPv4 from the SMF/UPF UE-IP pool (DNN and pool are configured
in the core `open5gs/values.yaml`); the UPF NATs the user plane out through
`ogstun`→`eth0` (`enableNAT`), so a UE with a PDU session should reach the internet
(e.g. `ping 8.8.8.8`).

> If uplink works but **replies never return**, the RAN is not advertising a
> reachable N3 downlink endpoint (the CU-UP advertises `0.0.0.0`). The gNB must set
> its N3 `ext_addr` to the address it uses toward the UPF (the IP of its `n3`
> interface) — see
> [`../ran-helm-charts/ocudu-gnb/README.md`](../ran-helm-charts/ocudu-gnb/README.md)
> (“N2/N3 overrides”).

---

## Uninstall Open5GS

```bash
helm uninstall open5gs -n core
```

This removes the deployments, services, the Multus NADs and the chart-managed
`open5gs-mongodb` PVC.

> **Data note:** the `open5gs-mongodb` PVC (MongoDB, subscribers) is deleted by
> `helm uninstall`. To keep it across reinstalls, add
> `helm.sh/resource-policy: keep` to the mongodb persistence annotations or back
> it up first.

If you also want to remove the namespace-level NAD resources on a manual cleanup
(only needed if the release was force-deleted):

```bash
kubectl delete network-attachment-definition open5gs-amf-n2 open5gs-upf-n3 -n core
```

## License

Licensed under the Apache License 2.0; see [LICENSE](LICENSE). Third-party
files keep their own licenses: the charts in `oai-5g-core/` whose headers name
the OAI Public License 1.1 stay under it, and so do submodules under theirs.
