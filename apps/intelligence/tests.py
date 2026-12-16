import datetime as dt
import io
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import Role, User
from apps.core.models import Document, DocumentChunk, Source, VerificationStatus
from apps.core.services import search as search_service
from apps.core.services.documents import UploadRejected, approve_document, chunk_text, store_document
from apps.core.services.extraction import ExtractionError, extract_text
from apps.intelligence.services import assistant, llm


def make_user(username, role):
    return User.objects.create_user(username, password="Str0ng-pass-123", role=role)


def text_file(name="note.txt", content=b"Procurement audit of the Highlands road project."):
    return SimpleUploadedFile(name, content, content_type="text/plain")


class ExtractionTests(TestCase):
    def test_text_extraction(self):
        text, pages = extract_text(b"Hello observatory", "note.txt")
        self.assertEqual(text, "Hello observatory")
        self.assertIsNone(pages)

    def test_csv_extraction(self):
        text, _ = extract_text(b"a,b\n1,2\n", "table.csv")
        self.assertIn("a\tb", text)
        self.assertIn("1\t2", text)

    def test_xlsx_extraction(self):
        from openpyxl import Workbook

        workbook = Workbook()
        sheet = workbook.active
        sheet.append(["Electorate", "Votes"])
        sheet.append(["Example", 100])
        buffer = io.BytesIO()
        workbook.save(buffer)
        text, _ = extract_text(buffer.getvalue(), "results.xlsx")
        self.assertIn("Electorate", text)
        self.assertIn("100", text)

    def test_docx_extraction(self):
        from docx import Document as DocxDocument

        document = DocxDocument()
        document.add_paragraph("Audit finding text")
        buffer = io.BytesIO()
        document.save(buffer)
        text, _ = extract_text(buffer.getvalue(), "report.docx")
        self.assertIn("Audit finding text", text)

    def test_html_extraction_strips_scripts(self):
        text, _ = extract_text(b"<html><head><script>x=1</script></head><body><p>Body text</p></body></html>",
                               "page.html")
        self.assertIn("Body text", text)
        self.assertNotIn("x=1", text)

    def test_unsupported_type_raises(self):
        with self.assertRaises(ExtractionError):
            extract_text(b"data", "file.xyz")

    @override_settings(OCR_ENABLED=False)
    def test_image_without_ocr_is_rejected(self):
        with self.assertRaises(ExtractionError) as ctx:
            extract_text(b"\x89PNG", "scan.png")
        self.assertIn("OCR is disabled", str(ctx.exception))

    def test_chunking_overlaps_and_covers(self):
        text = "\n".join(f"line {index} " + "x" * 80 for index in range(60))
        chunks = chunk_text(text, size=400, overlap=50)
        self.assertGreater(len(chunks), 1)
        self.assertEqual(chunks[0][0], 0)
        self.assertGreaterEqual(chunks[1][0], chunks[0][0])


class DocumentStorageTests(TestCase):
    def setUp(self):
        self.user = make_user("editor", Role.DATA_EDITOR)

    def test_upload_extracts_and_chunks(self):
        document, duplicate = store_document(uploaded_file=text_file(), title="Audit note", user=self.user)
        self.assertIsNone(duplicate)
        self.assertEqual(document.extraction_status, Document.ExtractionStatus.EXTRACTED)
        self.assertTrue(document.chunks.exists())
        self.assertEqual(document.review_status, Document.ReviewStatus.PENDING)
        self.assertEqual(document.verification_status, VerificationStatus.DRAFT)

    def test_duplicate_detection(self):
        first, _ = store_document(uploaded_file=text_file(), title="First", user=self.user)
        second, duplicate = store_document(uploaded_file=text_file(), title="Second", user=self.user)
        self.assertEqual(duplicate, first)
        self.assertEqual(second.duplicate_of, first)

    def test_bad_extension_rejected(self):
        with self.assertRaises(UploadRejected):
            store_document(uploaded_file=SimpleUploadedFile("evil.exe", b"MZ"), title="Bad", user=self.user)

    @override_settings(DOCUMENT_MAX_BYTES=10)
    def test_oversized_file_rejected(self):
        with self.assertRaises(UploadRejected):
            store_document(uploaded_file=text_file(content=b"x" * 50), title="Big", user=self.user)

    def test_approval_publishes_and_verifies(self):
        document, _ = store_document(uploaded_file=text_file(), title="Approve me", user=self.user)
        verifier = make_user("verifier", Role.ANALYST)
        approve_document(document, verifier, "checked")
        document.refresh_from_db()
        self.assertEqual(document.review_status, Document.ReviewStatus.APPROVED)
        self.assertEqual(document.verification_status, VerificationStatus.VERIFIED)
        self.assertEqual(document.reviewed_by, verifier)

    def test_corrupt_file_records_failure(self):
        document, _ = store_document(uploaded_file=SimpleUploadedFile("broken.pdf", b"not a pdf", "application/pdf"),
                                     title="Broken", user=self.user)
        self.assertEqual(document.extraction_status, Document.ExtractionStatus.FAILED)
        self.assertTrue(document.extraction_error)


