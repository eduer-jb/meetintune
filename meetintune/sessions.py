import json
import os
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .answer import FIELDS, clean_tokens, spent
from .context import Context, readable
from .i18n import t
from .system import NO_LINK, SUPPORT


SESSIONS = SUPPORT / 'sessions.json'
PROFILE = SUPPORT / 'project.json'
LOCK = SUPPORT / 'sessions.lock'
STATUSES = ('detected', 'held', 'queued', 'processing', 'answered', 'no_answer', 'timeout', 'error')
MAX_NAME = 80
BOM = b'\xef\xbb\xbf'  # Some editors write it at the start of the file.


@dataclass
class Question:
    id: int
    text: str
    captured_at: Optional[float]
    status: str
    suggestion: Optional[dict] = None
    agent: str = 'claude'
    tokens: Optional[dict] = None
    # Why there was no query when a session permission is missing; the card shows it.
    note: str = ''
    # The question in the reply language when the agent found no evidence; with an answer it goes inside it.
    translation: str = ''
    # The context it was asked with and when: a repeated question reuses the answer only if they match.
    origin: Optional[dict] = None
    checked: Optional[float] = None
    # The query was refused for lack of a session permission: the card says so whatever language the note is in.
    needs_permission: bool = False

    def __post_init__(self):
        self.text = readable(self.text)

    def stored(self):
        return {**self.public(), 'origin': self.origin, 'checked': self.checked}

    def public(self):
        return {'id': self.id, 'text': self.text, 'capturedAt': self.captured_at,
                'status': self.status, 'suggestion': self.suggestion, 'agent': self.agent, 'tokens': self.tokens,
                'note': self.note, 'translation': self.translation, 'needsPermission': self.needs_permission}

    @classmethod
    def from_stored(cls, data):
        status = data.get('status')
        # A query left halfway when the panel closed has no answer on the way anymore; neither does a status this
        # version does not know.
        if status not in STATUSES or status in ('queued', 'processing'):
            status = 'error'
        suggestion, agent = data.get('suggestion'), data.get('agent')
        if not isinstance(suggestion, dict) or not all(isinstance(suggestion.get(key), str) for key in FIELDS):
            suggestion = None
        if suggestion:  # The translation data is optional and, like the rest, text only.
            suggestion = {key: value for key, value in suggestion.items()
                          if key in FIELDS or (key in ('original', 'lang') and isinstance(value, str))}
        if status == 'answered' and not suggestion:
            status = 'error'
        origin = data.get('origin')
        note = str(data.get('note') or '')[:400]
        # Sessions saved before the flag existed told it by the name of the section in the note.
        needs_permission = data.get('needsPermission') is True or 'Permisos de la sesión' in note
        return cls(int(data['id']), str(data['text']), instant(data.get('capturedAt')), status,
                   suggestion, agent if agent and isinstance(agent, str) else 'claude', clean_tokens(data.get('tokens')),
                   note, str(data.get('translation') or '')[:1500],
                   origin if isinstance(origin, dict) else None,
                   instant(data.get('checked')), needs_permission)


