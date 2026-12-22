from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import Mock, patch
from concurrent.futures import Future
from app import daily
from app.telegram import ApiError
from tests import test_bot as fixtures


class DailyTests(TestCase):
    setUp = fixtures.BotTests.setUp

    def setup_feed(self):
        daily.init(self.feed)
        self.feed.put("owner", 17)
        self.result = ({1, 4, 6}, 3, 3)

    def test_only_seen(self):
        self.setup_feed()
        self.assertEqual([x.id for x in daily.candidates(self.feed, {1})], [1])

    def test_tracking(self):
        self.setup_feed()
        self.feed.mark(1, "apply")
        self.feed.mark(4, "hide")
        self.assertEqual([x.id for x in daily.candidates(self.feed)], [6])

    def test_daily_idempotence(self):
        self.setup_feed()
        api = Mock()
        for _ in range(2):
            daily.deliver(self.feed, "2026-12-22", self.result, api)
        api.assert_called_once()
        self.assertFalse(daily.candidates(self.feed))

    def test_failed_delivery(self):
        self.setup_feed()
        with self.assertRaises(ApiError):
            daily.deliver(self.feed, "today", self.result, Mock(side_effect=ApiError(429, 30)))
        self.assertTrue(daily.candidates(self.feed))

    def test_ambiguous_delivery(self):
        self.setup_feed()
        with self.assertLogs("app.daily"), self.assertRaises(ApiError):
            daily.deliver(self.feed, "today", self.result, Mock(side_effect=ApiError(0)))
        self.assertFalse(daily.candidates(self.feed))
        self.assertEqual(self.db.execute("SELECT state FROM digest_days").fetchone()[0], "pending")

    def test_summer_and_winter(self):
        self.setup_feed()
        for month, hour in [(7, 6), (12, 7)]:
            pool, api = Mock(), Mock()
            future = Future()
            future.set_result(self.result)
            pool.submit.return_value = future
            scheduler = daily.Morning(self.feed, pool, self.path)
            scheduler.tick(api, datetime(2026, month, 22, hour-1, tzinfo=timezone.utc))
            pool.submit.assert_not_called()
            for _ in range(3):
                scheduler.tick(api, datetime(2026, month, 22, hour, tzinfo=timezone.utc))
            api.assert_called_once()

    def test_unpaired(self):
        pool = Mock()
        daily.Morning(self.feed, pool, self.path).tick(Mock(), datetime(2026,12,22,10,tzinfo=timezone.utc))
        pool.submit.assert_not_called()

    def test_collection(self):
        from app.demo import demo_sources, mock_response
        import httpx
        with httpx.Client(transport=httpx.MockTransport(mock_response)) as client:
            with patch("app.daily.sources", return_value=demo_sources(client)):
                seen, good, total = daily.refresh(self.path, self.settings, transport=httpx.MockTransport(mock_response))
        self.assertEqual((len(seen), good, total), (7, 3, 3))
