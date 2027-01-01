"""Join native publish results to readable links in the first final answer."""
from __future__ import annotations

from collections import defaultdict
import ipaddress
import json
import re
from typing import NamedTuple
from urllib.parse import urlsplit


CALL_OUTPUT = {"function_call": "function_call_output", "custom_tool_call": "custom_tool_call_output"}
PUBLISH = "mcp__html_report__report_publish"
PUBLISH_NAMES = (PUBLISH, "html_report__report_publish")
REPORT_ID = re.compile(r"[0-9a-f]{64}\Z")
SNAPSHOT_PATH = re.compile(r"(?:^|/)reports/[0-9a-f]{64}(?:/|$)", re.I)
SHORT_PATH = re.compile(r"/r/([0-9a-f]{12}(?:[0-9a-f]{4}){0,12})")
REPORT_WORD = re.compile(r"\breports?\b", re.I)
LOCAL_WORD = re.compile(r"\b(?:reports?|preview|html)\b", re.I)
JS_STRING = re.compile(r'''"(?:[^"\\\r\n]|\\.)*"|'(?:[^'\\\r\n]|\\.)*' ''', re.VERBOSE)
JS_NAME = r"[A-Za-z_$][A-Za-z0-9_$]*"
JS_CALL = re.compile(
    rf"\s*const\s+({JS_NAME})\s*=\s*await\s+tools\.{PUBLISH}\(\s*(\{{[^()]*\}})\s*\)\s*;",
    re.S,
)
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
CODE_SPAN = re.compile(r"(?<!`) (`+) (?!`) .*? (?<!`) \1 (?!`)", re.S | re.X)
DESTINATION = r"(?:<([^<>\s]+)>|([^\s<>()]+(?:\([^\s<>()]*\)[^\s<>()]*)*))"
TITLE = r'''(?:[ \t]+(?:"[^"\n]*"|'[^'\n]*'))?'''
INLINE_LINK = re.compile(rf"([!\\]?)\[([^\[\]\n]+)\]\([ \t]*{DESTINATION}{TITLE}[ \t]*\)")
DEFINITION = re.compile(rf"^ {{0,3}}\[([^\[\]\n]+)\]:[ \t]*{DESTINATION}{TITLE}[ \t]*$", re.M)
REFERENCE = re.compile(r"([!\\]?)\[([^\[\]\n]+)\](?:\[([^\[\]\n]*)\])?(?!\(|\[)")
AUTO_LINK = re.compile(r"<((?:https?|file)://[^\s<>]+)>", re.I)


def direct_publisher(item):
    name = item.get("name")
    return name in PUBLISH_NAMES or (
        name == "report_publish" and item.get("namespace") in ("html_report", "mcp__html_report")
    )


def wrapper_source(item):
    source = item.get("input", item.get("arguments"))
    return source if isinstance(source, str) else ""


def is_publish_call(item):
    if not isinstance(item, dict) or item.get("type") not in tuple(CALL_OUTPUT):
        return False
    return direct_publisher(item) or (item.get("name") == "exec" and PUBLISH in wrapper_source(item))


def safe_forwarding_wrapper(source):
    """Recognize the native single-operation wrapper with literal arguments."""
    neutral = JS_STRING.sub('"_"', source)
    neutral = re.sub(r"(?m)^[ \t]*//[^\n]*\n", "", neutral)
    match = JS_CALL.match(neutral)
    if not match:
        return False
    binding, arguments = match.groups()
    # With string contents removed, JSON validation permits only literal values
    # in the publisher call. Unquoted JavaScript object keys are common here.
    quoted = re.sub(rf'([{{,]\s*)({JS_NAME})\s*:', r'\1"\2":', arguments)
    try:
        json.loads(quoted)
    except (ValueError, RecursionError):
        return False

    name = re.escape(binding)
    property_value = rf"{name}\.structuredContent"
    fallback = rf"{property_value}\s*(?:\?\?|\|\|)\s*{name}(?:\.content)?"
    tail = neutral[match.end():]
    alias = re.match(rf"\s*const\s+({JS_NAME})\s*=\s*{fallback}\s*;", tail)
    forwards = [name, property_value, fallback]
    if alias:
        if alias[1] == binding:
            return False
        forwards.append(re.escape(alias[1]))
        tail = tail[alias.end():]
    expression = "(?:" + "|".join(forwards) + ")"
    store = rf'(?:store\(\s*"_"\s*,\s*{expression}\s*\)\s*;\s*)?'
    value = rf"(?:{expression}|JSON\.stringify\(\s*{expression}\s*\))"
    return bool(re.fullmatch(rf"\s*{store}text\(\s*{value}\s*\)\s*;?\s*", tail))


def json_objects(output):
    if isinstance(output, dict):
        yield output
        return
    if isinstance(output, list):
        for block in output:
            if not isinstance(block, dict):
                continue
            if block.get("type") in ("text", "input_text", "output_text") and isinstance(block.get("text"), str):
                yield from json_objects(block["text"])
            elif "structuredContent" in block:
                yield block
        return
    if not isinstance(output, str):
        return
    # Code Mode gives the printed value as a whole JSON object or as the
    # object line in a text block prefixed with execution metadata.
    for line in dict.fromkeys((output, *output.splitlines())):
        if not line.lstrip().startswith("{"):
            continue
        try:
            value = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(value, dict):
            yield value


