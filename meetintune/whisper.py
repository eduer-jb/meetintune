import io
import os
import re
import stat
import subprocess
import tempfile
import threading
import time
import unicodedata
import wave
from difflib import SequenceMatcher
from pathlib import Path

from . import system
from .i18n import t
from .system import SUPPORT


MODELS = SUPPORT / 'models'
# small recognizes technical Spanish better than base and transcribes a phrase in about 1 s on a recent laptop.
MODEL = next((path for path in (MODELS / 'ggml-small.bin', MODELS / 'ggml-base.bin') if path.is_file()),
             MODELS / 'ggml-small.bin')
# Whisper uses this text as prior context: it improves the spelling of technical terms and the punctuation of questions.
VOCABULARY = ('¿Cómo afecta la feature flag al backend? ¿Qué job sincroniza los datos del frontend? '
              'Reunión técnica sobre despliegues, rutas, usuarios, jobs, sincronización nocturna, '
              'pipeline legacy, migraciones y caché.')
# The same hint in English. In automatic there is no fixed hint: it would push Whisper towards one language.
PROMPTS = {'es': VOCABULARY,
           'en': ('How does the feature flag affect the backend? Which job syncs the frontend data? '
                  'Technical meeting about deployments, routes, users, jobs, nightly sync, '
                  'legacy pipeline, migrations and cache.'),
           'auto': ''}
# Silero voice detector for whisper.cpp. With it, a chunk of noise comes out empty;
# without it, Whisper makes up a phrase or repeats the vocabulary hint, and that phrase may end up in a query.
VAD = MODELS / 'ggml-silero-v5.1.2.bin'
# Each phrase is transcribed in its own temporary folder, deleted at once. Only a process killed halfway leaves it behind.
AUDIO_FOLDER = 'meetintune-audio-'
# Longer than any transcription: a more recent folder may belong to another panel that is open.
LEFTOVER_AGE = 3600
# Seconds a phrase waits for the previous one: after stopping and listening again, the last phrase may still be in progress.
TURN = 30
RATE = 16000
MAX_WAV_BYTES = RATE * 2 * 12 + 1024


def find_program(folder=SUPPORT / 'whisper'):
    """The program installed on the system or, as on Windows, the one unpacked into the data folder."""
    file = 'whisper-cli.exe' if system.NAME == 'windows' else 'whisper-cli'
    packaged = sorted(folder.glob(f'**/{file}')) if folder.is_dir() else []
    return system.find_program('whisper-cli') or (str(packaged[-1]) if packaged else None)


class Whisper:
    def __init__(self, model=MODEL, executable=None, vad=VAD):
        self.model = model
        self.vad = vad
        self.executable = executable or find_program()
        self.lock = threading.Lock()

    @property
    def ready(self):
        # While it is missing, it is looked for again: that way the panel recognizes an installation without restarting.
        self.executable = self.executable or find_program()
        return bool(self.executable and self.model.is_file())

    def status(self):
        """What the panel shows about the transcription: which engine and model are in use and what is missing."""
        ready = self.ready
        return {'engine': 'Whisper local', 'model': self.model.stem.replace('ggml-', ''), 'ready': ready,
                'program': bool(self.executable), 'modelFile': self.model.is_file(), 'vad': self.vad.is_file(),
                'vocabulary': True}

    def transcribe(self, data, vocabulary='', language='es'):
        if not self.ready:
            raise RuntimeError(t('Local Whisper needs the executable and the multilingual model.'))
        validate_wav(data)
        if not self.lock.acquire(timeout=TURN):
            raise RuntimeError(t('Whisper is still processing the previous phrase.'))
        try:
            with tempfile.TemporaryDirectory(prefix=AUDIO_FOLDER) as directory:
                wav = Path(directory) / 'input.wav'
                output = Path(directory) / 'text'
                wav.write_bytes(data)
                prompt = f'{PROMPTS.get(language, VOCABULARY)} {vocabulary}'.strip()
                near = self.model.parent
                command = [self.executable, '-m', reachable(self.model, near), '-l', language if language in PROMPTS else 'es',
                           '-f', reachable(wav, near), '-otxt', '-of', reachable(output, near), '-nt', '-np']
                if prompt:
                    command.extend(['--prompt', prompt])
                if self.vad.is_file():
                    command.extend(['--vad', '-vm', reachable(self.vad, near)])
                text = run_whisper(command, output, near)
                # Not only with noise: a real phrase in another language than the one of the meeting may come out as a question of the hint.
                if not echoes_vocabulary(text, prompt):
                    return text
                # Somebody may have said just that: without the hint, a real phrase comes out again and noise does not.
                start = command.index('--prompt')
                try:
                    again = run_whisper(command[:start] + command[start + 2:], output, near)
                except subprocess.SubprocessError:
                    return ''
                if alike(text, again):
                    return text  # With the hint, the technical terms are written better.
                return '' if re.fullmatch(r'[\[(].*[\])]', again) else again
        except (OSError, subprocess.SubprocessError) as error:
            raise RuntimeError(t('Whisper could not transcribe the last audio chunk.')) from error
        finally:
            self.lock.release()