def instant(value):
    """A saved time, or None if it is not one this system can show."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        time.localtime(value)
    except (OverflowError, ValueError, OSError):
        return None
    return value


@dataclass
class Session:
    """A named meeting or topic: its folder, its agent and its history of questions."""

    id: str
    name: str
    context: Optional[Context] = None
    questions: dict = field(default_factory=dict)
    # Total spent in the session. It is stored apart so it does not drop when a question is deleted.
    tokens: dict = field(default_factory=spent)
    # The saved context that could not be opened, such as a folder on a disk that is not connected: it is kept as it was.
    missing: Optional[dict] = None

    def spend(self, tokens):
        for key in self.tokens:
            self.tokens[key] += (tokens or {}).get(key, 0)

    @classmethod
    def new(cls, name, context=None):
        return cls(uuid.uuid4().hex[:12], clean_name(name), context)

    def reopen(self):
        """Opens the saved context if it can be opened now: its folder may have been moved, or its disk be missing."""
        saved = self.missing
        if self.context or not saved:
            return
        try:
            self.context = Context.from_values(saved.get('workspace'), saved.get('session') or None,
                                               saved.get('project'), saved.get('agent'), saved.get('vocabulary'),
                                               saved.get('language'), saved.get('sources'),
                                               allow=saved.get('allow'), reply=saved.get('reply'),
                                               model=saved.get('model'))
        except (OSError, ValueError, TypeError, AttributeError):
            return  # The session keeps its history and what was saved.
        self.missing = None

    def summary(self):
        return {'id': self.id, 'name': self.name, 'questions': len(self.questions), 'tokens': dict(self.tokens),
                'agent': self.context.agent if self.context else None,
                'folder': self.context.workspace.name if self.context and self.context.sources != 'web' else '',
                'sources': self.context.sources if self.context else None}

    def stored(self):
        return {'id': self.id, 'name': self.name, 'tokens': self.tokens,
                'context': self.context.stored() if self.context else self.missing,
                'questions': [question.stored() for question in self.questions.values()]}

    @classmethod
    def from_stored(cls, data):
        """Raises an exception only if there is nothing to keep: what cannot be read does not take the rest with it."""
        saved = data.get('context') if isinstance(data.get('context'), dict) else None
        questions, stored = [], data.get('questions')
        for item in stored if isinstance(stored, list) else []:
            try:
                questions.append(Question.from_stored(item))
            except (KeyError, TypeError, AttributeError, ValueError, OverflowError):
                continue
        name = data.get('name')
        named = isinstance(name, str) and bool(name.strip())
        if not named and not questions and not saved:
            raise ValueError('There is nothing readable in this session.')
        identifier = data.get('id')
        session = cls(str(identifier) if identifier and isinstance(identifier, (str, int)) else uuid.uuid4().hex[:12],
                      clean_name(name if named else t('Recovered session')), None,
                      {question.id: question for question in questions}, missing=saved)
        session.reopen()
        saved_tokens = clean_tokens(data.get('tokens'))
        for tokens in [saved_tokens] if saved_tokens else [question.tokens for question in questions]:
            session.spend(tokens)
        return session


def clean_name(name):
    if not isinstance(name, str) or not name.strip():
        raise ValueError(t('Write a name for the session.'))
    return ' '.join(readable(name).split())[:MAX_NAME]


class NotSaved(OSError):
    """Trying again would not save the sessions either; the message tells the person why."""


class SessionStore:
    def __init__(self, path=SESSIONS, legacy=PROFILE):
        self.path = path
        self.legacy = legacy
        # A file that could not be read nor copied is not saved over: it holds the whole history.
        self.protected = False
        # What the person has to know when only a part of the file could be read.
        self.notice = ''

    def read(self):
        """Returns (sessions, id of the active session)."""
        try:
            content = self.path.read_bytes()
        except FileNotFoundError:
            return self.read_legacy()
        except OSError:
            self.protected = True
            raise
        try:
            text = content.decode('utf-8-sig', errors='replace')  # A damaged byte does not hide the rest.
            data = json.loads(text)
            sessions, complete = self.read_sessions(data['sessions'])
            if data['sessions'] and not sessions:
                raise ValueError('None of the sessions could be read.')
            active = data.get('active')
        except (KeyError, TypeError, AttributeError, ValueError, RecursionError) as error:
            # The panel is going to save over this file: a copy is set aside first.
            raise ValueError(t('The saved sessions could not be read. A copy was left in {name}, '
                               'inside the MeetInTune data folder.', name=self.set_aside(content))) from error
        if not complete or text.encode('utf-8', errors='replace') != content.removeprefix(BOM):
            try:
                self.notice = t('Part of the saved sessions could not be read. The rest is here and a copy of the '
                                'whole file was left in {name}, inside the MeetInTune data folder.',
                                name=self.set_aside(content))
            except ValueError as error:
                self.notice = str(error)
        return sessions, active if isinstance(active, str) else None

    @staticmethod
    def read_sessions(stored):
        """The sessions that can be read, and whether nothing was left out."""
        sessions, complete = {}, True
        for item in stored:
            try:
                session = Session.from_stored(item)
            except (KeyError, TypeError, AttributeError, ValueError, OverflowError):
                complete = False
                continue
            if session.id in sessions:
                session.id = uuid.uuid4().hex[:12]
            sessions[session.id] = session
            name, context, questions = item.get('name'), item.get('context'), item.get('questions', [])
            if not isinstance(name, str) or not name.strip() or not isinstance(context, (dict, type(None))) \
                    or not isinstance(questions, list) or len(questions) != len(session.questions) \
                    or sum(bool(question.get('suggestion')) for question in questions) \
                    != sum(bool(question.suggestion) for question in session.questions.values()):
                complete = False
        return list(sessions.values()), complete

    def set_aside(self, content):
        """Keeps a copy of a damaged file and returns its name. Without a copy, the file is not saved over."""
        try:
            for copy in self.path.parent.glob(f'{self.path.stem}.unreadable-*'):
                if copy.read_bytes() == content:
                    return copy.name  # The panel was opened before and nothing has been saved since.
            backup = self.path.with_name(f'{self.path.stem}.unreadable-{time.strftime("%Y%m%d-%H%M%S")}{self.path.suffix}')
            if backup.exists():
                backup = backup.with_name(f'{backup.stem}-{uuid.uuid4().hex[:4]}{backup.suffix}')
            backup.write_bytes(content)
            backup.chmod(0o600)
            return backup.name
        except OSError as error:
            self.protected = True
            raise ValueError(t('The saved sessions are invalid and a copy could not be set aside: check {path}.',
                               path=self.path)) from error

    def read_legacy(self):
        """Turns the folder saved by earlier versions into the first session."""
        try:
            data = json.loads(self.legacy.read_text())
            context = Context.from_values(data.get('workspace'), data.get('session'), data.get('project'))
        except (OSError, ValueError, AttributeError):
            return [], None
        session = Session.new(context.name, context)
        return [session], session.id

    def save(self, sessions, active):
        if self.protected:
            raise NotSaved(t('The sessions could not be saved to disk: the file of the earlier ones could not be read and '
                             'stays as it was. Check {path} and open Meet in Tune again.', path=self.path))
        data = {'active': active, 'sessions': [session.stored() for session in sessions]}
        try:
            content = json.dumps(data, ensure_ascii=False).encode('utf-8')
        except UnicodeEncodeError:
            content = json.dumps(data).encode('ascii')  # Half a character, as `\ud83d` alone, can only be written escaped.
        private_folder(self.path.parent)
        path = None
        try:
            with tempfile.NamedTemporaryFile('wb', dir=self.path.parent, delete=False) as handle:
                path = Path(handle.name)
                handle.write(content)
            path.replace(self.path)  # Already closed: Windows does not let an open file be renamed.
        finally:
            if path:
                path.unlink(missing_ok=True)


def private_folder(folder):
    folder.mkdir(parents=True, exist_ok=True)
    if folder.name == SUPPORT.name:
        folder.chmod(0o700)  # It holds questions and answers from meetings.


class ProfileLock:
    """Leaves the saved sessions to one panel at a time: each panel writes the whole file from its own memory.

    The system frees the lock when the process ends, whatever the way: a file left behind locks nothing.
    """

    # Windows does not let another process read what is locked: the locked byte is far from the port of the panel.
    PLACE = 1 << 20
    WIDTH = 5

    def __init__(self, path=LOCK):
        self.path = path
        self.handle = None
        self.port = None  # That of the panel that has the lock, if it is known.

    def take(self):
        """Returns False if another panel has it. Raises OSError where nothing can be locked."""
        private_folder(self.path.parent)
        handle = open(os.open(self.path, os.O_RDWR | os.O_CREAT | NO_LINK, 0o600), 'r+b', buffering=0)
        try:
            lock(handle, self.PLACE)
        except (BlockingIOError, PermissionError):
            written = handle.read(self.WIDTH).strip()
            self.port = int(written) if written.isdigit() else None
            handle.close()
            return False
        except OSError:
            handle.close()
            raise
        self.handle = handle
        self.tell(None)
        return True

    def tell(self, port):
        """Writes where the panel is open, or that it is not open anymore."""
        if self.handle:
            try:
                self.handle.seek(0)
                self.handle.write(f'{port or "":<{self.WIDTH}}'.encode())
            except OSError:
                pass  # The disk is full: the sessions are still reserved, only the address is missing.

    def release(self):
        if self.handle:
            self.handle.close()
            self.handle = None


def lock(handle, place):
    if os.name == 'nt':
        import msvcrt
        handle.seek(place)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        finally:
            handle.seek(0)
    else:
        import fcntl
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
