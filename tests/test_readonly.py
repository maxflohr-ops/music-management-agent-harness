"""Read-only browser regression. Only synthetic loopback pages are used."""
from mimh.browser import browse
from test_browser import PAGES, site  # noqa: F401


def test_readonly_browser_blocks_form_writes_on_ordinary_navigation(site,monkeypatch):
    page=('''<html><body>Registry detail<script>fetch("/ignored", {method:"POST",body:"example"})
             .catch(()=>document.body.innerText="Registry detail, no write");</script></body></html>''')
    monkeypatch.setitem(PAGES,"/detail",page)
    result=browse(site+"/detail",wait_ms=100)
    assert "blocked a non-read request" in result
    assert "Registry detail, no write" in result
