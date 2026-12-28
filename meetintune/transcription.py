import hashlib
import json
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

from .i18n import t


TRANSCRIBER = Path.home() / 'Library/Application Support/MeetingTranscriber'


def mark_of(handle, offset):
    start = max(0, offset - 1024)
    handle.seek(start)
    return hashlib.sha256(handle.read(offset - start)).hexdigest()[:16] if offset else ''


class Transcript:
    def __init__(self, cutoff, explicit_path=None, positions=None):
        """`positions` is the file that remembers how far a given transcript was read, for when the panel starts again."""
        self.cutoff = cutoff
        self.explicit_path = explicit_path
        self.positions = positions
        self.path = None
        # `mark` tells the text right before the offset: if it is another one, the file was written again.
        self.offset, self.mark = self.saved().get(str(explicit_path), (0, '')) if explicit_path else (0, '')

    def read(self):
        if self.path is None:
            self.path = self.find_recording()
        if self.path is None:
            return []
        events = []
        before = self.offset
        with self.path.open('rb') as handle:
            if handle.seek(0, 2) < self.offset or self.mark != mark_of(handle, self.offset):
                self.offset = 0  # The file was cut or written again: what it has now is new.
            handle.seek(self.offset)
            for _ in range(256):
                line = handle.readline()
                if not line.endswith(b'\n'):
                    break
                self.offset = handle.tell()
                try:
                    event = json.loads(line)
                except (ValueError, UnicodeError, RecursionError):  # The last one: thousands of nested brackets.
                    continue
                if isinstance(event, dict):
                    events.append(event)
            self.mark = mark_of(handle, self.offset)
        if self.offset != before and self.explicit_path:
            self.remember()
        return events

    def saved(self):
        try:
            saved = json.loads(self.positions.read_text(encoding='utf-8')) if self.positions else {}
        except (OSError, ValueError):
            return {}
        return {path: tuple(place) for path, place in saved.items() if isinstance(place, list) and len(place) == 2
                and type(place[0]) is int and place[0] >= 0 and isinstance(place[1], str)} if isinstance(saved, dict) else {}

    def remember(self):
        if not self.positions:
            return
        saved = self.saved()
        saved.pop(str(self.explicit_path), None)
        latest = dict([*saved.items(), (str(self.explicit_path), (self.offset, self.mark))][-20:])
        path = None
        try:
            with tempfile.NamedTemporaryFile('w', dir=self.positions.parent, delete=False, encoding='utf-8') as handle:
                path = Path(handle.name)
                json.dump(latest, handle)
            path.replace(self.positions)
        except OSError:
            if path:  # Without it, the next start reads the file from the beginning, as the first time.
                path.unlink(missing_ok=True)

    def find_recording(self):
        if self.explicit_path:
            return self.explicit_path if self.explicit_path.is_file() else None
        for path in sorted((TRANSCRIBER / 'live-transcripts').glob('*_live.jsonl')):
            try:
                if path.stat().st_mtime_ns >= self.cutoff:
                    return path
            except FileNotFoundError:
                continue
        return None


class Capture:
    def __init__(self, automatic):
        self.automatic = automatic
        self.owned = False

    def start(self):
        if not self.automatic:
            return True, t('Start a recording in Meeting Transcriber to receive the conversation.')
        try:
            try:
                status = self.watch()
            except OSError:
                subprocess.run(['/usr/bin/open', '-a', 'MeetingTranscriber'], check=True,
                               capture_output=True, timeout=4)
                time.sleep(1)
                status = self.watch()
            if not status.get('watching'):
                status = self.watch('start')
                self.owned = bool(status.get('watching'))
            if not status.get('permissionsHealthy'):
                return False, t('Check the audio permissions of Meeting Transcriber.')
            if not status.get('watching'):
                return False, t('Meeting Transcriber did not start detecting meetings.')
            return True, t('Waiting for the transcript from Meeting Transcriber.')
        except (OSError, ValueError, subprocess.SubprocessError):
            return False, t('Meeting Transcriber is not available. You can use the browser microphone to try your voice.')

    def stop(self):
        if self.owned:
            self.watch('stop')
            self.owned = False

    @staticmethod
    def watch(action=None):
        # Without privileges, `lsof` only sees the programs of your user: if it does not see who listens on that port,
        # another account of the computer holds it and the Meeting Transcriber key is not sent to it.
        mine = subprocess.run(['/usr/sbin/lsof', '-nP', '-iTCP:9876', '-sTCP:LISTEN', '-Fp'], capture_output=True,
                              text=True, timeout=4)
        if not mine.stdout.strip():
            raise OSError('Meeting Transcriber is not listening under your user.')
        token = (TRANSCRIBER / '.rpc-token').read_text().strip()
        data = json.dumps({'action': action}).encode() if action else None
        request = Request('http://127.0.0.1:9876/v1/watch', data, {
            'Authorization': f'Bearer {token}', 'Content-Type': 'application/json',
        })
        with build_opener(ProxyHandler({})).open(request, timeout=4) as response:
            return json.load(response)
