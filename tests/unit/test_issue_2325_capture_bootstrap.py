"""The scripted ACP startup must not create unanswered Hub requests."""
import ast
import asyncio
import importlib.util
import io
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('capture_standin_2325', ROOT / 'scripts/readme_shots/acp_standin.py')
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def prompt(agent, text):
    asyncio.run(agent.prompt({'prompt': [{'type': 'text', 'text': text}]}))


def updates(agent):
    return [json.loads(line)['params']['update'] for line in agent.writer.getvalue().splitlines()]


def test_identity_prompt_gets_a_response_without_consuming_the_script():
    for role in ('claude', 'codex'):
        agent = MODULE.StandIn(role)
        agent.writer = io.StringIO()
        agent.session_id = 'test'
        prompt(agent, f'You are {role}, an agent on the Kollab mesh. Instructions follow.')
        assert updates(agent) == [{
            'sessionUpdate': 'agent_message_chunk',
            'content': {'type': 'text', 'text': 'Ready.'},
        }]
        assert not agent.completed


def test_startup_response_preserves_the_actual_checkout_story(tmp_path):
    shop = tmp_path / 'shop'
    shop.mkdir()
    checkout = shop / 'checkout.py'
    checkout.write_text('return subtotal * percent // 100\n')
    agent = MODULE.StandIn('claude')
    agent.writer = io.StringIO()
    agent.cwd = tmp_path
    agent.session_id = 'test'
    prompt(agent, 'You are claude, an agent on the Kollab mesh. Instructions follow.')
    prompt(agent, 'Find and fix the checkout rounding bug in shop/checkout.py, then run the tests.')
    assert checkout.read_text() == 'return subtotal * percent / 100\n'
    assert agent.completed
    messages = [
        update['content']['text']
        for update in updates(agent)
        if update.get('sessionUpdate') == 'agent_message_chunk'
    ]
    assert 'Fixed discount_for' in ''.join(messages)


def test_story_targets_koordinator_without_broadcasting():
    runner_source = (ROOT / 'scripts/readme_shots/run.py').read_text(encoding='utf-8')
    tree = ast.parse(runner_source)
    story_function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == 'script_story'
    )
    story_references = [
        node for node in ast.walk(story_function)
        if isinstance(node, ast.Name) and node.id == 'STORY'
    ]
    message_calls = [
        node for node in ast.walk(story_function)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == 'subprocess'
        and node.func.attr == 'run'
        and node.args
        and isinstance(node.args[0], ast.List)
        and any(
            isinstance(item, ast.Constant) and item.value == '--hub'
            for item in node.args[0].elts
        )
    ]

    assert len(story_references) == 1
    assert len(message_calls) == 1
    command = message_calls[0].args[0].elts
    assert len(command) == 6
    assert [item.value for item in command[2:5] if isinstance(item, ast.Constant)] == [
        '--hub', 'msg', 'koordinator',
    ]
    assert isinstance(command[-1], ast.Name) and command[-1].id == 'STORY'
    assert story_references[0] is command[-1]


def test_capture_keeps_edit_fallback_collapsed_and_frames_phone_review():
    capture_source = (ROOT / 'scripts/readme_shots/capture.py').read_text(encoding='utf-8')
    tree = ast.parse(capture_source)
    capture_function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == 'capture'
    )
    source = ast.unparse(capture_function)
    assert 'if not diff_visible' in source
    assert source.count('checkout_tools.last.click()') == 2
    assert 'align_thread_card(review)' in source
    assert "get_by_text('Reviewed the diff:', exact=False)" in source


def test_short_workspace_name_is_shared_by_story_repo_and_appearance_key():
    runner_source = (ROOT / 'scripts/readme_shots/run.py').read_text(encoding='utf-8')
    assert 'DEMO_WORKSPACE = "shop"' in runner_source
    assert 'STORY = f"The checkout test in {DEMO_WORKSPACE}' in runner_source
    assert 'repo = root / DEMO_WORKSPACE' in runner_source
    assert 'workspace_key = str(project / DEMO_WORKSPACE)' in runner_source
    assert len('shop') <= 12
