"""What a rollback is in a Git repository: every container gets the image back that it had in the earlier version (v5
roadmap item 11, part B).

In the cluster, Kubernetes goes back to the whole earlier version. In Git that is the same only when the two versions
differ in nothing but their images. The agent says in what else they differ, by name. Then ZELQORA doesn't propose half a
rollback: it says what else changed, and that the release has to be undone in Git as a whole.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Optional

from app.services.kustomize_render import split_image
from app.services.manifest_changes import IMAGE, CannotChange, Change, ManifestFolder, Target

# An agent reports them, and they go into a file and into the text of a pull request.
_IMAGE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@-]{0,510}")
_FIELD = re.compile(r"[A-Za-z]{1,60}")
_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,250}")
# The fields of a pod template in words. Others are called by their name in Kubernetes.
_IN_WORDS = {
    "env": "environment variables",
    "envFrom": "environment variables",
    "command": "the start command",
    "args": "the start command",
    "resources": "CPU and memory",
    "livenessProbe": "health checks",
    "readinessProbe": "health checks",
    "startupProbe": "health checks",
    "volumes": "volumes",
    "volumeMounts": "volumes",
    "containers": "the list of containers",
    "initContainers": "the list of containers",
}


@dataclass(frozen=True)
class GoingBack:
    images: dict[str, tuple[str, str]]  # container: the image that runs now, and the earlier one
    also: tuple[str, ...]  # what else differs and changes how the app runs, in words
    marks: tuple[str, ...]  # labels and annotations that differ
    worked: bool  # whether ZELQORA saw the earlier version running without errors


def going_back(stored: Optional[str]) -> Optional[GoingBack]:
    """The change kept with a rollback (`rollback_change`), or None when there is none that can be read."""
    try:
        change = json.loads(stored or "null")
        images = {str(i["container"]): (str(i["from"]), str(i["to"])) for i in change["images"]}
        differs = [str(name) for name in change["differs"]]
    except (ValueError, KeyError, TypeError):
        return None
    also, marks = [], []
    for difference in differs:
        what, _, name = difference.partition(":")
        if what in ("label", "annotation"):
            marks += [f"{what} `{name}`"] if _KEY.fullmatch(name) else []
            continue
        field = name.rpartition(":")[2]
        if field != "imagePullPolicy":  # Kubernetes sets it by the image's tag, where a manifest doesn't
            also.append(_IN_WORDS.get(field) or (field if _FIELD.fullmatch(field) else "other settings"))
    return GoingBack(images, tuple(dict.fromkeys(also)), tuple(dict.fromkeys(marks))[:20], bool(change.get("worked")))


def images_in_git(folder: ManifestFolder, target: Target, back: GoingBack) -> tuple[Change, dict[str, tuple[str, str]]]:
    """The change that gives the workload its earlier images, and those that change by container. Raises CannotChange."""
    if back.also or not back.images:
        differ = "differ in more than the image" if back.images else "have the same image. They differ in something else"
        what = f": {_listed(back.also)}" if back.also else ""
        raise CannotChange(
            f"The two versions {differ}{what}. ZELQORA only puts an image back in Git. Undo the whole release there, for example with git revert."
        )
    left = {}
    for container, (now, earlier) in back.images.items():
        if not _IMAGE_NAME.fullmatch(earlier):
            raise CannotChange("The earlier version's image has a name that isn't valid.")
        in_git = folder.find(Target(target.kind, target.namespace, target.name, container)).value(IMAGE)
        if in_git == earlier:
            continue
        if in_git != now:
            raise CannotChange(
                f'Git sets the image of container {container} to "{in_git[:200]}", not to the "{now[:200]}" that this fix goes back from. '
                "Look at what changed there first."
            )
        left[container] = (now, earlier)
    if not left:
        raise CannotChange("Git already sets the earlier image. The cluster doesn't run it yet: sync it with Argo CD or Flux.")
    declared = folder.find(Target(target.kind, target.namespace, target.name, next(iter(left))))
    return folder.change_images(declared, {container: earlier for container, (_, earlier) in left.items()}), left


def title_of(name: str, images: dict[str, tuple[str, str]]) -> str:
    pairs = set(images.values())
    if len(pairs) == 1:
        (now, earlier), = pairs
        (before, _, _), (after, tag, _) = split_image(now), split_image(earlier)
        if before == after and tag:
            return f"Roll {name} back to {tag}"
    return f"Roll {name} back to its earlier image{'s' if len(pairs) > 1 else ''}"


def images_text(stored: Optional[str]) -> str:
    """The earlier images for the person who approves the rollback, as in " (shop/web:1.4)"; "" when they aren't known or stay."""
    back = going_back(stored)
    earlier = dict.fromkeys(image for _, image in back.images.values() if _IMAGE_NAME.fullmatch(image)) if back else {}
    return f" ({', '.join(earlier)})" if earlier else ""


def _listed(words: tuple[str, ...]) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def notes_of(back: GoingBack, change: Change) -> list[str]:
    """What the reviewer of the pull request should know about this rollback."""
    notes = [] if back.worked else ["ZELQORA didn't see that earlier version running, so check that it worked."]
    if back.marks:
        notes.append(f"The two versions also differ in the {_listed(back.marks)}. This pull request leaves that as it is.")
    if change.note:
        notes.append(change.note)
    elif change.adds():
        notes.append(
            "The image is set in a Kustomize base that other folders may use too, so this pull request sets it for this folder only. "
            "Remove that again with your next release: until then, a newer image in the base doesn't reach this app."
        )
    return notes
