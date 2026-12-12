import os
import unittest
from unittest.mock import patch

import numpy as np

from app.image_pipeline import FaceRegion


class ModelAgentTests(unittest.TestCase):
    def test_fenced_json_decision(self):
        from app.model_agent import parse_decision
        self.assertEqual(parse_decision('```json\n{"strategy":"cover"}\n```')['strategy'], 'cover')

    def test_explanation_then_decision(self):
        from app.model_agent import parse_decision
        self.assertEqual(parse_decision('Use cover.\n{"strategy":"cover"}')['strategy'], 'cover')
        with self.assertRaises(ValueError):
            parse_decision('{"strategy":"cover"} trailing garbage')

    def test_real_langchain_loop_with_scripted_model(self):
        try:
            from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
            from langchain_core.messages import AIMessage
            import langchain_openai
        except ImportError:
            self.skipTest('install requirements-agent.txt for LangChain integration test')

        class ScriptedModel(GenericFakeChatModel):
            def bind_tools(self, tools, **kwargs):
                return self

        model = ScriptedModel(messages=iter([
            AIMessage(content='', tool_calls=[dict(name='inspect_scene', args={}, id='scene')]),
            AIMessage(content='', tool_calls=[dict(name='evaluate_candidate', args={'strategy': 'cover'}, id='candidate')]),
            AIMessage(content='{"strategy":"cover","reason":"strict preference"}'),
        ]))
        from app.model_agent import run_model_agent
        with patch.dict(os.environ, {'AGENT_MODEL': 'scripted-test', 'AGENT_API_KEY': 'test-only'}), \
                patch.object(langchain_openai, 'ChatOpenAI', return_value=model):
            selected, processed, trace = run_model_agent(
                np.full((100, 100, 3), 255, np.uint8), [FaceRegion(20, 20, 30, 30, .9)], {}, 'strict')
        self.assertEqual(selected, 'cover')
        self.assertTrue(np.all(processed[30, 30] == 32))
        self.assertEqual([step['action'] for step in trace],
                         ['inspect_scene', 'evaluate_candidate', 'model_decision'])
