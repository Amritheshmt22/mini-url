"""Tests for miniurl: the RFC 3986 section 5.4 examples, parsing, normalising
and the command line."""

import io
import os
import sys
import unittest
from contextlib import redirect_stdout, redirect_stderr

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import miniurl
from miniurl import URIError, normalize, parse, remove_dot_segments, resolve


class TestRfcExamples(unittest.TestCase):
    """RFC 3986 section 5.4: the examples a conforming resolver must produce."""

    BASE = "http://a/b/c/d;p?q"

    NORMAL = {
        "g:h": "g:h",
        "g": "http://a/b/c/g",
        "./g": "http://a/b/c/g",
        "g/": "http://a/b/c/g/",
        "/g": "http://a/g",
        "//g": "http://g",
        "?y": "http://a/b/c/d;p?y",
        "g?y": "http://a/b/c/g?y",
        "#s": "http://a/b/c/d;p?q#s",
        "g#s": "http://a/b/c/g#s",
        "g?y#s": "http://a/b/c/g?y#s",
        ";x": "http://a/b/c/;x",
        "g;x": "http://a/b/c/g;x",
        "g;x?y#s": "http://a/b/c/g;x?y#s",
        "": "http://a/b/c/d;p?q",
        ".": "http://a/b/c/",
        "./": "http://a/b/c/",
        "..": "http://a/b/",
        "../": "http://a/b/",
        "../g": "http://a/b/g",
        "../..": "http://a/",
        "../../": "http://a/",
        "../../g": "http://a/g",
    }

    ABNORMAL = {
        "../../../g": "http://a/g",
        "../../../../g": "http://a/g",
        "/./g": "http://a/g",
        "/../g": "http://a/g",
        "g.": "http://a/b/c/g.",
        ".g": "http://a/b/c/.g",
        "g..": "http://a/b/c/g..",
        "..g": "http://a/b/c/..g",
        "./../g": "http://a/b/g",
        "./g/.": "http://a/b/c/g/",
        "g/./h": "http://a/b/c/g/h",
        "g/../h": "http://a/b/c/h",
        "g;x=1/./y": "http://a/b/c/g;x=1/y",
        "g;x=1/../y": "http://a/b/c/y",
        "g?y/./x": "http://a/b/c/g?y/./x",
        "g?y/../x": "http://a/b/c/g?y/../x",
        "g#s/./x": "http://a/b/c/g#s/./x",
        "g#s/../x": "http://a/b/c/g#s/../x",
        "http:g": "http:g",
    }

    def check(self, cases, section):
        for reference, expected in cases.items():
            with self.subTest(section=section, reference=reference):
                self.assertEqual(str(resolve(self.BASE, reference)), expected)

    def test_normal_examples(self):
        self.check(self.NORMAL, "5.4.1")

    def test_abnormal_examples(self):
        self.check(self.ABNORMAL, "5.4.2")

    def test_every_example_is_covered(self):
        self.assertEqual(len(self.NORMAL) + len(self.ABNORMAL), 42)


class TestParsing(unittest.TestCase):
    def test_all_components(self):
        url = parse("https://user:pass@example.com:8443/a/b?x=1#frag")
        self.assertEqual(url.scheme, "https")
        self.assertEqual(url.userinfo, "user:pass")
        self.assertEqual(url.host, "example.com")
        self.assertEqual(url.port, 8443)
        self.assertEqual(url.path, "/a/b")
        self.assertEqual(url.query, "x=1")
        self.assertEqual(url.fragment, "frag")

    def test_ipv6_host(self):
        url = parse("http://[::1]:8080/x")
        self.assertEqual(url.host, "[::1]")
        self.assertEqual(url.port, 8080)

    def test_no_query_is_not_the_same_as_empty_query(self):
        self.assertIsNone(parse("http://a/b").query)
        self.assertEqual(parse("http://a/b?").query, "")
        self.assertIsNone(parse("http://a/b").fragment)
        self.assertEqual(parse("http://a/b#").fragment, "")

    def test_an_empty_authority_is_kept(self):
        # "file:///x" and "file:/x" are different URIs.
        self.assertTrue(parse("file:///etc/passwd").has_authority)
        self.assertFalse(parse("file:/etc/passwd").has_authority)
        self.assertEqual(str(parse("file:///etc/passwd")), "file:///etc/passwd")
        self.assertEqual(str(parse("file:/etc/passwd")), "file:/etc/passwd")

    def test_relative_references_parse(self):
        self.assertEqual(parse("../a/b?c").path, "../a/b")
        self.assertEqual(parse("../a/b?c").query, "c")
        self.assertEqual(parse("//host/path").host, "host")

    def test_round_trip(self):
        for text in ["http://a/b/c?d#e", "https://u:p@h:8443/p", "mailto:x@y",
                     "file:///etc/passwd", "//host/x", "/just/a/path", "urn:isbn:1234"]:
            with self.subTest(text=text):
                self.assertEqual(str(parse(text)), text)

    def test_errors(self):
        for text, message in [("http://", "no host"),
                              ("http://host:99999/x", "out of range"),
                              ("http://host:abc/x", "not a number"),
                              ("http://[::1/x", "IPv6")]:
            with self.subTest(text=text):
                with self.assertRaises(URIError) as ctx:
                    parse(text)
                self.assertIn(message, str(ctx.exception))


