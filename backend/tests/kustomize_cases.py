"""Kustomize folders and the workloads they declare: name -> (files, folder, expected).

Expected is {(kind, namespace, name): (copies, images of the containers in order)}. test_v5_item21_more_repositories.py
checks it against ZELQORA's own reader, and where kubectl is installed against `kubectl kustomize`, the real thing."""

from __future__ import annotations


def app(name, image="shop/web:1", copies=1, kind="Deployment", namespace="", containers=(), labels=""):
    lines = [f"apiVersion: apps/v1\nkind: {kind}\nmetadata:\n  name: {name}"]
    lines += [f"  namespace: {namespace}"] if namespace else []
    lines += [f"  labels: {{{labels}}}"] if labels else []
    lines += ["spec:"] + ([f"  replicas: {copies}"] if copies is not None else [])
    lines += [f"  template:\n    spec:\n      containers:\n        - name: app\n          image: {image}"]
    lines += [f"        - name: {n}\n          image: {i}" for n, i in containers]
    return "\n".join(lines) + "\n"


def patch(name, body, kind="Deployment"):
    return f"apiVersion: apps/v1\nkind: {kind}\nmetadata:\n  name: {name}\n{body}"


CONTAINERS = "spec:\n  template:\n    spec:\n      containers:\n"