def published(value):
    return (isinstance(value, dict) and type(value.get("schema")) is int and value["schema"] == 1
            and value.get("state") == "published" and value.get("publication") in ("created", "reused"))


def structured_output(item, *, allow_forwarded):
    output = item.get("output")
    if output is None and ("structuredContent" in item or "isError" in item):
        output = item
    for obj in json_objects(output):
        value = obj.get("result", obj)
        if not isinstance(value, dict):
            continue
        if value.get("isError") is True:
            yield None, True
        elif value.get("isError") is False and isinstance(value.get("structuredContent"), dict):
            yield value["structuredContent"], False
        elif allow_forwarded and published(value):
            yield value, False


def web_parts(value):
    try:
        return urlsplit(value)
    except ValueError:
        return None


class Receipt(NamedTuple):
    publication: str
    url: str
    report_id: str
    short_url: str | None = None

    @property
    def urls(self):
        return {self.url, self.short_url} if self.short_url else {self.url}

    @property
    def snapshot(self):
        return (self.report_id, self.url)


def verified_receipt(value):
    if not published(value):
        return None
    digest, href, delivery = (value.get(key) for key in ("report_id", "url", "delivery"))
    if (not isinstance(digest, str) or not REPORT_ID.fullmatch(digest)
            or not isinstance(href, str) or any(char.isspace() or ord(char) < 32 for char in href)
            or not isinstance(delivery, dict) or delivery.get("state") != "verified"
            or delivery.get("verified_url", href) != href):
        return None
    parts = web_parts(href)
    if (not parts or parts.scheme not in ("http", "https") or not parts.hostname
            or SHORT_PATH.fullmatch(parts.path)):
        return None
    short = delivery.get("verified_short_url")
    if short is not None:
        # The publisher attests both the exact shortcut and its full target.
        # Never infer another spelling from the report ID or from a link.
        target = web_parts(short) if isinstance(short, str) else None
        match = SHORT_PATH.fullmatch(target.path) if target else None
        if (not match or not digest.startswith(match[1]) or delivery.get("verified_url") != href
                or digest not in parts.path.split("/") or parts.username is not None
                or parts.query or parts.fragment or short != f"{parts.scheme}://{parts.netloc}{target.path}"):
            return None
    return Receipt(value["publication"], href, digest, short)


def visible_markdown(text):
    body = []
    fence = ""
    for line in text.splitlines():
        line = re.sub(r"^(?: {0,3}> ?)+", "", line)
        match = FENCE.match(line)
        if fence:
            if match and match[1].startswith(fence) and not match[2].strip():
                fence = ""
            body.append("")
        elif match:
            fence = match[1]
            body.append("")
        elif line.startswith(("    ", "\t")):
            body.append("")
        else:
            body.append(line)
    visible = CODE_SPAN.sub(" ", "\n".join(body))
    return re.sub(r"<!--.*?(?:-->|\Z)", " ", visible, flags=re.S)


def readable_links(text):
    body = visible_markdown(text)
    definitions = {" ".join(label.casefold().split()): angle or raw
                   for label, angle, raw in DEFINITION.findall(body)}
    body = DEFINITION.sub("", body)
    for match in INLINE_LINK.finditer(body):
        prefix, label, angle, raw = match.groups()
        if not prefix:
            yield label, angle or raw
    body = INLINE_LINK.sub("", body)
    for match in AUTO_LINK.finditer(body):
        yield "", match[1]
    for prefix, label, reference in REFERENCE.findall(body):
        if prefix:
            continue
        href = definitions.get(" ".join((reference or label).casefold().split()))
        if href:
            yield label, href


def loopback(host):
    if host in ("localhost", "localhost."):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def classify_link(label, href):
    parts = web_parts(href)
    if not parts:
        return None
    remote = parts.scheme in ("http", "https") or (not parts.scheme and bool(parts.netloc))
    html_file = parts.path.casefold().endswith((".html", ".htm"))
    snapshot = SNAPSHOT_PATH.search(parts.path) or SHORT_PATH.fullmatch(parts.path)
    if not remote and parts.scheme in ("", "file") and html_file:
        return "local_html"
    if remote and loopback(parts.hostname) and (html_file or snapshot or LOCAL_WORD.search(label)):
        return "local_html"
    if remote and (snapshot or REPORT_WORD.search(label)):
        return "unresolved_report_link"
    return None


