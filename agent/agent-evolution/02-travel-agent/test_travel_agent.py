"""离线测试：用假的 LLM 客户端和假工具，不访问网络，也不需要 API Key。"""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import main
import memory_reflection_agent as mra


class FakeLLM:
    """按顺序返回预先写好的模型输出，模拟 OpenAI 兼容客户端。"""

    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        output = self.outputs.pop(0)
        if isinstance(output, Exception):
            raise output
        message = SimpleNamespace(content=output)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def quiet(func, *args, **kwargs):
    with redirect_stdout(io.StringIO()):
        return func(*args, **kwargs)


FAKE_TOOLS = {
    "get_weather": lambda city: f"{city}当前天气:Sunny，气温20摄氏度",
    "get_attraction": lambda city, weather: f"{city}推荐：颐和园",
}


class ReactBaselineTests(unittest.TestCase):
    def test_finish_without_brackets_does_not_crash(self):
        finished, text = main.handle_action("Finish 北京很好", FAKE_TOOLS)
        self.assertFalse(finished)
        self.assertIn("Finish[", text)

    def test_action_without_parentheses_does_not_crash(self):
        finished, text = main.handle_action("get_weather city=北京", FAKE_TOOLS)
        self.assertFalse(finished)
        self.assertEqual(text, main.FORMAT_ERROR)

    def test_unknown_tool_and_bad_arguments(self):
        self.assertIn("未定义的工具", main.handle_action('fly(city="北京")', FAKE_TOOLS)[1])
        self.assertIn("参数不正确", main.handle_action('get_weather(town="北京")', FAKE_TOOLS)[1])

    def test_tool_call_and_finish(self):
        self.assertEqual(
            main.handle_action('get_weather(city="北京")', FAKE_TOOLS),
            (False, "北京当前天气:Sunny，气温20摄氏度"),
        )
        self.assertEqual(main.handle_action("Finish[去颐和园]", FAKE_TOOLS), (True, "去颐和园"))

    def test_truncate_keeps_first_thought_action(self):
        text = 'Thought: a\nAction: get_weather(city="北京")\nObservation: 编造的\nThought: b'
        self.assertEqual(quiet(main.truncate_output, text), 'Thought: a\nAction: get_weather(city="北京")')

    def test_full_loop_with_fake_llm(self):
        llm = FakeLLM([
            'Thought: 先查天气\nAction: get_weather(city="北京")',
            "我忘了格式",
            'Thought: 再查景点\nAction: get_attraction(city="北京", weather="Sunny")',
            "Thought: 完成\nAction: Finish[北京晴，推荐颐和园]",
        ])
        answer = quiet(main.run_agent, llm, "北京去哪玩", FAKE_TOOLS)
        self.assertEqual(answer, "北京晴，推荐颐和园")
        last_prompt = llm.calls[-1]["messages"][1]["content"]
        self.assertIn("Observation: 北京当前天气:Sunny", last_prompt)
        self.assertIn("Observation: " + main.FORMAT_ERROR, last_prompt)
        self.assertIn("Observation: 北京推荐：颐和园", last_prompt)

    def test_loop_stops_after_max_steps(self):
        llm = FakeLLM(["no action"] * 2)
        self.assertIsNone(quiet(main.run_agent, llm, "hi", FAKE_TOOLS, max_steps=2))


