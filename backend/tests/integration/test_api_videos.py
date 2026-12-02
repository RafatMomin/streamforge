import uuid

import pytest

from app.core.config import get_settings


def mp4_upload(data: bytes = b"\x00\x00\x00\x18ftypmp42" + b"0" * 2048, name="clip.mp4"):
    return {"file": (name, data, "video/mp4")}


async def test_health(client):
    r = await client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}
    assert "x-request-id" in r.headers
    r = await client.get("/api/v1/health", headers={"X-Request-ID": "abc123"})
    assert r.headers["x-request-id"] == "abc123"


async def test_ready_reports_each_dependency(client):
    r = await client.get("/api/v1/ready")
    body = r.json()
    assert body["checks"]["database"] == "ok"
    assert body["checks"]["storage"] == "ok"
    # Redis is intentionally unreachable in the test env.
    assert body["checks"]["redis"].startswith("error")
    assert r.status_code == 503 and body["status"] == "degraded"


async def test_upload_creates_video_and_stores_source(client, aws):
    r = await client.post("/api/v1/videos/upload", files=mp4_upload(), data={"title": "My clip"})
    assert r.status_code == 201, r.text
    video = r.json()
    assert video["title"] == "My clip"
    assert video["status"] == "UPLOADED"
    assert video["size_bytes"] == 2060
    assert video["hls_url"] is None and video["latest_job"] is None
    key = f"uploads/{video['id']}/clip.mp4"
    assert aws.exists(key)
    assert aws.head(key)["ContentType"] == "video/mp4"


async def test_upload_title_defaults_to_filename(client):
    r = await client.post("/api/v1/videos/upload", files=mp4_upload(name="Beach Day.mp4"))
    assert r.json()["title"] == "Beach Day"


async def test_upload_rejects_unsupported_type(client):
    r = await client.post(
        "/api/v1/videos/upload", files={"file": ("notes.txt", b"hello", "text/plain")}
    )
    assert r.status_code == 415
    err = r.json()["error"]
    assert err["code"] == "unsupported_media_type"
    assert "video/mp4" in err["details"]["allowed"]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("movie.mkv", "video/x-matroska"),
        ("IMG_0001.MOV", "video/quicktime"),
        ("clip.m4v", "video/mp4"),
    ],
)
async def test_upload_guesses_type_from_extension(client, name, expected):
    r = await client.post(
        "/api/v1/videos/upload",
        files={"file": (name, b"x" * 100, "application/octet-stream")},
    )
    assert r.status_code == 201
    assert r.json()["content_type"] == expected


async def test_upload_rejects_empty_file(client):
    r = await client.post("/api/v1/videos/upload", files=mp4_upload(b""))
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"