class TestDotSegments(unittest.TestCase):
    def test_cases(self):
        cases = {
            "/a/b/c/./../../g": "/a/g",
            "mid/content=5/../6": "mid/6",
            "/./g": "/g",
            "/../g": "/g",
            "a/./b": "a/b",
            # Not "b": the algorithm replaces "/../b" with "/b", so the leading
            # slash comes back even though the input had none. Resolution only
            # ever feeds this function paths that start with "/", which is why
            # the asymmetry never shows up in a real merge.
            "a/../b": "/b",
            "../a": "a",
            "a/..": "/",
            "": "",
            "/": "/",
        }
        for path, expected in cases.items():
            with self.subTest(path=path):
                self.assertEqual(remove_dot_segments(path), expected)


class TestNormalizing(unittest.TestCase):
    def normalised(self, text):
        return str(normalize(text))

    def test_scheme_and_host_are_lowercased(self):
        self.assertEqual(self.normalised("HTTP://Example.COM/Path"), "http://example.com/Path")

    def test_default_ports_go_away(self):
        self.assertEqual(self.normalised("http://a:80/x"), "http://a/x")
        self.assertEqual(self.normalised("https://a:443/x"), "https://a/x")
        self.assertEqual(self.normalised("https://a:8443/x"), "https://a:8443/x")

    def test_dot_segments_are_removed(self):
        self.assertEqual(self.normalised("http://a/b/./c/../d"), "http://a/b/d")

    def test_unreserved_escapes_are_decoded(self):
        self.assertEqual(self.normalised("http://a/%7Euser"), "http://a/~user")

    def test_reserved_escapes_are_uppercased_not_decoded(self):
        self.assertEqual(self.normalised("http://a/%2f%41"), "http://a/%2FA")

    def test_a_trailing_slash_is_not_invented(self):
        self.assertEqual(self.normalised("http://a"), "http://a")
        self.assertEqual(self.normalised("http://a/"), "http://a/")

    def test_normalising_twice_changes_nothing(self):
        once = str(normalize("HTTP://A:80/x/../y/%7e?q=%7e#%2f"))
        twice = str(normalize(once))
        self.assertEqual(once, twice)
        self.assertEqual(once, "http://a/y/~?q=~#%2F")


class TestCommandLine(unittest.TestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = miniurl.main(["miniurl.py"] + list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_parse(self):
        code, out, _ = self.run_cli("parse", "https://u@h:8080/p?q#f")
        self.assertEqual(code, 0)
        self.assertIn("scheme:   https", out)
        self.assertIn("port:     8080", out)

    def test_normalize(self):
        code, out, _ = self.run_cli("normalize", "HTTP://A:80/x/../y")
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "http://a/y")

    def test_resolve(self):
        code, out, _ = self.run_cli("resolve", "http://a/b/c/d", "../x")
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "http://a/b/x")

    def test_error_exits_1(self):
        code, _, err = self.run_cli("normalize", "http://")
        self.assertEqual(code, 1)
        self.assertIn("no host", err)

    def test_bad_usage_exits_2(self):
        self.assertEqual(self.run_cli("parse")[0], 2)
        self.assertEqual(self.run_cli("nonsense", "x")[0], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
