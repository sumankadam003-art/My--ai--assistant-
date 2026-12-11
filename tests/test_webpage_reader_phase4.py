import sys
import types
import unittest
from unittest.mock import patch

import webpage_reader
from webpage_reader import WebpageReadError


def pdf_response(body=b"%PDF-1.7 fixture"):
    return {
        "url": "https://example.org/report.pdf",
        "status": 200,
        "headers": {"content-type": "application/pdf"},
        "body": body,
    }


class ControlledNavigationTests(unittest.TestCase):
    def setUp(self):
        self.source = {
            "url": "https://example.org/research",
            "links": [
                {"text": "Same origin", "url": "https://example.org/related"},
                {"text": "External", "url": "https://outside.example/article"},
                {"text": "Unsafe", "url": "javascript:alert(1)"},
            ],
        }

    @patch("webpage_reader.read_webpage")
    def test_reads_only_selected_links_from_source_page(self, read_page):
        read_page.return_value = {"url": "https://example.org/related", "text": "Related"}
        result = webpage_reader.read_linked_pages(
            self.source, ["https://example.org/related"]
        )
        self.assertEqual(result["status"], "completed")
        self.assertEqual(len(result["pages"]), 1)
        self.assertEqual(result["pages"][0]["page"]["text"], "Related")
        read_page.assert_called_once()
        call_args = read_page.call_args
        self.assertEqual(call_args.args[0], "https://example.org/related")
        self.assertGreater(call_args.kwargs["timeout"], 0)
        self.assertLessEqual(call_args.kwargs["timeout"], 15)
        self.assertEqual(call_args.kwargs["max_bytes"], 1024 * 1024)

    @patch("webpage_reader.read_webpage")
    def test_blocks_cross_origin_navigation_by_default(self, read_page):
        result = webpage_reader.read_linked_pages(
            self.source, ["https://outside.example/article"]
        )
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["errors"][0]["code"], "cross_origin_blocked")
        read_page.assert_not_called()

    def test_rejects_urls_not_present_in_source_page(self):
        with self.assertRaises(WebpageReadError) as caught:
            webpage_reader.read_linked_pages(
                self.source, ["https://example.org/not-listed"]
            )
        self.assertEqual(caught.exception.code, "unlisted_link")

    def test_rejects_unsafe_selected_url(self):
        with self.assertRaises(WebpageReadError) as caught:
            webpage_reader.read_linked_pages(self.source, ["javascript:alert(1)"])
        self.assertEqual(caught.exception.code, "unsupported_scheme")

    def test_navigation_limits_are_bounded(self):
        with self.assertRaises(WebpageReadError) as caught:
            webpage_reader.read_linked_pages(self.source, max_pages=99)
        self.assertEqual(caught.exception.code, "invalid_limit")

    @patch("webpage_reader.read_webpage", side_effect=WebpageReadError("gone", "http_error"))
    def test_navigation_reports_partial_or_failed_retrieval(self, read_page):
        result = webpage_reader.read_linked_pages(
            self.source, ["https://example.org/related"]
        )
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["errors"][0]["code"], "http_error")


class JavaScriptDetectionTests(unittest.TestCase):
    def test_empty_javascript_shell_is_reported_explicitly(self):
        body = '<html><body><div id="root"></div><script src="/app.js"></script></body></html>'
        fake = {
            "url": "https://example.org/app",
            "status": 200,
            "headers": {"content-type": "text/html"},
            "body": body.encode(),
        }
        with patch.object(webpage_reader, "_request_once", return_value=fake):
            with self.assertRaises(WebpageReadError) as caught:
                webpage_reader.read_webpage("https://example.org/app")
        self.assertEqual(caught.exception.code, "javascript_required")

    def test_sparse_page_with_framework_markers_is_flagged(self):
        body = '<html><body><div id="__next">Loading</div><script id="__NEXT_DATA__" type="application/json">{}</script></body></html>'
        fake = {
            "url": "https://example.org/app",
            "status": 200,
            "headers": {"content-type": "text/html"},
            "body": body.encode(),
        }
        with patch.object(webpage_reader, "_request_once", return_value=fake):
            page = webpage_reader.read_webpage("https://example.org/app")
        self.assertEqual(page["rendering_status"], "likely_javascript_required")
        self.assertIn("app_root", page["javascript_signals"])
        self.assertIn("next_data", page["javascript_signals"])

    def test_normal_static_page_is_not_flagged(self):
        body = "<html><body><h1>Research</h1><p>" + ("Useful static content. " * 30) + "</p></body></html>"
        fake = {
            "url": "https://example.org/article",
            "status": 200,
            "headers": {"content-type": "text/html"},
            "body": body.encode(),
        }
        with patch.object(webpage_reader, "_request_once", return_value=fake):
            page = webpage_reader.read_webpage("https://example.org/article")
        self.assertEqual(page["rendering_status"], "static_html")
        self.assertEqual(page["javascript_signals"], [])