def clear_leftovers(folder=None):
    """Deletes the audio that a panel killed in the middle of a transcription left in the temporary folder."""
    try:
        leftovers = list(Path(folder or tempfile.gettempdir()).glob(f'{AUDIO_FOLDER}*'))
    except OSError:  # With a full disk there is no temporary folder, and the panel opens all the same.
        return
    for path in leftovers:
        try:
            found = path.lstat()
            # Only a real folder of this user: neither a link (or a Windows junction) nor what another account put there.
            if (not stat.S_ISDIR(found.st_mode) or getattr(found, 'st_reparse_tag', 0)
                    or (hasattr(os, 'getuid') and found.st_uid != os.getuid()) or time.time() - found.st_mtime < LEFTOVER_AGE):
                continue
            for name in ('input.wav', 'text.txt'):
                (path / name).unlink(missing_ok=True)
            path.rmdir()  # With anything else inside it fails, and the folder stays.
        except OSError:
            continue


def reachable(path, folder, name=None):
    """The path as whisper-cli can open it when it runs in `folder`.

    On Windows the program closes if a path has an accent or an "ñ", as in the folder of a user called Muñoz. From the
    folder of the models, the relative path to what lives in the same profile leaves that name out.
    """
    if (name or system.NAME) != 'windows' or str(path).isascii():
        return str(path)
    try:
        return os.path.relpath(path, folder)
    except ValueError:  # On another drive there is no relative path.
        return str(path)


def run_whisper(command, output, folder=None):
    written = output.with_suffix('.txt')
    written.unlink(missing_ok=True)
    try:
        subprocess.run(command, check=True, capture_output=True, timeout=25, cwd=folder)
    except subprocess.CalledProcessError:
        # Without free memory on the graphics card Whisper closes: the phrase is transcribed without the card.
        subprocess.run([*command, '-ng'], check=True, capture_output=True, timeout=25, cwd=folder)
    return written.read_text(encoding='utf-8', errors='replace').strip()[:1500] if written.is_file() else ''


def alike(text, other):
    """Two transcriptions of the same voice. By letters: "feature flag" may come as "peatura de fly" without the hint."""
    return SequenceMatcher(None, plain(text).replace(' ', ''), plain(other).replace(' ', ''), autojunk=False).ratio() >= .6


def plain(text):
    """The text without accents, marks or capitals, to recognize a repeated question. "C", "C++" and "C#" stay different."""
    letters = re.sub('([a-z])[\u0300-\u036f]+', r'\1', unicodedata.normalize('NFD', text.casefold()))
    return ' '.join(re.findall(r'[^\W_]+(?:\++|#)?', unicodedata.normalize('NFC', letters)))


def echoes_vocabulary(text, prompt=VOCABULARY):
    """With noise or silence, Whisper sometimes returns a piece of the vocabulary hint instead of speech."""
    words, source = plain(text).split(), plain(prompt).split()
    if len(words) < 3:
        return False
    # The echo may skip a word of the hint: it counts the words copied in the same order.
    blocks = SequenceMatcher(None, words, source, autojunk=False).get_matching_blocks()
    return max(block.size for block in blocks) >= 3 and sum(block.size for block in blocks) >= len(words) * .9


def validate_wav(data):
    if len(data) > MAX_WAV_BYTES:
        raise ValueError(t('The audio chunk exceeds the allowed size.'))
    try:
        with wave.open(io.BytesIO(data)) as audio:
            frames = audio.getnframes()
            if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, RATE):
                raise ValueError(t('Invalid audio format. Mono WAV at 16 kHz is required.'))
            if not 0 < frames <= RATE * 12 or len(audio.readframes(frames)) != frames * 2:
                raise ValueError(t('The audio chunk is empty or incomplete.'))
    except (wave.Error, EOFError) as error:
        raise ValueError(t('The audio chunk is not a valid WAV.')) from error
