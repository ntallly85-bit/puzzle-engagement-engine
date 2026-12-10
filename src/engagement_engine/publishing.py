"""Publishing and scheduling for rendered Shorts.

The clients implement the real upload protocols used by YouTube Shorts,
TikTok's Content Posting API and Instagram Reels Graph API. Credentials are
always supplied by the caller (normally from environment variables). A dry-run
publisher and a persistent scheduler make the workflow testable and restart
safe without pretending that a post was published.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

from pydantic import Field

from .errors import EngagementEngineError
from .integrations.http import HttpClient, HttpError, UrllibHttpClient, with_query
from .models import StrictModel, VideoMetadata, utcnow
from .storage import JsonFileStore, JsonlStore


class PublishingError(EngagementEngineError):
    """A platform rejected a post or the local publisher configuration is invalid."""


class PublishStatus(StrEnum):
    PUBLISHED = "published"
    DRY_RUN = "dry_run"
    FAILED = "failed"
    SCHEDULED = "scheduled"


class PublishPlatform(StrEnum):
    YOUTUBE = "youtube"
    TIKTOK = "tiktok"
    INSTAGRAM = "instagram"


class PublishRequest(StrictModel):
    platform: PublishPlatform
    video_path: str = Field(min_length=1)
    title: str = Field(min_length=1, max_length=100)
    description: str = ""
    hashtags: list[str] = Field(default_factory=list)
    privacy: str = "public"
    idempotency_key: str | None = None
    video_url: str | None = None
    scheduled_at: datetime | None = None
    extra: dict[str, Any] = Field(default_factory=dict)

    def download_metadata(self) -> VideoMetadata:
        return VideoMetadata(
            title=self.title,
            description=self.description,
            hashtags=self.hashtags,
        )


class PublishReceipt(StrictModel):
    request_id: str
    platform: PublishPlatform
    status: PublishStatus
    video_id: str | None = None
    url: str | None = None
    message: str = ""
    published_at: datetime = Field(default_factory=utcnow)
    attempts: int = 1
    raw_response: dict[str, Any] = Field(default_factory=dict)


class Publisher(Protocol):
    def publish(self, request: PublishRequest) -> PublishReceipt: ...


def _video_bytes(request: PublishRequest) -> bytes:
    path = Path(request.video_path)
    if not path.is_file():
        raise PublishingError(f"video not found: {path}")
    data = path.read_bytes()
    if len(data) < 1024:
        raise PublishingError(f"video is too small to publish: {path}")
    if data[4:8] != b"ftyp":
        raise PublishingError(f"not an MP4 file (missing ftyp box): {path}")
    return data


def _request_id(request: PublishRequest) -> str:
    if request.idempotency_key:
        return request.idempotency_key
    digest = hashlib.sha256(
        json.dumps(request.model_dump(mode="json"), sort_keys=True).encode("utf-8")
    ).hexdigest()
    return f"{request.platform.value}-{digest[:24]}"


class YouTubeShortsPublisher:
    def __init__(
        self,
        token: str,
        *,
        http: HttpClient | None = None,
        upload_url: str = "https://www.googleapis.com/upload/youtube/v3/videos",
        poll_timeout_s: float = 0.0,
    ) -> None:
        if not token:
            raise PublishingError("YouTube access token is required")
        self.token = token
        self.http = http or UrllibHttpClient()
        self.upload_url = upload_url
        self.poll_timeout_s = poll_timeout_s

    def publish(self, request: PublishRequest) -> PublishReceipt:
        data = _video_bytes(request)
        init = self.http.request(
            "POST",
            with_query(
                self.upload_url, {"uploadType": "resumable", "part": "snippet,status"}
            ),
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json; charset=UTF-8",
                "X-Upload-Content-Length": str(len(data)),
                "X-Upload-Content-Type": "video/mp4",
            },
            json_body={
                "snippet": {
                    "title": request.title,
                    "description": request.description,
                    "tags": [tag.lstrip("#") for tag in request.hashtags],
                },
                "status": {"privacyStatus": request.privacy},
            },
            idempotent=False,
        )
        location = _header(init, "Location")
        if not location:
            raise PublishingError("YouTube did not return a resumable upload URL")
        uploaded = self.http.request(
            "PUT",
            location,
            headers={"Content-Type": "video/mp4", "Content-Length": str(len(data))},
            data=data,
            idempotent=True,
        )
        payload = uploaded.json()
        video_id = payload.get("id") if isinstance(payload, dict) else None
        if not video_id:
            raise PublishingError("YouTube upload response is missing video id")
        return PublishReceipt(
            request_id=_request_id(request),
            platform=PublishPlatform.YOUTUBE,
            status=PublishStatus.PUBLISHED,
            video_id=str(video_id),
            url=f"https://youtube.com/shorts/{video_id}",
            message="YouTube Shorts uploaded",
            raw_response=_small_json(payload),
        )


class TikTokPublisher:
    def __init__(
        self,
        token: str,
        *,
        http: HttpClient | None = None,
        base_url: str = "https://open.tiktokapis.com/v2",
        poll_attempts: int = 5,
        poll_interval_s: float = 1.0,
        sleep: Any = time.sleep,
    ) -> None:
        if not token:
            raise PublishingError("TikTok access token is required")
        self.token = token
        self.http = http or UrllibHttpClient()
        self.base_url = base_url.rstrip("/")
        self.poll_attempts = poll_attempts
        self.poll_interval_s = poll_interval_s
        self.sleep = sleep

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }

    def publish(self, request: PublishRequest) -> PublishReceipt:
        data = _video_bytes(request)
        init = self.http.request(
            "POST",
            f"{self.base_url}/post/publish/video/init/",
            headers=self._headers(),
            json_body={
                "post_info": {
                    "title": request.title[:2200],
                    "privacy_level": "PUBLIC_TO_EVERYONE"
                    if request.privacy == "public"
                    else "SELF_ONLY",
                    "disable_duet": False,
                    "disable_comment": False,
                    "disable_stitch": False,
                },
                "source_info": {
                    "source": "FILE_UPLOAD",
                    "video_size": len(data),
                    "chunk_size": len(data),
                    "total_chunk_count": 1,
                },
            },
            idempotent=False,
        )
        payload = init.json()
        data_obj = payload.get("data", {}) if isinstance(payload, dict) else {}
        upload_url = data_obj.get("upload_url") if isinstance(data_obj, dict) else None
        publish_id = data_obj.get("publish_id") if isinstance(data_obj, dict) else None
        if not upload_url or not publish_id:
            raise PublishingError(
                "TikTok init response is missing upload_url or publish_id"
            )
        self.http.request(
            "PUT",
            upload_url,
            headers={
                "Content-Type": "video/mp4",
                "Content-Range": f"bytes 0-{len(data) - 1}/{len(data)}",
            },
            data=data,
            idempotent=True,
        )
        status = self._wait_for_publish(str(publish_id))
        return PublishReceipt(
            request_id=_request_id(request),
            platform=PublishPlatform.TIKTOK,
            status=PublishStatus.PUBLISHED,
            video_id=str(publish_id),
            url=f"https://www.tiktok.com/@/video/{publish_id}",
            message=f"TikTok post uploaded ({status})",
            raw_response={"publish_id": publish_id, "status": status},
        )

    def _wait_for_publish(self, publish_id: str) -> str:
        last = "PROCESSING"
        for attempt in range(self.poll_attempts):
            if attempt:
                self.sleep(self.poll_interval_s)
            response = self.http.request(
                "POST",
                f"{self.base_url}/post/publish/status/fetch/",
                headers=self._headers(),
                json_body={"publish_id": publish_id},
                idempotent=True,
            )
            payload = response.json()
            data = payload.get("data", {}) if isinstance(payload, dict) else {}
            last = str(data.get("status", last)) if isinstance(data, dict) else last
            if last in {"PUBLISH_COMPLETE", "PUBLISHED", "SUCCESS"}:
                return last
            if last in {"FAILED", "PUBLISH_FAILED"}:
                raise PublishingError(f"TikTok rejected the post: {last}")
        raise PublishingError(f"TikTok post did not complete: {last}")


class InstagramReelsPublisher:
    """Graph API publisher.

    Instagram requires a publicly reachable HTTPS video URL; it does not accept
    a local file upload from this client. The caller must provide ``video_url``
    (for example a signed CDN URL) and the local file is only used for checks.
    """

    def __init__(
        self,
        token: str,
        ig_user_id: str,
        *,
        http: HttpClient | None = None,
        base_url: str = "https://graph.facebook.com/v20.0",
        poll_attempts: int = 10,
        poll_interval_s: float = 2.0,
        sleep: Any = time.sleep,
    ) -> None:
        if not token:
            raise PublishingError("Instagram access token is required")
        if not ig_user_id:
            raise PublishingError("Instagram user id is required")
        self.token = token
        self.ig_user_id = ig_user_id
        self.http = http or UrllibHttpClient()
        self.base_url = base_url.rstrip("/")
        self.poll_attempts = poll_attempts
        self.poll_interval_s = poll_interval_s
        self.sleep = sleep

    def _url(self, path: str) -> str:
        return f"{self.base_url}/{path}"

    def publish(self, request: PublishRequest) -> PublishReceipt:
        _video_bytes(request)
        if not request.video_url or not request.video_url.startswith("https://"):
            raise PublishingError(
                "Instagram Reels requires a public HTTPS video_url; local uploads are not supported"
            )
        caption = "\n\n".join(
            part
            for part in [request.title, request.description, " ".join(request.hashtags)]
            if part
        )
        container = self.http.request(
            "POST",
            self._url(f"{self.ig_user_id}/media"),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data=with_query(
                "",
                {
                    "media_type": "REELS",
                    "video_url": request.video_url,
                    "caption": caption,
                    "share_to_feed": "true",
                    "access_token": self.token,
                },
            )
            .lstrip("?")
            .encode("utf-8"),
            idempotent=False,
        ).json()
        creation_id = container.get("id") if isinstance(container, dict) else None
        if not creation_id:
            raise PublishingError("Instagram did not return a creation id")
        self._wait_for_container(str(creation_id))
        published = self.http.request(
            "POST",
            self._url(f"{self.ig_user_id}/media_publish"),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data=with_query(
                "",
                {"creation_id": creation_id, "access_token": self.token},
            )
            .lstrip("?")
            .encode("utf-8"),
            idempotent=False,
        ).json()
        media_id = published.get("id") if isinstance(published, dict) else None
        if not media_id:
            raise PublishingError("Instagram did not return a media id")
        return PublishReceipt(
            request_id=_request_id(request),
            platform=PublishPlatform.INSTAGRAM,
            status=PublishStatus.PUBLISHED,
            video_id=str(media_id),
            url=f"https://www.instagram.com/reel/{media_id}",
            message="Instagram Reel published",
            raw_response=_small_json(published),
        )

    def _wait_for_container(self, creation_id: str) -> None:
        last = "IN_PROGRESS"
        for attempt in range(self.poll_attempts):
            if attempt:
                self.sleep(self.poll_interval_s)
            payload = self.http.request(
                "GET",
                with_query(
                    self._url(creation_id),
                    {
                        "fields": "status_code,status",
                        "access_token": self.token,
                    },
                ),
                idempotent=True,
            ).json()
            last = (
                str(payload.get("status_code", last))
                if isinstance(payload, dict)
                else last
            )
            if last in {"FINISHED", "PUBLISHED"}:
                return
            if last in {"ERROR", "EXPIRED"}:
                detail = (
                    payload.get("status", last) if isinstance(payload, dict) else last
                )
                raise PublishingError(f"Instagram container failed: {detail}")
        raise PublishingError(f"Instagram container did not finish: {last}")


class DryRunPublisher:
    """Validates the request and writes a receipt without contacting a platform."""

    def __init__(self, output_dir: str | Path) -> None:
        self.output_dir = Path(output_dir)

    def publish(self, request: PublishRequest) -> PublishReceipt:
        _video_bytes(request)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        request_id = _request_id(request)
        safe_name = re.sub(r"[^A-Za-z0-9_.-]", "_", request_id)[:100] or "post"
        path = self.output_dir / f"{safe_name}.dry-run.json"
        receipt = PublishReceipt(
            request_id=request_id,
            platform=request.platform,
            status=PublishStatus.DRY_RUN,
            message="dry run: request validated; no platform call made",
        )
        path.write_text(
            json.dumps(
                {
                    "request": request.model_dump(mode="json"),
                    "receipt": receipt.model_dump(mode="json"),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return receipt


class PublishService:
    """Idempotent publisher with a durable receipt log."""

    def __init__(self, data_dir: str | Path) -> None:
        self.store = JsonlStore(Path(data_dir) / "publishing" / "receipts.jsonl")

    def publish(self, request: PublishRequest, publisher: Publisher) -> PublishReceipt:
        request_id = _request_id(request)
        existing = self._find(request_id)
        if existing and existing.status in {
            PublishStatus.PUBLISHED,
            PublishStatus.DRY_RUN,
        }:
            return existing
        receipt = publisher.publish(request)
        receipt = receipt.model_copy(update={"request_id": request_id})
        self.store.upsert(receipt.model_dump(mode="json"), key="request_id")
        return receipt

    def receipts(self) -> list[PublishReceipt]:
        return [PublishReceipt.model_validate(item) for item in self.store.read_all()]

    def _find(self, request_id: str) -> PublishReceipt | None:
        for receipt in self.receipts():
            if receipt.request_id == request_id:
                return receipt
        return None


class ScheduledStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    PUBLISHED = "published"
    FAILED = "failed"


class ScheduledPost(StrictModel):
    post_id: str
    request: PublishRequest
    run_at: datetime
    status: ScheduledStatus = ScheduledStatus.PENDING
    attempts: int = 0
    max_attempts: int = Field(default=3, ge=1)
    last_error: str | None = None
    receipt: PublishReceipt | None = None


class PostScheduler:
    """Persistent due-post queue with bounded exponential retry."""

    def __init__(self, data_dir: str | Path) -> None:
        self.path = Path(data_dir) / "scheduling" / "queue.json"
        self.store = JsonFileStore(self.path)
        self._posts: list[ScheduledPost] | None = None

    def _load(self) -> list[ScheduledPost]:
        if self._posts is None:
            raw = self.store.read({"posts": []})
            self._posts = [
                ScheduledPost.model_validate(item) for item in raw.get("posts", [])
            ]
        return self._posts

    def _save(self) -> None:
        self.store.write(
            {"posts": [post.model_dump(mode="json") for post in self._load()]}
        )

    def enqueue(
        self,
        request: PublishRequest,
        *,
        run_at: datetime | None = None,
        max_attempts: int = 3,
    ) -> ScheduledPost:
        if max_attempts < 1:
            raise PublishingError("max_attempts must be at least 1")
        run_at = run_at or request.scheduled_at or utcnow()
        if run_at.tzinfo is None:
            run_at = run_at.replace(tzinfo=UTC)
        post = ScheduledPost(
            post_id=_request_id(request),
            request=request,
            run_at=run_at,
            max_attempts=max_attempts,
        )
        posts = self._load()
        existing = next((item for item in posts if item.post_id == post.post_id), None)
        if existing is not None:
            return existing
        posts.append(post)
        self._save()
        return post

    def list(self) -> list[ScheduledPost]:
        return list(self._load())

    def cancel(self, post_id: str) -> bool:
        posts = self._load()
        for post in posts:
            if post.post_id == post_id and post.status in {
                ScheduledStatus.PENDING,
                ScheduledStatus.FAILED,
            }:
                posts.remove(post)
                self._save()
                return True
        return False

    def run_due(
        self,
        publisher: Publisher | Callable[[PublishRequest], Publisher],
        *,
        now: datetime | None = None,
        service: PublishService | None = None,
    ) -> list[PublishReceipt]:
        now = now or utcnow()
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)
        receipts: list[PublishReceipt] = []
        changed = False
        for post in self._load():
            if post.status not in {ScheduledStatus.PENDING, ScheduledStatus.FAILED}:
                continue
            if post.run_at > now or post.attempts >= post.max_attempts:
                continue
            post.status = ScheduledStatus.RUNNING
            post.attempts += 1
            changed = True
            try:
                selected = publisher(post.request) if callable(publisher) else publisher
                receipt = (
                    service.publish(post.request, selected)
                    if service is not None
                    else selected.publish(post.request)
                )
                post.receipt = receipt
                post.status = ScheduledStatus.PUBLISHED
                post.last_error = None
                receipts.append(receipt)
            except (PublishingError, HttpError, OSError, EngagementEngineError) as exc:
                post.last_error = str(exc)
                if post.attempts >= post.max_attempts:
                    post.status = ScheduledStatus.FAILED
                else:
                    post.status = ScheduledStatus.PENDING
                    post.run_at = now + timedelta(
                        seconds=min(3600, 60 * (2 ** (post.attempts - 1)))
                    )
            self._save()
        if changed:
            self._save()
        return receipts


def _header(response: Any, name: str) -> str | None:
    for key, value in response.headers.items():
        if key.lower() == name.lower():
            return value
    return None


def _small_json(payload: Any) -> dict[str, Any]:
    """Keep provider responses useful but bounded in the receipt log."""
    if not isinstance(payload, dict):
        return {}
    text = json.dumps(payload, ensure_ascii=False)
    if len(text) <= 4000:
        return payload
    return {"truncated": True, "preview": text[:4000]}


def publisher_from_env(
    platform: PublishPlatform,
    *,
    env: dict[str, str] | None = None,
    http: HttpClient | None = None,
    dry_run: bool = False,
    dry_run_dir: str | Path = "out/dry-run",
    ig_user_id: str | None = None,
) -> Publisher:
    values = os.environ if env is None else env
    if dry_run:
        return DryRunPublisher(dry_run_dir)
    if platform is PublishPlatform.YOUTUBE:
        return YouTubeShortsPublisher(values.get("YOUTUBE_ACCESS_TOKEN", ""), http=http)
    if platform is PublishPlatform.TIKTOK:
        return TikTokPublisher(values.get("TIKTOK_ACCESS_TOKEN", ""), http=http)
    if platform is PublishPlatform.INSTAGRAM:
        user_id = ig_user_id or values.get("INSTAGRAM_USER_ID", "")
        return InstagramReelsPublisher(
            values.get("INSTAGRAM_ACCESS_TOKEN", ""), user_id, http=http
        )
    raise PublishingError(f"unsupported platform: {platform}")
