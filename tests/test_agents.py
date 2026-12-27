import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from meetintune import i18n, system
from meetintune.answer import AgentError, cleaned, reply_from, shown
from meetintune.antigravity import Antigravity
from meetintune.claude import Claude
from meetintune.codex import Codex
from meetintune.context import Context
from meetintune.copilot import Copilot
from meetintune.followup import launch
from meetintune.meeting import Meeting
from meetintune.opencode import OpenCode, config_folder, prepare
from meetintune.search import related
from meetintune.sessions import Session


ANSWER = {'show': True, 'question': 'q', 'answer': 'a', 'source': 's', 'excerpt': ''}
POSIX = unittest.skipIf(system.NAME == 'windows', 'The fake agents are shell scripts')


def ended(output='', errors='', code=0):
    return subprocess.CompletedProcess([], code, output, errors)


class AgentsTest(unittest.TestCase):
    def setUp(self):
        i18n.use('en')
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        if system.NAME == 'windows':
            # The Windows temporary folder is in ~/AppData, which asks for "Broad folder": the test uses another home.
            home = self.root.parent / f'{self.root.name}-home'
            home.mkdir()
            self.addCleanup(home.rmdir)
            fake = patch.object(Path, 'home', return_value=home)
            fake.start()
            self.addCleanup(fake.stop)
        self.context = Context.from_values(self.root)

    def wait_for(self, condition, seconds=5):
        end = time.monotonic() + seconds
        while not condition():
            if time.monotonic() >= end:
                self.fail('It did not reach the expected state.')
            time.sleep(.02)

    def ask(self, name, agent, run):
        with patch(f'meetintune.{name}.run_agent', return_value=run):
            return agent.ask(self.context, 'q')

    def failure(self, name, agent, run):
        with self.assertRaises(AgentError) as failed:
            self.ask(name, agent, run)
        return str(failed.exception)

    def script(self, text):
        path = self.root / 'agent.sh'
        path.write_text(f'#!/bin/sh\n{text}\n')
        path.chmod(0o700)
        return str(path)

    # OpenCode

    def settings(self, folder, **files):
        folder.mkdir(exist_ok=True)
        for name, value in files.items():
            (folder / f'opencode.{name}').write_text(json.dumps(value), encoding='utf-8')
        return folder

    def prepared(self, source, **options):
        home = Path(tempfile.mkdtemp(dir=self.root))
        prepare(home, source, **options)
        return home / 'opencode', [json.loads(path.read_text()) for path in sorted((home / 'opencode').glob('opencode.json*'))]

    def test_opencode_gets_no_program_of_the_person_without_the_permission(self):
        programs = {'plugins': ['one'], 'plugin': ['two'], 'mcp': {'servers': {}}, 'lsp': {'x': {'command': ['x']}},
                    'formatter': {'x': {'command': ['x']}}}
        source = self.settings(self.root / 'config', json={'model': 'acme/one', **programs}, jsonc={'plugins': ['three']})
        for name in ('Plugins', 'agents'):
            (source / name).mkdir()
        (source / 'cli.json').write_text('{"plugins": ["four"]}')
        folder, files = self.prepared(source)
        for settings in files:
            self.assertFalse(set(programs).intersection(settings))
            # Its own policies stop the ones that come from other places, as the settings of an organization.
            for action in ('plugin.use', 'mcp.use'):
                self.assertIn({'action': action, 'resource': '*', 'effect': 'deny'}, settings['policies'])
            self.assertIs(settings['automations'], False)
        self.assertEqual(files[0]['model'], 'acme/one')
        self.assertEqual(sorted(path.name for path in folder.iterdir()), ['agents', 'opencode.json', 'opencode.jsonc'])
        folder, files = self.prepared(source, extensions=True)
        self.assertEqual({key: files[0][key] for key in programs}, programs)
        self.assertNotIn('plugin.use', json.dumps(files))
        self.assertTrue((folder / 'Plugins').is_dir())

    def test_opencode_keeps_the_model_and_the_providers_wherever_they_are(self):
        self.assertEqual(config_folder({'XDG_CONFIG_HOME': '/x'}), Path('/x/opencode'))
        self.assertEqual(config_folder({'XDG_CONFIG_HOME': '/x', 'OPENCODE_CONFIG_DIR': '/y'}), Path('/y'))
        self.assertEqual(config_folder({}), Path.home() / '.config/opencode')
        source = self.settings(self.root / 'opencode', json={'model': 'acme/one', 'websearch': {'provider': 'tavily'}, 'permissions': None},
                               jsonc={'providers': {'acme': {}}})
        (source / 'AGENTS.md').write_text('hi')
        (source / 'agents').mkdir()
        (source / 'agents/one.md').write_text('one')
        home = self.root / 'home'
        home.mkdir()
        with patch.dict('os.environ', {'XDG_CONFIG_HOME': str(self.root)}):
            os.environ.pop('OPENCODE_CONFIG_DIR', None)
            prepare(home)
        self.assertEqual(json.loads((home / 'opencode/opencode.json').read_text())['model'], 'acme/one')
        # Windows only lets some accounts create links.
        with patch.object(Path, 'symlink_to', side_effect=OSError):
            folder, files = self.prepared(source, sources='both')
        self.assertEqual((files[0]['model'], files[1]['providers']), ('acme/one', {'acme': {}}))
        self.assertEqual(((folder / 'AGENTS.md').read_text(), (folder / 'agents/one.md').read_text()), ('hi', 'one'))
        # The second file wins in OpenCode: it does not bring the default search over the one the person chose.
        self.assertEqual([settings['websearch'] for settings in files], [{'provider': 'tavily'}] * 2)
        # A file that cannot be read does not take the other one away.
        (source / 'opencode.json').write_text('{')
        self.assertEqual(self.prepared(source)[1][0]['providers'], {'acme': {}})

    def test_goes_deeper_with_the_form_of_opencode_that_takes_a_model(self):
        self.assertEqual(OpenCode('opencode').interactive(self.context), ['opencode', '--prompt'])
        self.assertEqual(OpenCode('opencode', 'acme/one').interactive(self.context),
                         ['opencode', 'mini', '--model', 'acme/one', '--prompt'])


def alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def from_antigravity(result):
    return json.dumps({'event': 'result', 'result': result})


if __name__ == '__main__':
    unittest.main()
