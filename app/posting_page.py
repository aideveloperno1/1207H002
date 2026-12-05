"""Read visible text from an employer posting URL supplied by Work24."""
import asyncio
import codecs
import ipaddress
import json
import re
import socket
import ssl
from html.parser import HTMLParser
from urllib.parse import urljoin

import httpx


class PostingText(HTMLParser):
    excluded = {"script", "style", "nav", "footer", "header", "noscript", "svg", "template", "form"}
    blocks = {"p", "div", "br", "tr", "li", "section", "h1", "h2", "h3", "dd", "dt"}

    def __init__(self):
        super().__init__()
        self.hidden = []
        self.parts = []
        self.structured = []
        self.read_schema = False

    def handle_starttag(self, tag, attrs):
        if tag in self.excluded:
            if tag == "script":
                self.read_schema = dict(attrs).get("type", "") == "application/ld+json"
            self.hidden.append(tag)
        elif not self.hidden:
            if tag in self.blocks:
                self.parts.append("\n")
            if tag == "img":
                self.parts.append(dict(attrs).get("alt") or "")

    def handle_endtag(self, tag):
        if tag == "script":
            self.read_schema = False
        if self.hidden and tag == self.hidden[-1]:
            self.hidden.pop()
        elif not self.hidden and tag in self.blocks:
            self.parts.append("\n")

    def handle_data(self, data):
        if self.read_schema:
            try:
                obj = json.loads(data)
            except (ValueError, RecursionError):
                return
            entries = obj.get("@graph", [obj]) if isinstance(obj, dict) else obj
            if isinstance(entries, list):
                self.structured.extend(e for e in entries if isinstance(e, dict) and e.get("@type") == "JobPosting")
        elif not self.hidden:
            self.parts.extend((data, " "))

    def text(self):
        lines = "".join(self.parts).splitlines()
        return "\n".join(filter(None, (" ".join(line.split()) for line in lines)))


def visible_text(html):
    parser = PostingText()
    parser.feed(html)
    return parser.text()


def posting_body(html):
    parser = PostingText()
    parser.feed(html)
    text = parser.text()
    if re.search(r"\{\{\s*(?:detail|notice|condition)\.",text):
        return ""
    if len(parser.structured) == 1:
        job = parser.structured[0]
        fields = {key:job[key] for key in ("title","description","qualifications","jobLocation","employmentType","validThrough") if job.get(key)}
        parts = [key + " · " + (visible_text(val) if isinstance(val,str) else json.dumps(val,ensure_ascii=False))
                 for key,val in fields.items()]
        text = "\n".join([*parts,text])
    if len(text) >= 100 and re.search(r"근무|담당\s*업무|지원\s*(자격|방법)|전형|모집\s*(분야|직무)|jobLocation|qualifications|responsibilit", text, re.I):
        return text[:36000]
    return ""


async def public_target(url):
    if url.scheme not in {"http", "https"} or url.userinfo or url.port not in (None, 80, 443) or not url.host:
        raise ValueError("Unsupported posting URL")
    records = await asyncio.get_running_loop().getaddrinfo(
        url.host, url.port or (443 if url.scheme == "https" else 80), type=socket.SOCK_STREAM)
    ips = [ipaddress.ip_address(record[4][0]) for record in records]
    if not ips or any(not ip.is_global or ip.is_multicast for ip in ips):
        raise ValueError("Non-public posting URL")
    return next((str(ip) for ip in ips if ip.version == 4), str(ips[0]))


def decode_page(body, content_type):
    head = content_type + " " + body[:4096].decode("ascii", errors="ignore")
    match = re.search(r"""charset\s*=\s*["']?([\w-]+)""", head, re.I)
    encoding = match[1] if match else "utf-8"
    try:
        return body.decode(codecs.lookup(encoding).name)
    except (LookupError, UnicodeError):
        return body.decode("cp949", errors="replace")


class Posting(str):
    directions_url = ""


