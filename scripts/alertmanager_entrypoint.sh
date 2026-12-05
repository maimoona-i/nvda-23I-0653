#!/bin/sh
set -eu
WEBHOOK=${SLACK_WEBHOOK_URL:-http://127.0.0.1:1}
cat > /tmp/alertmanager.yml <<EOF
global:
  resolve_timeout: 1m
route:
  receiver: slack
receivers:
  - name: slack
    slack_configs:
      - api_url: '${WEBHOOK}'
        send_resolved: true
        title: 'NVDA MLOps alert'
        text: '{{ range .Alerts }}{{ .Annotations.summary }}{{ end }}'
EOF
exec /bin/alertmanager --config.file=/tmp/alertmanager.yml --log.level=debug "$@"
