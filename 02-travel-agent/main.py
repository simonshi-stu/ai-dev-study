import os
import re

from attraction_tool import get_attraction
from weather_tool import get_weather


available_tools = {
    "get_weather": get_weather,
    "get_attraction": get_attraction,
}


AGENT_SYSTEM_PROMPT = """你是一个旅行助手，可以使用以下工具：
1. get_weather(city="城市名")：查询指定城市的实时天气。
2. get_attraction(city="城市名", weather="天气信息")：根据城市和天气推荐景点。

你每次只能执行一个行动，并且必须严格使用以下格式回复：
Thought: 描述你的思考
Action: 工具名(参数名="参数值")

获得 Observation 后继续思考并执行下一步。当任务完成时，使用：
Thought: 描述你的最终思考
Action: Finish[最终答案]
"""


BASE_URL = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
MODEL_ID = os.environ.get("DEEPSEEK_MODEL_ID", "deepseek-v4-flash")
MAX_STEPS = 5

DEFAULT_USER_PROMPT = "你好，请帮我查询一下今天北京的天气，然后根据天气推荐一个合适的旅游景点。"

FORMAT_ERROR = (
    "错误: 未能解析到 Action 字段。请确保你的回复严格遵循 "
    "'Thought: ... Action: ...' 的格式。"
)


def truncate_output(llm_output: str) -> str:
    """只保留第一组 Thought-Action，模型多写的部分丢掉。"""

    match = re.search(
        r"(Thought:.*?Action:.*?)(?=\n\s*(?:Thought:|Action:|Observation:)|\Z)",
        llm_output,
        re.DOTALL,
    )
    if match:
        truncated = match.group(1).strip()
        if truncated != llm_output.strip():
            print("已截断多余的 Thought-Action 对")
            return truncated
    return llm_output


def handle_action(action_str: str, tools: dict | None = None) -> tuple[bool, str]:
    """执行一条 Action。

    返回 (是否结束, 文本)：结束时文本是最终答案，否则是 Observation。
    模型输出格式不对时不抛异常，而是把错误作为 Observation 交还给模型。
    """

    tools = available_tools if tools is None else tools

    if action_str.startswith("Finish"):
        finish_match = re.match(r"Finish\[(.*)\]", action_str, re.DOTALL)
        if finish_match is None:
            return False, "错误: Finish 的格式应为 Finish[最终答案]。"
        return True, finish_match.group(1)

    name_match = re.search(r"(\w+)\(", action_str)
    if name_match is None:
        return False, FORMAT_ERROR
    tool_name = name_match.group(1)

    args_match = re.search(r"\((.*)\)", action_str, re.DOTALL)
    args_str = args_match.group(1) if args_match else ""
    kwargs = dict(re.findall(r'(\w+)="([^"]*)"', args_str))

    if tool_name not in tools:
        return False, f"错误:未定义的工具 '{tool_name}'"
    try:
        return False, tools[tool_name](**kwargs)
    except TypeError as exc:
        return False, f"错误:工具参数不正确 - {exc}"


def run_agent(llm, user_prompt: str, tools: dict | None = None, max_steps: int = MAX_STEPS) -> str | None:
    """运行 Thought-Action-Observation 循环，返回最终答案；超过步数返回 None。"""

    prompt_history = [f"用户请求: {user_prompt}"]
    print(f"用户输入: {user_prompt}\n" + "=" * 40)

    for i in range(max_steps):
        print(f"--- 循环 {i + 1} ---\n")

        response = llm.chat.completions.create(
            model=MODEL_ID,
            messages=[
                {"role": "system", "content": AGENT_SYSTEM_PROMPT},
                {"role": "user", "content": "\n".join(prompt_history)},
            ],
        )
        llm_output = truncate_output(response.choices[0].message.content or "")

        print(f"模型输出:\n{llm_output}\n")
        prompt_history.append(llm_output)

        action_match = re.search(r"Action: (.*)", llm_output, re.DOTALL)
        if action_match:
            finished, text = handle_action(action_match.group(1).strip(), tools)
        else:
            finished, text = False, FORMAT_ERROR

        if finished:
            print(f"任务完成，最终答案: {text}")
            return text

        observation_str = f"Observation: {text}"
        print(f"{observation_str}\n" + "=" * 40)
        prompt_history.append(observation_str)

    print("超过最大循环次数，未得到最终答案。")
    return None


def main() -> None:
    from deepseek_client import DeepSeekCompatibleClient

    llm = DeepSeekCompatibleClient(
        api_key=os.environ.get("DEEPSEEK_API_KEY"),
        base_url=BASE_URL,
    )
    run_agent(llm, DEFAULT_USER_PROMPT)


if __name__ == "__main__":
    main()
