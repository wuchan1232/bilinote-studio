"""Regression tests for lossless single-shot JSON repair. No client or network."""
import json
import unittest
from types import SimpleNamespace

try:
    from .test_universal_gpt_content_format import UniversalGPT
except ImportError:
    from test_universal_gpt_content_format import UniversalGPT


def extract(text, **_kwargs):
    try:
        return json.loads(text)
    except ValueError:
        return None


class JsonRepairTests(unittest.TestCase):
    def setUp(self):
        self.gpt = UniversalGPT.__new__(UniversalGPT)
        self.gpt._structured_module = lambda: SimpleNamespace(
            extract_json_object=extract, extract_structured_note_json=extract,
        )
        self.src = SimpleNamespace(title="fixture", segment=[])
        self.reply = "{}"
        self.calls = []
        def create(messages):
            self.calls.append(messages)
            return SimpleNamespace(choices=[SimpleNamespace(
                finish_reason="stop", message=SimpleNamespace(content=self.reply, refusal=None))])
        self.gpt._chat_completion_create = create

    def parse(self, key, raw):
        if key == "cards":
            return self.gpt._parse_knowledge_cards(raw, [], "fixture")
        return self.gpt._parse_or_fallback_structured(raw, self.src, "tutorial")["sections"]

    def test_complete_multibyte_tail_and_exact_budget(self):
        raw = "长" * 18005 + '"\\TAIL'
        self.gpt._repair_json_once(raw, "schema")
        messages = self.calls.pop()
        self.assertTrue(messages[0]["content"].endswith(raw))
        self.gpt.max_request_bytes = self.gpt._estimate_messages_bytes(messages)
        self.gpt._repair_json_once(raw, "schema")
        self.assertEqual(self.calls, [messages])
        self.gpt.max_request_bytes -= 1
        with self.assertRaisesRegex(ValueError, "预算"):
            self.gpt._repair_json_once(raw, "schema")
        self.assertEqual(len(self.calls), 1)

    def test_budget_errors_escape_both_parsers_before_submission(self):
        for key in ("sections", "cards"):
            with self.subTest(key=key):
                raw = '{"' + key + '":[{"title":"x"}'
                self.reply = json.dumps({key: [{"title": "x"}]})
                # Raw payload fits, wrapped messages do not.
                self.gpt.max_request_bytes = len(raw.encode())
                with self.assertRaisesRegex(ValueError, "预算"):
                    self.parse(key, raw)
                self.assertEqual(self.calls, [])

    def test_token_budget_is_honoured_with_new_fixture(self):
        self.gpt.rate_limiter = SimpleNamespace(
            policy=SimpleNamespace(max_request_tokens=100),
            estimate_message_tokens=lambda messages: 200)
        with self.assertRaisesRegex(ValueError, "预算"):
            self.gpt._repair_json_once("small", "schema")
        self.assertFalse(self.calls)

    def test_refuses_fewer_items_after_repair(self):
        for original, repaired in (("sections", "sections"), ("chapters", "sections"), ("cards", "cards")):
            with self.subTest(original=original):
                self.reply = json.dumps({repaired: [{"title": "one"}]})
                raw = '{"%s":[{"title":"one"}, {"title":"two' % original
                with self.assertRaisesRegex(ValueError, "减少"):
                    self.parse(repaired, raw)

    def test_unusable_card_repair_cannot_become_single_plaintext_card(self):
        for reply in ("unparseable", '{"cards":[null,"bogus",{}]}'):
            with self.subTest(reply=reply):
                self.reply = reply
                with self.assertRaisesRegex(ValueError, "减少"):
                    self.parse("cards", '{"cards":[{},{}')

    def test_nested_arrays_strings_and_bare_partial_object_are_not_extra_items(self):
        for key in ("sections", "cards"):
            with self.subTest(key=key):
                trap = {key: [{}, {}, {}]}
                item = {"example": trap, "text": json.dumps(trap) + ' \\"{]'}
                prefix = json.dumps({"metadata": trap, key: [item]})
                # An unlabelled trailing opener is not a discernible item.
                raw = prefix[:-2] + ', {'
                self.reply = json.dumps({key: [item]})
                self.assertEqual(self.parse(key, raw), [item])

    def test_valid_inputs_are_not_repaired(self):
        for key in ("sections", "cards"):
            body = {key: [{"title": "one"}]}
            self.assertEqual(self.parse(key, json.dumps(body)), body[key])
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