class MemoryTests(unittest.TestCase):
    def test_extracts_interests_budget_and_avoid(self):
        memory = mra.AgentMemory()
        memory.update_from_user_message("我喜欢博物馆和美食，预算300到800元，不要太拥挤")
        self.assertEqual(memory.preferences["interests"], ["历史文化", "美食"])
        self.assertEqual(memory.preferences["budget"], {"min": 300, "max": 800})
        self.assertIn("太拥挤", memory.preferences["avoid"])

    def test_single_budget(self):
        memory = mra.AgentMemory()
        memory.update_from_user_message("预算 500 元")
        self.assertEqual(memory.preferences["budget"], {"max": 500})

    def test_rejections_count_and_acceptance_resets(self):
        memory = mra.AgentMemory()
        memory.record_rejection("故宫", "太贵")
        memory.record_rejection("长城", "太远")
        self.assertEqual(memory.consecutive_rejections, 2)
        self.assertEqual(memory.rejected_candidates, ["故宫", "长城"])
        memory.record_acceptance("颐和园")
        self.assertEqual(memory.consecutive_rejections, 0)
        self.assertEqual(memory.accepted_candidates, ["颐和园"])

    def test_feedback_is_stored_and_parsed(self):
        memory = mra.AgentMemory()
        memory.remember_feedback("不喜欢购物，预算可以到 800 元")
        self.assertEqual(memory.recent_events[-1]["type"], "user_feedback")
        self.assertEqual(memory.preferences["budget"], {"max": 800})

    def test_save_and_load_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "memory.json"
            memory = mra.AgentMemory()
            memory.update_from_user_message("想去公园")
            memory.save(path)
            loaded = mra.AgentMemory.load(path)
            self.assertEqual(loaded.preferences["interests"], ["自然风景"])

    def test_load_missing_or_broken_file_gives_empty_memory(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "memory.json"
            self.assertEqual(mra.AgentMemory.load(path), mra.AgentMemory())
            path.write_text("{not json", encoding="utf-8")
            self.assertEqual(mra.AgentMemory.load(path), mra.AgentMemory())

    def test_is_rejection(self):
        self.assertTrue(mra.is_rejection("太贵了，换一个"))
        self.assertFalse(mra.is_rejection("可以，就去这里"))


class ActionParsingTests(unittest.TestCase):
    def test_parse_tool_and_finish(self):
        action = mra.parse_action('Thought: x\nAction: get_weather(city="上海")')
        self.assertEqual((action.name, action.kwargs), ("get_weather", {"city": "上海"}))
        self.assertEqual(mra.parse_action("Action: Finish[好的]").final_answer, "好的")
        self.assertIsNone(mra.parse_action("没有行动"))

    def test_execute_action_reports_errors(self):
        self.assertIn("未定义的工具", mra.execute_action(mra.ParsedAction(name="fly")))
        bad = mra.ParsedAction(name="get_weather", kwargs={"town": "上海"})
        with mock.patch.dict(mra.AVAILABLE_TOOLS, FAKE_TOOLS):
            self.assertIn("参数不正确", mra.execute_action(bad))

    def test_sold_out_marker(self):
        self.assertTrue(mra.contains_sold_out_marker("Tickets are SOLD OUT today"))
        self.assertTrue(mra.contains_sold_out_marker("今日门票已售罄"))
        self.assertFalse(mra.contains_sold_out_marker("有票"))

    def test_parse_json_object_handles_code_fence_and_garbage(self):
        self.assertEqual(mra.parse_json_object('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(mra.parse_json_object("no json"), {})
        self.assertEqual(mra.parse_json_object("{broken"), {})


class ReactWithMemoryTests(unittest.TestCase):
    def test_sold_out_triggers_alternative_search(self):
        calls = []

        def fake_attraction(city, weather):
            calls.append(weather)
            return "故宫门票已售罄" if len(calls) == 1 else "推荐：天坛"

        llm = FakeLLM([
            'Thought: 查景点\nAction: get_attraction(city="北京", weather="晴")',
            "Thought: 有备选了\nAction: Finish[去天坛]",
        ])
        memory = mra.AgentMemory()
        tools = {"get_weather": FAKE_TOOLS["get_weather"], "get_attraction": fake_attraction}
        with mock.patch.dict(mra.AVAILABLE_TOOLS, tools), \
                mock.patch.object(mra, "get_attraction", fake_attraction):
            answer = quiet(mra.run_react_cycle, llm, memory, "北京历史景点，预算200元")

        self.assertEqual(answer, "去天坛")
        self.assertEqual(len(calls), 2)
        self.assertIn("避开已售罄", calls[1])
        self.assertIn("历史文化", calls[1])
        self.assertIn("备选推荐：推荐：天坛", memory.current_candidate)
        second_prompt = llm.calls[1]["messages"][1]["content"]
        self.assertIn("自动进入备选循环", second_prompt)

    def test_memory_is_injected_into_prompt(self):
        llm = FakeLLM(["Thought: 够了\nAction: Finish[ok]"])
        memory = mra.AgentMemory()
        memory.strategy = "只推荐室内景点"
        quiet(mra.run_react_cycle, llm, memory, "下雨天去哪")
        self.assertIn("只推荐室内景点", llm.calls[0]["messages"][1]["content"])


class ReflectionTests(unittest.TestCase):
    def setUp(self):
        self.memory = mra.AgentMemory()
        for reason in ("太贵", "太挤", "太远"):
            self.memory.record_rejection("某景点", reason)

    def test_reflection_updates_strategy_and_preferences(self):
        reply = json.dumps({
            "preference_updates": {"interests_add": ["自然风景"], "avoid_add": ["人多"], "budget": {"max": 100}},
            "new_strategy": "推荐免费公园",
            "clarifying_question": "可以接受多远的路程？",
        }, ensure_ascii=False)
        quiet(mra.reflect_and_update, FakeLLM([reply]), self.memory)
        self.assertEqual(self.memory.strategy, "推荐免费公园")
        self.assertIn("自然风景", self.memory.preferences["interests"])
        self.assertIn("人多", self.memory.preferences["avoid"])
        self.assertEqual(self.memory.preferences["budget"], {"max": 100})
        self.assertEqual(self.memory.consecutive_rejections, 0)
        self.assertEqual(self.memory.reflection_count, 1)
        self.assertEqual(self.memory.recent_events[-1]["type"], "reflection")

    def test_reflection_survives_llm_failure(self):
        quiet(mra.reflect_and_update, FakeLLM([RuntimeError("offline")]), self.memory)
        self.assertIn("反思服务暂时不可用", self.memory.strategy)
        self.assertEqual(self.memory.consecutive_rejections, 0)
        self.assertTrue(self.memory.clarifying_question)


if __name__ == "__main__":
    unittest.main()
