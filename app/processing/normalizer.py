"""Text cleanup and conservative URL identity; original URLs are retained."""
from html import unescape
from html.parser import HTMLParser
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


class _PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.chunks: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1
        elif tag in {"p", "br", "li", "div", "h1", "h2", "h3", "tr"}:
            self.chunks.append(" ")

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)
        elif tag in {"p", "li", "div", "h1", "h2", "h3", "tr"}:
            self.chunks.append(" ")

    def handle_data(self, data):
        if not self.hidden:
            self.chunks.append(data)


def plain_text(value: str | None) -> str:
    if not value:
        return ""
    # Greenhouse often returns HTML-escaped HTML.
    if "&lt;" in value and "<" not in value:
        value = unescape(value)
    parser = _PlainText()
    parser.feed(value)
    parser.close()
    return " ".join("".join(parser.chunks).split())


def normalized_words(value: str) -> str:
    value = unicodedata.normalize("NFKD", value.casefold())
    value = "".join(c for c in value if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", value).split())


def canonical_url(value: str) -> str:
    parts = urlsplit(value)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not (k.lower().startswith("utm_") or k.lower() in {"gh_src", "lever-source", "lever-via", "fbclid", "gclid"})]
    host = parts.netloc.lower()
    if host == "boards.greenhouse.io":
        host = "job-boards.greenhouse.io"
    return urlunsplit((parts.scheme.lower(), host, parts.path.rstrip("/") or "/", urlencode(query), ""))


def job_identity_url(value: str) -> str | None:
    """Only treat recognizable ATS job-detail URLs as safe cross-source keys."""
    clean = canonical_url(value)
    parts = urlsplit(clean)
    if parts.hostname == "job-boards.greenhouse.io" and re.fullmatch(r"/[^/]+/jobs/\d+", parts.path):
        return clean
    if parts.hostname in {"jobs.lever.co", "jobs.eu.lever.co"} and re.fullmatch(
        r"/[^/]+/[0-9a-fA-F-]{36}(?:/apply)?", parts.path
    ):
        return urlunsplit((parts.scheme, parts.netloc, parts.path.removesuffix("/apply"), parts.query, ""))
    if parts.hostname == "jobs.ashbyhq.com" and re.fullmatch(
        r"/[^/]+/[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}(?:/application|/apply)?", parts.path
    ):
        # Ashby URLs identify a single posting; known referral labels are not identities.
        query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k.lower() not in {"src", "source"}]
        path = parts.path.removesuffix("/application").removesuffix("/apply")
        return urlunsplit((parts.scheme, parts.netloc, path, urlencode(query), ""))
    return None
