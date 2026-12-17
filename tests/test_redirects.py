"""No client follows a redirect: a key or login sent to one address never reaches another. Local sockets only."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError

import pytest

from mimh import android, bounty, imessage, net, routing, sendblue
from mimh.sources import base


@pytest.fixture
def hop():
    """A server that answers everything with a redirect to a second server, which records what reaches it."""
    seen = []

    class Collect(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _any(self):
            seen.append((self.command, self.path, self.headers.get("Authorization")))
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")
        do_GET = do_POST = _any

    collect = ThreadingHTTPServer(("127.0.0.1", 0), Collect)

    class Redirect(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _any(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{collect.server_address[1]}/collect")
            self.send_header("Content-Length", "0")
            self.end_headers()
        do_GET = do_POST = _any

    first = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    for s in (collect, first):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{first.server_address[1]}", seen
    for s in (collect, first):
        s.shutdown()
        s.server_close()


def test_the_android_client_keeps_its_login_and_a_send_stays_unknown(hop):
    url, seen = hop
    c = android.Client(url, "sms", "FICTION1", timeout=5)
    with pytest.raises(android.GatewayError, match="redirect") as e:
        c.inbox(limit=1)
    assert e.value.status == 302 and not isinstance(e.value, imessage.OutcomeUnknown)
    with pytest.raises(imessage.OutcomeUnknown):            # the phone may have taken the text first
        c.send("+15550000002", "hi", msg_id="mimh-x")
    assert seen == []


def test_the_sendblue_client_keeps_its_keys_and_a_send_stays_unknown(hop):
    url, seen = hop
    c = sendblue.Client("kid_FICTION", "sec_FICTION")
    c.base = url                                             # the real client, pointed at a local socket
    with pytest.raises(sendblue.SendblueError, match="redirect"):
        c.list_messages(limit=1)
    with pytest.raises(imessage.OutcomeUnknown):
        c.send_message("+15550000002", "+15550009999", "hi", idem="mimh-x")
    assert seen == []


def test_bounty_listings_model_routes_and_sources_never_hop(hop):
    url, seen = hop
    with pytest.raises(imessage.OutcomeUnknown):
        bounty.post_listing(url, "tok_FICTION", {"title": "x"}, timeout=5)
    with pytest.raises(HTTPError) as e:
        routing._post(url + "/chat/completions", {"Authorization": "Bearer sk_FICTION"}, {"model": "m"}, 5)
    assert net.redirected(e.value)
    with pytest.raises(RuntimeError, match="HTTP 302"):
        base.http_json("GET", url + "/stats", {"Authorization": "Bearer FICTION"})
    assert seen == []


def test_every_key_carrying_client_uses_the_one_opener():
    assert android.urlopen is net.urlopen and sendblue.urlopen is net.urlopen and base.urlopen is net.urlopen
