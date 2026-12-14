"""--render-only는 워드프레스 접속 정보를 스스로 비운다(2026-12-14).

맥 가이드 작업은 `Bash(python3:*)`만 허용한다 — 지시문이 명령 앞에 `WORDPRESS_URL= …`를 붙이게 해서 12/14 가이드가
렌더 단계에서 권한에 막혀 커밋되지 않았다. 이제 명령은 python3로 시작하고, 올리지 않는다는 보장은 프로그램 안에 있다.
"""
import os
import unittest
from pathlib import Path
from unittest import mock

from src import publish_feature

ROOT = Path(__file__).resolve().parents[1]


class RenderOnlyTest(unittest.TestCase):
    def test_render_only_blanks_credentials_before_publish(self):
        seen = {}

        def fake_publish(path, upload, live):
            seen.update({k: os.environ.get(k) for k in publish_feature.WORDPRESS_KEYS}, upload=upload)
            return {}
        with mock.patch.dict(os.environ, {"WORDPRESS_URL": "https://x", "WORDPRESS_USERNAME": "u", "WORDPRESS_APP_PASSWORD": "p"}), \
                mock.patch.object(publish_feature, "publish", side_effect=fake_publish):
            publish_feature.main(["editorial/guides/ko_x.json", "--render-only"])
        self.assertEqual(seen, {"WORDPRESS_URL": "", "WORDPRESS_USERNAME": "", "WORDPRESS_APP_PASSWORD": "", "upload": False})

    def test_guide_routines_start_the_render_command_with_python3(self):
        for name in ("routine_guide_ko.md", "routine_guide_en.md"):
            text = (ROOT / "docs" / name).read_text(encoding="utf-8")
            with self.subTest(doc=name):
                self.assertIn("`python3 -m src.publish_feature editorial/guides/", text)
                self.assertNotIn("WORDPRESS_URL= ", text)


if __name__ == "__main__":
    unittest.main()