class DocumentViewTests(TestCase):
    def setUp(self):
        self.source = Source.objects.create(name="Registry source", category="manual")
        self.editor = make_user("uploader", Role.DATA_EDITOR)
        self.verifier = make_user("reviewer", Role.ANALYST)
        self.public = make_user("reader", Role.PUBLIC)

    def test_upload_requires_editor_role(self):
        self.client.force_login(self.public)
        self.assertEqual(self.client.get(reverse("document_upload")).status_code, 403)

    def test_upload_creates_document(self):
        self.client.force_login(self.editor)
        response = self.client.post(reverse("document_upload"), {
            "title": "Uploaded audit", "source": self.source.pk, "file": text_file(),
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Document.objects.count(), 1)

    def test_review_queue_is_editor_only(self):
        self.client.force_login(self.public)
        self.assertEqual(self.client.get(reverse("document_review_queue")).status_code, 403)
        self.client.force_login(self.editor)
        self.assertEqual(self.client.get(reverse("document_review_queue")).status_code, 200)

    def test_review_action_requires_verifier(self):
        document, _ = store_document(uploaded_file=text_file(), title="Review me", user=self.editor)
        self.client.force_login(self.editor)
        self.assertEqual(self.client.post(reverse("document_review", args=[document.pk]),
                                          {"decision": "approve"}).status_code, 403)
        self.client.force_login(self.verifier)
        self.client.post(reverse("document_review", args=[document.pk]), {"decision": "approve"})
        document.refresh_from_db()
        self.assertEqual(document.review_status, Document.ReviewStatus.APPROVED)

    def test_download_requires_login(self):
        document, _ = store_document(uploaded_file=text_file(), title="Private", user=self.editor)
        response = self.client.get(reverse("document_download", args=[document.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])

    def test_download_denied_to_non_analyst_for_private_evidence(self):
        document, _ = store_document(uploaded_file=text_file(), title="Private", user=self.editor)
        self.client.force_login(self.public)
        self.assertEqual(self.client.get(reverse("document_download", args=[document.pk])).status_code, 403)

    def test_download_allowed_for_public_evidence(self):
        document, _ = store_document(uploaded_file=text_file(), title="Public", user=self.editor,
                                     is_public_evidence=True)
        self.client.force_login(self.public)
        response = self.client.get(reverse("document_download", args=[document.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertIn("attachment", response["Content-Disposition"])

    def test_download_allowed_for_analyst(self):
        document, _ = store_document(uploaded_file=text_file(), title="Analyst only", user=self.editor)
        self.client.force_login(self.verifier)
        self.assertEqual(self.client.get(reverse("document_download", args=[document.pk])).status_code, 200)

    def test_source_form_requires_robots_note_for_urls(self):
        self.client.force_login(self.editor)
        response = self.client.post(reverse("source_create"), {
            "name": "Crawled", "url": "https://example.com/news", "category": "media",
            "collection_frequency": "daily", "is_active": "on",
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "robots.txt")
        self.assertEqual(Source.objects.count(), 1)  # only the fixture source

    def test_source_form_accepts_with_note(self):
        self.client.force_login(self.editor)
        response = self.client.post(reverse("source_create"), {
            "name": "Crawled", "url": "https://example.com/news", "category": "media",
            "collection_frequency": "daily", "robots_policy": "robots.txt allows /news; reuse with attribution",
            "is_active": "on",
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Source.objects.count(), 2)


class DocumentSearchTests(TestCase):
    def setUp(self):
        self.editor = make_user("editor2", Role.DATA_EDITOR)
        self.document, _ = store_document(
            uploaded_file=text_file(content=b"The procurement contract was awarded without an open tender."),
            title="Procurement review", user=self.editor)
        approve_document(self.document, make_user("verifier2", Role.ANALYST))
        self.pending, _ = store_document(
            uploaded_file=text_file(content=b"Secret draft about procurement that is not approved."),
            title="Draft procurement memo", user=self.editor)

    def test_search_returns_approved_only(self):
        results = search_service.search_documents("procurement")
        titles = [document.title for document in results]
        self.assertIn("Procurement review", titles)
        self.assertNotIn("Draft procurement memo", titles)

    def test_analyst_can_search_unapproved(self):
        results = search_service.search_documents("procurement", include_unapproved=True)
        titles = [document.title for document in results]
        self.assertIn("Draft procurement memo", titles)

    def test_chunk_search_filters_unapproved(self):
        pairs = search_service.search_chunks("procurement")
        self.assertTrue(pairs)
        self.assertTrue(all(document.review_status == Document.ReviewStatus.APPROVED for _, document in pairs))

    def test_snippet_centres_on_match(self):
        snippet = search_service.snippet("a" * 400 + " procurement " + "b" * 400, "procurement", width=100)
        self.assertIn("procurement", snippet)
        self.assertLess(len(snippet), 200)

    def test_document_search_page_renders(self):
        response = self.client.get(reverse("document_search"), {"q": "procurement"})
        self.assertContains(response, "Procurement review")
        self.assertNotContains(response, "Draft procurement memo")

    def test_site_search_includes_documents(self):
        response = self.client.get(reverse("search"), {"q": "procurement"})
        self.assertContains(response, "Procurement review")


class LLMLayerTests(TestCase):
    @override_settings(LLM_PROVIDER="none")
    def test_no_provider_is_not_configured(self):
        self.assertFalse(llm.is_configured())
        with self.assertRaises(llm.LLMUnavailable):
            llm.chat([{"role": "user", "content": "hi"}])

    @override_settings(LLM_PROVIDER="openai", LLM_API_KEY="")
    def test_openai_without_key_raises(self):
        self.assertFalse(llm.is_configured())
        with self.assertRaises(llm.LLMUnavailable):
            llm.chat([{"role": "user", "content": "hi"}])

    @override_settings(LLM_PROVIDER="ollama", LLM_BASE_URL="http://localhost:11434", LLM_MODEL="llama3")
    @mock.patch("apps.intelligence.services.llm.requests.post")
    def test_ollama_call_parses_response(self, post):
        post.return_value = mock.Mock(status_code=200, json=lambda: {"message": {"content": "Answer [D1]"}})
        self.assertEqual(llm.chat([{"role": "user", "content": "hi"}]), "Answer [D1]")
        self.assertIn("/api/chat", post.call_args[0][0])

    @override_settings(LLM_PROVIDER="openai", LLM_API_KEY="test-key")
    @mock.patch("apps.intelligence.services.llm.requests.post")
    def test_openai_error_status_raises(self, post):
        post.return_value = mock.Mock(status_code=500, json=lambda: {})
        with self.assertRaises(llm.LLMUnavailable):
            llm.chat([{"role": "user", "content": "hi"}])


class AssistantTests(TestCase):
    def setUp(self):
        self.editor = make_user("assistant-editor", Role.DATA_EDITOR)
        document, _ = store_document(
            uploaded_file=text_file(content=b"The Auditor-General reported that the road contract was varied twice."),
            title="Audit report 2024", user=self.editor)
        document.published_date = dt.date(2024, 5, 1)
        document.save()
        approve_document(document, make_user("assistant-verifier", Role.ANALYST))

    @override_settings(LLM_PROVIDER="none")
    def test_no_provider_falls_back_to_search(self):
        result = assistant.answer_question("What did the Auditor-General report about the road contract?")
        self.assertEqual(result["mode"], "search")
        self.assertIn("No language-model provider", result["answer"])
        self.assertTrue(result["citations"])

    @override_settings(LLM_PROVIDER="none")
    def test_missing_information_is_stated(self):
        result = assistant.answer_question("What is the price of cocoa in Wewak?")
        self.assertIn("do not establish this", result["answer"])
        self.assertEqual(result["citations"], [])

    @override_settings(LLM_PROVIDER="openai", LLM_API_KEY="test-key")
    @mock.patch("apps.intelligence.services.llm.chat")
    def test_answer_cites_supplied_documents(self, chat):
        chat.return_value = ("Facts: The Auditor-General reported two variations [D1].\n"
                             "Interpretation: This may indicate weak contract control.")
        result = assistant.answer_question("What did the Auditor-General report about the road contract?")
        self.assertEqual(result["mode"], "llm")
        self.assertTrue(result["fact_separated"])
        self.assertEqual(result["citations"][0]["marker"], "D1")
        self.assertEqual(result["citations"][0]["title"], "Audit report 2024")
        self.assertEqual(result["citations"][0]["date"], dt.date(2024, 5, 1))

    @override_settings(LLM_PROVIDER="openai", LLM_API_KEY="test-key")
    @mock.patch("apps.intelligence.services.llm.chat")
    def test_invented_citations_are_removed(self, chat):
        chat.return_value = "Facts: Something unsupported [D9]. Interpretation: analysis."
        result = assistant.answer_question("What did the Auditor-General report about the road contract?")
        self.assertEqual(result["unsupported_citations"], ["D9"])
        self.assertNotIn("[D9]", result["answer"])

    @override_settings(LLM_PROVIDER="openai", LLM_API_KEY="test-key")
    @mock.patch("apps.intelligence.services.llm.chat", side_effect=llm.LLMUnavailable("network down"))
    def test_provider_failure_degrades_without_inventing(self, chat):
        result = assistant.answer_question("What did the Auditor-General report about the road contract?")
        self.assertEqual(result["mode"], "search")
        self.assertIn("could not reach", result["answer"])
        self.assertIn("network down", result["error"])

    @override_settings(LLM_PROVIDER="none")
    def test_assistant_page_renders_and_falls_back(self):
        response = self.client.post(reverse("assistant"), {"question": "road contract variations"})
        self.assertContains(response, "Answer")
        self.assertContains(response, "document search result")


class CollectSourcesTests(TestCase):
    def setUp(self):
        self.source = Source.objects.create(
            name="Test outlet", url="https://news.example.com/story", category="media",
            robots_policy="robots.txt allows /story; cite with attribution")

    def test_refuses_without_robots_note(self):
        from django.core.management import call_command
        from io import StringIO

        Source.objects.create(name="No note", url="https://other.example.com/a", category="media")
        out, err = StringIO(), StringIO()
        call_command("collect_sources", stdout=out, stderr=err)
        self.assertIn("refused", err.getvalue())
        self.assertEqual(Document.objects.count(), 0)

    @mock.patch("apps.core.management.commands.collect_sources.requests.get")
    def test_robots_disallow_skips_fetch(self, get):
        get.return_value = mock.Mock(status_code=200, text="User-agent: *\nDisallow: /story\n")
        from django.core.management import call_command
        from io import StringIO

        err = StringIO()
        call_command("collect_sources", stdout=StringIO(), stderr=err)
        self.assertIn("disallows", err.getvalue())
        self.assertEqual(Document.objects.count(), 0)

    @mock.patch("apps.core.management.commands.collect_sources.requests.get")
    def test_successful_collection_is_pending_review(self, get):
        robots = mock.Mock(status_code=200, text="User-agent: *\nAllow: /\n")
        page = mock.Mock(status_code=200, content=b"<html><title>Story</title><body>Body text</body></html>",
                         headers={"Content-Type": "text/html"})
        get.side_effect = [robots, page]
        from django.core.management import call_command
        from io import StringIO

        call_command("collect_sources", stdout=StringIO())
        document = Document.objects.get()
        self.assertEqual(document.title, "Story")
        self.assertEqual(document.review_status, Document.ReviewStatus.PENDING)
        self.assertEqual(document.verification_status, VerificationStatus.DRAFT)
        self.source.refresh_from_db()
        self.assertIsNotNone(self.source.last_success_at)

    @mock.patch("apps.core.management.commands.collect_sources.requests.get")
    def test_blocked_status_is_not_retried(self, get):
        robots = mock.Mock(status_code=200, text="User-agent: *\nAllow: /\n")
        blocked = mock.Mock(status_code=403, content=b"", headers={})
        get.side_effect = [robots, blocked]
        from django.core.management import call_command
        from io import StringIO

        call_command("collect_sources", stdout=StringIO(), stderr=StringIO())
        self.assertEqual(Document.objects.count(), 0)
        self.source.refresh_from_db()
        self.assertIn("403", self.source.last_error)
        self.assertIn("bypass", self.source.last_error)
