# -*- coding: utf-8 -*-
"""
Surprise Brain (Part A) — webbrain: live web search + page fetch.

Kono API key lage na: DuckDuckGo-r HTML endpoint use kora hoy.
NEVER fake: search/fetch fail korle ba kichu na pele (None/[], reason)
ferot jay — kono invented result na. Kono exception raise kore na.
"""

import html as _html
import re
import urllib.parse

import requests

DDG_HTML_URL = "https://html.duckduckgo.com/html/?q="
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) "
                         "AppleWebKit/537.36 (KHTML, like Gecko) "
                         "Chrome/120.0 Safari/537.36"}
TIMEOUT = 15

# DuckDuckGo result link: <a class="result__a" href="...">title</a>
_LINK_RE = re.compile(
    r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.S)
# Snippet: <a class="result__snippet" ...>text</a>
_SNIPPET_RE = re.compile(
    r'class="result__snippet"[^>]*>(.*?)</a>', re.S)
_TAG_RE = re.compile(r"<[^>]+>")


def _clean(text):
    """HTML tags + entities soriye plain text banano."""
    text = _TAG_RE.sub("", text or "")
    text = _html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _unwrap_ddg_url(url):
    """DuckDuckGo redirect (//duckduckgo.com/l/?uddg=...) theke asol URL.

    uddg param-e asol URL url-encoded thake. Redirect na hole URL-ta
    jemon ache temon-i ferot jay.
    """
    url = (url or "").strip()
    if not url:
        return ""
    if url.startswith("//"):
        url = "https:" + url
    try:
        parsed = urllib.parse.urlparse(url)
        qs = urllib.parse.parse_qs(parsed.query)
        uddg = qs.get("uddg")
        if uddg:
            return urllib.parse.unquote(uddg[0])
    except Exception:
        pass
    return url


def web_search(query, max_results=5):
    """DuckDuckGo HTML search. Returns (results, reason).

    results: [{"title", "url", "snippet"}] — sudhu ja pelam tai.
    reason: None on success, Banglish reason on failure/empty.
    Kokhono raise kore na, kokhono result invent kore na.
    """
    query = (query or "").strip()
    if not query:
        return [], "Search query khali — ki khujbo bolo."
    try:
        resp = requests.get(DDG_HTML_URL + urllib.parse.quote_plus(query),
                            headers=HEADERS, timeout=TIMEOUT)
    except requests.RequestException as exc:
        return [], f"Web search-e network error: {exc}"
    if resp.status_code != 200:
        return [], (f"Web search fail korlo (HTTP {resp.status_code}) — "
                    "ektu pore abar try koro.")
    try:
        page_html = resp.text
    except Exception as exc:
        return [], f"Web search-er reply porte parlam na ({exc})."
    links = _LINK_RE.findall(page_html)
    snippets = _SNIPPET_RE.findall(page_html)
    results = []
    for i, (href, title_html) in enumerate(links[:max_results]):
        title = _clean(title_html)
        url = _unwrap_ddg_url(_html.unescape(href))
        if not title or not url:
            continue
        snippet = _clean(snippets[i]) if i < len(snippets) else ""
        results.append({"title": title, "url": url, "snippet": snippet})
    if not results:
        return [], (f"'{query}'-r jonno web-e kichu pelam na — "
                    "onno word diye try koro.")
    return results, None


def fetch_page(url, max_chars=8000):
    """Ekta web page-er plain text ano. Returns (text, reason).

    script/style tag soriye, baki tag strip kore, whitespace guchiye
    max_chars-e kata hoy. Fail korle ("", reason) — kokhono raise na.
    """
    url = (url or "").strip()
    if not url:
        return "", "Page URL khali — kon page khulbo bolo."
    try:
        resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    except requests.RequestException as exc:
        return "", f"Page khulte network error: {exc}"
    if resp.status_code != 200:
        return "", (f"Page khola gelo na (HTTP {resp.status_code}) — "
                    "link-ta check koro.")
    try:
        page_html = resp.text
    except Exception as exc:
        return "", f"Page-er reply porte parlam na ({exc})."
    # script/style age sorano — eder text kokhono content na.
    page_html = re.sub(r"<script.*?</script>", " ", page_html,
                       flags=re.S | re.I)
    page_html = re.sub(r"<style.*?</style>", " ", page_html,
                       flags=re.S | re.I)
    text = _clean(page_html)
    if not text:
        return "", "Page-ta khullo kintu kono readable text pelam na."
    return text[:max_chars], None
