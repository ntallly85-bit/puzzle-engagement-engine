from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from engagement_engine.publishing import (
    DryRunPublisher,
    InstagramReelsPublisher,
    PostScheduler,
    PublishingError,
    PublishPlatform,
    PublishRequest,
    PublishService,
    PublishStatus,
    ScheduledStatus,
    TikTokPublisher,
    YouTubeShortsPublisher,
    publisher_from_env,
)


@pytest.fixture
def video_file(tmp_path):
    path = tmp_path / "video.mp4"
    path.write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\x00" * 2048)
    return path


def _request(video_file, platform=PublishPlatform.YOUTUBE, **update):
    data = {
        "platform": platform,
        "video_path": str(video_file),
        "title": "لغز سريع",
        "description": "وصف",
        "hashtags": ["#لغز", "#ذكاء"],
        "idempotency_key": "post-1",
    }
    data.update(update)
    return PublishRequest(**data)


def test_youtube_resumable_upload(live_http_server, video_file):
    live_http_server.routes[("POST", "/upload")] = (
        200,
        {"Location": live_http_server.base_url + "/upload/video"},
        {},
    )
    live_http_server.routes[("PUT", "/upload/video")] = (200, {}, {"id": "yt1"})
    receipt = YouTubeShortsPublisher(
        "token", upload_url=live_http_server.base_url + "/upload"
    ).publish(_request(video_file))
    assert receipt.status is PublishStatus.PUBLISHED
    assert receipt.video_id == "yt1"
    assert receipt.url == "https://youtube.com/shorts/yt1"
    init = live_http_server.requests[0]
    assert init["headers"]["Authorization"] == "Bearer token"
    assert init["headers"]["X-Upload-Content-Length"] == "2060"
    assert live_http_server.requests[1]["method"] == "PUT"
    assert len(live_http_server.requests[1]["body"]) == 2060


def test_youtube_rejects_invalid_video(live_http_server, tmp_path):
    path = tmp_path / "bad.mp4"
    path.write_bytes(b"not a video")
    with pytest.raises(PublishingError, match="too small"):
        YouTubeShortsPublisher("token").publish(_request(path))
    path.write_bytes(b"\x00\x00\x00\x00nope" + b"\x00" * 2048)
    with pytest.raises(PublishingError, match="not an MP4"):
        YouTubeShortsPublisher("token").publish(_request(path))
    with pytest.raises(PublishingError, match="video not found"):
        YouTubeShortsPublisher("token").publish(_request(tmp_path / "missing.mp4"))


def test_youtube_missing_location(live_http_server, video_file):
    live_http_server.routes[("POST", "/upload")] = (200, {}, {})
    with pytest.raises(PublishingError, match="upload URL"):
        YouTubeShortsPublisher(
            "token", upload_url=live_http_server.base_url + "/upload"
        ).publish(_request(video_file))


def test_tiktok_upload_and_poll(live_http_server, video_file):
    live_http_server.routes[("POST", "/post/publish/video/init/")] = (
        200,
        {},
        {
            "data": {
                "upload_url": live_http_server.base_url + "/upload",
                "publish_id": "tt1",
            }
        },
    )
    live_http_server.routes[("PUT", "/upload")] = (200, {}, {})
    live_http_server.routes[("POST", "/post/publish/status/fetch/")] = (
        200,
        {},
        {"data": {"status": "PUBLISH_COMPLETE"}},
    )
    receipt = TikTokPublisher(
        "token", base_url=live_http_server.base_url, poll_interval_s=0
    ).publish(_request(video_file, PublishPlatform.TIKTOK))
    assert receipt.video_id == "tt1"
    assert receipt.status is PublishStatus.PUBLISHED
    assert "Content-Range" in live_http_server.requests[1]["headers"]


def test_tiktok_failed_status(live_http_server, video_file):
    live_http_server.routes[("POST", "/post/publish/video/init/")] = (
        200,
        {},
        {
            "data": {
                "upload_url": live_http_server.base_url + "/upload",
                "publish_id": "tt1",
            }
        },
    )
    live_http_server.routes[("PUT", "/upload")] = (200, {}, {})
    live_http_server.routes[("POST", "/post/publish/status/fetch/")] = (
        200,
        {},
        {"data": {"status": "FAILED"}},
    )
    with pytest.raises(PublishingError, match="rejected"):
        TikTokPublisher(
            "token", base_url=live_http_server.base_url, poll_interval_s=0
        ).publish(_request(video_file, PublishPlatform.TIKTOK))


