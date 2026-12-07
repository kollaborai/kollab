"""The scripted ACP startup must not create unanswered Hub requests."""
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
