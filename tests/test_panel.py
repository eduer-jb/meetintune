import json
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from meetintune import i18n, server, system
from meetintune.antigravity import Antigravity
from meetintune.claude import Claude
from meetintune.codex import Codex
from meetintune.context import Context
from meetintune.copilot import Copilot
from meetintune.meeting import Meeting
from meetintune.opencode import OpenCode
from meetintune.server import serve
from meetintune.sessions import Question, SessionStore


class Listener:
    ready = True

    def __init__(self):
        self.calls = []

    def status(self):
        return {}

    def transcribe(self, _audio, vocabulary='', language='es'):
        self.calls.append((vocabulary, language))
        return ''


class PanelTest(unittest.TestCase):
    """What the panel asks of the server: from which session, with which language and with which folder."""

    def setUp(self):
        i18n.use('en')
        self.addCleanup(i18n.use, 'en')
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        # "Web only" works in an empty folder of the data folder: not in the real one.
        real = Context.from_values.__func__
        inside = lambda cls, *values, **named: real(cls, *values, **{'empty': self.root / 'empty', **named})
        self.replace(Context, 'from_values', classmethod(inside))
        if system.NAME == 'windows':
            self.replace(Path, 'home', lambda: self.root / 'home')
        self.project = self.root / 'confidential-project'
        self.project.mkdir()

    def replace(self, target, name, value):
        patched = patch.object(target, name, value)
        patched.start()
        self.addCleanup(patched.stop)

    def meeting(self, agents=None, **options):
        meeting = Meeting({'claude': Claude('claude')} if agents is None else agents, **options)
        self.addCleanup(meeting.close)
        return meeting

    def serving(self, meeting, whisper):
        panel = serve(meeting, 0, whisper)
        threading.Thread(target=panel.serve_forever, daemon=True).start()
        self.addCleanup(panel.server_close)
        self.addCleanup(panel.shutdown)
        host = f'127.0.0.1:{panel.server_port}'

        def post(path, body, kind='application/json', **headers):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            request = Request(f'http://{host}{path}', data, {'Origin': f'http://{host}', 'Content-Type': kind, **headers})
            try:
                with urlopen(request, timeout=5) as response:
                    return response.status, json.load(response)
            except HTTPError as error:
                return error.code, json.load(error)
        return post

    def test_a_tab_does_not_change_the_session_another_tab_opened(self):
        meeting = self.meeting()
        first = meeting.snapshot()['session']
        second = meeting.create_session()['session']
        with meeting.lock:
            meeting.questions[7] = Question(7, 'Which job?', 1.0, 'detected')
        post = self.serving(meeting, Listener())
        self.replace(server, 'launch', lambda *_values: self.fail('A terminal was about to open.'))
        context = {'action': 'context', 'workspace': str(self.project), 'agent': 'claude'}
        for path, body in (('/api/sessions', {**context, 'id': first}),
                           ('/api/listen', {'action': 'start', 'source': 'microphone', 'session': first}),
                           *(('/api/questions', {'action': action, 'id': 7, 'session': first}) for action in ('ask', 'open', 'delete'))):
            with self.subTest(body['action']):
                status, reply = post(path, body)
                self.assertEqual(status, 400)
                self.assertIn('another tab opened a different session', reply['error'])
        now = meeting.snapshot()
        self.assertEqual((now['state'], now['context'], len(now['questions'])), ('idle', None, 1))

        self.assertEqual(post('/api/sessions', {**context, 'id': second})[1]['context']['workspace'], str(self.project))
        self.assertEqual(post('/api/questions', {'action': 'delete', 'id': 7, 'session': second})[1]['questions'], [])
        self.assertEqual(post('/api/listen', {'action': 'start', 'source': 'microphone', 'session': second})[1]['state'], 'running')
        # Stopping never depends on what the tab shows.
        self.assertEqual(post('/api/listen', {'action': 'stop'})[1]['state'], 'idle')

    def test_the_language_and_the_vocabulary_of_the_form_reach_the_transcription_without_a_folder(self):
        meeting, whisper = self.meeting(), Listener()
        post = self.serving(meeting, whisper)
        start = {'action': 'start', 'source': 'microphone', 'language': 'en', 'vocabulary': ' Kafka,  Sidekiq '}
        self.assertEqual(post('/api/listen', {**start, 'language': 'fr'})[0], 400)
        self.assertEqual(post('/api/listen', {**start, 'vocabulary': ['Kafka']})[0], 400)
        self.assertEqual(meeting.state, 'idle')
        generation = str(post('/api/listen', start)[1]['generation'])
        self.assertEqual(post('/api/audio', b'x' * 50, 'audio/wav', **{'X-MeetInTune-Generation': generation})[0], 200)
        self.assertEqual(whisper.calls, [('Kafka, Sidekiq', 'en')])
        meeting.command('stop')
        # The saved context counts over what the form says.
        meeting.save_context(str(self.project), 'claude', vocabulary='Redis', language='es')
        generation = str(post('/api/listen', start)[1]['generation'])
        post('/api/audio', b'x' * 50, 'audio/wav', **{'X-MeetInTune-Generation': generation})
        self.assertEqual(whisper.calls[-1], ('Redis', 'es'))

    def test_web_only_keeps_the_folder_for_the_form_and_no_agent_receives_it(self):
        store = SessionStore(self.root / 'sessions.json', self.root / 'project.json')
        meeting = self.meeting(save=store.save)
        folder = str(self.project)
        meeting.save_context(folder, 'claude')
        saved = meeting.save_context(folder, 'claude', sources='web')['context']
        self.assertEqual((saved['sources'], saved['workspace']), ('web', folder))
        self.assertEqual(meeting.session.summary()['folder'], '')
        sessions, _active = store.read()
        self.assertEqual(sessions[0].stored()['context']['workspace'], folder)
        # What tells whether an answer can be reused does not depend on a folder that is not used.
        self.assertEqual(meeting.context.public(), Context.from_values('', sources='web').public())

        for name, adapter in (('claude', Claude), ('codex', Codex), ('antigravity', Antigravity), ('copilot', Copilot), ('opencode', OpenCode)):
            context = Context.from_values(folder, agent=name, sources='web')
            self.assertEqual((context.workspace, context.projects()), ((self.root / 'empty').resolve(), []))
            given = []

            def run(command, *values, **named):
                given.append(repr((command, values, named)))
                return subprocess.CompletedProcess(command, 1, '', 'stopped by the test')

            with self.subTest(name), patch(f'meetintune.{name}.run_agent', side_effect=run):
                agent = adapter(name)
                with self.assertRaises((RuntimeError, OSError)):
                    agent.ask(context, 'Which version is the latest?')
                self.assertTrue(given)
                given.append(repr(agent.interactive(context)))
                self.assertNotIn('confidential-project', ''.join(given))

    def test_the_message_of_the_panel_is_shown_in_its_language(self):
        meeting = self.meeting()
        meeting.command('start', 'microphone')
        meeting.command('stop')
        i18n.use('es')
        self.assertEqual(meeting.snapshot()['message'], 'Escucha detenida.')

    def test_a_saved_note_is_shown_in_the_language_of_the_panel(self):
        note = i18n.t('Antigravity reached the usage limit of your account: {detail} Choose another agent until it resets.', detail='Resets in 3h.')
        meeting = self.meeting()
        with meeting.lock:
            for key, text in enumerate((note, 'boom', i18n.t('The context folder does not exist.'), ''), 1):
                meeting.questions[key] = Question(key, 'Which job?', 1.0, 'error', note=text)
        shown = lambda: [question['note'] for question in reversed(meeting.snapshot()['questions'])]
        english = shown()
        self.assertEqual(english[0], note)
        i18n.use('es')
        self.assertEqual(shown(), ['Antigravity llegó al límite de uso de tu cuenta: Resets in 3h. Elige otro agente mientras se restablece.',
                                   'boom', 'La carpeta de contexto no existe.', ''])
        # A note saved in Spanish goes back to English too.
        meeting.questions[1].note = shown()[0]
        i18n.use('en')
        self.assertEqual(shown(), english)


if __name__ == '__main__':
    unittest.main()
