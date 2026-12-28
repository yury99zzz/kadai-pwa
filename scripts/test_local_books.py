"""Run after npm run build with Playwright Chromium and PyMuPDF. Uses only loopback and original PDFs."""

import json
import os
import threading
import tempfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pymupdf
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
LESSONS = [3, 4, 5, 6, 8, 9, 10, 11, 12, 13]
BOOKS = [{"name": "Sample", "template_id": 400}] + [
    {"name": f"やさしい基礎生物学 第{n:02}回", "template_id": 300 + n, "lesson": n}
    for n in LESSONS
]
ANSWERS = {"60": {"Words": ["bridge"]}, "61": {"Quiz": ["three"]}}
requests = []


class Handler(SimpleHTTPRequestHandler):
    account = "1-1"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / "frontend/dist"), **kwargs)

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path.startswith("/api/"):
            requests.append(self.path)
            if self.path == "/api/textbooks/export?id=400":
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", 'attachment; filename="Sample.strokebook"')
                self.end_headers()
                answers = json.dumps(ANSWERS).encode()
                self.wfile.write(b"STROKE02" + (400).to_bytes(4, "big") +
                                 len(self.published).to_bytes(8, "big") +
                                 len(answers).to_bytes(4, "big") + answers + self.published)
                return
            if self.path.startswith("/api/textbooks/file?id=400"):
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Length", str(len(self.published)))
                if "download=1" in self.path:
                    self.send_header("Content-Disposition", 'attachment; filename="Sample.pdf"')
                self.end_headers()
                self.wfile.write(self.published)
                return
            if self.path in ("/api/materials/10", "/api/materials/20"):
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.end_headers()
                self.wfile.write(self.lesson)
                return
            value = {
                "/api/courses": [{"id": 1, "name": "Sample", "selected": True, "timetable": []}],
                "/api/courses/1/materials": {"available": True, "groups": [
                    {"name": "Example", "files": [{"id": 10, "name": "A.pdf"}, {"id": 20, "name": "B.pdf"}]}
                ], "backups": [], "unblocked": []},
                "/api/me": {"id": 1, "library_key": self.account, "display_name": "Example"},
                "/api/textbooks": BOOKS,
                "/api/textbooks/answers?id=400": ANSWERS,
            }.get(self.path, [])
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            try:
                self.wfile.write(json.dumps(value).encode())
            except ConnectionError:
                pass
            return
        if self.path.startswith("/materials"):
            self.path = "/index.html"
        super().do_GET()


def sample(labels):
    with pymupdf.open() as doc:
        for n in range(5):
            doc.new_page().insert_text((32, 50), f"An original sample {n}")
        if labels:
            doc.set_page_labels([{"startpage": 0, "prefix": "", "style": "D", "firstpagenum": 60}])
        return {"name": "arbitrary.pdf", "mimeType": "application/pdf", "buffer": doc.tobytes()}


