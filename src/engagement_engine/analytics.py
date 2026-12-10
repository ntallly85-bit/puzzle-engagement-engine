"""Platform analytics ingestion for the performance learning loop.

The adapters normalize only metrics the platform actually returns. Missing
metrics stay ``None``; the learning layer excludes them from samples. A local
catalog maps platform video ids to puzzle metadata because invented puzzle
types or hook styles would corrupt the learning report.
"""

from __future__ import annotations

import csv
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .errors import EngagementEngineError
from .integrations.http import HttpClient, UrllibHttpClient, with_query
from .models import EndingType, PerformanceRecord, StrictModel
from .storage import JsonFileStore


class AnalyticsError(EngagementEngineError):
    """A platform analytics payload could not be normalized safely."""


class VideoPerformanceContext(StrictModel):
    """Metadata that platforms do not expose and the engine must not invent."""

    video_id: str
    channel_id: str
    plan_id: str | None = None
    puzzle_type: str
    hook_style: str
    thinking_time_s: float
    ending_type: EndingType = EndingType.SOLUTION_ONLY
    published_at: datetime | None = None
    duration_s: float | None = None


class AnalyticsCatalog:
    """Local, auditable map from platform video ids to puzzle metadata."""

    def __init__(
        self,
        path: str | Path | None = None,
        contexts: Iterable[VideoPerformanceContext] = (),
    ) -> None:
        self.path = Path(path) if path is not None else None
        self._contexts = {context.video_id: context for context in contexts}

    def get(self, video_id: str) -> VideoPerformanceContext | None:
        return self._contexts.get(video_id)

    def add(self, context: VideoPerformanceContext) -> None:
        self._contexts[context.video_id] = context

    @classmethod
    def from_file(cls, path: str | Path) -> AnalyticsCatalog:
        raw = JsonFileStore(path).read({"videos": []})
        if isinstance(raw, list):
            items = raw
        elif isinstance(raw, dict):
            items = raw.get("videos", [])
        else:
            raise AnalyticsError("analytics catalog must be a JSON object or list")
        try:
            return cls(
                path=path,
                contexts=[
                    VideoPerformanceContext.model_validate(item) for item in items
                ],
            )
        except Exception as exc:
            raise AnalyticsError(f"invalid analytics catalog: {exc}") from exc

    def save(self) -> None:
        if self.path is None:
            raise AnalyticsError("catalog has no path")
        JsonFileStore(self.path).write(
            {
                "videos": [
                    context.model_dump(mode="json")
                    for context in self._contexts.values()
                ]
            }
        )

    def all(self) -> list[VideoPerformanceContext]:
        return list(self._contexts.values())


def _iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int(value: Any) -> int | None:
    number = _number(value)
    return int(number) if number is not None else None


def _record(
    context: VideoPerformanceContext,
    *,
    views: int | None,
    source: str,
    measured_at: datetime,
    retention_rate: float | None = None,
    avg_watch_time_s: float | None = None,
    completion_rate: float | None = None,
    hook_retention_3s: float | None = None,
    replays: int | None = None,
    rewatch_rate: float | None = None,
    comments: int | None = None,
    shares: int | None = None,
    likes: int | None = None,
) -> PerformanceRecord | None:
    if views is None or views <= 0:
        return None
    return PerformanceRecord(
        video_id=context.video_id,
        channel_id=context.channel_id,
        plan_id=context.plan_id,
        puzzle_type=context.puzzle_type,
        hook_style=context.hook_style,
        thinking_time_s=context.thinking_time_s,
        ending_type=context.ending_type,
        views=views,
        retention_rate=retention_rate,
        avg_watch_time_s=avg_watch_time_s,
        completion_rate=completion_rate,
        hook_retention_3s=hook_retention_3s,
        replays=replays,
        rewatch_rate=rewatch_rate,
        comments=comments,
        shares=shares,
        likes=likes,
        source=source,
        measured_at=measured_at,
    )