CASES = {
    "a base in another folder": (
        {
            "k8s/base/kustomization.yaml": "resources: [web.yaml, db.yaml]\nnamePrefix: shop-\n",
            "k8s/base/web.yaml": app("web"),
            "k8s/base/db.yaml": app("db", "postgres:16", 1, "StatefulSet"),
            "k8s/prod/kustomization.yml": (
                "namespace: prod\nnameSuffix: -eu\nresources:\n  - ../base\n"
                "images:\n  - name: shop/web\n    newTag: '2'\nreplicas:\n  - name: web\n    count: 4\n  - name: shop-db\n    count: 3\n"
            ),
        },
        "k8s/prod",
        {("Deployment", "prod", "shop-web-eu"): (4, ["shop/web:2"]), ("StatefulSet", "prod", "shop-db-eu"): (3, ["postgres:16"])},
    ),
    "bases, the old name, and a base of a base": (
        {
            "a/Kustomization": "bases: [../b]\nnamespace: team-a\n",
            "b/kustomization.yaml": "resources: [./c/, x/one.yaml]\n",
            "b/c/kustomization.yaml": "resources: [two.yaml]\nnamespace: team-c\n",
            "b/c/two.yaml": app("two", namespace="old"),
            "b/x/one.yaml": app("one", copies=None, kind="DaemonSet"),
        },
        "a",
        {("Deployment", "team-a", "two"): (1, ["shop/web:1"]), ("DaemonSet", "team-a", "one"): (None, ["shop/web:1"])},
    ),
    "components change what their parent has": (
        {
            "prod/kustomization.yaml": "resources: [web.yaml]\ncomponents: [../parts/big, ../parts/extra]\nnamePrefix: p-\n",
            "prod/web.yaml": app("web"),
            "parts/big/kustomization.yaml": (
                "apiVersion: kustomize.config.k8s.io/v1alpha1\nkind: Component\nreplicas:\n  - name: web\n    count: 9\n"
            ),
            "parts/extra/kustomization.yaml": (
                "apiVersion: kustomize.config.k8s.io/v1alpha1\nkind: Component\nresources: [cache.yaml]\nimages:\n  - name: shop/web\n    newTag: big\n"
            ),
            "parts/extra/cache.yaml": app("cache", "redis:7"),
        },
        "prod",
        {("Deployment", "default", "p-web"): (9, ["shop/web:big"]), ("Deployment", "default", "p-cache"): (1, ["redis:7"])},
    ),
    "patches that name what they change": (
        {
            "kustomization.yaml": (
                "resources: [all.yaml]\npatches:\n  - path: more.yaml\n  - patch: |\n"
                "      apiVersion: apps/v1\n      kind: StatefulSet\n      metadata:\n        name: db\n      $patch: delete\n"
            ),
            "all.yaml": app("web", containers=[("log", "fluent:1")]) + "---\n" + app("db", kind="StatefulSet") + "---\n" + app("api"),
            "more.yaml": (
                patch("web", "spec:\n  replicas: 5\n  template:\n    spec:\n      containers:\n        - name: log\n          image: fluent:2\n"
                      "        - name: new\n          image: envoy:1\n")
                + "---\n" + patch("api", CONTAINERS + "        - name: app\n          $patch: delete\n        - name: other\n          image: o:1\n")
            ),
        },
        "",
        {
            ("Deployment", "default", "web"): (5, ["fluent:2", "envoy:1", "shop/web:1"]),
            ("Deployment", "default", "api"): (1, ["o:1"]),
        },
    ),
    "patches with a target": (
        {
            "kustomization.yaml": (
                "resources: [all.yaml]\npatches:\n"
                "  - target: {kind: Deployment, name: web.*}\n    patch: |-\n      - op: replace\n        path: /spec/replicas\n        value: 7\n"
                "      - op: replace\n        path: /spec/template/spec/containers/0/image\n        value: shop/web:9\n"
                "  - target: {kind: StatefulSet}\n    path: three.yaml\n"
            ),
            "all.yaml": "---\n".join([app("web-a"), app("web-b"), app("a-web"), app("db", kind="StatefulSet")]),
            "three.yaml": "apiVersion: apps/v1\nkind: StatefulSet\nmetadata:\n  name: ignored\nspec:\n  replicas: 3\n",
        },
        "",
        {
            ("Deployment", "default", "web-a"): (7, ["shop/web:9"]),
            ("Deployment", "default", "web-b"): (7, ["shop/web:9"]),
            ("Deployment", "default", "a-web"): (1, ["shop/web:1"]),
            ("StatefulSet", "default", "db"): (3, ["shop/web:1"]),
        },
    ),
    "a target by label, set by the base": (
        {
            "prod/kustomization.yaml": (
                "resources: [../base]\npatches:\n"
                "  - target: {labelSelector: 'tier=back'}\n    patch: '[{\"op\": \"replace\", \"path\": \"/spec/replicas\", \"value\": 6}]'\n"
                "  - target: {labelSelector: 'tier!=back'}\n    patch: '[{\"op\": \"remove\", \"path\": \"/spec/replicas\"}]'\n"
                "  - target: {annotationSelector: 'big'}\n    patch: |-\n      - op: replace\n        path: /spec/template/spec/containers/0/image\n        value: big:1\n"
            ),
            "base/kustomization.yaml": "resources: [../api, web.yaml]\ncommonAnnotations: {big: 'yes'}\n",
            "base/web.yaml": app("web"),
            "api/kustomization.yaml": "resources: [api.yaml]\nlabels:\n  - pairs: {tier: back}\n",
            "api/api.yaml": app("api", labels="tier: front"),
        },
        "prod",
        {("Deployment", "default", "api"): (6, ["big:1"]), ("Deployment", "default", "web"): (None, ["big:1"])},
    ),
    "images by tag, digest and new name": (
        {
            "kustomization.yaml": (
                "resources: [all.yaml]\nimages:\n"
                "  - {name: shop/web, newName: 'reg.example.com:5000/web', newTag: '3'}\n"
                f"  - {{name: 'reg.example.com:5000/web', digest: 'sha256:{'a' * 64}'}}\n"
                "  - {name: nginx, newTag: '1.27'}\n"
                "  - {name: redis, newName: valkey}\n"
                f"  - {{name: both, newTag: '5', digest: 'sha256:{'b' * 64}'}}\n"
            ),
            "all.yaml": app("web", containers=[("n", "nginx"), ("r", "redis:7"), ("b", f"both@sha256:{'c' * 64}"), ("o", "other/nginx:1")]),
        },
        "",
        {
            ("Deployment", "default", "web"): (
                1, [f"reg.example.com:5000/web@sha256:{'a' * 64}", "nginx:1.27", "valkey:7", f"both:5@sha256:{'b' * 64}", "other/nginx:1"],
            )
        },
    ),
    "the older kinds of patches": (
        {
            "kustomization.yaml": (
                "namespace: prod\nnamePrefix: p-\nresources: [web.yaml]\npatchesStrategicMerge:\n  - copies.yaml\n  - |-\n"
                "    apiVersion: apps/v1\n    kind: Deployment\n    metadata: {name: web, namespace: shop}\n"
                "    spec: {template: {spec: {containers: [{name: app, image: 'shop/web:5'}]}}}\n"
                "patchesJson6902:\n  - target: {group: apps, version: v1, kind: Deployment, name: web}\n    path: add.yaml\n"
            ),
            "web.yaml": app("web", namespace="shop"),
            "copies.yaml": "apiVersion: apps/v1\nkind: Deployment\nmetadata: {name: web, namespace: shop}\nspec: {replicas: 2}\n",
            "add.yaml": (
                "- {op: add, path: /spec/template/spec/containers/-, value: {name: last, image: 'l:1'}}\n"
                "- {op: add, path: /spec/template/spec/containers/0, value: {name: first, image: 'f:1'}}\n"
                "- {op: test, path: /spec/replicas, value: 2}\n"
                "- {op: copy, from: /spec/template/spec/containers/0, path: /spec/template/spec/containers/1}\n"
                "- {op: replace, path: /spec/template/spec/containers/1/name, value: second}\n"
            ),
        },
        "",
        {("Deployment", "prod", "p-web"): (2, ["f:1", "f:1", "shop/web:5", "l:1"])},
    ),
    "fields that change nothing here": (
        {
            "kustomization.yaml": (
                "resources: [list.yaml]\nconfigMapGenerator:\n  - name: c\n    literals: [a=b]\ntransformers: [labels.yaml]\n"
                "replacements:\n  - source: {kind: Deployment, name: web, fieldPath: metadata.name}\n"
                "    targets:\n      - select: {kind: Deployment, name: web}\n        fieldPaths: [metadata.labels.app]\n        options: {create: true}\n"
            ),
            "labels.yaml": (
                "apiVersion: builtin\nkind: LabelTransformer\nmetadata: {name: labels}\nlabels: {app: shop}\nfieldSpecs:\n"
                "  - {path: metadata/labels, create: true}\n"
            ),
            "list.yaml": "apiVersion: v1\nkind: List\nitems:\n  - " + app("web").rstrip().replace("\n", "\n    ") + "\n",
        },
        "",
        {("Deployment", "default", "web"): (1, ["shop/web:1"])},
    ),
}