class PdfReadingTests(unittest.TestCase):
    def _fake_pypdf(self, reader_type):
        return patch.dict(sys.modules, {"pypdf": types.SimpleNamespace(PdfReader=reader_type)})

    @patch("webpage_reader._request_once", return_value=pdf_response())
    def test_extracts_text_and_metadata_with_limits(self, _request):
        class Page:
            def extract_text(self):
                return "Evidence from page one"

        class Reader:
            is_encrypted = False
            pages = [Page()]
            metadata = types.SimpleNamespace(
                title="Research report", author="A. Researcher",
                subject="Science", creator="Generator", creation_date=None,
            )

            def __init__(self, *_args, **_kwargs):
                pass

        with self._fake_pypdf(Reader):
            result = webpage_reader.read_pdf("https://example.org/report.pdf")
        self.assertEqual(result["text"], "Evidence from page one")
        self.assertEqual(result["page_count"], 1)
        self.assertEqual(result["metadata"]["title"], "Research report")
        self.assertFalse(result["truncated"])

    @patch("webpage_reader._request_once", return_value=pdf_response())
    def test_rejects_encrypted_pdf(self, _request):
        class Reader:
            is_encrypted = True

            def __init__(self, *_args, **_kwargs):
                pass

        with self._fake_pypdf(Reader):
            with self.assertRaises(WebpageReadError) as caught:
                webpage_reader.read_pdf("https://example.org/report.pdf")
        self.assertEqual(caught.exception.code, "encrypted_pdf")

    @patch("webpage_reader._request_once", return_value=pdf_response())
    def test_rejects_pdf_over_page_limit(self, _request):
        class Reader:
            is_encrypted = False
            pages = [object(), object()]

            def __init__(self, *_args, **_kwargs):
                pass

        with self._fake_pypdf(Reader):
            with self.assertRaises(WebpageReadError) as caught:
                webpage_reader.read_pdf("https://example.org/report.pdf", max_pages=1)
        self.assertEqual(caught.exception.code, "pdf_too_many_pages")

    @patch("webpage_reader._request_once", return_value=pdf_response(b"%PDF-1.7"))
    def test_reports_image_only_pdf_without_claiming_ocr(self, _request):
        class Page:
            def extract_text(self):
                return None

        class Reader:
            is_encrypted = False
            pages = [Page()]
            metadata = None

            def __init__(self, *_args, **_kwargs):
                pass

        with self._fake_pypdf(Reader):
            with self.assertRaises(WebpageReadError) as caught:
                webpage_reader.read_pdf("https://example.org/report.pdf")
        self.assertEqual(caught.exception.code, "pdf_no_extractable_text")

    @patch("webpage_reader._request_once", return_value=pdf_response(b"not a pdf"))
    def test_rejects_invalid_pdf_signature(self, _request):
        with self.assertRaises(WebpageReadError) as caught:
            webpage_reader.read_pdf("https://example.org/report.pdf")
        self.assertEqual(caught.exception.code, "invalid_pdf")

    @patch("webpage_reader._request_once", return_value=pdf_response())
    def test_reports_malformed_pdf(self, _request):
        class Reader:
            def __init__(self, *_args, **_kwargs):
                raise ValueError("malformed")

        with self._fake_pypdf(Reader):
            with self.assertRaises(WebpageReadError) as caught:
                webpage_reader.read_pdf("https://example.org/report.pdf")
        self.assertEqual(caught.exception.code, "pdf_parse_error")

    @patch("webpage_reader._request_once")
    def test_extracts_text_from_a_real_generated_pdf(self, request):
        from io import BytesIO
        from pypdf import PdfWriter
        from pypdf.generic import (
            DecodedStreamObject, DictionaryObject, NameObject,
        )

        writer = PdfWriter()
        page = writer.add_blank_page(width=300, height=300)
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        font_ref = writer._add_object(font)
        resources = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})
        })
        page[NameObject("/Resources")] = resources
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 72 250 Td (Real PDF extraction works) Tj ET")
        page[NameObject("/Contents")] = writer._add_object(stream)
        output = BytesIO()
        writer.write(output)
        request.return_value = pdf_response(output.getvalue())

        result = webpage_reader.read_pdf("https://example.org/report.pdf")
        self.assertIn("Real PDF extraction works", result["text"])
        self.assertEqual(result["page_count"], 1)
        self.assertEqual(result["page_texts"][0]["page"], 1)
        self.assertIn("Real PDF extraction works", result["page_texts"][0]["text"])

    def test_rejects_oversized_pdf_configuration(self):
        with self.assertRaises(WebpageReadError) as caught:
            webpage_reader.read_pdf(
                "https://example.org/report.pdf", max_bytes=6 * 1024 * 1024
            )
        self.assertEqual(caught.exception.code, "invalid_limit")



