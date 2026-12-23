import json
import unittest

from app.gpt import prompt, prompt_builder
from app.models.structured_note import extract_structured_note_json, serialize_structured_note_to_markdown


class DirectKnowledgeTests(unittest.TestCase):
    def test_direct_knowledge_only(self):
        def build(style, formats):
            return prompt_builder.generate_structured_prompt(
                '示例', '00:10 - 这是来源', '', formats, style,
                extras='保留例题', output_language='source')

        knowledge = build('knowledge', ['link'])
        self.assertIn(prompt.KNOWLEDGE_DIRECT_INSTRUCTIONS, knowledge)
        self.assertIn('仅依据本次提供的转写和图片', knowledge)
        self.assertIn('保留例题', knowledge)
        self.assertIn('跟随原始素材的主要语言', knowledge)
        self.assertNotIn('"type":"screenshot"', knowledge)
        enabled = build('knowledge', ['screenshot'])
        self.assertIn(prompt.KNOWLEDGE_SCREENSHOT_RULES, enabled)
        tutorial = build('tutorial', ['screenshot'])
        self.assertIn(prompt.STRUCTURED_NOTE_INSTRUCTIONS, tutorial)
        self.assertIn(prompt.STRUCTURED_SCREENSHOT_RULES, tutorial)
        self.assertNotIn(prompt.KNOWLEDGE_DIRECT_INSTRUCTIONS, tutorial)
        cards = prompt_builder.generate_knowledge_pass1_prompt('标题', '原文', '')
        self.assertNotIn(prompt.KNOWLEDGE_DIRECT_INSTRUCTIONS, cards)
        self.assertIn(prompt.KNOWLEDGE_ATOM_PASS1_INSTRUCTIONS, cards)

    def test_compact_schema_round_trip(self):
        example = prompt.KNOWLEDGE_DIRECT_INSTRUCTIONS.strip().splitlines()[-1]
        doc = extract_structured_note_json(example)
        self.assertEqual(doc['note_style'], 'knowledge')
        section = doc['sections'][0]
        self.assertEqual(section['level'], 2)
        self.assertEqual(section['time_ranges'][0]['start'], 80)
        self.assertEqual(section['core_takeaways'][0]['spans'][0]['annotation_id'],
                         section['annotations'][0]['id'])
        paragraph, flow, table, items = section['blocks']
        self.assertEqual(paragraph['spans'][0]['text'], '解释关键条件')
        self.assertEqual(flow['steps'][2][0]['text'], '结果')
        self.assertEqual(table['rows'][1][1][0]['text'], '结果乙')
        self.assertEqual(items['items'][0][0]['text'], '示例一')
        self.assertEqual([opt['key'] for opt in section['quiz']['options']], list('ABC'))
        self.assertEqual(extract_structured_note_json(json.dumps(doc)), doc)
        md = serialize_structured_note_to_markdown(doc)
        for phrase in ['结果乙', '示例一', '选项三', '原理详解']:
            self.assertIn(phrase, md)
