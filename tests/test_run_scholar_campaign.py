import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from scripts.run_scholar_campaign import candidates_for_review, query_outcome, run_campaign
from scripts.scholar_campaign import prepare
from scripts.scholar_hygiene.config import get_scholar_user_id
from scripts.scholar_hygiene.search_memory import normalize_query
from scripts.scholar_operation import atomic_json


class CampaignOutcomeTests(unittest.TestCase):
    def test_explicit_stop_reasons_and_unexpected_termination(self):
        self.assertEqual(query_outcome({"status":"exhausted","stop_reason":"no_next_page"}), "exhausted")
        self.assertEqual(query_outcome({"status":"paused","stop_reason":"page_cap"}), "capped")
        self.assertEqual(query_outcome({"status":"paused","stop_reason":"low_yield_8_pages"}), "low_yield")
        with self.assertRaises(RuntimeError):
            query_outcome({"status":"active","stop_reason":"low_yield_8_pages"})

    def test_candidates_require_review_and_exclude_ineligible_rows(self):
        paper={"id":"p","title":"A complete paper about scientific research"}
        row={"doc_id":"d","title":paper["title"],"artifact_file":"capture.json"}
        found=candidates_for_review(paper,[row],{})
        self.assertEqual(found[0]["status"],"needs_review")
        for change in ({"in_profile":True},{"disabled":True}):
            self.assertEqual(candidates_for_review(paper,[{**row,**change}],{}),[])
        self.assertEqual(candidates_for_review(paper,[row],{"candidate_decisions":{"d":{"disposition":"rejected"}}}),[])


class CampaignResumeTests(unittest.IsolatedAsyncioTestCase):
    def ledger(self):
        return prepare({"profile_id":get_scholar_user_id(),"complete":True,
            "captured_at":"2026-12-05T08:00:00+00:00", "rows":[{"row_id":"a","title":"Test paper"}]},[])

    async def capture(self, **args):
        query=args["add_articles_queries"][0]
        out=args["artifact_dir"]
        atomic_json(out/'page_add_articles.json',{"search_query":query,
            "captured_url":"https://scholar.google.com/citations?user="+get_scholar_user_id(),
            "rows":[]})
        atomic_json(args['search_memory_path'],{"query_history":{normalize_query(query):{
            "status":"exhausted","stop_reason":"no_next_page","scanned_starts":["1"]}}})

    async def test_resume_skips_finished_queries_and_retains_failed_attempt(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'coverage.json';atomic_json(path,self.ledger())
            calls=[]
            async def fail_second(**args):
                calls.append(args['add_articles_queries'][0])
                if len(calls)==2:raise RuntimeError('UI drift')
                await self.capture(**args)
            with self.assertRaisesRegex(RuntimeError,'UI drift'):
                await run_campaign(path,cdp_url='fixture',scanner=fail_second,sleep=AsyncMock())
            partial=json.loads(path.read_text())
            self.assertEqual(partial['stop_reason'],'interrupted')
            self.assertEqual(partial['query_results']['test paper']['status'],'interrupted')
            scanner=AsyncMock(side_effect=self.capture)
            result=await run_campaign(path,cdp_url='fixture',scanner=scanner,sleep=AsyncMock())
            self.assertEqual(scanner.await_count,1)
            self.assertEqual(result['stop_reason'],'all_queries_searched')
            self.assertEqual(result['papers'][0]['status'],'searched')
            self.assertEqual(len(result['query_results']['test paper']['attempts']),2)

    async def test_wrong_profile_refused_before_scan(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'coverage.json';ledger=self.ledger();ledger['profile_id']='other'
            atomic_json(path,ledger);scanner=AsyncMock()
            with self.assertRaises(ValueError):
                await run_campaign(path,cdp_url='fixture',scanner=scanner,sleep=AsyncMock())
            scanner.assert_not_awaited()

    async def test_wrong_query_capture_stops_campaign(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'coverage.json';atomic_json(path,self.ledger())
            async def wrong(**args):
                await self.capture(**args)
                capture=args['artifact_dir']/'page_add_articles.json'
                data=json.loads(capture.read_text());data['search_query']='different';atomic_json(capture,data)
            with self.assertRaisesRegex(RuntimeError,'differs'):
                await run_campaign(path,cdp_url='fixture',scanner=wrong,sleep=AsyncMock())
            saved=json.loads(path.read_text())
            self.assertEqual(saved['stop_reason'],'interrupted')
            self.assertEqual(saved['papers'][0]['status'],'pending')
