import unittest
from investing_calendar_widget import widget_url

URL = "https://sslecal2.investing.com/?countries=5&importance=3&calType=week"


class InvestingWidgetTests(unittest.TestCase):
    def test_url(self):
        self.assertEqual(widget_url(URL), URL)

    def test_generated_html(self):
        html = '<iframe src="' + URL.replace("&", "&amp;") + '"></iframe><div>Attribution</div>'
        self.assertEqual(widget_url(html), URL)

    def test_rejects_nonofficial_or_unsafe(self):
        for value in ("javascript:alert(1)", "http://sslecal2.investing.com/?x=1",
                      "https://sslecal2.investing.com.evil.test/?x=1",
                      "https://evil.test/?x=1", "https://user@sslecal2.investing.com/?x=1",
                      "https://sslecal2.investing.com:444/?x=1", URL + "#fragment",
                      '<iframe src="' + URL + '"></iframe><iframe src="' + URL + '"></iframe>'):
            with self.subTest(value=value):
                self.assertIsNone(widget_url(value))


if __name__ == "__main__":
    unittest.main()
