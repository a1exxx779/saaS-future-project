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
