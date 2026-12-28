import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from fnmatch import fnmatchcase
from pathlib import Path
from unittest.mock import patch

from meetintune import i18n, system
from meetintune.answer import AgentError, cleaned, reply_from, shown
from meetintune.antigravity import Antigravity
from meetintune.claude import Claude
from meetintune.codex import Codex, outside, permissions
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
        self.assertEqual(sorted(path.name for path in folder.iterdir()), ['opencode.json', 'opencode.jsonc'])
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
        (source / 'themes').mkdir()
        (source / 'themes/one.json').write_text('one')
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
        self.assertEqual(((folder / 'AGENTS.md').read_text(), (folder / 'themes/one.json').read_text()), ('hi', 'one'))
        # The second file wins in OpenCode: it does not bring the default search over the one the person chose.
        self.assertEqual([settings['websearch'] for settings in files], [{'provider': 'tavily'}] * 2)
        # A file that cannot be read does not take the other one away.
        (source / 'opencode.json').write_text('{')
        self.assertEqual(self.prepared(source)[1][0]['providers'], {'acme': {}})

    def test_opencode_only_gets_the_tools_to_read_and_search(self):
        """Checked with OpenCode 2.5.1: without this it could create worktrees, and `agent.build` could open everything."""
        def verdict(settings, action, resource='x'):
            rules = settings['agents']['meetintune']['permissions']
            self.assertEqual(rules, settings['permissions'])
            return [rule['effect'] for rule in rules if fnmatchcase(action, rule['action']) and fnmatchcase(resource, rule['resource'])][-1]
        tools = ('read', 'glob', 'grep', 'websearch', 'edit', 'shell', 'opencode_worktree_create', 'one_of_a_new_version')
        everything = [{'action': '*', 'resource': '*', 'effect': 'allow'}, {'action': 'shell', 'resource': '*', 'effect': 'allow'},
                      {'action': 'read', 'resource': 'private/*', 'effect': 'deny'}]
        source = self.settings(self.root / 'config', json={'permissions': everything, 'default_agent': 'build',
                               'agent': {'build': {'permission': 'allow'}}, 'agents': {'meetintune': {'permissions': everything}}},
                               jsonc={'model': 'acme/one'})
        (source / 'Agents').mkdir()
        for sources, allowed in (('folder', tools[:3]), ('both', tools[:4]), ('web', tools[3:4])):
            folder, files = self.prepared(source, sources=sources)
            self.assertFalse((folder / 'Agents').exists())
            for settings in files:
                self.assertEqual((list(settings['agents']), 'agent' in settings, 'default_agent' in settings), (['meetintune'], False, False))
                self.assertEqual(tuple(tool for tool in tools if verdict(settings, tool) == 'allow'), allowed)
                self.assertEqual({verdict(settings, 'read', name) for name in ('.env', 'a/.env.local', 'private/a.md')}, {'deny'})
        # The tools of the MCP servers the person allowed have any name: there only the ones of OpenCode are denied.
        for settings in self.prepared(self.settings(self.root / 'other', json={}), extensions=True)[1]:
            self.assertEqual(verdict(settings, 'opencode_worktree_create'), 'deny')
            self.assertNotIn('*', [rule['action'] for rule in settings['permissions']])
        # What the person opens for their own use does not open the files with credentials here, nor an example they denied.
        for effect, example in (('allow', 'allow'), ('deny', 'deny')):
            source = self.settings(self.root / effect, json={'permissions': [{'action': 'read', 'resource': '*', 'effect': effect}]})
            for extensions in (False, True):
                settings = self.prepared(source, extensions=extensions)[1][0]
                self.assertEqual({verdict(settings, 'read', name) for name in ('.env', 'a/.env.local')}, {'deny'})
            self.assertEqual(verdict(self.prepared(source)[1][0], 'read', '.env.example'), example)
        # The "Secret files" permission of the session also counts for OpenCode, and not without a folder.
        for options, effect in (({}, 'allow'), ({'extensions': True}, 'allow'), ({'sources': 'web'}, 'deny')):
            settings = self.prepared(self.settings(self.root / 'other', json={}), secrets=True, **options)[1][0]
            self.assertEqual(verdict(settings, 'read', '.env'), effect)

    def test_goes_deeper_with_the_form_of_opencode_that_takes_a_model(self):
        self.assertEqual(OpenCode('opencode').interactive(self.context), ['opencode', '--prompt'])
        self.assertEqual(OpenCode('opencode', 'acme/one').interactive(self.context),
                         ['opencode', 'mini', '--model', 'acme/one', '--prompt'])

    # What each agent receives

    def test_a_query_leaves_no_conversation_and_no_keys_to_its_commands(self):
        with patch('meetintune.claude.run_agent', return_value=ended(json.dumps({'structured_output': ANSWER}))) as call:
            Claude('claude').ask(self.context, 'q')
        self.assertIn('--no-session-persistence', call.call_args.args[0])
        with patch('meetintune.codex.run_agent', return_value=ended()) as call, self.assertRaises(AgentError):
            Codex('codex').ask(self.context, 'q')
        command = call.call_args.args[0]
        self.assertEqual(command[command.index('shell_environment_policy.inherit="core"') - 1], '-c')

    def test_the_list_of_models_of_claude_leaves_no_conversation(self):
        with patch('meetintune.claude.run_agent', return_value=ended()) as call, self.assertRaises(ValueError):
            Claude('claude').models()
        self.assertIn('--no-session-persistence', call.call_args.args[0])

    @POSIX
    def test_codex_is_denied_a_home_folder_that_is_a_link_and_the_real_one(self):
        real, link = (self.root / 'disk').resolve(), self.root / 'home'
        (real / 'project').mkdir(parents=True)
        link.symlink_to(real)
        with patch.object(Path, 'home', return_value=link):
            places = outside()
            self.assertLessEqual({link, real}, set(places))
            profile = permissions(Context.from_values(link / 'project', agent='codex'), [link, real])
            for place in (link, real):
                self.assertIn(f'{json.dumps(str(place))}="deny"', profile)
            # The home folder itself as context, with "Broad folder": denying its link would close it.
            whole = permissions(Context.from_values(link, agent='codex', allow=['broad']), [link, real])
            for place in (link, real):
                self.assertNotIn(f'{json.dumps(str(place))}="deny"', whole)

    def test_without_a_desktop_no_browser_of_the_terminal_is_opened(self):
        with patch.object(system, 'NAME', 'linux'), patch('meetintune.system.webbrowser.open', return_value=True) as opened:
            with patch.dict('os.environ', clear=True):
                self.assertFalse(system.open_url('http://127.0.0.1:1/'))
            opened.assert_not_called()
            for name in ('DISPLAY', 'WAYLAND_DISPLAY', 'BROWSER', 'WSL_DISTRO_NAME'):
                with patch.dict('os.environ', {name: 'x'}, clear=True):
                    self.assertTrue(system.open_url('http://127.0.0.1:1/'))

    @unittest.skipIf(system.NAME == 'windows', 'the folder picker and the terminal of Linux')
    def test_a_program_of_the_current_folder_is_not_the_one_of_the_system(self):
        for place in ('bin', 'system'):
            (self.root / place).mkdir()
            (self.root / place / 'zenity').write_text('#!/bin/sh\n')
            (self.root / place / 'zenity').chmod(0o755)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)
        for path, found in (('bin::.', None), (f'bin:{self.root}/system', f'{self.root}/system/zenity')):
            with patch.dict('os.environ', {'PATH': path}):
                self.assertEqual(system.on_path('zenity'), found)

    # What each agent answers

    def test_a_source_with_thousands_of_brackets_does_not_stop_the_panel(self):
        context, began = Context.from_values(self.root), time.monotonic()
        self.assertTrue(shown({'answer': 'a', 'source': '[' * 60_000}, context))
        self.assertIsNone(shown({'answer': 'a', 'source': '[docs](https://example.com)'}, context))
        self.assertLess(time.monotonic() - began, 1)

    def test_a_half_character_of_an_agent_can_be_saved(self):
        broken = json.loads('{"show": true, "question": "q", "answer": "cut \\ud83d", "source": ["a.py:1", "b.py:2"], "excerpt": "ok \\ud83d\\ude00"}')
        answer = reply_from(broken, 'q', None).answer
        json.dumps(answer, ensure_ascii=False).encode('utf-8')
        self.assertEqual((answer['answer'], answer['excerpt'], answer['source']), ('cut \ufffd', 'ok \U0001f600', 'a.py:1, b.py:2'))
        self.assertEqual(reply_from({'show': False, 'question': 'x \udc00'}, 'q', None).question, 'x \ufffd')
        self.assertEqual(cleaned('bad \ud83d'), 'bad \ufffd')

    def test_hides_a_credential_before_cutting_the_text(self):
        key = 'AKIA' + 'IOSFODNN7EXAMPLE'
        long = 'x' * 1984 + ' ' + key
        answer = reply_from({**ANSWER, 'excerpt': long}, 'q', None).answer
        excerpt = shown(answer, self.context)['excerpt']
        self.assertNotIn('AKIA', excerpt)
        self.assertLessEqual(len(excerpt), 2000)
        self.assertEqual(shown(answer, Context.from_values(self.root, allow=['secrets']))['excerpt'], long[:2000])
        self.assertNotIn('AKIA', reply_from({'show': False, 'question': 'x' * 1490 + ' ' + key}, 'q', None).question)
        quota = json.dumps({'event': 'result', 'result': {'status': 'ERROR', 'error': 'quota ' + 'x' * 185 + ' ' + key}})
        self.assertNotIn('AKIA', self.failure('antigravity', Antigravity('agy'), ended(quota)))

    def test_the_card_says_why_an_agent_failed_and_not_the_error_of_python(self):
        lost = 'No conversation found with session ID: x'
        self.assertIn(lost, self.failure('claude', Claude('claude'), ended('', lost + '\n', 1)))
        self.assertIn('Please log in', self.failure('claude', Claude('claude'), ended('Please log in\n', '', 1)))
        event = json.dumps({'type': 'error', 'error': {'name': 'X', 'data': {'message': 'Rate limit exceeded'}}})
        node = "/x/cli.js:10\n    throw new TypeError('no');\n    ^\n\nTypeError: no route\n    at main\n\nNode.js v22.11.0\n"
        for name, agent in (('copilot', Copilot('copilot')), ('opencode', OpenCode('opencode'))):
            self.assertIn('Rate limit exceeded', self.failure(name, agent, ended(event, 'a notice')))
            self.assertIn('TypeError: no route', self.failure(name, agent, ended('', node, 1)))
        self.assertNotIn('a notice', self.failure('codex', Codex('codex'), ended('', 'a notice')))
        self.assertIn('stream disconnected', self.failure('codex', Codex('codex'), ended('', 'ERROR: stream disconnected\nbye')))
        for said in (self.failure('claude', Claude('claude'), ended(json.dumps({'subtype': 'success'}))),
                     self.failure('claude', Claude('claude'), ended('garbage')),
                     self.failure('codex', Codex('codex'), ended()),
                     self.failure('copilot', Copilot('copilot'), ended()),
                     self.failure('antigravity', Antigravity('agy'), ended(from_antigravity({'status': 'SUCCESS'})))):
            self.assertNotRegex(said, r'\w+Error\b|Errno|Expecting|structured_output')

    def test_uses_the_answer_claude_left_in_its_text(self):
        reply = self.ask('claude', Claude('claude'), ended(json.dumps({'subtype': 'success', 'result': json.dumps(ANSWER)})))
        self.assertEqual(reply.answer['answer'], 'a')

    def test_reads_the_answer_of_codex_in_utf_8_whatever_the_system_uses(self):
        def run(command, **_options):
            Path(command[command.index('-o') + 1]).write_bytes(json.dumps({**ANSWER, 'answer': 'Sí'}, ensure_ascii=False).encode('utf-8'))
            return ended()

        read = Path.read_text
        with patch('meetintune.codex.run_agent', side_effect=run), \
                patch.object(Path, 'read_text', lambda path, encoding=None, errors=None: read(path, encoding or 'latin-1', errors)):
            self.assertEqual(Codex('codex').ask(self.context, 'q').answer['answer'], 'Sí')

    def test_the_search_for_antigravity_finds_words_with_accents(self):
        folder = self.root / 'project'
        folder.mkdir()
        (folder / 'pagos.md').write_text('# Pagos\nEl número máximo de créditos por página es 40.\n', encoding='utf-8')
        (folder / 'configuración.md').write_text('nada', encoding='utf-8')
        for number in range(3):
            (folder / f'otro{number}.md').write_text('nada')
        found = related(folder, '¿Cuál es el número de créditos por página?').splitlines()
        self.assertEqual(found[:2], ['pagos.md', '  2: El número máximo de créditos por página es 40.'])
        self.assertIn('configuraci', related(folder, '¿Dónde está la configuracion?').splitlines()[0])

    def test_a_terminal_that_does_not_open_leaves_no_question_behind(self):
        def fails(_script):
            raise OSError('no terminal')

        with patch.object(tempfile, 'tempdir', str(self.root)), self.assertRaisesRegex(RuntimeError, 'terminal could not be opened'):
            launch(['claude'], self.root, 'private', fails, 'linux')
        self.assertEqual(list(self.root.glob('meetintune-follow-*')), [])

    # The programs

    def test_an_answer_does_not_wait_for_a_program_left_behind(self):
        # On Windows too: the child keeps the output of the agent open.
        child = 'import time; time.sleep(6)'
        agent = f'import subprocess, sys; subprocess.Popen([sys.executable, "-c", {child!r}]); print("¿Sí?", flush=True)'
        began = time.monotonic()
        with patch.dict('os.environ', {'PYTHONIOENCODING': 'utf-8'}):
            run = system.run_agent([sys.executable, '-c', agent], stdin=subprocess.DEVNULL, timeout=30)
        self.assertEqual((run.stdout, run.returncode), ('¿Sí?\n', 0))
        self.assertLess(time.monotonic() - began, 5)

    @POSIX
    def test_what_an_agent_leaves_running_ends_with_it(self):
        pid = self.root / 'pid'
        system.run_agent([self.script(f'sleep 30 >/dev/null 2>&1 &\necho $! > "{pid}"')], timeout=5)
        self.wait_for(lambda: not alive(int(pid.read_text())))

    def test_a_stopped_query_starts_no_other_agent(self):
        query = system.Query()
        query.stop()
        with query, patch('subprocess.Popen') as popen, self.assertRaises(system.Stopped):
            system.run_agent(['agent'])
        popen.assert_not_called()
        with patch('subprocess.Popen', side_effect=OSError), self.assertRaises(OSError):
            system.run_agent(['agent'])  # Outside of it nothing changes.

    def meeting(self, agent, *questions):
        session = Session.new('One', self.context)
        meeting = Meeting({'claude': agent}, [session])
        self.addCleanup(meeting.close)
        self.addCleanup(system.stop_agents)
        meeting.command('start', 'microphone')
        for question in questions:
            meeting.inbox.append({'type': 'question', 'text': question})
        return meeting

    def running(self, folder):
        return {path.name: int(path.read_text()) for path in folder.iterdir() if path.read_text().strip()}

    @POSIX
    def test_deleting_a_question_stops_its_agent_and_only_its_agent(self):
        pids = self.root / 'pids'
        pids.mkdir()
        slow = self.script(f'sleep 30 &\necho $! > "{pids}/$1"\nwait')

        class Slow:
            name = 'Slow'

            def ask(self, context, question):
                system.run_agent([slow, question.split()[-1].strip('?')], timeout=30)

        meeting = self.meeting(Slow(), '¿Cómo funciona la cola uno?', '¿Cómo funciona la cola dos?')
        self.wait_for(lambda: len(self.running(pids)) == 2)
        one = next(key for key, question in meeting.questions.items() if 'uno' in question.text)
        meeting.delete_question(one)
        meeting.inbox.append({'type': 'question', 'text': '¿Cómo funciona la cola tres?'})
        self.wait_for(lambda: 'tres' in self.running(pids))  # Its turn is free.
        started = self.running(pids)
        self.wait_for(lambda: not alive(started['uno']))
        self.assertTrue(alive(started['dos']) and alive(started['tres']))
        self.assertEqual(sorted(question.status for question in meeting.questions.values()), ['processing', 'processing'])
        # Deleting the session stops the others.
        meeting.command('stop')
        meeting.delete_session(meeting.session.id)
        self.wait_for(lambda: not meeting.reviewing)
        self.wait_for(lambda: not alive(started['dos']) and not alive(started['tres']))
        self.assertEqual((meeting.queries, system.RUNNING), ({}, set()))

    @POSIX
    def test_deleting_a_question_that_is_ending_breaks_nothing(self):
        quick = self.script('sleep .0$1')
        asked = []

        class Quick:
            name = 'Quick'

            def ask(self, context, question):
                asked.append(question)
                system.run_agent([quick, str(len(asked) % 4)], timeout=5)
                return dict(question=question, answer='a', source='s', excerpt='')

        meeting = self.meeting(Quick())
        for number in range(12):
            meeting.inbox.append({'type': 'question', 'text': f'¿Cómo funciona la cola {number}?'})
            self.wait_for(lambda: len(asked) == number + 1)
            time.sleep(.005 * (number % 6))
            for key in list(meeting.questions):
                meeting.delete_question(key)
        self.wait_for(lambda: not meeting.reviewing)
        self.assertTrue(meeting.worker.is_alive())
        self.assertEqual((meeting.queries, len(meeting.questions), system.RUNNING), ({}, 0, set()))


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
