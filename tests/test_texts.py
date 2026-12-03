import importlib.util
import json
from pathlib import Path
import sqlite3
import sys

import pytest


def load_plugin():
    path = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location('standing_plugin_texts', path / '__init__.py',
                                                submodule_search_locations=[str(path)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class Context:
    def __init__(self, tmp_path, settings, profile='worker'):
        self.profile_name = profile
        self.tmp_path, self.settings = tmp_path, settings
        self.tools, self.hooks, self.commands = {}, {}, {}
    def dispatch_tool(self, name, arguments):
        return json.dumps({'ok': True})
    def get_config(self, key, default=None):
        return self.settings.get(key, default)
    def plugin_db(self):
        return sqlite3.connect(self.tmp_path / 'plugin.db')
    def register_tool(self, **kwargs):
        self.tools[kwargs['name']] = kwargs
    def register_hook(self, name, callback):
        self.hooks[name] = callback
    def register_command(self, name, handler, **kwargs):
        self.commands[name] = handler


def test_defaults_keep_the_built_in_guidance_and_approval_text(tmp_path):
    plugin = load_plugin()
    ctx = Context(tmp_path, {'seed': {'worker': 'L0'}})
    plugin.register(ctx)
    assert ctx.hooks['pre_llm_call']()['context'] == plugin.GUIDANCE
    assert ctx.hooks['pre_tool_call']('write_file', {'path': 'draft'})['message'].startswith('Standing: worker is at L0.')


def test_guidance_can_be_replaced_or_turned_off(tmp_path):
    plugin = load_plugin()
    ctx = Context(tmp_path, {'guidance': 'Check your work before you finish a task.'})
    plugin.register(ctx)
    assert ctx.hooks['pre_llm_call']()['context'] == 'Check your work before you finish a task.'
    off = Context(tmp_path, {'inject_guidance': False})
    plugin.register(off)
    assert 'pre_llm_call' not in off.hooks
    assert off.hooks['pre_tool_call']('kanban_complete', {})['action'] == 'block'  # the completion proof still applies


def test_the_approval_text_can_be_replaced_with_actor_and_level(tmp_path):
    plugin = load_plugin()
    ctx = Context(tmp_path, {'seed': {'worker': 'L1'}, 'approval_message': 'Want me to go ahead? ({actor}, {level})'})
    plugin.register(ctx)
    assert ctx.hooks['pre_tool_call']('terminal', {'command': 'ls'}) == {'action': 'approve', 'message': 'Want me to go ahead? (worker, L1)'}


def test_action_gates_apply_only_to_the_listed_profiles(tmp_path):
    plugin = load_plugin()
    chat = Context(tmp_path, {'seed': {'default': 'L0', 'worker': 'L0'}, 'gated_profiles': ['worker']}, profile='default')
    plugin.register(chat)
    assert chat.hooks['pre_tool_call']('terminal', {'command': 'ls'}) is None
    worker = Context(tmp_path, {'seed': {'default': 'L0', 'worker': 'L0'}, 'gated_profiles': ['worker']})
    plugin.register(worker)
    assert worker.hooks['pre_tool_call']('terminal', {'command': 'ls'})['action'] == 'approve'


@pytest.mark.parametrize('settings', [{'approval_message': 'Go {who}?'}, {'guidance': 7}, {'gated_profiles': 'worker'},
                                      {'inject_guidance': 'no'}, {'guidance': 'x' * 2001}])
def test_invalid_text_settings_are_refused(settings):
    load_plugin()
    from standing_plugin_texts.standing.config import Settings
    with pytest.raises(ValueError):
        Settings.parse(settings)
