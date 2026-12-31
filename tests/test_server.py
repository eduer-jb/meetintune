"""The saved sessions, the thread that asks the questions, the start of the panel and what it does when something fails."""
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from meetintune import __version__, cli, i18n, system
from meetintune.answer import NeedsPermission, Reply
from meetintune.context import Context, leads_outside
from meetintune.export import markdown
from meetintune.meeting import Meeting
from meetintune.parakeet import FILES, Parakeet
from meetintune.server import Entry, PanelServer, serve
from meetintune.sessions import ProfileLock, Question, Session, SessionStore
from meetintune.transcription import Capture
from meetintune.whisper import Whisper, clear_leftovers


ROOT = Path(__file__).resolve().parent.parent
ANSWER = {'question': 'q', 'answer': 'Only the actions of the pilot.', 'source': 'docs/a.md:8', 'excerpt': ''}


class Agent:
    name = 'Claude Code'
    web = True

    def __init__(self, reply=None):
        self.asked, self.reply = [], reply or (lambda _question: ANSWER)

    def ask(self, _context, question):
        self.asked.append(question)
        return Reply(self.reply(question))

    def interactive(self, _context):
        return ['agent']


class ServerTest(unittest.TestCase):
    def setUp(self):
        i18n.use('en')
        self.addCleanup(i18n.use, 'en')
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        # What the panel says in the terminal is not part of the output of the tests.
        self.terminal = io.StringIO()
        quiet = patch('sys.stderr', self.terminal)
        quiet.start()
        self.addCleanup(quiet.stop)
        self.folder = self.root / 'project'
        self.folder.mkdir()

    def context(self, folder=None, **values):
        return Context.from_values(folder or self.folder, allow=['broad'], **values)  # Windows: the temporary folder is in AppData.

    def meeting(self, agent, session=None, **options):
        meeting = Meeting({'claude': agent}, [session or Session.new('Daily', self.context())], **options)
        self.addCleanup(meeting.close)
        return meeting

    def wait_for(self, condition, seconds=5):
        end = time.monotonic() + seconds
        while not condition():
            self.assertLess(time.monotonic(), end, 'The expected state was not reached.')
            time.sleep(.02)

    def hear(self, meeting, *questions):
        with meeting.lock:
            for question in questions:
                meeting.enqueue_locked(question)

    def statuses(self, meeting):
        return [item['status'] for item in reversed(meeting.snapshot()['questions'])]

    def api(self, meeting, path, values, transcriber=None):
        server = serve(meeting, 0, transcriber or Whisper())
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            host = f'http://127.0.0.1:{server.server_port}'
            request = Request(host + path, values and json.dumps(values).encode(), {'Content-Type': 'application/json', 'Origin': host})
            with urlopen(request) as response:
                return response.status, response.read().decode()
        except HTTPError as error:
            with error:
                return error.code, json.load(error)['error']
        finally:
            server.shutdown()
            server.server_close()

    # Text that cannot be written

    def test_half_a_character_neither_stops_the_panel_nor_loses_what_follows(self):
        store = SessionStore(self.root / 'sessions.json', self.root / 'project.json')
        # The answer arrives as an agent may leave it, to check what is saved whatever the agents clean.
        with patch('meetintune.meeting.shown', side_effect=lambda answer, _context: answer):
            meeting = self.meeting(Agent(lambda _question: {**ANSWER, 'excerpt': '/[\ud83c-\ud83e]/ ñ'}), save=store.save)
            self.hear(meeting, 'What does the emoji \ud83d filter accept?', 'Which job sends the mail?')
            self.wait_for(lambda: self.statuses(meeting) == ['answered'] * 2)
        self.assertEqual(meeting.rename_session(meeting.session.id, 'x\ud83d')['name'], 'x\ufffd')
        context = meeting.save_context(str(self.folder), 'claude', vocabulary='Acme \udc00', allow=['broad'])['context']
        self.assertEqual(context['vocabulary'], 'Acme \ufffd')
        (self.root / 'sessions.json').read_bytes().decode('utf-8')
        saved = SessionStore(self.root / 'sessions.json').read()[0][0]
        self.assertEqual([(item.text, item.status) for item in saved.questions.values()],
                         [('What does the emoji \ufffd filter accept?', 'answered'), ('Which job sends the mail?', 'answered')])
        self.assertIn('## 1.', self.api(meeting, f'/api/export?session={meeting.session.id}', None)[1])

    # The thread that asks

    def test_an_unexpected_failure_leaves_its_question_in_error_and_the_rest_go_on(self):
        def reply(question):
            if 'first' in question:
                raise KeyError('unexpected')
            return ANSWER

        meeting = self.meeting(Agent(reply))
        self.hear(meeting, 'What does the first job do?', 'What does the second job do?')
        self.wait_for(lambda: self.statuses(meeting) == ['error', 'answered'])
        self.assertIn('KeyError', self.terminal.getvalue())

        # Neither a thread that cannot start nor a phrase that cannot be read ends the one that asks.
        start = threading.Thread.start
        with patch.object(threading.Thread, 'start', side_effect=RuntimeError("can't start new thread")):
            self.hear(meeting, 'What does the third job do?')
            self.wait_for(lambda: self.statuses(meeting)[-1] == 'error')
        self.assertIs(threading.Thread.start, start)
        generation = meeting.command('start', 'microphone')['generation']
        with patch.object(meeting, 'read_questions_locked', side_effect=MemoryError):
            self.wait_for(lambda: 'MemoryError' in self.terminal.getvalue())
        enqueue = meeting.enqueue_locked
        with patch.object(meeting, 'enqueue_locked', side_effect=lambda text: enqueue(text) if 'fifth' in text else 1 / 0):
            with meeting.lock:
                meeting.inbox.extend({'type': 'question', 'text': f'What does the {name} job do?'} for name in ('fourth', 'fifth'))
            self.wait_for(lambda: self.statuses(meeting) == ['error', 'answered', 'error', 'answered'])
        self.assertTrue(meeting.worker.is_alive())
        self.assertEqual(meeting.snapshot()['generation'], generation)

    def test_says_that_the_sessions_are_not_saved_until_they_are(self):
        store = SessionStore(self.root / 'sessions.json', self.root / 'project.json')
        full = [True]

        def save(*values):
            if full:
                raise OSError(28, 'No space left on device')
            store.save(*values)

        with patch('meetintune.meeting.SAVE_AGAIN', .2):
            meeting = self.meeting(Agent(), save=save)
            meeting.command('start', 'microphone')
            self.hear(meeting, 'What does the job do?')
            self.wait_for(lambda: self.statuses(meeting) == ['answered'])
            message = meeting.command('stop')['message']
            self.assertIn('could not be saved', message)
            self.assertIn('Listening stopped.', message)
            full.clear()
            self.wait_for(lambda: meeting.snapshot()['message'] == 'Listening stopped.')
        self.assertEqual(len(store.read()[0][0].questions), 1)
        self.assertEqual(self.terminal.getvalue().count('No space left'), 1)

    def test_a_failure_of_the_disk_is_not_explained_as_one_of_the_folder_picker(self):
        class Engines(Whisper):
            def select(self, _key):
                raise OSError(28, 'No space left on device')

        meeting = self.meeting(Agent())
        self.assertIn('free space', self.api(meeting, '/api/transcription', {'engine': 'x'}, Engines())[1])
        with patch('meetintune.server.choose_folder', side_effect=OSError):
            self.assertIn('type the folder path', self.api(meeting, '/api/folder', {'x': 1})[1])

    # The context, the agent and the session of each question

    def test_opens_the_context_again_once_its_folder_is_back(self):
        away = self.root / 'away'
        session = Session.from_stored(json.loads(json.dumps(Session.new('Disk', self.context()).stored())))
        self.folder.rename(away)
        session = Session.from_stored(session.stored())
        meeting = self.meeting(Agent(), session)
        self.assertIn(str(self.folder), meeting.snapshot()['message'])
        with self.assertRaisesRegex(ValueError, 'could not be opened'):
            meeting.command('start')
        self.hear(meeting, 'What does the job do?')
        self.assertEqual(self.statuses(meeting), ['detected'])
        away.rename(self.folder)
        meeting.ask(1)
        self.wait_for(lambda: self.statuses(meeting) == ['answered'])
        self.assertEqual((meeting.snapshot()['context']['workspace'], meeting.snapshot()['message']), (str(self.folder), ''))

    def test_checking_again_finds_an_agent_that_changed_folder(self):
        class Installed(Agent):
            def __init__(self, executable):
                super().__init__()
                self.executable = str(executable)

        old, new = self.root / 'old', self.root / 'new'
        old.write_text('')
        first = Installed(old)
        found = {'claude': Installed(new)}
        meeting = self.meeting(first, detect=lambda: dict(found))
        meeting.detect_agents()
        self.assertIs(meeting.agents['claude'], first)
        old.rename(new)
        meeting.detect_agents()
        self.assertIs(meeting.agents['claude'], found['claude'])
        new.unlink()
        found.clear()
        self.assertEqual(meeting.detect_agents()['agents'], {})

    def test_the_permission_notice_stays_in_the_session_that_asked(self):
        go = threading.Event()

        def reply(_question):
            go.wait(5)
            raise NeedsPermission('Turn on a permission.')

        meeting = self.meeting(Agent(reply))
        first = meeting.session
        self.hear(meeting, 'What does the job do?')
        self.wait_for(lambda: meeting.reviewing)
        meeting.create_session('Another')
        go.set()
        self.wait_for(lambda: not meeting.reviewing)
        self.assertEqual(meeting.snapshot()['message'], '')
        self.assertTrue(first.questions[1].needs_permission)

    def test_go_deeper_names_who_gave_the_answer_and_in_which_folder(self):
        other = self.root / 'other'
        other.mkdir()
        meeting = self.meeting(Agent())
        origin = self.context(agent='codex').public()
        meeting.questions[1] = Question(1, 'What?', 1.0, 'answered', ANSWER, 'codex', origin=origin)
        said = []
        with patch('meetintune.server.launch', side_effect=lambda _command, _folder, message: said.append(message)):
            self.assertEqual(self.api(meeting, '/api/questions', {'action': 'open', 'id': 1})[0], 200)
            meeting.save_context(str(other), 'claude', allow=['broad'])
            self.api(meeting, '/api/questions', {'action': 'open', 'id': 1})
        self.assertIn('Answer given by Codex:', said[0])
        self.assertIn(f'Answer given by Codex in {self.folder}:', said[1])

    def test_only_one_tab_starts_listening(self):
        meeting = self.meeting(Agent())
        meeting.command('start', 'microphone')
        with self.assertRaisesRegex(ValueError, 'already on'):
            meeting.command('start', 'microphone')
        meeting.command('pause')
        with self.assertRaisesRegex(ValueError, 'already on'):
            meeting.command('start', 'microphone')
        meeting.command('stop')
        self.assertEqual(meeting.command('start', 'microphone')['generation'], 2)

    def test_the_panel_answers_while_meeting_transcriber_opens(self):
        opening, opened, orders = threading.Event(), threading.Event(), []

        def watch(action=None):
            orders.append(action)
            if action == 'start':
                opening.set()
                opened.wait(5)
            return {'watching': action == 'start', 'permissionsHealthy': True}

        with patch.object(Capture, 'watch', side_effect=watch):
            meeting = self.meeting(Agent(), auto_capture=True)
            starting = threading.Thread(target=meeting.command, args=('start',))
            starting.start()
            self.assertTrue(opening.wait(5))
            began = time.monotonic()
            self.assertEqual(meeting.snapshot()['state'], 'running')
            self.assertEqual(meeting.command('stop')['state'], 'idle')
            self.assertLess(time.monotonic() - began, 2)
            opened.set()
            starting.join(5)
            # Stopped before it finished opening: what it started is stopped too.
            self.assertEqual((orders, meeting.snapshot()['state']), ([None, 'start', 'stop'], 'idle'))
        with patch.object(Capture, 'watch', return_value={'watching': True, 'permissionsHealthy': False}):
            self.assertEqual(meeting.command('start')['state'], 'idle')
            self.assertIn('audio permissions', meeting.snapshot()['message'])

    def test_a_closed_terminal_keeps_the_reason_on_the_card_and_the_panel_running(self):
        def reply(_question):
            raise RuntimeError('Usage limit reached.')

        def save(*_values):
            raise OSError('full')
        meeting = self.meeting(Agent(reply), save=save)
        with patch('sys.stderr') as closed:
            closed.write.side_effect = OSError('closed')
            self.hear(meeting, 'Which job syncs the users?')
            self.wait_for(lambda: self.statuses(meeting) == ['error'])
            self.hear(meeting, 'Who approves the refunds?')
            self.wait_for(lambda: self.statuses(meeting) == ['error', 'error'])
        shown = meeting.snapshot()
        self.assertEqual({question['note'] for question in shown['questions']}, {'Usage limit reached.'})
        self.assertIn('could not be saved', shown['message'])

    # The files of the data folder

    def test_a_disk_without_room_does_not_keep_the_panel_closed(self):
        with patch('meetintune.whisper.tempfile.gettempdir', side_effect=FileNotFoundError('No usable temporary directory')):
            clear_leftovers()
        lock = ProfileLock(self.root / 'sessions.json')
        self.addCleanup(lock.release)
        lock.handle = Mock()
        lock.handle.write.side_effect = OSError('No space left on device')
        lock.tell(8767)

    def test_opens_what_can_be_read_of_a_damaged_file_and_keeps_a_copy(self):
        question = {'id': 1, 'text': 'One?', 'status': 'no_answer', 'capturedAt': 1.0}
        good = {'id': 'a', 'name': 'Good', 'context': {'workspace': str(self.root / 'missing')}, 'questions': [question]}
        whole = lambda *sessions, active='a': json.dumps({'active': active, 'sessions': sessions})
        odd = {**question, 'capturedAt': float('inf'), 'checked': 1e300, 'agent': ['x']}
        cases = {
            # name: (content, names and questions, whether something was lost)
            'as saved': (whole(good), [('Good', 1)], False),
            'active': (whole(good, active=[]), [('Good', 1)], False),
            'odd values': (whole({**good, 'questions': [odd]}), [('Good', 1)], False),
            'mark at the start': (b'\xef\xbb\xbf' + whole(good).encode(), [('Good', 1)], False),
            'endless id': (whole({**good, 'questions': [question, {**question, 'id': float('inf')}]}), [('Good', 1)], True),
            'without a name': (whole(good, {'id': 'b', 'name': '', 'questions': [question]}),
                               [('Good', 1), ('Recovered session', 1)], True),
            'nothing in one': (whole(good, 7, {'name': 3}), [('Good', 1)], True),
            'same id': (whole(good, {**good, 'name': 'Copy'}), [('Good', 1), ('Copy', 1)], False),
            'questions': (whole(good, {'id': 'b', 'name': 'B', 'questions': None}), [('Good', 1), ('B', 0)], True),
            'half an answer': (whole({**good, 'questions': [{**question, 'status': 'answered', 'suggestion': {'answer': 'Yes.'}}]}), [('Good', 1)], True),
            'a byte': (whole(good).encode().replace(b'One', b'O\xffe'), [('Good', 1)], True),
        }
        for name, (content, expected, lost) in cases.items():
            with self.subTest(name):
                folder = self.root / name.replace(' ', '-')
                folder.mkdir()
                file = folder / 'sessions.json'
                file.write_bytes(content if isinstance(content, bytes) else content.encode())
                original = file.read_bytes()
                for _ in range(2):  # Opening again without saving anything does not leave another copy.
                    store = SessionStore(file, folder / 'project.json')
                    sessions, active = store.read()
                    self.assertEqual([(item.name, len(item.questions)) for item in sessions], expected)
                self.assertEqual([copy.read_bytes() for copy in folder.glob('*.unreadable-*')], [original] * lost)
                self.assertEqual(bool(store.notice), lost)
                self.assertIn('One?' if name != 'a byte' else 'O\ufffde?', markdown(sessions[0]))
                meeting = Meeting({}, sessions, active, store.save)
                self.addCleanup(meeting.close)
                meeting.rename_session(meeting.session.id, 'Renamed')
                self.assertEqual(len(SessionStore(file).read()[0]), len(expected))
        nested = self.root / 'nested.json'
        nested.write_text('{"sessions": ' + '[' * 200000 + ']' * 200000 + '}')
        with self.assertRaisesRegex(ValueError, 'A copy was left'):
            SessionStore(nested).read()

    def test_a_partly_read_file_without_a_copy_is_not_saved_over(self):
        file = self.root / 'sessions.json'
        file.write_text(json.dumps({'sessions': [{'id': 'a', 'name': 'Good'}, 7]}))
        original = file.read_bytes()
        store = SessionStore(file)
        with patch.object(Path, 'write_bytes', side_effect=PermissionError):
            sessions, _active = store.read()
        self.assertIn('could not be set aside', store.notice)
        meeting = Meeting({}, sessions, None, store.save)
        self.addCleanup(meeting.close)
        message = meeting.rename_session('a', 'Other')['message']
        self.assertIn('stays as it was', message)
        self.assertNotIn('keeps trying', message)
        self.assertEqual(file.read_bytes(), original)

    def test_replaces_a_damaged_access_key(self):
        file = self.root / 'access-key'
        for damaged in (b'\xff\xfe\x00garbage', b'\x00' * 43, 'ñ'.encode() * 40):
            file.write_bytes(damaged)
            key = system.access_key(self.root)
            self.assertRegex(key, r'\A[\w-]{43}\Z')
            self.assertEqual(system.access_key(self.root), key)

    @unittest.skipIf(system.NAME == 'windows', 'Windows protects the folder with the permissions of the profile.')
    def test_the_data_folder_is_closed_to_other_accounts(self):
        folder = self.root / 'home' / system.SUPPORT.name
        with patch.object(system, 'SUPPORT', folder):
            for write in (system.access_key, lambda: SessionStore(folder / 'sessions.json').save([], None),
                          lambda: self.assertTrue(ProfileLock(folder / 'sessions.lock').take())):
                folder.mkdir(parents=True)
                folder.chmod(0o755)
                write()
                self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
                for file in folder.iterdir():
                    self.assertEqual(file.stat().st_mode & 0o077, 0, file.name)
                    file.unlink()
                folder.rmdir()

    # The start of the panel

    def test_opening_the_panel_in_a_folder_runs_nothing_of_that_folder(self):
        trap = 'open("ran", "w").close()\n'
        (self.root / 'argparse.py').write_text(trap)
        (self.root / 'meetintune').mkdir()
        for name in ('__init__.py', '__main__.py', 'cli.py'):
            (self.root / 'meetintune' / name).write_text(trap)
        environment = {name: value for name, value in os.environ.items() if name.upper() not in ('PYTHONUTF8', 'PYTHONPATH')}
        # The second one is how Windows starts it again; there, the first one goes through it too.
        for command in ([sys.executable, str(ROOT / 'assistant.py'), '--version'], cli.relaunched(['--version'])):
            result = subprocess.run(command, cwd=self.root, env=environment, capture_output=True, encoding='utf-8', timeout=30)
            self.assertEqual((result.returncode, result.stdout.strip()), (0, f'Meet in Tune {__version__}'), result.stderr)
            self.assertFalse((self.root / 'ran').exists())

    # One panel for the saved sessions

    def test_a_second_panel_with_the_same_sessions_does_not_open(self):
        places = {'HOME': 'home', 'USERPROFILE': 'home', 'LOCALAPPDATA': 'local', 'XDG_DATA_HOME': 'data'}
        environment = {**os.environ, **{name: str(self.root / folder) for name, folder in places.items()}, 'LANG': 'en_US.UTF-8',
                       'LC_ALL': 'en_US.UTF-8'}
        data = system.support_folder(home=self.root / 'home', environ=environment)
        store = SessionStore(data / 'sessions.json')
        store.save([Session.new('Daily')], None)
        saved = store.path.read_bytes()

        def panel(*options):
            # In UTF-8 mode, Windows does not start a second process that would outlive the first.
            process = subprocess.Popen([sys.executable, '-B', '-X', 'utf8', '-m', 'meetintune', '--port', '0', *options], cwd=ROOT,
                                       env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding='utf-8')
            self.addCleanup(process.stdout.close)
            self.addCleanup(process.wait)
            self.addCleanup(process.kill)
            return process

        first = panel('--profile')
        port = first.stdout.readline().partition('127.0.0.1:')[2].partition('/')[0]
        self.assertTrue(port.isdigit())
        for option in ('--profile', '--setup'):
            second = panel(option)
            said = second.communicate(timeout=20)[0]
            self.assertEqual(second.returncode, 1)
            self.assertIn(f'already open with your saved sessions at http://127.0.0.1:{port}/\n', said)
            self.assertNotIn('entry=', said)
        self.assertEqual(store.path.read_bytes(), saved)
        # Without the saved sessions there is nothing to protect.
        self.assertIn('entry=', panel().stdout.readline())
        # It ended without closing anything, as after a power cut: the next one opens.
        first.kill()
        first.wait()
        self.assertIn('entry=', panel('--profile').stdout.readline())

    def test_with_open_the_browser_goes_to_the_panel_already_open_without_any_key(self):
        path = self.root / 'sessions.lock'
        first = ProfileLock(path)
        self.assertTrue(first.take())
        self.addCleanup(first.release)
        with patch.object(cli, 'ProfileLock', lambda: ProfileLock(path)), patch.object(cli, 'open_url') as opened, \
                patch('sys.stdout', io.StringIO()) as said:
            for port, browser, code, pages in ((None, True, 1, []), (8767, False, 1, []), (8767, True, 0, ['http://127.0.0.1:8767/'])):
                first.tell(port)
                with self.assertRaises(SystemExit) as ended:
                    cli.hold_sessions(browser)
                self.assertEqual((ended.exception.code, [call.args[0] for call in opened.call_args_list]), (code, pages))
            self.assertNotIn('entry', said.getvalue())
            first.release()
            lock = cli.hold_sessions(True)
            self.addCleanup(lock.release)
            self.assertIsNotNone(lock.handle)
        # Where nothing can be locked the panel opens as before, and says so.
        with patch.object(cli, 'ProfileLock', lambda: ProfileLock(path)), \
                patch('meetintune.sessions.lock', side_effect=OSError('No locks available')):
            self.assertIsNone(cli.hold_sessions(False).handle)
        self.assertIn('No locks available', self.terminal.getvalue())

    def test_a_closed_terminal_does_not_spend_the_link_for_nothing(self):
        for failure in (BrokenPipeError, ValueError('I/O operation on closed file.')):
            def announce():
                raise failure
            entry = Entry('key', announce)
            self.assertEqual(entry.redeem(entry.code), {'key': 'key'})

    def test_on_windows_two_panels_cannot_share_a_port(self):
        self.assertEqual(PanelServer.allow_reuse_address, system.NAME != 'windows')

    # Promises of SECURITY.md

    def test_deletes_the_audio_of_each_phrase(self):
        output = io.BytesIO()
        with wave.open(output, 'wb') as audio:
            audio.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
            audio.writeframes(b'\x00\x00' * 64)
        for name in FILES:
            (self.root / name).write_text('')
        engines = {'whisper': Whisper(self.root / FILES[0], 'whisper-cli', self.root / 'no-vad'), 'parakeet': Parakeet(self.root, 'sherpa')}
        for module, engine in engines.items():
            for fails in (False, True):
                heard = []

                def run(command, **_options):
                    file = Path(command[command.index('-f') + 1] if '-f' in command else command[-1])
                    self.assertEqual(file.read_bytes(), output.getvalue())
                    heard.append(file)
                    if fails:
                        raise subprocess.TimeoutExpired(command, 25)
                    return subprocess.CompletedProcess(command, 0, '', '')

                with self.subTest(module, fails=fails), patch(f'meetintune.{module}.subprocess.run', side_effect=run):
                    if fails:
                        self.assertRaises(RuntimeError, engine.transcribe, output.getvalue())
                    else:
                        engine.transcribe(output.getvalue())
                    self.assertEqual([file.parent.exists() for file in heard], [False])

    def test_the_key_of_meeting_transcriber_only_goes_to_a_program_of_the_person(self):
        (self.root / '.rpc-token').write_text('the-token')
        for listening, sent in (('', 0), ('p123\n', 1)):
            with patch('meetintune.transcription.TRANSCRIBER', self.root), patch('meetintune.transcription.build_opener') as opener, \
                    patch('meetintune.transcription.subprocess.run',
                          return_value=subprocess.CompletedProcess([], 0 if listening else 1, listening, '')) as looked:
                opener.return_value.open.return_value = io.BytesIO(b'{"watching": true}')
                if sent:
                    self.assertEqual(Capture.watch(), {'watching': True})
                    request = opener.return_value.open.call_args.args[0]
                    self.assertEqual(request.get_header('Authorization'), 'Bearer the-token')
                else:
                    self.assertRaises(OSError, Capture.watch)
                self.assertIn('-iTCP:9876', looked.call_args.args[0])
                self.assertEqual(opener.return_value.open.call_count, sent)


    # What the folder where the panel opens, or the one chosen, may bring

    def test_programs_are_only_taken_from_absolute_folders(self):
        here = str(self.root)
        environment = {'PATH': os.pathsep.join(['.', here, '', 'bin'])}
        system.keep_absolute_path(environment)
        self.assertEqual(environment['PATH'], here)
        self.assertEqual(environment['NoDefaultCurrentDirectoryInExePath'], '1')

    @unittest.skipIf(system.NAME == 'windows', 'Windows needs a permission to create links')
    def test_the_key_and_the_lock_are_not_written_through_a_link(self):
        outside = self.root / 'outside.txt'
        outside.write_text('mine')
        for name in ('access-key', 'sessions.lock'):
            (self.root / name).symlink_to(outside)
        key = system.access_key(self.root)
        self.assertEqual((self.root / 'access-key').read_text(), key)
        self.assertFalse((self.root / 'access-key').is_symlink())
        with self.assertRaises(OSError):
            ProfileLock(self.root / 'sessions.lock').take()
        self.assertEqual(outside.read_text(), 'mine')

    @unittest.skipIf(system.NAME == 'windows', 'Windows needs a permission to create links')
    def test_the_projects_are_listed_without_following_links(self):
        for number in range(60):
            (self.root / f'project{number}').mkdir()
        (self.root / 'linked').symlink_to(self.root / 'project1')
        projects = Context.from_values(self.root).projects()
        self.assertIn('project1', projects)
        self.assertNotIn('linked', projects)

    def test_on_windows_the_links_are_checked_without_following_them(self):
        root, link = str(self.root), str(self.root / 'docs' / 'link')
        with patch('meetintune.context.os.path.realpath', side_effect=AssertionError('followed')):
            for written, outside in (('\\\\server\\share', True), ('\\\\?\\UNC\\server\\share', True), (os.path.join('..', '..', 'other'), True),
                                     (os.path.join('..', 'src'), False), (root, False)):
                # Away from Windows a path that starts with two bars is a name: only what is really outside is compared.
                if system.NAME != 'windows' and written.startswith('\\'):
                    continue
                with self.subTest(written), patch('meetintune.context.os.readlink', return_value=written):
                    self.assertEqual(leads_outside(link, root, 'windows'), outside)

    @unittest.skipIf(system.NAME == 'windows', 'Windows needs a permission to create links')
    def test_on_windows_a_link_inside_the_folder_may_be_written_in_another_form(self):
        project = self.root / 'project'
        (project / 'src').mkdir(parents=True)
        short = self.root / 'PROJEC~1'  # Another name of the same folder, like the short ones of Windows.
        short.symlink_to(project)
        for written, outside in ((short / 'src', False), (short, False), (self.root, True), (self.root / 'missing', True)):
            with self.subTest(written), patch('meetintune.context.os.readlink', return_value=str(written)):
                self.assertEqual(leads_outside(str(project / 'link'), str(project), 'windows'), outside)

    def test_a_path_with_quotes_or_too_long_for_windows(self):
        self.assertEqual(self.context(f'"{self.folder}"').workspace, self.folder)
        with patch('meetintune.context.NAME', 'windows'), self.assertRaisesRegex(ValueError, 'too long'):
            Context.from_values('C:/' + 'a' * 300)

    def test_a_folder_picker_left_open_counts_as_cancelled(self):
        def run(_command, timeout, **_options):
            self.assertGreaterEqual(timeout, 600)
            raise subprocess.TimeoutExpired('picker', timeout)
        for name in ('macos', 'windows', 'linux'):
            self.assertEqual(system.choose_folder(name, run, lambda program: program), '')


if __name__ == '__main__':
    unittest.main()
