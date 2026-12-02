#!/bin/sh
# Starts a single-node SeaweedFS (master + volume + filer + S3 gateway).
# S3 identities are generated from env so no credentials live in the repo:
#   - the app identity gets full access
#   - anonymous users may only READ packaged playback assets under <bucket>/videos/*
#     (raw uploads live under <bucket>/uploads/* and stay private)
set -eu

cat > /tmp/s3.json <<EOF
{
  "identities": [
    {
      "name": "streamforge",
      "credentials": [{"accessKey": "${AWS_ACCESS_KEY_ID}", "secretKey": "${AWS_SECRET_ACCESS_KEY}"}],
      "actions": ["Admin", "Read", "List", "Tagging", "Write"]
    },
    {
      "name": "anonymous",
      "actions": ["Read:${S3_BUCKET}/videos/*"]
    }
  ]
}
EOF

exec weed server -dir=/data -ip.bind=0.0.0.0 -volume.max=0 -s3 -s3.port=8333 -s3.config=/tmp/s3.json
