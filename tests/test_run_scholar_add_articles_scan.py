from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from scripts.run_scholar_add_articles_scan import load_queries, resolve_capture_pages


class TestRunScholarAddArticlesScan(unittest.TestCase):
    def test_load_queries_ignores_blank_lines_and_comments(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "queries.txt"
            path.write_text(
                "\n".join(
                    [
                        "# comment",
                        "",
                        "Kyle Lo",
                        '  "OpenScholar"  ',
                        "# another comment",
                        '"CORD-19"',
                    ]
                )
            )
            self.assertEqual(load_queries(path), ["Kyle Lo", '"OpenScholar"', '"CORD-19"'])

    def test_load_queries_allows_more_than_three_queries_for_deep_batches(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "queries.txt"
            path.write_text("\n".join(f"query {index}" for index in range(5)))
            self.assertEqual(
                load_queries(path),
                ["query 0", "query 1", "query 2", "query 3", "query 4"],
            )

    def test_resolve_capture_pages_preserves_explicit_zero_for_validation(self) -> None:
        self.assertEqual(
            resolve_capture_pages(max_pages=0, capture_add_articles_pages=3),
            0,
        )
        self.assertEqual(
            resolve_capture_pages(max_pages=None, capture_add_articles_pages=3),
            3,
        )


if __name__ == "__main__":
    unittest.main()