class YouTubeAnalyticsEngine:
    """YouTube Data + Analytics API adapter for Shorts.

    ``averageViewPercentage`` is stored as completion rate, which is how
    YouTube defines it. YouTube does not expose a 3-second retention metric
    through this API, so that value remains ``None``.
    """

    def __init__(
        self,
        *,
        channel_id: str,
        catalog: AnalyticsCatalog,
        token: str | None = None,
        api_key: str | None = None,
        uploads_playlist_id: str | None = None,
        http: HttpClient | None = None,
        base_url: str = "https://www.googleapis.com/youtube/v3",
        analytics_url: str = "https://youtubeanalytics.googleapis.com/v2/reports",
        max_videos: int = 50,
        now: datetime | None = None,
    ) -> None:
        if not token and not api_key:
            raise AnalyticsError("YouTube analytics needs a token or API key")
        self.channel_id = channel_id
        self.catalog = catalog
        self.token = token
        self.api_key = api_key
        self.uploads_playlist_id = uploads_playlist_id
        self.http = http or UrllibHttpClient()
        self.base_url = base_url.rstrip("/")
        self.analytics_url = analytics_url
        self.max_videos = max_videos
        self.now = now or datetime.now(UTC)

    def _auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    def _params(self, params: dict[str, Any]) -> dict[str, Any]:
        if self.api_key and not self.token:
            params["key"] = self.api_key
        return params

    def _get(self, url: str, params: dict[str, Any]) -> Any:
        response = self.http.request(
            "GET",
            with_query(url, self._params(params)),
            headers=self._auth_headers(),
            idempotent=True,
        )
        return response.json()

    def _uploads(self) -> list[str]:
        playlist = self.uploads_playlist_id
        if not playlist:
            payload = self._get(
                f"{self.base_url}/channels",
                {"part": "contentDetails", "id": self.channel_id},
            )
            items = payload.get("items", []) if isinstance(payload, dict) else []
            if not items:
                raise AnalyticsError(f"YouTube channel not found: {self.channel_id}")
            playlist = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        video_ids: list[str] = []
        page_token: str | None = None
        while len(video_ids) < self.max_videos:
            payload = self._get(
                f"{self.base_url}/playlistItems",
                {
                    "part": "contentDetails",
                    "playlistId": playlist,
                    "maxResults": min(50, self.max_videos - len(video_ids)),
                    "pageToken": page_token,
                },
            )
            for item in payload.get("items", []) if isinstance(payload, dict) else []:
                video_ids.append(item["contentDetails"]["videoId"])
            page_token = (
                payload.get("nextPageToken") if isinstance(payload, dict) else None
            )
            if not page_token:
                break
        return video_ids

    def _statistics(self, video_ids: list[str]) -> dict[str, dict[str, Any]]:
        stats: dict[str, dict[str, Any]] = {}
        for start in range(0, len(video_ids), 50):
            payload = self._get(
                f"{self.base_url}/videos",
                {
                    "part": "statistics,snippet",
                    "id": ",".join(video_ids[start : start + 50]),
                },
            )
            for item in payload.get("items", []) if isinstance(payload, dict) else []:
                stats[item["id"]] = item
        return stats

    def _analytics(
        self, video_ids: list[str], since: datetime
    ) -> dict[str, dict[str, float]]:
        end = self.now.date().isoformat()
        start = (
            since.date() if since else (self.now - timedelta(days=28)).date()
        ).isoformat()
        payload = self._get(
            self.analytics_url,
            {
                "ids": f"channel=={self.channel_id}",
                "startDate": start,
                "endDate": end,
                "metrics": "views,averageViewDuration,averageViewPercentage,likes,comments,shares",
                "dimensions": "video",
                "sort": "-views",
                "maxResults": len(video_ids) or 1,
            },
        )
        headers = [
            str(item.get("name", ""))
            for item in (
                payload.get("columnHeaders", []) if isinstance(payload, dict) else []
            )
        ]
        result: dict[str, dict[str, float]] = {}
        for row in payload.get("rows", []) if isinstance(payload, dict) else []:
            if not headers or "video" not in headers:
                continue
            item = dict(zip(headers, row, strict=False))
            video_id = str(item.get("video", ""))
            if video_id in video_ids:
                result[video_id] = {
                    key: value
                    for key, value in item.items()
                    if key != "video" and isinstance(value, (int, float))
                }
        return result

    def fetch_records(
        self, channel_id: str, since: datetime | None = None
    ) -> list[PerformanceRecord]:
        if channel_id != self.channel_id:
            raise AnalyticsError(
                f"adapter is bound to {self.channel_id!r}, not {channel_id!r}"
            )
        video_ids = self._uploads()
        stats = self._statistics(video_ids)
        analytics = self._analytics(video_ids, since or self.now - timedelta(days=28))
        records: list[PerformanceRecord] = []
        for video_id in video_ids:
            context = self.catalog.get(video_id)
            if context is None or context.channel_id != channel_id:
                continue
            item = stats.get(video_id, {})
            snippet = item.get("snippet", {}) if isinstance(item, dict) else {}
            published = _iso(snippet.get("publishedAt")) if snippet else None
            if since is not None and published is not None and published < since:
                continue
            values = analytics.get(video_id, {})
            statistics = item.get("statistics", {}) if isinstance(item, dict) else {}
            views = _int(values.get("views", statistics.get("viewCount")))
            completion = _number(values.get("averageViewPercentage"))
            record = _record(
                context,
                views=views,
                source="youtube",
                measured_at=self.now,
                avg_watch_time_s=_number(values.get("averageViewDuration")),
                completion_rate=(completion / 100.0)
                if completion is not None
                else None,
                comments=_int(values.get("comments", statistics.get("commentCount"))),
                shares=_int(values.get("shares")),
                likes=_int(values.get("likes", statistics.get("likeCount"))),
            )
            if record is not None:
                records.append(record)
        return records


