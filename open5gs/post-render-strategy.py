#!/usr/bin/env python3
"""Helm post-render stage: give the static-address NFs a `Recreate` strategy.

WHY
---
A Multus macvlan NAD with `ipam: static` hands the pod ONE fixed address, which
is a single-instance resource. With the Deployment default (`RollingUpdate`) the
replacement pod is created BEFORE the old one is removed, Multus then tries to
bring the interface up with an address the old pod still holds, and the rollout
wedges forever:

    failed to setup network for sandbox "...": plugin type="multus" ...
    error adding container to network "open5gs-amf-n2":
    failed to set "n2" UP: address already in use

The stuck pod is `ContainerCreating`, the old pod keeps serving, and the
Deployment never finishes rolling -- every `helm upgrade --wait` and every
`kubectl rollout status` on it hangs until the timeout. `Recreate` terminates the
old pod before the new one is scheduled, so the address is free.

WHY HERE, NOT IN VALUES
-----------------------
The Deployments come from the pristine upstream subcharts (open5gs-<nf>.tgz),
which expose no update-strategy value. Patching the rendered output keeps the
upstream chart unmodified, exactly like the other two fix-ups in
`post-render.sh`.

Only the NFs that hold a static NAD address are rewritten: every other NF uses
the pod network and may keep rolling (a rolling update of them costs no outage).
"""

from __future__ import annotations

import re
import sys

#: NF names (suffixes, after the release name) whose pod carries a static
#: macvlan address from this chart's own NADs: `-amf` uses `multus.amf.ipAdd`
#: (N2), `-upf` uses `multus.upf.ipAdd` (N3). A name added here must have a
#: static address; an address that becomes static must be added here.
#:
#: The rendered names are `<release>-<nf>`, so the suffix is what is matched --
#: a hardcoded `open5gs-amf` would silently skip a release installed under any
#: other name.
STATIC_ADDRESS_SUFFIXES = ("-amf", "-upf")

#: The multus pod annotation.  It is what makes a Deployment one of the pods
#: that gets an extra interface at all, so it is used to double-check the name
#: match rather than trusting the suffix alone.
_MULTUS_ANNOTATION = "k8s.v1.cni.cncf.io/networks"

_NAME = re.compile(r"^  name: (\S+)\s*$", re.MULTILINE)
_NAME_IN_DOC = re.compile(r"^  name: (\S+)\s*$", re.MULTILINE)
_TOP_SPEC = re.compile(r"^spec:\s*$", re.MULTILINE)
_STRATEGY = re.compile(r"^  strategy:\s*$")

_RECREATE_BLOCK = ["  strategy:", "    type: Recreate"]


def _force_recreate(document: str, name: str) -> str:
    """Replace (or add) the Deployment's `spec.strategy` with `Recreate`."""
    lines = document.split("\n")

    for index, line in enumerate(lines):
        if not _STRATEGY.match(line):
            continue
        end = index + 1
        # The block owns every following line indented deeper than `strategy:`.
        while end < len(lines) and lines[end].startswith("    ") and lines[end].strip():
            end += 1
        # Dropping the whole block also drops `rollingUpdate`, which the API
        # server rejects when the type is Recreate.
        return "\n".join(lines[:index] + _RECREATE_BLOCK + lines[end:])

    for index, line in enumerate(lines):
        if _TOP_SPEC.match(line):
            return "\n".join(lines[: index + 1] + _RECREATE_BLOCK + lines[index + 1 :])

    raise SystemExit(
        f"post-render-strategy: {name} holds a static multus address but the "
        "rendered Deployment has no top-level `spec:` line, so its update "
        "strategy cannot be set to Recreate (a RollingUpdate on a static "
        "address wedges the rollout). Refusing to emit a broken release."
    )


def patch(document: str) -> str:
    """Rewrite one rendered document, if it is a static-address NF."""
    if not re.search(r"^kind: Deployment$", document, re.MULTILINE):
        return document
    match = _NAME.search(document)
    if match is None:
        return document
    name = match.group(1)
    if not name.endswith(STATIC_ADDRESS_SUFFIXES):
        return document
    if _MULTUS_ANNOTATION not in document:
        raise SystemExit(
            f"post-render-strategy: Deployment {name} matches a static-address "
            f"NF by name but carries no `{_MULTUS_ANNOTATION}` annotation, so "
            "it has no multus address to protect. The chart changed shape: "
            "re-check STATIC_ADDRESS_SUFFIXES before forcing Recreate."
        )
    return _force_recreate(document, name)


def main() -> int:
    rendered = sys.stdin.read()
    # `---` on its own line separates Helm's documents; keep the separator so
    # the output stays a valid multi-document stream.
    documents = re.split(r"(?m)^---$", rendered)
    documents = [patch(document) for document in documents]
    sys.stdout.write("---".join(drop_dangling_multus_annotations(documents)))
    return 0


# --------------------------------------------------------------------------- --
# Dangling Multus annotations
# --------------------------------------------------------------------------- --
#
# The upstream subcharts ALWAYS put `k8s.v1.cni.cncf.io/networks` in the AMF/UPF
# pod template, pointing at the NADs this wrapper renders.  When the NAD is not
# rendered (a core whose gNBs all use `pod-net` needs no L2 presence at all --
# see templates/n2n3-service.yaml), that annotation would keep the pod asking
# for a network that does not exist: the pod never starts, with
# `Failed to create pod sandbox: <ns>/<nad> not found`.
#
# Only annotations that name a NAD *this* release does not render are removed;
# anything referencing a network managed elsewhere is left untouched.
_MULTUS_LINE = re.compile(r"^.*k8s\.v1\.cni\.cncf\.io/networks:.*$", re.M)
_NAD_NAME = re.compile(r'"name"\s*:\s*"([^"]+)"')


def drop_dangling_multus_annotations(documents: list[str]) -> list[str]:
    rendered_nads = {
        match.group(1)
        for doc in documents
        if re.search(r"^kind: NetworkAttachmentDefinition$", doc, re.M)
        for match in [_NAME_IN_DOC.search(doc)]
        if match
    }
    out: list[str] = []
    for doc in documents:
        def keep_or_drop(line_match: re.Match[str]) -> str:
            names = _NAD_NAME.findall(line_match.group(0))
            missing = [name for name in names if name not in rendered_nads]
            if not missing:
                return line_match.group(0)
            sys.stderr.write(
                "post-render-strategy: dropping multus annotation that names a "
                "NAD this release no longer renders: " + ", ".join(missing) + "\n"
            )
            return ""

        out.append(_MULTUS_LINE.sub(keep_or_drop, doc))
    return out



if __name__ == "__main__":
    raise SystemExit(main())