async def test_upload_rejects_oversized_file(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_upload_bytes", 1000)
    r = await client.post("/api/v1/videos/upload", files=mp4_upload(b"x" * 5000))
    assert r.status_code == 413
    assert r.json()["error"]["details"] == {"max_bytes": 1000}


async def test_upload_requires_file(client):
    r = await client.post("/api/v1/videos/upload", data={"title": "x"})
    assert r.status_code == 422
    assert r.json()["error"]["details"][0]["loc"] == ["body", "file"]


async def test_upload_is_rate_limited(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "upload_rate_limit_per_minute", 2)
    codes = [
        (await client.post("/api/v1/videos/upload", files=mp4_upload())).status_code
        for _ in range(3)
    ]
    assert codes == [201, 201, 429]


async def test_list_get_and_paginate(client):
    ids = []
    for i in range(3):
        r = await client.post("/api/v1/videos/upload", files=mp4_upload(name=f"v{i}.mp4"))
        ids.append(r.json()["id"])

    page = (await client.get("/api/v1/videos", params={"limit": 2})).json()
    assert page["total"] == 3 and len(page["items"]) == 2
    assert page["items"][0]["id"] == ids[-1]  # newest first
    page2 = (await client.get("/api/v1/videos", params={"limit": 2, "offset": 2})).json()
    assert [v["id"] for v in page2["items"]] == [ids[0]]

    filtered = (await client.get("/api/v1/videos", params={"status": "READY"})).json()
    assert filtered["total"] == 0

    one = await client.get(f"/api/v1/videos/{ids[1]}")
    assert one.status_code == 200 and one.json()["original_filename"] == "v1.mp4"


async def test_get_missing_video_uses_error_envelope(client):
    r = await client.get(f"/api/v1/videos/{uuid.uuid4()}")
    assert r.status_code == 404
    assert set(r.json()["error"]) == {"code", "message", "details"}
    assert r.json()["error"]["code"] == "not_found"


async def test_invalid_uuid_is_validation_error(client):
    r = await client.get("/api/v1/videos/not-a-uuid")
    assert r.status_code == 422


async def test_delete_removes_row_and_storage(client, aws):
    vid = (await client.post("/api/v1/videos/upload", files=mp4_upload())).json()["id"]
    aws.client.put_object(Bucket=aws.bucket, Key=f"videos/{vid}/cmaf/master.m3u8", Body=b"#EXTM3U")
    assert list(aws.list_keys(f"uploads/{vid}/"))
    r = await client.delete(f"/api/v1/videos/{vid}")
    assert r.status_code == 204
    assert list(aws.list_keys(f"videos/{vid}/")) == []
    assert list(aws.list_keys(f"uploads/{vid}/")) == []
    assert (await client.get(f"/api/v1/videos/{vid}")).status_code == 404
    assert (await client.delete(f"/api/v1/videos/{vid}")).status_code == 404


async def test_presigned_multipart_upload_flow(client, aws, monkeypatch):
    monkeypatch.setattr(get_settings(), "multipart_part_size_bytes", 5 * 1024 * 1024)
    size = 6 * 1024 * 1024 + 123  # forces 2 parts of >= 5 MiB
    r = await client.post(
        "/api/v1/videos/upload/presign",
        json={"filename": "big.mp4", "content_type": "video/mp4", "size_bytes": size},
    )
    assert r.status_code == 201, r.text
    presign = r.json()
    assert presign["part_size"] >= 5 * 1024 * 1024
    assert [p["part_number"] for p in presign["parts"]] == [1, 2]
    assert "X-Amz-Signature" in presign["parts"][0]["url"]

    video = (await client.get(f"/api/v1/videos/{presign['video_id']}")).json()
    assert video["status"] == "UPLOADING"
    # Submitting a job before the upload completes is a conflict.
    r = await client.post("/api/v1/jobs", json={"video_id": presign["video_id"]})
    assert r.status_code == 409

    # Simulate the browser PUTting each part (moto intercepts the S3 API, not raw URLs).
    payload = b"a" * size
    etags = []
    for part in presign["parts"]:
        start = (part["part_number"] - 1) * presign["part_size"]
        resp = aws.client.upload_part(
            Bucket=aws.bucket,
            Key=presign["key"],
            UploadId=presign["upload_id"],
            PartNumber=part["part_number"],
            Body=payload[start : start + presign["part_size"]],
        )
        etags.append({"part_number": part["part_number"], "etag": resp["ETag"]})

    r = await client.post(
        "/api/v1/videos/upload/complete", json={"video_id": presign["video_id"], "parts": etags}
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "UPLOADED"
    assert r.json()["size_bytes"] == size
    assert aws.exists(presign["key"])

    # Completing twice is a conflict.
    r = await client.post(
        "/api/v1/videos/upload/complete", json={"video_id": presign["video_id"], "parts": etags}
    )
    assert r.status_code == 409


async def test_presign_rejects_large_and_bad_type(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_upload_bytes", 100)
    r = await client.post(
        "/api/v1/videos/upload/presign",
        json={"filename": "a.mp4", "content_type": "video/mp4", "size_bytes": 101},
    )
    assert r.status_code == 413
    monkeypatch.setattr(get_settings(), "max_upload_bytes", 10**9)
    r = await client.post(
        "/api/v1/videos/upload/presign",
        json={"filename": "a.exe", "content_type": "application/x-msdownload", "size_bytes": 10},
    )
    assert r.status_code == 415


@pytest.mark.parametrize("bad", [{"parts": []}, {"parts": [{"part_number": 0, "etag": "x"}]}])
async def test_complete_validates_parts(client, bad):
    r = await client.post(
        "/api/v1/videos/upload/complete", json={"video_id": str(uuid.uuid4()), **bad}
    )
    assert r.status_code == 422


async def test_openapi_is_documented(client):
    spec = (await client.get("/openapi.json")).json()
    tags = {t["name"] for t in spec["tags"]}
    assert {"videos", "jobs", "system"} <= tags
    for path, ops in spec["paths"].items():
        for op in ops.values():
            assert op.get("summary"), f"{path} is missing a summary"


async def test_network_profile_disabled_by_default(client):
    r = await client.get("/api/v1/network/profile")
    assert r.status_code == 200
    assert r.json()["enabled"] is False
    assert [p["id"] for p in r.json()["presets"]] == ["unthrottled", "4g", "3g", "slow"]
    r = await client.put("/api/v1/network/profile", json={"preset": "3g"})
    assert r.status_code == 503