class DirectionsLinks(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.href = ""
        self.label = ""
        self.url = ""

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.href = dict(attrs).get("href") or ""
            self.label = ""

    def handle_data(self, data):
        if self.href:
            self.label += data

    def handle_endtag(self, tag):
        if tag == "a" and self.href:
            if not self.url and re.fullmatch(r"(?:오시는길|찾아오시는길|위치안내)", "".join(self.label.split())):
                target = httpx.URL(urljoin(str(self.page), self.href))
                if target != self.page and target.netloc == self.page.netloc and target.scheme == self.page.scheme and not target.userinfo:
                    self.url = str(target)
            self.href = ""


async def read_posting(link, *, directions=False):
    return await read_public_page(link, mode="directions" if directions else "posting")


async def read_public_page(link, *, mode):
    if not link:
        return ""
    try:
        async with asyncio.timeout(9), httpx.AsyncClient(trust_env=False, timeout=5, verify=ssl.create_default_context(),
                limits=httpx.Limits(max_keepalive_connections=0)) as client:
            url = httpx.URL(link)
            origin = url
            if mode == "posting" and url.host == "recruit.joongang.co.kr" and url.path == "/jobnotice/detail.do":
                seq = url.params.get("recSeq","")
                if re.fullmatch(r"[0-9]{1,12}",seq):
                    return await joongang_posting(client,seq)
            for _ in range(4):
                if mode in {"directions", "lodging", "lodging-html", "booking"} and (url.netloc != origin.netloc or url.scheme != origin.scheme):
                    return ""
                if mode == "booking" and url.path.rstrip("/") != origin.path.rstrip("/"):
                    return ""
                ip = await public_target(url)
                # Connect to the validated address, retaining the original HTTP and TLS identity.
                async with client.stream("GET", url.copy_with(host=ip),
                        headers={"Host":url.netloc.decode(), "Accept":"text/html,text/plain"},
                        extensions={"sni_hostname":url.raw_host.decode()}) as response:
                    if response.is_redirect:
                        url = httpx.URL(urljoin(str(url), response.headers["location"]))
                        continue
                    response.raise_for_status()
                    media = response.headers.get("content-type", "").lower()
                    if not any(t in media for t in ("text/html", "text/plain", "application/xhtml+xml")):
                        return ""
                    body = bytearray()
                    async for chunk in response.aiter_bytes(chunk_size=32768):
                        body.extend(chunk)
                        if len(body) > 2_000_000:
                            return ""
                    html = decode_page(body, media)
                    if mode in {"lodging-html", "booking"}:
                        return html
                    if mode in {"directions","lodging"}:
                        return visible_text(html)[:18000]
                    page = Posting(posting_body(html))
                    if page:
                        links = DirectionsLinks(url)
                        links.feed(html)
                        page.directions_url = links.url
                    return page
    except (httpx.HTTPError, httpx.InvalidURL, OSError, TimeoutError, ValueError, KeyError):
        pass
    return ""


async def joongang_posting(client, seq):
    base = "https://recruit.joongang.co.kr/jobnotice/"
    # Follow the same read-only detail request as the public page, with its session cookie.
    page = await client.get(base+"detail.do", params={"recSeq":seq})
    page.raise_for_status()
    token = re.search(r"""\bcsrf:\s*["']([^"']{0,512})["']""",page.text)
    if not token:
        return posting_body(page.text)
    response = await client.post(base+"detail/guide.do", params={"recSeq":seq,"csrf":token[1]},json={})
    response.raise_for_status()
    data = response.json()
    if not isinstance(data,dict) or str((data.get("map") or {}).get("recSeq")) != seq:
        return ""
    lines = []
    for section, label in (("support","지원안내"),("position","담당업무"),("require","지원자격"),
                           ("plus","우대사항"),("condition","근무 환경"),("etc","참고사항")):
        for row in data.get(section) or []:
            if not isinstance(row,dict) or not isinstance(row.get("contents"),str):
                continue
            value = visible_text(row["contents"])
            if value:
                lines.append(f"{row.get('title') or label}: {value}")
    return "\n".join(lines)[:36000]
