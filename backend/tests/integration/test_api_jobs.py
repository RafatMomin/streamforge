import uuid
from datetime import timedelta

from app.domain.states import JobStatus, VideoStatus
from app.models import EncodingJob, Video, utcnow
from app.workers.pipeline import reap_stale_jobs


async def upload(client, name="clip.mp4") -> str:
    r = await client.post("/api/v1/videos/upload", files={"file": (name, b"x" * 512, "video/mp4")})
    assert r.status_code == 201
    return r.json()["id"]


async def test_submit_job_enqueues_and_is_idempotent(client, enqueued):
    vid = await upload(client)
    r = await client.post("/api/v1/jobs", json={"video_id": vid})
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["status"] == "QUEUED" and job["progress"] == 0
    assert job["segment_duration"] == 4
    assert enqueued == [job["id"]]

    again = await client.post("/api/v1/jobs", json={"video_id": vid})
    assert again.status_code == 200
    assert again.json()["id"] == job["id"]
    assert enqueued == [job["id"]]  # not enqueued twice

    video = (await client.get(f"/api/v1/videos/{vid}")).json()
    assert video["status"] == "PROCESSING"
    assert video["latest_job"]["id"] == job["id"]


async def test_submit_with_options(client):
    vid = await upload(client)
    r = await client.post(
        "/api/v1/jobs",
        json={"video_id": vid, "renditions": ["720p", "360p", "360p"], "segment_duration": 6},
    )
    assert r.status_code == 201
    assert r.json()["requested_renditions"] == ["360p", "720p"]
    assert r.json()["segment_duration"] == 6


async def test_submit_validation(client):
    vid = await upload(client)
    r = await client.post("/api/v1/jobs", json={"video_id": vid, "renditions": ["8k"]})
    assert r.status_code == 422 and r.json()["error"]["details"]["unknown"] == ["8k"]
    r = await client.post("/api/v1/jobs", json={"video_id": vid, "segment_duration": 0})
    assert r.status_code == 422
    r = await client.post("/api/v1/jobs", json={"video_id": str(uuid.uuid4())})
    assert r.status_code == 404


async def test_get_and_list_jobs(client):
    v1, v2 = await upload(client), await upload(client)
    j1 = (await client.post("/api/v1/jobs", json={"video_id": v1})).json()
    j2 = (await client.post("/api/v1/jobs", json={"video_id": v2})).json()
    await client.post(f"/api/v1/jobs/{j2['id']}/cancel")

    assert (await client.get(f"/api/v1/jobs/{j1['id']}")).json()["id"] == j1["id"]
    assert (await client.get(f"/api/v1/jobs/{uuid.uuid4()}")).status_code == 404

    all_jobs = (await client.get("/api/v1/jobs")).json()
    assert all_jobs["total"] == 2
    queued = (await client.get("/api/v1/jobs", params={"status": "QUEUED"})).json()
    assert [j["id"] for j in queued["items"]] == [j1["id"]]
    by_video = (await client.get("/api/v1/jobs", params={"video_id": v2})).json()
    assert [j["id"] for j in by_video["items"]] == [j2["id"]]
    bad = await client.get("/api/v1/jobs", params={"status": "DANCING"})
    assert bad.status_code == 422


async def test_cancel_then_retry(client, enqueued):
    vid = await upload(client)
    job = (await client.post("/api/v1/jobs", json={"video_id": vid})).json()

    r = await client.post(f"/api/v1/jobs/{job['id']}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    assert r.json()["finished_at"] is not None
    video = (await client.get(f"/api/v1/videos/{vid}")).json()
    assert video["status"] == "UPLOADED"

    # Cancelling a cancelled job is an invalid transition.
    r = await client.post(f"/api/v1/jobs/{job['id']}/cancel")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "invalid_state_transition"
    assert r.json()["error"]["details"] == {"from": "CANCELLED", "to": "CANCELLED"}

    r = await client.post(f"/api/v1/jobs/{job['id']}/retry")
    assert r.status_code == 200
    assert r.json()["status"] == "QUEUED"
    assert r.json()["retry_count"] == 1
    assert r.json()["finished_at"] is None
    assert len(enqueued) == 2


async def test_retry_of_active_job_is_rejected(client):
    vid = await upload(client)
    job = (await client.post("/api/v1/jobs", json={"video_id": vid})).json()
    r = await client.post(f"/api/v1/jobs/{job['id']}/retry")
    assert r.status_code == 409


async def test_retry_blocked_when_another_job_is_active(client):
    vid = await upload(client)
    first = (await client.post("/api/v1/jobs", json={"video_id": vid})).json()
    await client.post(f"/api/v1/jobs/{first['id']}/cancel")
    second = (await client.post("/api/v1/jobs", json={"video_id": vid})).json()
    assert second["id"] != first["id"]
    r = await client.post(f"/api/v1/jobs/{first['id']}/retry")
    assert r.status_code == 409


async def test_sse_stream_for_finished_job(client):
    vid = await upload(client)
    job = (await client.post("/api/v1/jobs", json={"video_id": vid})).json()
    await client.post(f"/api/v1/jobs/{job['id']}/cancel")
    async with client.stream("GET", f"/api/v1/jobs/{job['id']}/events") as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        body = "".join([chunk async for chunk in r.aiter_text()])
    assert "event: progress" in body and '"status":"CANCELLED"' in body
    assert "event: done" in body
    assert (await client.get(f"/api/v1/jobs/{uuid.uuid4()}/events")).status_code == 404


async def test_delete_video_cancels_active_jobs(client):
    vid = await upload(client)
    job = (await client.post("/api/v1/jobs", json={"video_id": vid})).json()
    assert (await client.delete(f"/api/v1/videos/{vid}")).status_code == 204
    assert (await client.get(f"/api/v1/jobs/{job['id']}")).status_code == 404


def test_stale_job_reaper(sync_db):
    video = Video(
        title="t",
        original_filename="t.mp4",
        content_type="video/mp4",
        source_key="k",
        status=VideoStatus.PROCESSING,
    )
    sync_db.add(video)
    sync_db.flush()
    old = utcnow() - timedelta(hours=1)
    stuck = EncodingJob(video_id=video.id, status=JobStatus.TRANSCODING, updated_at=old)
    fresh = EncodingJob(video_id=video.id, status=JobStatus.TRANSCODING)
    queued_old = EncodingJob(video_id=video.id, status=JobStatus.QUEUED, updated_at=old)
    sync_db.add_all([stuck, fresh, queued_old])
    sync_db.commit()
    # SQLAlchemy's onupdate would bump updated_at on commit; force the stale timestamp.
    sync_db.query(EncodingJob).filter(EncodingJob.id == stuck.id).update(
        {"updated_at": old}, synchronize_session=False
    )
    sync_db.commit()

    assert reap_stale_jobs(sync_db, timeout_seconds=900) == 1
    sync_db.expire_all()
    assert sync_db.get(EncodingJob, stuck.id).status == JobStatus.FAILED
    assert "reaped" in sync_db.get(EncodingJob, stuck.id).error_message
    assert sync_db.get(EncodingJob, fresh.id).status == JobStatus.TRANSCODING
    assert sync_db.get(EncodingJob, queued_old.id).status == JobStatus.QUEUED
    assert sync_db.get(Video, video.id).status == VideoStatus.FAILED
