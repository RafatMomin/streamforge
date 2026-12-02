# Deployment

Locally everything runs in Docker Compose with SeaweedFS as the S3 store. In production you point
the same images at **AWS S3** (and optionally **CloudFront**) with environment variables only.
This guide gets you to a single EC2 instance running `docker-compose.prod.yml`. It does not create
anything for you; the JSON below is meant to be pasted into the console / CLI / Terraform.

## 1. S3 bucket

```bash
aws s3api create-bucket --bucket streamforge-media-<suffix> --region us-east-1
aws s3api put-public-access-block --bucket streamforge-media-<suffix> \
  --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
```

Keep the bucket private and serve playback through CloudFront (step 3). The key layout already
separates private raw uploads (`uploads/*`) from playback assets (`videos/*`).

### CORS (needed for presigned browser uploads)

`cors.json`:
```json
{
  "CORSRules": [
    {
      "AllowedOrigins": ["https://streamforge.example.com"],
      "AllowedMethods": ["PUT", "GET", "HEAD"],
      "AllowedHeaders": ["*"],
      "ExposeHeaders": ["ETag"],
      "MaxAgeSeconds": 3600
    }
  ]
}
```
```bash
aws s3api put-bucket-cors --bucket streamforge-media-<suffix> --cors-configuration file://cors.json
```
`ExposeHeaders: ETag` matters: the browser must read each part's ETag to complete the multipart upload.

Optional lifecycle rule: abort incomplete multipart uploads after 1 day.
```json
{"Rules": [{"ID": "abort-mpu", "Status": "Enabled", "Filter": {"Prefix": "uploads/"},
            "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 1}}]}
```

## 2. IAM (least privilege)

Attach to an **EC2 instance role** (preferred: no long-lived keys) used by the api and worker:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ObjectAccess",
      "Effect": "Allow",
      "Action": [
        "s3:GetObject", "s3:PutObject", "s3:DeleteObject",
        "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts"
      ],
      "Resource": [
        "arn:aws:s3:::streamforge-media-<suffix>/uploads/*",
        "arn:aws:s3:::streamforge-media-<suffix>/videos/*"
      ]
    },
    {
      "Sid": "BucketLevel",
      "Effect": "Allow",
      "Action": ["s3:ListBucket", "s3:ListBucketMultipartUploads"],
      "Resource": "arn:aws:s3:::streamforge-media-<suffix>"
    }
  ]
}
```
`s3:ListBucket` on the bucket is needed both for prefix listing (deleting a video's objects) and for
`HeadBucket`, which the `/ready` probe uses. Object writes and deletes are limited to the two prefixes.
No `s3:CreateBucket`: create the bucket out of band (the `storage-init` step is only for local dev;
the prod compose file doesn't run it).

## 3. CloudFront (recommended)

- Origin: the bucket's REST endpoint with **Origin Access Control (OAC)**.
- Behavior `videos/*`: GET/HEAD, cache policy *CachingOptimized* (respects our `Cache-Control`:
  manifests `max-age=10`, segments `immutable` for a year), response headers policy with CORS
  (`Access-Control-Allow-Origin` = your site).
- Bucket policy (CloudFront can read only playback assets):

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Sid": "AllowCloudFrontReadPlayback",
    "Effect": "Allow",
    "Principal": {"Service": "cloudfront.amazonaws.com"},
    "Action": "s3:GetObject",
    "Resource": "arn:aws:s3:::streamforge-media-<suffix>/videos/*",
    "Condition": {"StringEquals": {"AWS:SourceArn": "arn:aws:cloudfront::<account>:distribution/<id>"}}
  }]
}
```

Then set `MEDIA_PUBLIC_BASE_URL=https://dxxxxxxxx.cloudfront.net` and the API returns manifest URLs
on the CDN. For private content, switch to CloudFront signed cookies (roadmap).

Without CloudFront you can set `MEDIA_PUBLIC_BASE_URL=https://<bucket>.s3.<region>.amazonaws.com`
and allow public `s3:GetObject` on `videos/*` only (and relax the public-access block accordingly).

## 4. Single EC2 instance

Instance: `c7i.2xlarge` (8 vCPU) or larger; encoding is CPU-bound. Amazon Linux 2023 or Ubuntu 24.04,
attach the instance role, open 80/443 (put an ALB or Caddy in front for TLS).

```bash
sudo dnf install -y docker git && sudo systemctl enable --now docker
sudo mkdir -p /usr/local/lib/docker/cli-plugins
sudo curl -sSL https://github.com/docker/compose/releases/latest/download/docker-compose-linux-x86_64 \
  -o /usr/local/lib/docker/cli-plugins/docker-compose && sudo chmod +x $_

git clone https://github.com/RafatMomin/streamforge.git && cd streamforge
cp .env.example .env.prod
```

Edit `.env.prod`:
```ini
APP_ENV=production
POSTGRES_PASSWORD=<strong password>
DATABASE_URL=postgresql+asyncpg://streamforge:<strong password>@postgres:5432/streamforge
S3_ENDPOINT_URL=
S3_PUBLIC_ENDPOINT_URL=
S3_BUCKET=streamforge-media-<suffix>
S3_REGION=us-east-1
AWS_ACCESS_KEY_ID=            # leave empty: boto3 uses the instance role
AWS_SECRET_ACCESS_KEY=
MEDIA_PUBLIC_BASE_URL=https://dxxxxxxxx.cloudfront.net
CORS_ORIGINS=["https://streamforge.example.com"]
TOXIPROXY_ENABLED=false
FFMPEG_PRESET=veryfast        # or "medium" for ~25% smaller files at ~2x encode time
```

```bash
sudo docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build
curl localhost/api/v1/ready
```

Managed alternatives: swap the `postgres` service for **RDS** and `redis` for **ElastiCache** by
changing `DATABASE_URL` / `REDIS_URL` and deleting those services.

## 5. Scaling notes

- Add workers: `docker compose up -d --scale worker=3` (one host) or run the worker image on more
  hosts pointed at the same Redis/DB/S3. Move the beat scheduler to a single dedicated process
  (`celery beat`) when running more than one worker so the reaper runs once.
- Worker concurrency defaults to 2 jobs per container; FFmpeg uses all cores per job (`FFMPEG_THREADS=0`).
- Uploads > 64 MB never touch the API (presigned). Playback never touches the API (CDN).
- Back up Postgres; S3 is the source of truth for media (enable versioning if you want undelete).
