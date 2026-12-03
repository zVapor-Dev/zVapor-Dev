import unittest
from collections import Counter
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse
from xml.etree import ElementTree

import update_stats


class ProfileStatsTests(unittest.TestCase):
    def test_pagination_keeps_every_public_repository(self):
        first_page = [{"private": False, "id": index} for index in range(100)]
        second_page = [{"private": True, "id": 100}, {"private": False, "id": 101}]
        with patch.object(update_stats, "github_json", side_effect=[first_page, second_page]) as api:
            repositories = update_stats.public_repositories("example")
        self.assertEqual(len(repositories), 101)
        self.assertEqual(repositories[-1]["id"], 101)
        self.assertIn("page=2", api.call_args_list[1].args[0])

    def test_forks_count_as_repositories_but_not_earned_stats_or_languages(self):
        repos = [
            {"private": False, "fork": False, "full_name": "example/original", "stargazers_count": 7, "forks_count": 2},
            {"private": False, "fork": True, "full_name": "example/fork", "stargazers_count": 100, "forks_count": 50},
            {"private": True, "fork": False, "full_name": "example/private", "stargazers_count": 200, "forks_count": 99},
        ]
        responses = [
            {"followers": 4}, repos, {"Python": 200, "HTML": 100},
            {"total_count": 12, "incomplete_results": False},
            {"total_count": 3, "incomplete_results": False},
        ]
        with patch.object(update_stats, "github_json", side_effect=responses) as api:
            metrics, languages = update_stats.collect_stats("example")
        self.assertEqual(dict(metrics), {
            "Public repositories": 2, "Stars earned": 7, "Followers": 4,
            "Public pull requests": 12, "Public issues": 3, "Forks received": 2,
        })
        self.assertEqual(languages, Counter({"Python": 200, "HTML": 100}))
        paths = [call.args[0] for call in api.call_args_list]
        self.assertEqual([path for path in paths if path.endswith("/languages")], ["/repos/example/original/languages"])
        for path, kind in zip(paths[-2:], ("pr", "issue")):
            query = parse_qs(urlparse(path).query)["q"][0]
            self.assertEqual(query, f"is:{kind} is:public author:example")

    def test_incomplete_search_and_api_errors_fail_the_refresh(self):
        with patch.object(update_stats, "github_json", return_value={"incomplete_results": True, "total_count": 1}):
            with self.assertRaisesRegex(RuntimeError, "incomplete pr"):
                update_stats.contribution_count("example", "pr")
        error = HTTPError("https://api.github.com", 403, "rate limited", {}, None)
        with patch.object(update_stats, "github_json", side_effect=error):
            with self.assertRaises(HTTPError):
                update_stats.collect_stats("example")

    def test_language_shares_include_the_long_tail(self):
        languages = Counter({"A": 40, "B": 20, "C": 15, "D": 10, "E": 5, "F": 6, "G": 4})
        shares = update_stats.language_shares(languages)
        self.assertEqual([name for name, _ in shares], ["A", "B", "C", "D", "F", "Other"])
        self.assertAlmostEqual(sum(percentage for _, percentage in shares), 100)
        self.assertEqual(shares[-1], ("Other", 9.0))
        self.assertEqual(update_stats.language_shares(Counter()), [])
        self.assertEqual(update_stats.language_shares(Counter({"Python": 0})), [])

    def test_cards_are_valid_svg_for_both_themes_and_escape_labels(self):
        for theme in update_stats.THEMES.values():
            cards = [
                update_stats.stats_card([("Stars & forks", 1234)], theme, "2026-01-01"),
                update_stats.languages_card(Counter({"A&B <test>": 1}), theme, "2026-01-01"),
                update_stats.languages_card(Counter(), theme, "2026-01-01"),
            ]
            for svg in cards:
                root = ElementTree.fromstring(svg)
                self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg")
                self.assertNotIn("<script", svg)
                self.assertNotIn("href=", svg)
            self.assertIn("1,234", cards[0])
            self.assertIn("A&amp;B &lt;test&gt;", cards[1])
            self.assertIn("No public language data yet.", cards[2])

    def test_theme_text_meets_contrast_requirements(self):
        def luminance(color):
            channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in channels]
            return sum(value * weight for value, weight in zip(linear, (0.2126, 0.7152, 0.0722)))

        for theme in update_stats.THEMES.values():
            background = luminance(theme["background"])
            for color in (theme["text"], theme["muted"], *theme["metrics"]):
                foreground = luminance(color)
                contrast = (max(background, foreground) + 0.05) / (min(background, foreground) + 0.05)
                self.assertGreaterEqual(contrast, 4.5, (color, theme["background"]))


if __name__ == "__main__":
    unittest.main()