class StrictLimitsAndDeadlineTests(unittest.TestCase):
    def test_html_reader_rejects_non_finite_and_boolean_timeouts(self):
        for timeout in (True, False, float("nan"), float("inf"), float("-inf"), 0, 61):
            with self.subTest(timeout=timeout):
                with self.assertRaises(WebpageReadError) as caught:
                    webpage_reader.read_webpage("https://example.org", timeout=timeout)
                self.assertEqual(caught.exception.code, "invalid_limit")

    def test_html_reader_rejects_boolean_integer_limits(self):
        for kwargs in ({"max_bytes": True}, {"max_bytes": False},
                       {"max_redirects": True}, {"max_redirects": False}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(WebpageReadError) as caught:
                    webpage_reader.read_webpage("https://example.org", **kwargs)
                self.assertEqual(caught.exception.code, "invalid_limit")

    def test_pdf_reader_rejects_non_finite_timeout_and_boolean_limits(self):
        for kwargs in ({"timeout": float("nan")}, {"timeout": True},
                       {"max_bytes": True}, {"max_pages": True},
                       {"max_chars": True}, {"max_redirects": True}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(WebpageReadError) as caught:
                    webpage_reader.read_pdf("https://example.org/report.pdf", **kwargs)
                self.assertEqual(caught.exception.code, "invalid_limit")

    def test_linked_page_reader_validates_timeout_and_boolean_limits(self):
        page = {"url": "https://example.org/start", "links": []}
        for kwargs in ({"timeout": float("nan")}, {"timeout": True},
                       {"max_bytes": True}, {"max_pages": True}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(WebpageReadError) as caught:
                    webpage_reader.read_linked_pages(page, **kwargs)
                self.assertEqual(caught.exception.code, "invalid_limit")


    @patch("webpage_reader.read_webpage")
    def test_linked_pages_share_one_total_deadline(self, read_page):
        source = {
            "url": "https://example.org/start",
            "links": [
                {"text": "One", "url": "https://example.org/one"},
                {"text": "Two", "url": "https://example.org/two"},
            ],
        }
        read_page.side_effect = [
            {"url": "https://example.org/one", "text": "One"},
            {"url": "https://example.org/two", "text": "Two"},
        ]
        with patch.object(
            webpage_reader.time, "monotonic",
            side_effect=[100, 101, 102, 103, 104],
        ):
            result = webpage_reader.read_linked_pages(source, timeout=10)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(
            [call.kwargs["timeout"] for call in read_page.call_args_list],
            [9, 7],
        )

    def test_expired_deadline_stops_before_dns_lookup(self):
        with patch.object(webpage_reader.time, "monotonic", return_value=10):
            with patch.object(webpage_reader, "_resolve_public_addresses") as resolve:
                with self.assertRaises(WebpageReadError) as caught:
                    webpage_reader._request_once(
                        "https://example.org/", 5, 1024, deadline=9
                    )
        self.assertEqual(caught.exception.code, "timeout")
        resolve.assert_not_called()

    def test_redirects_share_one_total_deadline(self):
        response = {
            "url": "https://example.org/final",
            "status": 200,
            "headers": {"content-type": "text/html"},
            "body": b"<html><body><p>Final page text</p></body></html>",
        }
        with patch.object(webpage_reader.time, "monotonic", return_value=100):
            with patch.object(
                webpage_reader, "_request_once",
                side_effect=[{"redirect": "https://example.org/final"}, response],
            ) as request:
                page = webpage_reader.read_webpage("https://example.org/start", timeout=5)
        self.assertEqual(page["redirect_count"], 1)
        first_deadline = request.call_args_list[0].kwargs["deadline"]
        second_deadline = request.call_args_list[1].kwargs["deadline"]
        self.assertEqual(first_deadline, second_deadline)
        self.assertEqual(first_deadline, 105)



if __name__ == "__main__":
    unittest.main()
