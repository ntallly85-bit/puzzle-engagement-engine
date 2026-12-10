from __future__ import annotations

from datetime import UTC, datetime

import pytest

from engagement_engine.analytics import (
    AnalyticsCatalog,
    AnalyticsError,
    CsvAnalyticsEngine,
    InstagramAnalyticsEngine,
    TikTokAnalyticsEngine,
    VideoPerformanceContext,
    YouTubeAnalyticsEngine,
)
from engagement_engine.models import EndingType


def _context(video_id, channel_id="ch1", duration_s=None):
    return VideoPerformanceContext(
        video_id=video_id,
        channel_id=channel_id,
        puzzle_type="odd_one_out",
        hook_style="zoom",
        thinking_time_s=4,
        ending_type=EndingType.SMART_LOOP,
        duration_s=duration_s,
    )


def test_catalog_round_trip(tmp_path):
    path = tmp_path / "catalog.json"
    catalog = AnalyticsCatalog(path, [_context("v1")])
    catalog.save()
    loaded = AnalyticsCatalog.from_file(path)
    downloaded = loaded.get("v1")
    assert downloaded is not None
    assert downloaded.puzzle_type == "odd_one_out"


def test_catalog_validation_errors(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text('{"videos": [{}]}', encoding="utf-8")
    with pytest.raises(AnalyticsError, match="invalid analytics catalog"):
        AnalyticsCatalog.from_file(path)
    with pytest.raises(AnalyticsError, match="must be a JSON"):
        bad = tmp_path / "bad2.json"
        bad.write_text("1", encoding="utf-8")
        AnalyticsCatalog.from_file(bad)
    with pytest.raises(AnalyticsError, match="no path"):
        AnalyticsCatalog().save()


def test_youtube_analytics_maps_real_metrics(live_http_server):
    live_http_server.routes[("GET", "/youtube/v3/channels")] = (
        200,
        {},
        {"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "PL1"}}}]},
    )
    live_http_server.routes[("GET", "/youtube/v3/playlistItems")] = (
        200,
        {},
        {
            "items": [
                {"contentDetails": {"videoId": "v1"}},
                {"contentDetails": {"videoId": "v2"}},
            ]
        },
    )
    live_http_server.routes[("GET", "/youtube/v3/videos")] = (
        200,
        {},
        {
            "items": [
                {
                    "id": "v1",
                    "statistics": {
                        "viewCount": "100",
                        "likeCount": "10",
                        "commentCount": "3",
                    },
                    "snippet": {"publishedAt": "2026-01-01T00:00:00Z"},
                },
                {
                    "id": "v2",
                    "statistics": {
                        "viewCount": "50",
                        "likeCount": "5",
                        "commentCount": "1",
                    },
                    "snippet": {"publishedAt": "2025-01-01T00:00:00Z"},
                },
            ]
        },
    )
    live_http_server.routes[("GET", "/analytics")] = (
        200,
        {},
        {
            "columnHeaders": [
                {"name": "video"},
                {"name": "views"},
                {"name": "averageViewDuration"},
                {"name": "averageViewPercentage"},
                {"name": "likes"},
                {"name": "comments"},
                {"name": "shares"},
            ],
            "rows": [["v1", 120, 7.5, 62.5, 12, 4, 2]],
        },
    )
    catalog = AnalyticsCatalog(contexts=[_context("v1"), _context("v2")])
    engine = YouTubeAnalyticsEngine(
        channel_id="ch1",
        catalog=catalog,
        token="token",
        http=None,
        base_url=live_http_server.base_url + "/youtube/v3",
        analytics_url=live_http_server.base_url + "/analytics",
        now=datetime(2026, 2, 1, tzinfo=UTC),
    )
    records = engine.fetch_records("ch1", since=datetime(2025, 6, 1, tzinfo=UTC))
    assert len(records) == 1
    record = records[0]
    assert record.views == 120
    assert record.avg_watch_time_s == 7.5
    assert record.completion_rate == 0.625
    assert record.comments == 4
    assert record.shares == 2
    assert record.hook_retention_3s is None
    assert record.source == "youtube"
    assert any(
        request["headers"].get("Authorization") == "Bearer token"
        for request in live_http_server.requests
    )


def test_youtube_api_key_mode_and_bad_channel(live_http_server):
    live_http_server.routes[("GET", "/youtube/v3/channels")] = (200, {}, {"items": []})
    engine = YouTubeAnalyticsEngine(
        channel_id="ch1",
        catalog=AnalyticsCatalog(),
        api_key="key",
        base_url=live_http_server.base_url + "/youtube/v3",
        analytics_url=live_http_server.base_url + "/analytics",
    )
    with pytest.raises(AnalyticsError, match="channel not found"):
        engine.fetch_records("ch1")
    assert "key=key" in live_http_server.requests[-1]["path"]
    with pytest.raises(AnalyticsError, match="bound to"):
        engine.fetch_records("other")


def test_tiktok_analytics(live_http_server):
    live_http_server.routes[("POST", "/video/list/")] = (
        200,
        {},
        {
            "data": {
                "videos": [
                    {
                        "id": "t1",
                        "create_time": 1767225600,
                        "view_count": 1000,
                        "like_count": 10,
                        "comment_count": 2,
                        "share_count": 1,
                    }
                ],
                "cursor": 0,
            }
        },
    )
    engine = TikTokAnalyticsEngine(
        channel_id="ch1",
        catalog=AnalyticsCatalog(contexts=[_context("t1")]),
        token="token",
        base_url=live_http_server.base_url,
        now=datetime(2026, 2, 1, tzinfo=UTC),
    )
    records = engine.fetch_records("ch1")
    assert records[0].views == 1000
    assert records[0].source == "tiktok"
    assert records[0].completion_rate is None
    assert "fields=" in live_http_server.requests[0]["path"]
    with pytest.raises(AnalyticsError, match="bound to"):
        engine.fetch_records("other")


def test_instagram_analytics(live_http_server):
    live_http_server.routes[("GET", "/v20.0/ig1/media")] = (
        200,
        {},
        {
            "data": [
                {
                    "id": "i1",
                    "timestamp": "2026-01-01T00:00:00Z",
                    "insights": {
                        "data": [
                            {"name": "plays", "values": [{"value": 500}]},
                            {"name": "likes", "values": [{"value": 20}]},
                            {"name": "comments", "values": [{"value": 3}]},
                            {"name": "shares", "values": [{"value": 4}]},
                            {
                                "name": "ig_reels_avg_watch_time",
                                "values": [{"value": 5000}],
                            },
                        ]
                    },
                }
            ]
        },
    )
    engine = InstagramAnalyticsEngine(
        channel_id="ch1",
        ig_user_id="ig1",
        catalog=AnalyticsCatalog(contexts=[_context("i1", duration_s=10)]),
        token="token",
        base_url=live_http_server.base_url + "/v20.0",
        now=datetime(2026, 2, 1, tzinfo=UTC),
    )
    record = engine.fetch_records("ch1")[0]
    assert record.views == 500
    assert record.avg_watch_time_s == 5
    assert record.completion_rate == 0.5
    assert record.source == "instagram"
    assert "access_token=token" in live_http_server.requests[0]["path"]


def test_composite_and_csv_analytics(tmp_path):
    csv_path = tmp_path / "records.csv"
    csv_path.write_text(
        "video_id,channel_id,puzzle_type,hook_style,thinking_time_s,views,source,measured_at\n"
        "c1,ch1,logic,zoom,4,10,csv,2026-01-01T00:00:00Z\n",
        encoding="utf-8",
    )
    csv_engine = CsvAnalyticsEngine(csv_path)
    records = csv_engine.fetch_records("ch1")
    assert records[0].video_id == "c1"
    assert records[0].channel_id == "ch1"
    with pytest.raises(AnalyticsError, match="not found"):
        CsvAnalyticsEngine(tmp_path / "missing.csv").fetch_records("ch1")


def test_analytics_constructor_requires_credentials():
    with pytest.raises(AnalyticsError, match="token or API key"):
        YouTubeAnalyticsEngine(channel_id="c", catalog=AnalyticsCatalog())
    with pytest.raises(AnalyticsError, match="access token"):
        TikTokAnalyticsEngine(channel_id="c", catalog=AnalyticsCatalog(), token="")
    with pytest.raises(AnalyticsError, match="access token"):
        InstagramAnalyticsEngine(
            channel_id="c", ig_user_id="i", catalog=AnalyticsCatalog(), token=""
        )
