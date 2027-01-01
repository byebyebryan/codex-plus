"""Synthetic first-final link and publish receipt fixtures."""
import json
import unittest

from codex_plus.report_delivery import PUBLISH, Receipt, conflicting_receipts, project_delivery


DIGEST = "a" * 64
URL = f"https://library.example.test/reports/{DIGEST}/"
OLDER = f"https://library.example.test/reports/{'b' * 64}/"
LINK = f"[Open report]({URL})"


def receipt(publication="created", url=URL, delivery=None):
    return {"schema": 1, "state": "published", "report_id": DIGEST,
            "publication": publication, "url": url, "delivery": delivery or {"state": "verified"}}


def envelope(value):
    return {"isError": False, "structuredContent": value}


def operation(value, *, name=PUBLISH, call_id="call", output_id=None, code=None):
    kind = "custom_tool_call" if code else "function_call"
    return [
        {"type": kind, "call_id": call_id, "name": name, "input": code},
        {"type": kind + "_output", "call_id": output_id or call_id,
         "output": [{"type": "input_text", "text": "Output:\n" + json.dumps(value)}]},
    ]


class ReceiptProjectionTests(unittest.TestCase):
    def test_only_the_verified_shortcut_and_canonical_url_count_as_the_same_snapshot(self):
        short = f"https://library.example.test/r/{DIGEST[:12]}"
        full = URL + "part/one/"
        checked = {"state": "verified", "verified_url": full, "verified_short_url": short}
        items = operation(envelope(receipt(url=full, delivery=checked)))
        for href in (short, full):
            result = project_delivery(f"[Open]({href}) [Clip]({URL}media/video.mp4)", items, set())
            self.assertEqual(result, ({"verified_created", "same_snapshot_asset_link"}, {full, short}))
        for href in (short + "?other=1", short + "aaaa", short.replace("library", "other")):
            self.assertEqual(project_delivery(f"[Open]({href})", items, set())[0],
                             {"verified_receipt_without_link", "unresolved_report_link"})
        self.assertEqual(project_delivery(f"[Open]({short})", operation(envelope(receipt())), set())[0],
                         {"verified_receipt_without_link", "unresolved_report_link"})
        self.assertEqual(project_delivery(f"[Open]({short})", operation(envelope(receipt(url=short))), set())[0],
                         {"publish_evidence_unknown", "unresolved_report_link"})
        self.assertEqual(project_delivery(f"[Open]({short})", [], {full, short})[0], {"earlier_reference"})

    def test_malformed_or_conflicting_shortcut_evidence_never_establishes_delivery(self):
        short = f"https://library.example.test/r/{DIGEST[:12]}"
        checked = {"state": "verified", "verified_url": URL}
        for invalid in (short + "/", short + "#part", short.replace("library", "foreign"),
                        short.replace(DIGEST[:12], "b" * 12), short[:-1], True):
            items = operation(envelope(receipt(delivery=dict(checked, verified_short_url=invalid))))
            self.assertEqual(project_delivery(f"[Open]({short})", items, set()),
                             ({"publish_evidence_unknown", "unresolved_report_link"}, set()))
        first = Receipt("created", URL, DIGEST, short)
        other = DIGEST[:12] + "b" * 52
        second = Receipt("created", URL.replace(DIGEST, other), other, short)
        self.assertEqual(conflicting_receipts({first, second}), {first, second})
        self.assertFalse(conflicting_receipts({first, second._replace(short_url=short + "bbbb")}))

    def test_exact_hrefs_and_earlier_references_can_share_a_final(self):
        statuses, urls = project_delivery(f"{LINK} and [Earlier]({OLDER}).",
                                          operation(envelope(receipt("reused"))), {OLDER, URL})
        self.assertEqual(statuses, {"verified_reused", "earlier_reference"})
        self.assertEqual(urls, {URL})

    def test_same_digest_at_a_different_host_path_or_query_is_unresolved(self):
        for href in (URL.replace("library", "elsewhere"), URL + "index.html", URL + "?mode=compact"):
            with self.subTest(href=href):
                statuses, _ = project_delivery(f"[Open report]({href})", operation(envelope(receipt())), set())
                self.assertEqual(statuses, {"verified_receipt_without_link", "unresolved_report_link"})

    def test_read_calls_foreign_outputs_and_reversed_order_never_join(self):
        for items in (operation(envelope(receipt()), name="mcp__html_report__report_get"),
                      operation(envelope(receipt()), name="mcp__html_report__report_list"),
                      operation(envelope(receipt()), output_id="foreign-call"),
                      operation(envelope(receipt()))[::-1]):
            with self.subTest(items=items):
                statuses, urls = project_delivery(LINK, items, set())
                self.assertEqual(statuses, {"publish_evidence_unknown", "unresolved_report_link"})
                self.assertEqual(urls, set())

    def test_duplicate_or_conflicting_outputs_are_unresolved(self):
        items = operation(envelope(receipt()))
        items.append(items[-1])
        self.assertEqual(project_delivery(LINK, items, set()),
                         ({"publish_evidence_unknown", "unresolved_report_link"}, set()))

    def test_wrapped_call_forwards_structured_value(self):
        code = (f"const response = await tools.{PUBLISH}({{source: '/fixture', title: 'Example'}});\n"
                "const value = response.structuredContent ?? response;\n"
                "store('fixture', value); text(value);")
        self.assertEqual(project_delivery(LINK, operation(receipt(), name="exec", code=code), set()),
                         ({"verified_created"}, {URL}))

    def test_fragment_and_untrusted_wrapper_output_remain_unknown(self):
        direct = f"const response = await tools.{PUBLISH}({{source: '/fixture'}});"
        cases = [
            (direct + " text(response.structuredContent.url);", receipt()),
            (f"if (false) {{ {direct} }} text({{role:'literal'}});", receipt()),
            (f"const example = 'tools.{PUBLISH}('; text(example);", receipt()),
            (direct + " text(response.structuredContent);", {"publication": "created", "url": URL}),
        ]
        for code, wire in cases:
            with self.subTest(code=code):
                self.assertEqual(project_delivery(LINK, operation(wire, name="exec", code=code), set()),
                                 ({"publish_evidence_unknown", "unresolved_report_link"}, set()))

    def test_denial_unavailable_and_inconsistent_verification(self):
        for result in ({"isError": True}, envelope(receipt(delivery={"state": "unavailable"}))):
            self.assertEqual(project_delivery("Saved the export.", operation(result), set()),
                             ({"delivery_denied_or_unavailable"}, set()))
        inconsistent = envelope(receipt(delivery={"state": "verified", "verified_url": OLDER}))
        self.assertEqual(project_delivery(LINK, operation(inconsistent), set()),
                         ({"publish_evidence_unknown", "unresolved_report_link"}, set()))

    def test_code_images_and_unused_reference_definitions_do_not_deliver_a_link(self):
        hidden = (f"```md\n{LINK}\n```\n~~~\n{LINK}\n~~~\n`{LINK}`\n    {LINK}\n"
                  f"> ```md\n> {LINK}\n> ```\n<!-- {LINK} -->\n"
                  f"![Image](<{URL}>)\n![Image][hidden]\n\n[hidden]: {URL}\n")
        self.assertEqual(project_delivery(hidden, operation(envelope(receipt())), set()),
                         ({"verified_receipt_without_link"}, {URL}))
        self.assertEqual(project_delivery(f"[Open][fixture]\n\n[fixture]: {URL}\n",
                                          operation(envelope(receipt())), set()), ({"verified_created"}, {URL}))

    def test_assets_under_an_exact_linked_snapshot_do_not_count_as_another_delivery(self):
        video = "[Clip](" + URL + "media/clip.mp4)"
        self.assertEqual(project_delivery(LINK + " " + video, operation(envelope(receipt())), set()),
                         ({"verified_created", "same_snapshot_asset_link"}, {URL}))
        self.assertEqual(project_delivery(video, [], set()), ({"unresolved_report_link"}, set()))
        different_host = video.replace("library", "another")
        self.assertEqual(project_delivery(LINK + " " + different_host, operation(envelope(receipt())), set()),
                         ({"verified_created", "unresolved_report_link"}, {URL}))

    def test_local_preview_and_ordinary_remote_html_are_distinct(self):
        final = ("[File](/tmp/fixture.html), [Preview](http://127.0.0.1:9090/), "
                 "[Manual](https://docs.example.test/reference.html)")
        self.assertEqual(project_delivery(final, [], set()), ({"local_html"}, set()))


if __name__ == "__main__":
    unittest.main()