class TikTokAnalyticsEngine:
    """TikTok Open API video list adapter.

    TikTok's public list endpoint exposes views/likes/comments/shares. It does
    not expose completion or replay metrics here, so those stay ``None``.
    """

    def __init__(
        self,
        *,
        channel_id: str,
        catalog: AnalyticsCatalog,
        token: str,
        http: HttpClient | None = None,
        base_url: str = "https://open.tiktokapis.com/v2",
        max_videos: int = 100,
        now: datetime | None = None,
    ) -> None:
        if not token:
            raise AnalyticsError("TikTok analytics needs an access token")
        self.channel_id = channel_id
        self.catalog = catalog
        self.token = token
        self.http = http or UrllibHttpClient()
        self.base_url = base_url.rstrip("/")
        self.max_videos = max_videos
        self.now = now or datetime.now(UTC)

    def _fetch_page(
        self, cursor: int | None
    ) -> tuple[list[dict[str, Any]], int | None]:
        response = self.http.request(
            "POST",
            with_query(
                f"{self.base_url}/video/list/",
                {
                    "fields": "id,title,create_time,view_count,like_count,comment_count,share_count",
                },
            ),
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
            json_body={"max_count": min(100, self.max_videos), "cursor": cursor},
            idempotent=True,
        )
        payload = response.json()
        data = payload.get("data", {}) if isinstance(payload, dict) else {}
        videos = data.get("videos", []) if isinstance(data, dict) else []
        next_cursor = data.get("cursor") if isinstance(data, dict) else None
        return videos, int(next_cursor) if next_cursor else None

    def fetch_records(
        self, channel_id: str, since: datetime | None = None
    ) -> list[PerformanceRecord]:
        if channel_id != self.channel_id:
            raise AnalyticsError(
                f"adapter is bound to {self.channel_id!r}, not {channel_id!r}"
            )
        records: list[PerformanceRecord] = []
        cursor: int | None = None
        seen: set[str] = set()
        while len(records) < self.max_videos:
            videos, cursor = self._fetch_page(cursor)
            if not videos:
                break
            for video in videos:
                video_id = str(video.get("id", ""))
                if not video_id or video_id in seen:
                    continue
                seen.add(video_id)
                context = self.catalog.get(video_id)
                if context is None or context.channel_id != channel_id:
                    continue
                created = _iso(
                    str(video["create_time"]) if "create_time" in video else None
                )
                if created is None and video.get("create_time"):
                    created = datetime.fromtimestamp(int(video["create_time"]), tz=UTC)
                if since is not None and created is not None and created < since:
                    continue
                record = _record(
                    context,
                    views=_int(video.get("view_count")),
                    source="tiktok",
                    measured_at=self.now,
                    comments=_int(video.get("comment_count")),
                    shares=_int(video.get("share_count")),
                    likes=_int(video.get("like_count")),
                )
                if record is not None:
                    records.append(record)
                if len(records) >= self.max_videos:
                    break
            if not cursor:
                break
        return records


