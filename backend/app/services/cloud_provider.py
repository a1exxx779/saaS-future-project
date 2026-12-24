"""Where a cluster runs, as its agent works it out from the nodes (agent 1.14.0+, v5 item 6).

It replaces what was chosen when the cluster was added, which is often left on the form's default and decides the
prices of the cost estimates (app.services.cost_radar). A cluster whose nodes don't say keeps the choice.
"""

from __future__ import annotations

from typing import Any, Optional

# What the agent sends -> what is shown. The AWS, Azure and Google names also select the rates of the estimates.
_LABELS = {
    "eks": "AWS EKS",
    "aks": "Azure AKS",
    "gke": "Google GKE",
    "aws": "AWS (self-managed)",
    "azure": "Azure (self-managed)",
    "gcp": "Google Cloud (self-managed)",
    "aws-openshift": "Red Hat OpenShift on AWS",
    "azure-openshift": "Red Hat OpenShift on Azure",
    "gcp-openshift": "Red Hat OpenShift on Google Cloud",
    "digitalocean": "DigitalOcean",
    "hetzner": "Hetzner Cloud",
    "linode": "Akamai (Linode)",
    "openstack": "OpenStack",
    "vsphere": "VMware vSphere",
    "kind": "Docker Desktop / Kind",
}


def provider_label(reported: Any) -> Optional[str]:
    """The name shown for the provider an agent reports; None when it reports none, or one this server doesn't know."""
    return _LABELS.get(reported) if isinstance(reported, str) else None
