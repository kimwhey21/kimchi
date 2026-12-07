"""scripts.site_ui_audit — 작성자 화면 주소는 적어 두지 않고 글의 작성자 링크에서 읽는다(2026-12-07)."""
import unittest

from scripts import site_ui_audit as audit


class _Page:
    def __init__(self, html): self.html = html
    def route(self, *a, **k): pass
    def goto(self, *a, **k): pass
    def content(self): return self.html
    def close(self): pass


class _Browser:
    def __init__(self, html): self.html = html
    def new_page(self, **k): return _Page(self.html)


class AuthorPathTest(unittest.TestCase):
    def test_reads_the_author_link_a_post_actually_carries(self):
        self.assertEqual(audit.author_path('<a href="https://fermata.it.kr/author/kimhui/">글쓴이</a>'), "/author/kimhui/")
        self.assertEqual(audit.author_path('<a href="/author/someone/">'), "/author/someone/")
        self.assertIsNone(audit.author_path('<a href="https://other.example/author/x/">'))

    def test_no_author_slug_is_written_into_the_page_list(self):
        self.assertFalse([p for p, _ in audit.PAGES if p.startswith("/author/")])
        self.assertIn(audit.AUTHOR, [p for p, _ in audit.PAGES])

    def test_missing_author_link_is_a_problem_not_a_silent_skip(self):
        problems = []
        pages = audit.resolve_pages(_Browser("<html>작성자 링크 없음</html>"), problems)
        self.assertEqual(len(problems), 1)
        self.assertNotIn(audit.AUTHOR, [p for p, _ in pages])
        problems = []
        pages = audit.resolve_pages(_Browser('<a href="/author/kimhui/">'), problems)
        self.assertEqual(problems, [])
        self.assertIn("/author/kimhui/", [p for p, _ in pages])


if __name__ == "__main__":
    unittest.main()
