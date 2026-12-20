"""Optional LangChain tool-calling ReAct loop; image bytes never enter messages."""
import json
import os
import time
from typing import Literal

from .image_pipeline import apply_strategy, face_region_metrics


def parse_decision(content):
    text = content.strip()
    if text.startswith('```'):
        lines = text.splitlines()
        if len(lines) >= 3 and lines[-1].strip() == '```':
            text = '\n'.join(lines[1:-1])
    try:
        decision = json.loads(text)
    except json.JSONDecodeError:
        # Some compatible models prepend a short explanation. Accept only one
        # trailing JSON object; normal strategy/tool validation still applies.
        start = text.find('{')
        if start < 0:
            raise ValueError('missing decision object')
        decision, end = json.JSONDecoder().raw_decode(text[start:])
        if text[start + end:].strip():
            raise ValueError('unexpected text after decision')
    if not isinstance(decision, dict):
        raise ValueError('decision must be a JSON object')
    return decision


def run_model_agent(original, faces, quality, privacy_level, progress_callback=None):
    from langchain.agents import create_agent
    from langchain_core.tools import tool
    from langchain_openai import ChatOpenAI

    model_name = os.environ['AGENT_MODEL']
    trace, candidates = [], {}
    deadline = time.monotonic() + 18

    def record(action, observation):
        if time.monotonic() > deadline:
            raise TimeoutError('agent budget exhausted')
        trace.append(dict(action=action, thought='工具执行记录（非模型内部思维）', observation=observation))
        if progress_callback:
            descriptions = {
                'inspect_scene': 'Agent调用场景检查工具，读取人数、尺寸与质量统计',
                'evaluate_candidate': f"Agent调用候选评价工具，已评估{observation.get('strategy', '策略')}",
                'model_decision': f"Agent完成策略选择：{observation.get('strategy', '策略')}",
            }
            progress_callback({"phase": action, "message": descriptions.get(action, action)})

    @tool
    def inspect_scene() -> str:
        """Read detected face sizes, image statistics, and required privacy preference."""
        observation = dict(faceCount=len(faces), faceSizes=[dict(width=f.width, height=f.height) for f in faces],
                           quality=quality, privacyLevel=privacy_level)
        record('inspect_scene', observation)
        return json.dumps(observation)

    @tool
    def evaluate_candidate(strategy: Literal['blur', 'mosaic', 'cover']) -> str:
        """Generate a candidate from the original and measure ROI visual changes, not privacy security."""
        if len(candidates) >= 3 and strategy not in candidates:
            raise ValueError('candidate limit reached')
        if privacy_level == 'strict' and strategy != 'cover':
            raise ValueError('strict preference requires cover')
        processed = apply_strategy(original, faces, strategy, privacy_level)
        metrics = face_region_metrics(original, processed, faces, privacy_level)
        candidates[strategy] = processed
        record('evaluate_candidate', dict(strategy=strategy, metrics=metrics))
        return json.dumps(dict(strategy=strategy, metrics=metrics))

    model = ChatOpenAI(model=model_name, api_key=os.environ['AGENT_API_KEY'],
                       base_url=os.getenv('AGENT_BASE_URL') or None,
                       temperature=0, timeout=5, max_retries=0)
    agent = create_agent(model=model, tools=[inspect_scene, evaluate_candidate], system_prompt=(
        'You select face obfuscation tools. First inspect_scene, then evaluate_candidate. '
        'Strict requires cover. For other preferences compare candidates if useful. '
        'ROI PSNR/SSIM measure visual fidelity only and are never privacy safety thresholds. '
        'End with only JSON {"strategy":"blur|mosaic|cover","reason":"brief rationale"}. '
        'Never claim optimality or certified safety. Maximum 3 candidate evaluations.'))
    response = agent.invoke({'messages': [{'role': 'user', 'content': 'Inspect and choose a permitted strategy.'}]},
                            config={'recursion_limit': 8})
    if time.monotonic() > deadline:
        raise TimeoutError('agent budget exhausted')
    decision = parse_decision(response['messages'][-1].content)
    selected = decision.get('strategy')
    if selected not in candidates or not any(step['action'] == 'inspect_scene' for step in trace):
        raise ValueError('agent must inspect and evaluate selected strategy')
    if privacy_level == 'strict' and selected != 'cover':
        raise ValueError('strict preference requires cover')
    record('model_decision', dict(strategy=selected, reason=str(decision.get('reason', ''))[:500], model=model_name))
    return selected, candidates[selected], trace
