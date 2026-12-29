"""Loads YAML that comes from an organization's Git repository, within limits on its size and on its aliases."""

from __future__ import annotations

import re
from typing import Any

import yaml

MAX_MANIFEST_BYTES = 512 * 1024
MAX_YAML_ANCHOR_ALIASES = 50
# Anything that could be an anchor or an alias, also inside [ ] and { }. It counts too many (a shell's && in a ConfigMap),
# so above the limit the parser counts them.
_PERHAPS_ALIAS = re.compile(r"(?:^|[\s\[{,:])[&*][^\s,\[\]{}]", re.MULTILINE)
_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def checked_yaml(raw: str) -> str:
    if len(raw.encode("utf-8", errors="ignore")) > MAX_MANIFEST_BYTES:
        raise ValueError("Manifest exceeds maximum allowed size (512 KiB).")
    if len(_PERHAPS_ALIAS.findall(raw)) > MAX_YAML_ANCHOR_ALIASES:
        # Aliases of lists of aliases describe a document that grows with every level.
        marks = sum(isinstance(t, (yaml.AnchorToken, yaml.AliasToken)) for t in yaml.scan(raw, Loader=_LOADER))
        if marks > MAX_YAML_ANCHOR_ALIASES:
            raise ValueError("Manifest contains excessive YAML anchors/aliases.")
    return raw


def load_document(raw: str) -> Any:
    return yaml.load(checked_yaml(raw), Loader=_LOADER)


def load_documents(raw: str) -> list[Any]:
    return list(yaml.load_all(checked_yaml(raw), Loader=_LOADER))