def run():
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server, sync_playwright() as pw:
        Handler.lesson = sample(False)["buffer"]
        Handler.published = sample(True)["buffer"]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.set_default_timeout(6000)
        page.add_init_script("localStorage.setItem('kadai.notifyGateSkipped','1')")
        page.on("pageerror", lambda e: print("Page error", e))
        page.on("console", lambda msg: print(msg.text) if msg.type == "error" and "INTERNET_DISCONNECTED" not in msg.text else None)
        url = f"http://127.0.0.1:{server.server_port}/materials"
        page.goto(url)
        page.evaluate("navigator.serviceWorker.ready.then(() => true)")
        row = page.locator(".textbook-row").first
        expect(row).to_contain_text("PDFを追加")

        def choose(button, file):
            with page.expect_file_chooser() as event:
                button.click()
            event.value.set_files(file)

        with tempfile.TemporaryDirectory() as folder:
            original = Path(folder) / "a different name.pdf"
            with pymupdf.open(stream=sample(True)["buffer"], filetype="pdf") as doc:
                # Uncompressed dummy data exercises PDF.js ranges and multi-chunk storage.
                for _ in range(int(os.getenv("BOOK_TEST_MB", "6"))):
                    xref = doc.get_new_xref()
                    doc.update_object(xref, "<<>>")
                    doc.update_stream(xref, b"X" * (1024 * 1024), compress=False)
                doc.save(original, garbage=0, deflate=False)
            assert original.stat().st_size >= int(os.getenv("BOOK_TEST_MB", "6")) * 1024 * 1024
            choose(row, original)
            expect(row).to_contain_text("開く", timeout=60000)
        page.reload()
        expect(row).to_contain_text("開く")
        row.click()
        page.get_by_role("button", name="解答", exact=True).click()
        expect(page.locator(".pdf-answers")).to_contain_text("bridge")
        page.locator(".pdf-answers select").select_option("61")
        expect(page.locator(".pdf-answers")).to_contain_text("three")
        page.wait_for_timeout(350)
        page.context.set_offline(True)
        page.reload()
        page.get_by_role("button", name="解答", exact=True).click()
        expect(page.locator(".pdf-answers")).to_contain_text("three")
        page.context.set_offline(False)
        page.goto(url)
        row.click(button="right")
        replace = page.get_by_text("PDFを差し替える", exact=True)
        choose(replace, {**sample(True), "buffer": b"not a pdf"})
        expect(page.locator("dialog [role=alert]")).to_be_visible()
        expect(row).to_contain_text("開く")
        choose(replace, {**sample(True), "buffer": sample(True)["buffer"][:-100]})
        expect(page.locator("dialog [role=alert]")).to_be_visible()
        choose(replace, sample(False))
        expect(page.locator("dialog")).not_to_be_visible()
        row.click()
        expect(page.get_by_label("ページ番号", exact=True)).to_have_value("2")
        page.once("dialog", lambda d: d.accept("60"))
        page.get_by_role("button", name="補正", exact=True).click()
        page.get_by_role("button", name="解答", exact=True).click()
        expect(page.locator(".pdf-answers")).to_contain_text("bridge")
        page.goto(url)
        page.get_by_text("ここからインポート・管理").click()
        page.locator("dialog select").select_option("300")
        choose(page.get_by_text("PDFを選択", exact=True), sample(False))
        page.locator("[name=a303]").fill("2")
        page.locator("[name=b303]").fill("4")
        page.get_by_text("範囲を保存").click()
        expect(page.locator(".textbook-group .textbook-row")).to_have_count(10)
        page.locator(".textbook-group .textbook-row").first.click()
        expect(page.locator("[data-pdf-page]")).to_have_count(3)
        page.get_by_role("button", name="授業資料", exact=True).click()
        page.get_by_role("button", name="A.pdf", exact=True).click()
        page.get_by_label("次のスライド").click()
        expect(page.get_by_label("スライド 2 枚目")).to_be_visible()
        page.locator(".slide-name").click()
        page.get_by_role("button", name="B.pdf", exact=True).click()
        expect(page.get_by_label("スライド 1 枚目")).to_be_visible()
        page.locator(".slide-name").click()
        page.locator(".slide-pick").first.click()
        expect(page.get_by_label("スライド 2 枚目")).to_be_visible()
        expect(page.get_by_label("ページ番号", exact=True)).to_have_value("1")
        Handler.account = "1-2"
        page.goto(url)
        expect(row).to_contain_text("PDFを追加")
        Handler.account = "1-1"
        page.reload()
        expect(row).to_contain_text("開く")
        row.click(button="right")
        page.once("dialog", lambda d: d.accept())
        page.get_by_text("削除", exact=True).click()
        expect(row).to_contain_text("PDFを追加")
        assert not any("textbooks/file" in r or "textbooks/cover" in r for r in requests)
        BOOKS[0]["size"] = len(Handler.published)
        page.reload()
        download = page.get_by_role("link", name="Sampleをダウンロード")
        expect(download).to_be_visible()
        assert not any("textbooks/file" in r for r in requests)
        with page.expect_download() as exported:
            page.get_by_role("link", name="SampleをiOS用に書き出す").click()
        package = exported.value.path().read_bytes()
        assert exported.value.suggested_filename.endswith(".strokebook")
        assert int.from_bytes(package[8:12], "big") == 400 and package[20:] == Handler.published
        with page.expect_download() as saved:
            download.click()
        assert saved.value.path().read_bytes() == Handler.published
        page.get_by_role("link", name="Sampleを開く").click()
        expect(page.locator("[data-pdf-page]")).to_have_count(5)
        page.get_by_role("button", name="解答", exact=True).click()
        expect(page.locator(".pdf-answers")).to_contain_text("bridge")
        with page.expect_download() as saved:
            page.get_by_role("link", name="保存", exact=True).click()
        assert saved.value.path().read_bytes() == Handler.published
        browser.close()
        server.shutdown()
        print("Web download and local textbook smoke tests passed")


if __name__ == "__main__":
    run()
