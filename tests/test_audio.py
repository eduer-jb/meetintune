import json
import os
import re
import subprocess
import tempfile
import threading
import time
import unittest
import wave
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from meetintune import i18n
from meetintune.answer import Reply
from meetintune.context import Context
from meetintune.meeting import Meeting
from meetintune.parakeet import FILES, Parakeet
from meetintune.questions import QuestionFragments, extract_questions, lacks_a_subject
from meetintune.server import serve
from meetintune.sessions import Session
from meetintune.transcriber import Transcriber
from meetintune.transcription import Transcript
from meetintune.whisper import AUDIO_FOLDER, Whisper, clear_leftovers, plain, reachable


PHRASES = Path(__file__).parent / 'fixtures/phrases.txt'
NOT_QUESTIONS = ('statement', 'exclamation', 'courtesy', 'noise')


def phrases():
    language = kind = None
    for line in PHRASES.read_text(encoding='utf-8').splitlines():
        group = re.fullmatch(r'\[(\w+) (\w+)\]', line)
        if group:
            language, kind = group.groups()
        elif line and not line.startswith('#'):
            said, _, expected = line.partition(' => ')
            yield language, kind, said, re.findall(r'[^?]+\?', expected)


def detected(chunks, language='es'):
    fragments = QuestionFragments()
    return [question for chunk in chunks for question in fragments.scan(chunk, language)] + fragments.expired(at_once=True)


def recording(frames=64):
    output = BytesIO()
    with wave.open(output, 'wb') as audio:
        audio.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
        audio.writeframes(b'\x00\x00' * frames)
    return output.getvalue()


class Agent:
    name = 'Claude Code'

    def __init__(self):
        self.asked = []

    def ask(self, context, question):
        self.asked.append((context.workspace.name, question))
        return Reply({'question': question, 'answer': 'Yes.', 'source': 'a.py:1', 'excerpt': ''}, None)


class DetectionTest(unittest.TestCase):
    def test_detects_the_questions_of_a_meeting_and_nothing_else(self):
        for language, kind, said, expected in phrases():
            with self.subTest(language=language, kind=kind, said=said):
                found = detected(said.split(' | '), language)
                if kind in NOT_QUESTIONS:
                    # What lacks a subject only leaves a card with its "Ask" button: it spends no query.
                    self.assertEqual([question for question in found if not lacks_a_subject(question)], [])
                elif expected:
                    self.assertEqual([plain(question) for question in found], [plain(question) for question in expected])
                else:
                    self.assertEqual(len(found), 1, found)
                    self.assertTrue(plain(said).endswith(plain(found[0])), found)
                    self.assertFalse(lacks_a_subject(found[0]))

    def test_waits_for_the_rest_of_a_question_by_its_silence_and_not_by_its_length(self):
        rest = 'un cliente con suscripción activa cambia de plan a mitad de mes y además tiene un saldo pendiente?'
        whole = ['¿Qué pasa cuando un cliente con suscripción activa cambia de plan a mitad de mes y además tiene un saldo pendiente?']
        with patch('meetintune.questions.time.monotonic', side_effect=(clock := iter([100.0, 116.0, 200.0, 216.0])).__next__):
            fragments = QuestionFragments()
            self.assertEqual(fragments.scan('¿Qué pasa cuando', 'es', 1.0, 2.0), [])
            self.assertEqual(fragments.scan(rest, 'es', 4.0, 14.0), whole)  # 2 s of silence; the text came 16 s later.
            self.assertEqual(fragments.scan('¿Qué pasa cuando', 'es', 101.0, 102.0), [])
            self.assertEqual(fragments.scan(rest, 'es', 111.0, 121.0), [f'¿U{rest[1:]}'])  # 9 s of silence: something else.
        self.assertIsNone(next(clock, None))

    def test_an_opening_without_its_rest_is_asked_if_it_names_something(self):
        fragments = QuestionFragments()
        with patch('meetintune.questions.time.monotonic', return_value=0.0):
            self.assertEqual(fragments.scan('¿El job de facturas reintenta si'), [])
        with patch('meetintune.questions.time.monotonic', return_value=fragments.PATIENCE - 1.0):
            self.assertEqual(fragments.expired(), [])
        with patch('meetintune.questions.time.monotonic', return_value=fragments.PATIENCE + 1.0):
            self.assertEqual(fragments.expired(), ['¿El job de facturas reintenta si?'])
        self.assertEqual(fragments.expired(at_once=True), [])
        self.assertEqual(detected(['¿El job de facturas reintenta si', '¿Cómo se despliega el panel?']),
                         ['¿El job de facturas reintenta si?', '¿Cómo se despliega el panel?'])
        self.assertEqual(detected(['¿Qué pasa cuando']), [])

    def test_tells_similar_questions_apart(self):
        self.assertEqual(len({plain(f'¿Cómo compilamos el código en {name}?') for name in ('C', 'C++', 'C#')}), 3)
        self.assertEqual(plain('¿Cómo se compila en C++?'), plain('como se compila en c++'))
        self.assertEqual(plain('¡Qué ÚTIL, el "job" #12!'), plain('que util el job 12'))
        self.assertNotEqual(plain('Как работает кэш?'), plain('Как работает поиск?'))
        self.assertNotEqual(plain('どう動く?'), plain('いつ動く?'))

    def test_odd_text_does_not_slow_the_detection_down(self):
        started = time.monotonic()
        for text in ('no, ' * 400, 'la ' * 500 + '?', 'para que ' * 160, 'you know, ' * 150, 'como se ' * 180, '¿el ' * 300 + '?', ' ' * 1500 + '?'):
            for language in ('es', 'en'):
                detected([text], language)
                list(extract_questions(text, language))
        self.assertLess(time.monotonic() - started, 3)


    def test_a_doubt_announced_with_a_comma_is_a_question(self):
        for text in ('Una duda, qué pasa si falla el pago.', 'Otra pregunta, cuándo se despliega.', 'Tengo otra duda: cómo se revierte.',
                     'Una duda es qué pasa si falla el pago.'):
            with self.subTest(text):
                self.assertEqual(len(list(extract_questions(text, 'es'))), 1)
        self.assertEqual(list(extract_questions('Otra duda menos, ya quedó listo.', 'es')), [])