class InstagramAnalyticsEngine:
    """Instagram Graph API Reels insights adapter."""

    def __init__(
        self,
        *,
        channel_id: str,
        ig_user_id: str,
        catalog: AnalyticsCatalog,
        token: str,
        http: HttpClient | None = None,
        base_url: str = "https://graph.facebook.com/v20.0",
        max_videos: int = 50,
        now: datetime | None = None,
    ) -> None:
        if not token:
            raise AnalyticsError("Instagram analytics needs an access token")
        self.channel_id = channel_id
        self.ig_user_id = ig_user_id
        self.catalog = catalog
        self.token = token
        self.http = http or UrllibHttpClient()
        self.base_url = base_url.rstrip("/")
        self.max_videos = max_videos
        self.now = now or datetime.now(UTC)

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        params = {**params, "access_token": self.token}
        response = self.http.request(
            "GET", with_query(f"{self.base_url}/{path}", params), idempotent=True
        )
        payload = response.json()
        if not isinstance(payload, dict):
            raise AnalyticsError("Instagram response must be a JSON object")
        return payload

    def _insights(self, media: dict[str, Any]) -> dict[str, float]:
        metrics: dict[str, float] = {}
        insights = media.get("insights")
        if isinstance(insights, dict):
            for item in insights.get("data", []):
                name = item.get("name")
                values = item.get("values", [])
                if name and values and isinstance(values[0], dict):
                    value = _number(values[0].get("value"))
                    if value is not None:
                        metrics[str(name)] = value
        for key in (
            "plays",
            "likes",
            "comments",
            "shares",
            "saved",
            "ig_reels_avg_watch_time",
        ):
            value = _number(media.get(key))
            if value is not None:
                metrics.setdefault(key, value)
        return metrics

    def fetch_records(
        self, channel_id: str, since: datetime | None = None
    ) -> list[PerformanceRecord]:
        if channel_id != self.channel_id:
            raise AnalyticsError(
                f"adapter is bound to {self.channel_id!r}, not {channel_id!r}"
            )
        payload = self._get(
            f"{self.ig_user_id}/media",
            {
                "fields": (
                    "id,caption,media_product_type,timestamp,"
                    "insights.metric(plays,likes,comments,shares,saved,"
                    "ig_reels_avg_watch_time)"
                ),
                "limit": self.max_videos,
            },
        )
        records: list[PerformanceRecord] = []
        for media in payload.get("data", []) if isinstance(payload, dict) else []:
            video_id = str(media.get("id", ""))
            context = self.catalog.get(video_id)
            if context is None or context.channel_id != channel_id:
                continue
            published = _iso(media.get("timestamp"))
            if since is not None and published is not None and published < since:
                continue
            metrics = self._insights(media)
            avg_watch_ms = metrics.get("ig_reels_avg_watch_time")
            avg_watch_s = avg_watch_ms / 1000.0 if avg_watch_ms is not None else None
            completion = None
            if avg_watch_s is not None and context.duration_s:
                completion = min(1.0, avg_watch_s / context.duration_s)
            record = _record(
                context,
                views=_int(metrics.get("plays")),
                source="instagram",
                measured_at=self.now,
                avg_watch_time_s=avg_watch_s,
                completion_rate=completion,
                comments=_int(metrics.get("comments")),
                shares=_int(metrics.get("shares")),
                likes=_int(metrics.get("likes")),
            )
            if record is not None:
                records.append(record)
        return records


class CompositeAnalyticsEngine:
    """Fan-in adapter for multiple real platform sources."""

    def __init__(self, sources: list[Any]) -> None:
        self.sources = sources

    def fetch_records(
        self, channel_id: str, since: datetime | None = None
    ) -> list[PerformanceRecord]:
        records: list[PerformanceRecord] = []
        for source in self.sources:
            records.extend(source.fetch_records(channel_id, since))
        return records


class CsvAnalyticsEngine:
    """Safe import path for manually exported platform reports.

    The CSV must already contain the PerformanceRecord columns; the adapter
    refuses to infer puzzle metadata from captions or filenames.
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def fetch_records(
        self, channel_id: str, since: datetime | None = None
    ) -> list[PerformanceRecord]:
        if not self.path.exists():
            raise AnalyticsError(f"CSV analytics file not found: {self.path}")
        with self.path.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        records: list[PerformanceRecord] = []
        for row in rows:
            if row.get("channel_id") not in {None, "", channel_id}:
                continue
            if not row.get("channel_id"):
                row["channel_id"] = channel_id
            try:
                record = PerformanceRecord.model_validate(
                    {key: value if value != "" else None for key, value in row.items()}
                )
            except Exception as exc:
                raise AnalyticsError(f"invalid CSV performance record: {exc}") from exc
            if since is None or record.measured_at >= since:
                records.append(record)
        return records