def rollout_receipts(items):
    """Match only the supported rollout publisher call and output families."""
    statuses = set()
    verified = set()
    calls = defaultdict(list)
    outputs = defaultdict(list)
    for position, item in enumerate(items):
        kind = item.get("type")
        identity = item.get("call_id")
        if not isinstance(identity, str) or not identity:
            continue
        if kind in tuple(CALL_OUTPUT):
            calls[identity].append((position, item))
        elif kind in tuple(CALL_OUTPUT.values()):
            outputs[identity].append((position, item))

    for identity in calls.keys() | outputs.keys():
        inputs = calls[identity]
        results = outputs[identity]
        candidates = [(position, item) for position, item in inputs if is_publish_call(item)]
        if not candidates:
            if any(published(value) for _, output in results
                   for value, _ in structured_output(output, allow_forwarded=True)):
                statuses.add("publish_evidence_unknown")
            continue
        position, call = candidates[0]
        wrapped = not direct_publisher(call)
        failed = call.get("status") in ("denied", "failed", "error", "cancelled", "canceled")
        if len(inputs) != 1 or len(results) != 1 or (wrapped and not safe_forwarding_wrapper(wrapper_source(call))):
            if len(inputs) == 1 and not results and failed and not wrapped:
                statuses.add("delivery_denied_or_unavailable")
            else:
                statuses.add("publish_evidence_unknown")
            continue
        after, result = results[0]
        if after <= position or result.get("type") != CALL_OUTPUT[call["type"]]:
            statuses.add("publish_evidence_unknown")
            continue
        records = list(structured_output(result, allow_forwarded=wrapped))
        receipts = {receipt for value, _ in records if (receipt := verified_receipt(value))}
        unavailable = failed or any(error or (published(value) and isinstance(value.get("delivery"), dict)
                                    and value["delivery"].get("state") in ("denied", "unavailable", "failed"))
                          for value, error in records)
        if len(receipts) == 1 and not unavailable:
            verified.update(receipts)
        elif unavailable and not receipts:
            statuses.add("delivery_denied_or_unavailable")
        else:
            statuses.add("publish_evidence_unknown")

    return statuses, verified


def same_snapshot_asset(href, accepted_urls):
    parts = web_parts(href)
    if not parts or not parts.path.lower().endswith((".mp4", ".webm", ".png", ".jpg", ".jpeg", ".gif", ".svg")):
        return False
    for url in accepted_urls:
        base = web_parts(url)
        if (base and parts.scheme == base.scheme and parts.netloc == base.netloc
                and not parts.query and not parts.fragment):
            match = re.match(r"(.*/reports/[0-9a-f]{64}/)", base.path)
            if match and parts.path.startswith(match[1]):
                relative = parts.path[len(match[1]):]
                if re.fullmatch(r"(?:[a-zA-Z0-9_-]+/)*[a-zA-Z0-9_.-]+", relative):
                    return True
    return False


def conflicting_receipts(receipts):
    """Hold a URL mapped to different IDs or an ID mapped to different URLs."""
    receipts = set(receipts)
    by_id, by_url, shortcuts = defaultdict(set), defaultdict(set), defaultdict(set)
    for receipt in receipts:
        by_id[receipt.report_id].add(receipt.url)
        if receipt.short_url:
            shortcuts[receipt.report_id].add(receipt.short_url)
        for url in receipt.urls:
            by_url[url].add(receipt.report_id)
    return {r for r in receipts if len(by_id[r.report_id]) > 1 or len(shortcuts[r.report_id]) > 1
            or any(len(by_url[url]) > 1 for url in r.urls)}


def conflicting_sources(rollout, native):
    """A shared snapshot needs a compatible publication result across sources."""
    by_rollout, by_native = defaultdict(set), defaultdict(set)
    for receipt in rollout:
        by_rollout[receipt.snapshot].add(receipt)
    for receipt in native:
        by_native[receipt.snapshot].add(receipt)
    return {receipt for key in by_rollout.keys() & by_native.keys()
            if by_rollout[key].isdisjoint(by_native[key])
            for receipt in by_rollout[key] | by_native[key]}


def link_delivery(links, current, earlier_urls):
    """Classify exact links and return the URLs backed by receipt evidence."""
    statuses = set()
    linked_urls = {href for _, href in links}
    current_urls = {url for receipt in current for url in receipt.urls}
    asset_bases = set()
    for receipt, sources in current.items():
        if receipt.urls & linked_urls:
            asset_bases.add(receipt.url)
            prefix = "shell_reported" if sources == {"shell_output"} else "verified"
            statuses.add(f"{prefix}_{receipt.publication}")
        else:
            statuses.add("verified_receipt_without_link")
    backed = linked_urls & (current_urls | set(earlier_urls))
    for label, href in links:
        if href in current_urls:
            continue
        if href in earlier_urls:
            statuses.add("earlier_reference")
        elif same_snapshot_asset(href, backed | asset_bases):
            statuses.add("same_snapshot_asset_link")
        elif status := classify_link(label, href):
            statuses.add(status)
    return statuses, backed


def project_delivery(final_text, items, earlier_urls):
    statuses, receipts = rollout_receipts(items)
    delivery, _ = link_delivery(list(readable_links(final_text)), {r: {"rollout"} for r in receipts}, earlier_urls)
    return statuses | delivery, {url for r in receipts for url in r.urls}