class AudioTest(unittest.TestCase):
    def setUp(self):
        i18n.use('en')
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        home = patch.object(Path, 'home', return_value=self.root / 'home')  # On Windows the temporary folder is inside the home.
        home.start()
        self.addCleanup(home.stop)
        self.agent = Agent()

    def meeting(self, *names, **options):
        for name in names:
            (self.root / name).mkdir()
        sessions = [Session.new(name, Context.from_values(self.root / name)) for name in names]
        meeting = Meeting({'claude': self.agent}, sessions, sessions[0].id, **options)
        self.addCleanup(meeting.close)
        return meeting

    def wait_for(self, condition):
        end = time.monotonic() + 4
        while not condition():
            if time.monotonic() >= end:
                self.fail('The local process did not reach the expected state.')
            time.sleep(.03)

    def test_what_was_recorded_before_stopping_goes_to_its_own_session(self):
        meeting = self.meeting('daily', 'client')
        first, second = meeting.sessions.values()
        generation = meeting.command('start', 'microphone')['generation']
        with meeting.transcribing(generation, .1):
            meeting.command('stop')
            meeting.select_session(second.id)
            newer = meeting.command('start', 'microphone')['generation']
            meeting.accept_mic_text(newer, '¿Qué pasa cuando')
            meeting.accept_mic_text(generation, '¿Qué job sincroniza los usuarios?')
        self.assertEqual([item.text for item in first.questions.values()], ['¿Qué job sincroniza los usuarios?'])
        self.assertEqual((dict(second.questions), meeting.snapshot()['lastText']), ({}, ''))
        self.wait_for(lambda: self.agent.asked == [('daily', '¿Qué job sincroniza los usuarios?')])
        # The opening kept by the new turn of listening is still its own.
        self.assertEqual(meeting.accept_mic_text(newer, 'se cae el servicio de pagos?')['text'], '¿Qué pasa cuando se cae el servicio de pagos?')

    def test_after_stopping_only_what_was_already_recorded_is_accepted(self):
        meeting = self.meeting('daily')
        generation = meeting.command('start', 'microphone')['generation']
        meeting.command('stop')
        with self.assertRaisesRegex(ValueError, 'no longer active'):
            with meeting.transcribing(generation, 60.0):
                self.fail('It was recorded after stopping.')
        with patch('meetintune.meeting.LAST_PHRASES', -1), self.assertRaisesRegex(ValueError, 'no longer active'):
            meeting.accept_mic_text(generation, '¿Qué job sincroniza los usuarios?')
        with self.assertRaisesRegex(ValueError, 'no longer active'):
            meeting.accept_mic_text(generation + 1, '¿Qué job sincroniza los usuarios?')

    def test_a_late_question_of_a_deleted_session_is_dropped(self):
        meeting = self.meeting('daily', 'client')
        first, second = meeting.sessions.values()
        generation = meeting.command('start', 'microphone')['generation']
        with meeting.transcribing(generation):
            meeting.command('stop')
            meeting.delete_session(first.id)
            meeting.accept_mic_text(generation, '¿Qué job sincroniza los usuarios?')
        self.assertEqual((dict(second.questions), self.agent.asked), ({}, []))

    def test_a_late_question_uses_the_context_saved_meanwhile(self):
        session = Session.new('daily')
        meeting = Meeting({'claude': self.agent}, [session], session.id)
        self.addCleanup(meeting.close)
        (self.root / 'daily').mkdir()
        generation = meeting.command('start', 'microphone')['generation']
        with meeting.transcribing(generation):
            meeting.command('stop')
            meeting.save_context(str(self.root / 'daily'), 'claude')
            meeting.accept_mic_text(generation, '¿Qué job sincroniza los usuarios?')
        self.wait_for(lambda: self.agent.asked == [('daily', '¿Qué job sincroniza los usuarios?')])
        self.assertEqual(meeting.snapshot()['message'], '')

    def test_an_audio_that_is_refused_says_why(self):
        with serve(self.meeting('daily'), 0, Whisper()) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.shutdown)
            host = f'http://127.0.0.1:{server.server_port}'
            for _ in range(4):  # Without reading the audio, the connection was cut at times before the reason arrived.
                with self.assertRaises(HTTPError) as refused:
                    urlopen(Request(f'{host}/api/audio', recording(175000), {'Content-Type': 'audio/wav', 'Origin': host,
                                                                             'X-MeetInTune-Generation': '9'}))
                with refused.exception as error:
                    self.assertIn('no longer active', json.load(error)['error'])

    def test_an_opening_left_when_listening_stops_is_asked(self):
        meeting = self.meeting('daily')
        generation = meeting.command('start', 'microphone')['generation']
        self.assertTrue(meeting.accept_mic_text(generation, '¿El job de facturas reintenta si')['continuation'])
        meeting.command('stop')
        with patch('meetintune.meeting.LAST_PHRASES', 0):
            self.wait_for(lambda: self.agent.asked == [('daily', '¿El job de facturas reintenta si?')])
        self.wait_for(lambda: not meeting.heard)

    def test_stopping_during_a_transcription_keeps_its_question(self):
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        class Slow:
            ready = True
            heard = []

            def transcribe(self, _data, vocabulary, language):
                self.heard.append((vocabulary, language))
                started.set()
                release.wait(4)
                return '¿Qué job sincroniza los usuarios?'

        meeting = self.meeting('daily')
        meeting.save_context(str(self.root / 'daily'), 'claude', vocabulary='Acme', language='es')
        with serve(meeting, 0, Slow()) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.shutdown)
            host = f'http://127.0.0.1:{server.server_port}'
            generation = meeting.command('start', 'microphone')['generation']
            answers = []

            def send(end):
                headers = {'Content-Type': 'audio/wav', 'Origin': host, 'X-MeetInTune-Generation': str(generation),
                           'X-MeetInTune-Start': '0', 'X-MeetInTune-End': end}
                with urlopen(Request(f'{host}/api/audio', recording(), headers)) as response:
                    answers.append(json.load(response))

            sending = threading.Thread(target=send, args=('100',))
            sending.start()
            self.assertTrue(started.wait(4))
            self.assertEqual(meeting.command('stop')['state'], 'idle')  # Stopping does not wait for the transcription.
            meeting.create_session('client')
            release.set()
            sending.join(4)
            self.assertEqual(answers, [{'text': '¿Qué job sincroniza los usuarios?', 'continuation': False}])
            self.assertEqual(Slow.heard, [('Acme', 'es')])
            self.wait_for(lambda: self.agent.asked == [('daily', '¿Qué job sincroniza los usuarios?')])
            for end in ('later', '600000'):
                with self.assertRaises(HTTPError) as failure:
                    send(end)
                self.assertEqual(failure.exception.code, 400)
                failure.exception.close()

    def test_a_phrase_waits_for_the_previous_transcription(self):
        model = self.root / 'model.bin'
        model.write_bytes(b'm')
        parakeet = self.root / 'parakeet'
        parakeet.mkdir()
        for name in FILES:
            (parakeet / name).write_bytes(b'x')
        for module, engine in (('whisper', Whisper(model, 'whisper-cli', self.root / 'no-vad.bin')), ('parakeet', Parakeet(parakeet, 'sherpa'))):
            engine.lock.acquire()
            threading.Timer(.2, engine.lock.release).start()
            with patch(f'meetintune.{module}.subprocess.run') as run:
                run.return_value.stdout = ''
                self.assertEqual(engine.transcribe(recording()), '')
            with patch(f'meetintune.{module}.TURN', .05), engine.lock, self.assertRaisesRegex(RuntimeError, 'still processing'):
                engine.transcribe(recording())

    def test_keeps_a_question_like_those_of_the_hint(self):
        model, vad = self.root / 'model.bin', self.root / 'vad.bin'
        model.write_bytes(b'm')
        vad.write_bytes(b'v')

        def heard(text, detector, without_hint='(Ruido)'):
            def run(command, **_options):
                written = text if '--prompt' in command else without_hint
                Path(command[command.index('-of') + 1]).with_suffix('.txt').write_text(written, encoding='utf-8')
            with patch('meetintune.whisper.subprocess.run', side_effect=run):
                return Whisper(model, 'whisper-cli', detector).transcribe(recording(), '', 'es')

        question, echo = '¿Qué job sincroniza los datos?', 'Reunión técnica sobre despliegues, rutas, usuarios, jobs.'
        # Noise comes back as any part of the hint.
        for detector in (vad, self.root / 'no-vad.bin'):
            self.assertEqual((heard(question, detector), heard(echo, detector)), ('', ''))
        # Said for real, it is kept; in its place, a phrase in another language had come out as a question of the hint.
        self.assertEqual(heard(question, vad, 'Qué job sincroniza los datos.'), question)
        self.assertEqual(heard('¿Cómo afecta la feature flag al backend?', vad, 'Which job retries the failed webhooks?'),
                         'Which job retries the failed webhooks?')
        # Said for real, it comes out again when Whisper listens without the hint.
        self.assertEqual(heard(question, self.root / 'no-vad.bin', 'Qué job sincroniza los datos.'), question)
        technical = '¿Cómo afecta la feature flag al backend?'
        self.assertEqual(heard(technical, self.root / 'no-vad.bin', 'cómo afecta la peatura de fly al bacán.'), technical)
        # The hint had taken the place of something else that was said.
        self.assertEqual(heard(question, self.root / 'no-vad.bin', '¿Quién aprueba el presupuesto?'), '¿Quién aprueba el presupuesto?')
        failed = subprocess.TimeoutExpired('whisper-cli', 25)
        with patch('meetintune.whisper.run_whisper', side_effect=[question, failed]):
            self.assertEqual(Whisper(model, 'whisper-cli', self.root / 'no-vad.bin').transcribe(recording(), '', 'es'), '')

    def test_deletes_the_audio_that_a_killed_panel_left(self):
        def folder(name, hours, *files):
            path = self.root / name
            path.mkdir()
            for file in files:
                (path / file).write_bytes(b'x')
            os.utime(path, (time.time() - hours * 3600,) * 2)
            return path

        old = folder(f'{AUDIO_FOLDER}old', 2, 'input.wav', 'text.txt')
        kept = [folder(f'{AUDIO_FOLDER}recent', 0, 'input.wav'), folder(f'{AUDIO_FOLDER}other', 2, 'input.wav', 'notes.txt'),
                folder('someone-else', 2, 'input.wav')]
        target = folder('target', 2, 'input.wav')
        try:
            (self.root / f'{AUDIO_FOLDER}link').symlink_to(target, target_is_directory=True)
        except OSError:
            pass  # Windows without permission to create links.
        with patch('meetintune.whisper.tempfile.gettempdir', return_value=str(self.root)):
            Transcriber.local(path=None)
        self.assertFalse(old.exists())
        self.assertTrue(all(path.is_dir() for path in kept))
        self.assertTrue((kept[1] / 'notes.txt').exists() and (target / 'input.wav').exists())
        if hasattr(os, 'getuid'):
            foreign = folder(f'{AUDIO_FOLDER}foreign', 2, 'input.wav')
            with patch('meetintune.whisper.os.getuid', return_value=os.getuid() + 1):
                clear_leftovers(self.root)
            self.assertTrue((foreign / 'input.wav').exists())

    def test_goes_on_with_a_transcript_where_it_was_left_when_the_panel_starts_again(self):
        path, positions = self.root / 'call_live.jsonl', self.root / 'transcripts.json'
        line = lambda text: json.dumps({'type': 'final', 'text': text}) + '\n'
        path.write_text(line('¿Cuál es la ruta del servicio?') + line('¿Qué job limpia la caché?'), encoding='utf-8')
        self.assertEqual(len(Transcript(0, path, positions).read()), 2)
        with path.open('a', encoding='utf-8') as handle:
            handle.write(line('¿Quién aprueba el despliegue?'))
        self.assertEqual([event['text'] for event in Transcript(0, path, positions).read()], ['¿Quién aprueba el despliegue?'])
        self.assertEqual(Transcript(0, path, positions).read(), [])
        self.assertNotIn('ruta', positions.read_text(encoding='utf-8'))
        self.assertEqual(len(Transcript(0, path).read()), 3)  # Without saved sessions there is no history to repeat.
        for damaged in ('{', '[1]', json.dumps({str(path): 'x'})):
            positions.write_text(damaged, encoding='utf-8')
            self.assertEqual(len(Transcript(0, path, positions).read()), 3)


        meeting = self.meeting('daily', transcript_path=path, positions=positions)
        meeting.command('start')
        time.sleep(.5)
        self.assertEqual(self.agent.asked, [])

    def test_reads_a_transcript_that_was_cut_or_written_again(self):
        path = self.root / 'call_live.jsonl'
        line = lambda text: json.dumps({'type': 'final', 'text': text}) + '\n'
        path.write_text(line('A long sentence before the file was cut.') * 3)
        transcript = Transcript(0, path)
        self.assertEqual(len(transcript.read()), 3)
        path.write_text(line('Which job syncs the users?'))
        self.assertEqual([event['text'] for event in transcript.read()], ['Which job syncs the users?'])
        self.assertEqual(transcript.read(), [])

    def test_a_line_with_thousands_of_brackets_does_not_stop_the_transcript(self):
        path = self.root / 'call_live.jsonl'
        line = json.dumps({'type': 'final', 'text': 'Which job syncs the users?'}) + '\n'
        path.write_text(line + '[' * 200_000 + '\n' + line)
        transcript = Transcript(0, path)
        self.assertEqual(len(transcript.read()), 2)
        self.assertEqual(transcript.read(), [])

    def test_reads_a_transcript_written_again_with_more_text(self):
        path, positions = self.root / 'call_live.jsonl', self.root / 'transcripts.json'
        line = lambda text: json.dumps({'type': 'final', 'text': text}) + '\n'
        path.write_text(line('A short one.'))
        transcript = Transcript(0, path, positions)
        self.assertEqual(len(transcript.read()), 1)
        longer = [f'Which job syncs the users of the plan {number}?' for number in range(40)]
        path.write_text(''.join(map(line, longer)))
        self.assertEqual([event['text'] for event in transcript.read()], longer)
        path.write_text(''.join(map(line, reversed(longer))) + line('One more.'))
        # Also when it was written again while the panel was closed.
        again = Transcript(0, path, positions)
        self.assertEqual(len(again.read()), 41)
        self.assertEqual(again.read(), [])


    # Listening forgotten on

    def test_an_hour_without_a_word_asks_and_then_stops(self):
        meeting = self.meeting('daily')
        start = meeting.command('start', 'microphone')
        self.assertIsNone(start['stillThere'])
        with meeting.lock:
            meeting.last_word -= 3599
            meeting.watch_silence_locked()
            self.assertIsNone(meeting.asked_there)
            meeting.last_word -= 1
            meeting.watch_silence_locked()
        self.assertAlmostEqual(meeting.snapshot()['stillThere'], 60, delta=2)
        # The answer, and any word that is heard, start the hour again.
        self.assertIsNone(meeting.command('stay')['stillThere'])
        with meeting.lock:
            meeting.last_word -= 3600
            meeting.watch_silence_locked()
        meeting.accept_mic_text(start['generation'], 'Good morning.')
        self.assertIsNone(meeting.snapshot()['stillThere'])
        with meeting.lock:
            meeting.last_word -= 3600
            meeting.watch_silence_locked()
            meeting.asked_there -= 60
            meeting.watch_silence_locked()
        stopped = meeting.snapshot()
        self.assertEqual((stopped['state'], stopped['stillThere']), ('idle', None))
        self.assertIn('an hour went by without a word', stopped['message'])

    def test_a_pause_or_a_phrase_being_transcribed_is_not_silence(self):
        meeting = self.meeting('daily')
        generation = meeting.command('start', 'microphone')['generation']
        with meeting.transcribing(generation), meeting.lock:
            meeting.last_word -= 3600
            meeting.watch_silence_locked()
            self.assertIsNone(meeting.asked_there)
        meeting.accept_mic_text(generation, '')  # Noise: no word was heard.
        with meeting.lock:
            meeting.watch_silence_locked()
            self.assertIsNotNone(meeting.asked_there)
        meeting.command('stop')
        path = self.root / 'call_live.jsonl'
        path.write_text('', encoding='utf-8')
        meeting = self.meeting('review', transcript_path=path)
        meeting.command('start', 'meeting')
        with meeting.lock:
            meeting.last_word -= 3600
            meeting.watch_silence_locked()
        self.assertIsNone(meeting.command('pause')['stillThere'])
        with meeting.lock:
            meeting.watch_silence_locked()
        self.assertEqual(meeting.snapshot()['state'], 'paused')
        self.assertIsNone(meeting.command('resume')['stillThere'])
        with meeting.lock:
            meeting.last_word -= 3600
            meeting.watch_silence_locked()
        with path.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps({'type': 'final', 'text': 'Good morning.'}) + '\n')
        self.wait_for(lambda: meeting.snapshot()['stillThere'] is None)

    def test_reads_the_transcript_once_more_on_stopping(self):
        path = self.root / 'call_live.jsonl'
        path.write_text('', encoding='utf-8')
        meeting = self.meeting('daily', transcript_path=path)
        meeting.command('start', 'meeting')
        with meeting.lock:  # The thread that follows the file cannot get in between.
            with path.open('a', encoding='utf-8') as handle:
                handle.write(json.dumps({'type': 'final', 'text': '¿Qué job sincroniza los usuarios?'}) + '\n')
            meeting.finish_locked('')
        self.wait_for(lambda: self.agent.asked == [('daily', '¿Qué job sincroniza los usuarios?')])

    def test_whisper_opens_a_model_in_a_folder_with_accents_on_windows(self):
        data = Path('/Users/Muñoz/AppData/Local/MeetInTune/models')
        audio = Path('/Users/Muñoz/AppData/Local/Temp/audio/input.wav')
        self.assertEqual(reachable(data / 'ggml-small.bin', data, 'windows'), 'ggml-small.bin')
        found = reachable(audio, data, 'windows')
        self.assertTrue(found.isascii())
        self.assertEqual(os.path.normpath(data / found), str(audio))
        self.assertEqual(reachable(data / 'ggml-small.bin', data, 'macos'), str(data / 'ggml-small.bin'))


if __name__ == '__main__':
    unittest.main()
