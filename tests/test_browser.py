import http.server
import socketserver
import threading
from functools import partial

import pytest

pytest.importorskip("playwright")
from mimh.browser import browse  # noqa: E402

PAGES = {
    "/search": """<html><body><h1>Registry</h1><div id=r>no search yet</div>
      <input type=search id=q placeholder="Search works">
      <script>document.getElementById('q').addEventListener('keydown', e => {
        if (e.key === 'Enter') document.getElementById('r').innerText = 'Results for ' + e.target.value + ': Wake Up Call (registered)';
      });</script>
      <a href="/tab">Writers tab</a> <button>Buy now</button></body></html>""",
    "/js": "<html><body><div id=x></div><script>document.getElementById('x').innerText='rendered by javascript'</script></body></html>",
    "/login": "<html><body><input type=text placeholder=search><input type=password></body></html>",
    "/tab": "<html><body>Writers: Ana Ruiz</body></html>",
}


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = PAGES.get(self.path, "<p>404</p>").encode()
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def site():
    srv = socketserver.TCPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, daemon=True); t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def test_reads_javascript_pages(site):
    assert "rendered by javascript" in browse(site + "/js", wait_ms=200)


def test_types_into_search_box(site):
    out = browse(site + "/search", search_text="Wake Up Call", wait_ms=200)
    assert "Results for Wake Up Call: Wake Up Call (registered)" in out


def test_clicks_tabs_but_never_actions(site):
    assert "Writers: Ana Ruiz" in browse(site + "/search", click_text="Writers tab", wait_ms=200)
    assert browse(site + "/search", click_text="Buy now").startswith("refused")


def test_never_logs_in(site):
    assert "password" in browse(site + "/login", search_text="x", wait_ms=100)