def test_instagram_container_and_publish(live_http_server, video_file):
    live_http_server.routes[("POST", "/ig1/media")] = (200, {}, {"id": "container1"})
    live_http_server.routes[("GET", "/container1")] = (
        200,
        {},
        {"status_code": "FINISHED"},
    )
    live_http_server.routes[("POST", "/ig1/media_publish")] = (
        200,
        {},
        {"id": "media1"},
    )
    receipt = InstagramReelsPublisher(
        "token", "ig1", base_url=live_http_server.base_url, poll_interval_s=0
    ).publish(
        _request(
            video_file,
            PublishPlatform.INSTAGRAM,
            video_url="https://cdn.example.com/video.mp4",
        )
    )
    assert receipt.video_id == "media1"
    assert receipt.status is PublishStatus.PUBLISHED
    form = live_http_server.requests[0]["body"].decode()
    assert "media_type=REELS" in form
    assert "video_url=https" in form


def test_instagram_requires_public_url(live_http_server, video_file):
    with pytest.raises(PublishingError, match="public HTTPS"):
        InstagramReelsPublisher(
            "token", "ig1", base_url=live_http_server.base_url
        ).publish(_request(video_file, PublishPlatform.INSTAGRAM))


def test_dry_run_and_idempotent_service(tmp_path, video_file):
    request = _request(video_file)
    publisher = DryRunPublisher(tmp_path / "dry")
    service = PublishService(tmp_path / "data")
    first = service.publish(request, publisher)
    second = service.publish(request, publisher)
    assert first.status is PublishStatus.DRY_RUN
    assert second == first
    assert (tmp_path / "dry" / "post-1.dry-run.json").exists()
    assert service.receipts()[0].request_id == "post-1"


def test_publisher_from_env(tmp_path, monkeypatch, video_file):
    publisher = publisher_from_env(PublishPlatform.YOUTUBE, env={}, dry_run=True)
    assert isinstance(publisher, DryRunPublisher)
    for platform, key in (
        (PublishPlatform.YOUTUBE, "YOUTUBE_ACCESS_TOKEN"),
        (PublishPlatform.TIKTOK, "TIKTOK_ACCESS_TOKEN"),
    ):
        with pytest.raises(PublishingError, match="required"):
            publisher_from_env(platform, env={})
        selected = publisher_from_env(platform, env={key: "token"})
        assert selected is not None
    with pytest.raises(PublishingError, match="required"):
        publisher_from_env(PublishPlatform.INSTAGRAM, env={}, ig_user_id="i")
    selected = publisher_from_env(
        PublishPlatform.INSTAGRAM,
        env={"INSTAGRAM_ACCESS_TOKEN": "token"},
        ig_user_id="i",
    )
    assert isinstance(selected, InstagramReelsPublisher)


def test_scheduler_runs_due_and_retries(tmp_path, video_file):
    scheduler = PostScheduler(tmp_path / "data")
    now = datetime(2026, 1, 1, tzinfo=UTC)
    post = scheduler.enqueue(_request(video_file), run_at=now, max_attempts=2)
    assert post.status is ScheduledStatus.PENDING
    assert scheduler.list()[0].post_id == post.post_id

    class Fail:
        def publish(self, request):
            raise PublishingError("temporary")

    assert scheduler.run_due(Fail(), now=now) == []
    assert scheduler.list()[0].status is ScheduledStatus.PENDING
    assert scheduler.list()[0].attempts == 1
    assert scheduler.run_due(Fail(), now=now + timedelta(days=1)) == []
    assert scheduler.list()[0].status is ScheduledStatus.FAILED
    assert scheduler.cancel(post.post_id)


def test_scheduler_publishes_and_cancels(tmp_path, video_file):
    scheduler = PostScheduler(tmp_path / "data")
    now = datetime(2026, 1, 1, tzinfo=UTC)
    post = scheduler.enqueue(_request(video_file), run_at=now + timedelta(hours=1))
    assert scheduler.run_due(DryRunPublisher(tmp_path / "dry"), now=now) == []
    receipts = scheduler.run_due(
        DryRunPublisher(tmp_path / "dry"), now=now + timedelta(hours=2)
    )
    assert len(receipts) == 1
    assert scheduler.list()[0].status is ScheduledStatus.PUBLISHED
    assert not scheduler.cancel(post.post_id)
    other = scheduler.enqueue(_request(video_file, idempotency_key="other"))
    assert scheduler.cancel(other.post_id)


def test_scheduler_mixed_platform_resolver(tmp_path, video_file):
    scheduler = PostScheduler(tmp_path / "data")
    now = datetime(2026, 1, 1, tzinfo=UTC)
    scheduler.enqueue(_request(video_file), run_at=now)
    seen = []

    def resolver(request):
        seen.append(request.platform)
        return DryRunPublisher(tmp_path / "dry")

    scheduler.run_due(resolver, now=now)
    assert seen == [PublishPlatform.YOUTUBE]
