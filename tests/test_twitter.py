import json
import unittest
from unittest.mock import patch

import httpx

from aiaggr.fetchers.twitter import TwitterFetcher


class TwitterFetcherTests(unittest.IsolatedAsyncioTestCase):
    async def collect(self, keys, responses, accounts=("NASA",), limit=20):
        self.requests = []

        def respond(request):
            self.requests.append(request)
            return responses.pop(0)

        with patch("aiaggr.fetchers.twitter.env", side_effect=keys.get):
            fetcher = TwitterFetcher({"accounts": accounts, "limit": limit})
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            return await fetcher.fetch(client)

    async def test_sorsa_uses_separate_key_and_maps_signal(self):
        tweet = {"id": "42", "full_text": "Hello\nworld", "likes_count": 8,
                 "retweet_count": 3, "reply_count": 2,
                 "created_at": "Tue Jan 16 10:30:00 +0000 2024"}
        response = httpx.Response(200, json={"tweets": [tweet, tweet], "next_cursor": "more"})
        signals = await self.collect({"SORSA_API_KEY": "new", "TWITTER_API_KEY": "old"}, [response])
        request, = self.requests
        self.assertEqual(request.method, "POST")
        self.assertEqual(str(request.url), "https://api.sorsa.io/v3/search-tweets")
        self.assertEqual(request.headers["ApiKey"], "new")
        self.assertNotIn("X-API-Key", request.headers)
        self.assertEqual(json.loads(request.content), {
            "query": "from:NASA -filter:replies within_time:24h", "order": "popular",
        })
        signal, = signals
        self.assertEqual(signal.source_key, "twitter")
        self.assertEqual(signal.url, "https://x.com/NASA/status/42")
        self.assertEqual((signal.title, signal.content), ("Hello", "Hello\nworld"))
        self.assertEqual((signal.raw_score, signal.comments), (14, 2))
        self.assertEqual(signal.published_at, "2024-01-16T10:30:00+00:00")

    async def test_sorsa_error_skips_account_without_switching_backends(self):
        signals = await self.collect(
            {"SORSA_API_KEY": "new", "XQUIK_API_KEY": "other"},
            [httpx.Response(429), httpx.Response(200, json={"tweets": [{"id": "1", "full_text": "ok"}]})],
            accounts=("first", "second", "third"), limit=1,
        )
        self.assertEqual([r.url.host for r in self.requests], ["api.sorsa.io"] * 2)
        self.assertEqual(signals[0].author, "second")

    async def test_legacy_fallback_keeps_keys_separate(self):
        signals = await self.collect(
            {"TWITTER_API_KEY": "old", "XQUIK_API_KEY": "other", "SORSA_API_KEY": " "},
            [httpx.Response(410), httpx.Response(200, json={"data": [{"id": "2", "text": "ok"}]})],
        )
        self.assertEqual([r.headers["x-api-key"] for r in self.requests], ["old", "other"])
        self.assertTrue(all("ApiKey" not in r.headers for r in self.requests))
        self.assertEqual(signals[0].title, "ok")

    async def test_no_keys(self):
        self.assertEqual(await self.collect({}, []), [])
        self.assertEqual(self.requests, [])
