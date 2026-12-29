"""Small Helm charts for the tests, as {path: text}, written the way real ones are."""

HELPERS = """
{{- define "NAME.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "NAME.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{- define "NAME.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{ include "NAME.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{- define "NAME.selectorLabels" -}}
app.kubernetes.io/name: {{ include "NAME.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}
"""

DEPLOYMENT = """apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{ include "NAME.fullname" . }}
  labels:
    {{- include "NAME.labels" . | nindent 4 }}
spec:
  {{- if not .Values.autoscaling.enabled }}
  replicas: {{ .Values.replicaCount }}
  {{- end }}
  selector:
    matchLabels:
      {{- include "NAME.selectorLabels" . | nindent 6 }}
  template:
    metadata:
      labels:
        {{- include "NAME.labels" . | nindent 8 }}
    spec:
      containers:
        - name: {{ .Chart.Name }}
          image: "{{ .Values.image.repository }}:{{ .Values.image.tag | default .Chart.AppVersion }}"
          {{- with .Values.resources }}
          resources:
            {{- toYaml . | nindent 12 }}
          {{- end }}
"""

AUTOSCALER = """{{- if .Values.autoscaling.enabled }}
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: {{ include "NAME.fullname" . }}
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: {{ include "NAME.fullname" . }}
  minReplicas: {{ .Values.autoscaling.minReplicas }}
  maxReplicas: {{ .Values.autoscaling.maxReplicas }}
{{- end }}
"""

SERVICE = """apiVersion: v1
kind: Service
metadata:
  name: {{ include "NAME.fullname" . }}
  labels:
    {{- include "NAME.labels" . | nindent 4 }}
spec:
  ports:
    - port: {{ .Values.service.port }}
  selector:
    {{- include "NAME.selectorLabels" . | nindent 4 }}
"""

VALUES = """# How many copies run.
replicaCount: 2

image:
  repository: REPOSITORY
  # Empty: the chart's appVersion.
  tag: ""

service:
  port: 80

resources: {}
  # limits:
  #   memory: 128Mi

autoscaling:
  enabled: false
  minReplicas: 1
  maxReplicas: 3
"""


def standard(name: str = "web", folder: str = "charts/web", repository: str = "ghcr.io/shop/web", **replaced: str) -> dict[str, str]:
    """A chart as `helm create` makes it, without what doesn't matter here. `replaced`: other contents for its files,
    named chart, values, deployment."""
    files = {
        "Chart.yaml": replaced.get("chart", f'apiVersion: v2\nname: {name}\nversion: 0.3.0\nappVersion: "1.37"\n'),
        "values.yaml": replaced.get("values", VALUES.replace("REPOSITORY", repository)),
        "templates/_helpers.tpl": HELPERS,
        "templates/deployment.yaml": replaced.get("deployment", DEPLOYMENT),
        "templates/hpa.yaml": AUTOSCALER,
        "templates/service.yaml": SERVICE,
        "templates/NOTES.txt": "Thank you for installing {{ .Chart.Name }}.\n",
    }
    return {f"{folder}/{path}": text.replace("NAME.", f"{name}.") for path, text in files.items()}


def umbrella() -> dict[str, str]:
    """A chart with others in it: twice the same one under two names, one switched off by a condition, one by a tag, one
    that isn't listed, one inside another, and a library beside it that has only definitions."""
    return {
        "shop/Chart.yaml": """apiVersion: v2
name: shop
version: 1.0.0
appVersion: 3.0
dependencies:
  - name: web
    alias: front
    version: 0.3.0
  - name: web
    alias: back
    version: 0.3.0
  - name: cache
    version: 1.0.0
    condition: cache.enabled,global.cache
  - name: mail
    version: 1.0.0
    tags: [extras]
  - name: common
    version: 1.0.0
    repository: file://../common
""",
        "shop/values.yaml": """global:
  registry: ghcr.io/shop
  team: {name: shop}
front:
  replicaCount: 3
  image: {repository: ghcr.io/shop/front, tag: "7"}
back:
  nameOverride: api
  resources: {limits: {memory: 256Mi}}
cache:
  enabled: false
tags:
  extras: false
queue:
  size: 5
  inner: {level: top}
worker:
  image: worker:1
""",
        "shop/templates/worker.yaml": """{{- $all := . }}
apiVersion: apps/v1
kind: StatefulSet
metadata:
  name: {{ .Release.Name }}-worker
  annotations:
    checksum/config: {{ include (print $.Template.BasePath "/config.yaml") . | sha256sum }}
spec:
  serviceName: worker
  replicas: 1
  selector: {matchLabels: {app: worker}}
  template:
    metadata: {labels: {app: worker}}
    spec:
      containers:
        - name: worker
          image: {{ include "common.image" (dict "image" .Values.worker.image "root" $all) }}
          env:
            - name: TEAM
              value: {{ .Values.global.team.name | quote }}
            - name: FRONT
              value: {{ .Values.front.service.port | quote }}
  volumeClaimTemplates: []
""",
        "shop/templates/config.yaml": """apiVersion: v1
kind: ConfigMap
metadata:
  name: {{ .Release.Name }}-config
data:
  greeting: {{ include "greeting" . | quote }}
  size: {{ .Values.queue.size | quote }}
""",
        "shop/templates/_greeting.tpl": '{{ define "greeting" }}from the outer chart{{ end }}',
        "common/Chart.yaml": "apiVersion: v2\nname: common\nversion: 1.0.0\ntype: library\n",
        "common/values.yaml": "secure: true\n",
        # Helm leaves this out: a library only gives definitions, from files that start with _
        "common/templates/example.yaml": '{{ define "common.image" }}wrong{{ end }}apiVersion: v1\nkind: ConfigMap\nmetadata: {name: example}\n',
        "common/templates/_image.tpl": '{{- define "common.image" -}}{{ .root.Values.global.registry }}/{{ .image }}{{- end -}}',
        **standard("web", "shop/charts/web"),
        **standard("cache", "shop/charts/cache", "redis"),
        **standard("mail", "shop/charts/mail", "postfix"),
        "shop/charts/queue/Chart.yaml": "apiVersion: v1\nname: queue\nversion: 1.0.0\n",
        "shop/charts/queue/values.yaml": "size: 1\nname: queue\nglobal: {registry: docker.io, zone: a}\ninner: {level: middle, own: yes}\n",
        "shop/charts/queue/templates/queue.yaml": """{{ define "greeting" }}from the inner chart{{ end -}}
apiVersion: apps/v1
kind: DaemonSet
metadata:
  name: {{ .Values.name }}
  namespace: queues
  labels: {size: {{ .Values.size | quote }}, greeting: {{ include "greeting" . | replace " " "-" }}, zone: {{ .Values.global.zone }}}
spec:
  selector: {matchLabels: {app: queue}}
  template:
    metadata: {labels: {app: queue}}
    spec:
      containers:
        - {name: queue, image: "{{ .Values.global.registry }}/queue:{{ .Chart.Version }}"}
""",
        "shop/charts/queue/charts/inner/Chart.yaml": "apiVersion: v2\nname: inner\nversion: 2.0.0\nappVersion: '9'\n",
        "shop/charts/queue/charts/inner/values.yaml": "level: bottom\ndeep: true\n",
        "shop/charts/queue/charts/inner/templates/inner.yaml": """apiVersion: v1
kind: ConfigMap
metadata: {name: inner}
data:
  level: {{ .Values.level }}
  own: {{ .Values.own | quote }}
  registry: {{ .Values.global.registry }}
  template: {{ .Template.Name }}
""",
    }
