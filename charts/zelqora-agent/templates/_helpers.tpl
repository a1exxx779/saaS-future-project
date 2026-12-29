{{/*
Resource names are fixed rather than derived from the release name: one agent runs per cluster, and a second
install fails on the existing ClusterRole instead of quietly running two agents.
*/}}

{{- define "zelqora-agent.selectorLabels" -}}
app: zelqora-agent
app.kubernetes.io/name: zelqora-agent
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{- define "zelqora-agent.labels" -}}
{{ include "zelqora-agent.selectorLabels" . }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" }}
{{- end }}

{{- define "zelqora-agent.tokenSecretName" -}}
{{ .Values.clusterTokenSecretName | default "zelqora-agent-token" }}
{{- end }}

{{/*
The RBAC profile, validated: "readonly" (the default), "remediation" (fixes in every namespace) or
"remediation-namespaced" (reads every namespace, fixes only in rbac.remediationNamespaces).
*/}}
{{- define "zelqora-agent.profile" -}}
{{- $profile := .Values.rbac.profile | default "readonly" -}}
{{- if not (has $profile (list "readonly" "remediation" "remediation-namespaced")) -}}
{{- fail (printf "rbac.profile must be readonly, remediation or remediation-namespaced, not %q" $profile) -}}
{{- end -}}
{{- $profile -}}
{{- end }}

{{/*
"yes" when the agent goes through a proxy, empty when not. A password in proxyUrl would be readable in the Deployment and
in Helm's release record, so it is refused; the agent speaks plain HTTP to the proxy, also for https addresses behind it.
*/}}
{{- define "zelqora-agent.proxy" -}}
{{- if and .Values.proxyUrl .Values.proxyUrlSecretName -}}
{{- fail "set proxyUrl or proxyUrlSecretName, not both" -}}
{{- end -}}
{{- if contains "@" (toString .Values.proxyUrl) -}}
{{- fail "proxyUrl must not hold a user name or password: store the address with them in a Secret and set proxyUrlSecretName" -}}
{{- end -}}
{{- if and .Values.proxyUrl (not (regexMatch "^http://[][A-Za-z0-9_.:-]+/?$" (toString .Values.proxyUrl))) -}}
{{- fail (printf "proxyUrl %q must look like http://proxy.example.com:3128" (toString .Values.proxyUrl)) -}}
{{- end -}}
{{- if or .Values.proxyUrl .Values.proxyUrlSecretName -}}yes{{- end -}}
{{- end }}

{{/*
The namespaces the remediation-namespaced profile may fix in, validated as Kubernetes namespace names.
Rendered as a comma-separated list (empty for the other profiles).
*/}}
{{- define "zelqora-agent.remediationNamespaces" -}}
{{- if eq (include "zelqora-agent.profile" .) "remediation-namespaced" -}}
{{- $namespaces := .Values.rbac.remediationNamespaces | default list -}}
{{- if not $namespaces -}}
{{- fail "rbac.profile=remediation-namespaced needs at least one namespace in rbac.remediationNamespaces" -}}
{{- end -}}
{{- range $namespaces -}}
{{- if not (regexMatch "^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$" (toString .)) -}}
{{- fail (printf "rbac.remediationNamespaces: %q is not a valid namespace name" (toString .)) -}}
{{- end -}}
{{- end -}}
{{- $namespaces | uniq | join "," -}}
{{- end -}}
{{- end }}

{{/*
The write verbs remediation needs. Every kubectl verb the agent's remediation executor uses must be granted here.
*/}}
{{- define "zelqora-agent.remediationRules" -}}
# Remediation: delete crashed pods & clear stuck finalizers (patch)
- apiGroups: [""]
  resources: ["pods"]
  verbs: ["delete", "patch"]
# Remediation: rollout restart / set resources / rollout undo on the pod's owner (patch, update)
- apiGroups: ["apps"]
  resources: ["deployments", "statefulsets", "daemonsets"]
  verbs: ["patch", "update"]
- apiGroups: ["apps"]
  resources: ["replicasets"]
  verbs: ["patch", "update"]
# Remediation: run a failed job again, as a new job. Like changing a workload above, this decides what runs in the namespace
- apiGroups: ["batch"]
  resources: ["jobs"]
  verbs: ["create"]
# Remediation: make an almost full volume bigger
- apiGroups: [""]
  resources: ["persistentvolumeclaims"]
  verbs: ["patch"]
{{- end }}
