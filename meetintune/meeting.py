import os
import subprocess
import threading
import time
from collections import deque
from contextlib import contextmanager

from . import system
from .answer import NeedsPermission, Reply, cleaned, redact, shown
from .context import Context, check_speech, clean_vocabulary
from .export import filename, markdown
from .i18n import N_, retold, t
from .models import Catalog
from .questions import QuestionFragments, extract_questions, lacks_a_subject
from .whisper import plain
from .sessions import NotSaved, Question, Session, clean_name
from .transcription import Capture, Transcript


# Without a folder there is no agent to ask: questions are detected and stay unanswered.
NO_AGENT = N_('The agent of this session is not installed on this computer. Questions are detected but not '
              'answered: choose another agent and save the context.')
MISSING_CONTEXT = N_('The context of this session could not be opened: {folder}. Questions are detected but not answered. '
                     'If that folder is on a disk, connect it and try again; otherwise choose a folder and save the session.')
NO_CONTEXT = N_('This session has no saved context: questions are detected but not answered. '
                'Stop listening, choose a folder or "Web only", and save the session.')
OTHER_SESSION = N_('Nothing was done: another tab opened a different session. Check the one on screen and try again.')


# Shown until the sessions are saved, on top of any other message: what is new would be lost on closing.
UNSAVED = N_('The sessions could not be saved to disk. The panel keeps trying: do not close it.')
SAVE_AGAIN = 5  # Seconds between two tries.
# Seconds during which a "no evidence" is reused for the same question in the same context.
NO_ANSWER_LASTS = 600
# Questions asked on their own in an hour. A meeting stays below; a transcript written to spend the account does not.
MAX_AN_HOUR = 60
# Seconds of each turn given to what was just heard: with thousands of questions at once, the panel still answers.
TAKE_IN = .1
# Texts that still wait to be looked at when listening stops: enough for the last thing said, not for a flood.
LEFT_ON_STOP = 10
TOO_MANY = N_('Not asked: the panel already asked 60 questions on its own in the last hour. Press Ask to send this one.')
# Seconds without audio after which a microphone that stopped is done: its last phrases are sent one after another.
LAST_PHRASES = 5
# Seconds listening without a word after which the panel asks whether somebody is still there, and those it waits for an answer.
SILENCE = 3600
STILL_THERE = 60
NOBODY = N_('Listening stopped on its own: an hour went by without a word and nobody answered.')
# What the person can send to the agent by hand: what was not asked, and what got no answer.
ASKABLE = ('held', 'detected', 'no_answer', 'timeout', 'error')


class Heard:
    """What one turn of listening with the microphone hears, and the session it belongs to.

    The last phrases are still being transcribed when listening stops. They go to the session and the context they
    were said in, even if by then another session is open or the microphone is on again.
    """

    def __init__(self, session, language, vocabulary):
        self.session, self.context, self.language, self.vocabulary = session, session.context, language, vocabulary
        self.fragments = QuestionFragments()
        self.transcribing = 0
        self.stopped = None  # Seconds it listened, once it stops: nothing recorded later is accepted.
        self.latest = 0.0

    @property
    def done(self):
        return self.stopped is not None and not self.transcribing and time.monotonic() - self.latest > LAST_PHRASES


class Meeting:
    """State of the listening and of the sessions. Each session keeps its context and its history."""

    def __init__(self, agents, sessions=(), active=None, save=None, transcript_path=None,
                 auto_capture=False, detect=None, positions=None):
        self.agents = agents or {}
        self.detect = detect
        self.catalog = Catalog()
        self.sessions = {session.id: session for session in sessions}
        if not self.sessions:
            session = Session.new(t('Session {number}', number=1))
            self.sessions[session.id] = session
        self.session = self.sessions.get(active) or next(reversed(self.sessions.values()))
        self.save = save
        self.unsaved, self.save_again = '', 0.0
        self.transcript_path = transcript_path
        self.positions = positions
        self.capture = Capture(auto_capture)
        self.opening = threading.Lock()
        self.lock = threading.Lock()
        self.closed = threading.Event()
        self.state = 'idle'
        self.source = 'meeting'
        self.message = ''
        self.last_text = ''
        # Language and vocabulary of the form while the session has no saved context.
        self.unsaved_speech = ('es', '')
        self.seconds = 0.0
        self.started = 0.0
        self.generation = 0
        self.last_word = 0.0  # When something was last heard while listening, or when listening started.
        self.asked_there = None  # Since when the panel asks whether somebody is still there.
        self.transcript = None
        self.file_transcript = None
        self.inbox = deque(maxlen=24)
        self.heard = {}  # Each microphone generation that may still send audio.
        self.unread = deque()  # What was heard and not looked at yet, with its session and its transcript.
        self.pending = deque()
        self.asked = deque(maxlen=MAX_AN_HOUR)  # When each of the latest questions was asked without anyone pressing Ask.
        self.reviewing = set()
        self.queries = {}  # By question, to stop the one of a question that is deleted.
        self.next_question = 1 + max((key for session in self.sessions.values() for key in session.questions),
                                     default=0)
        self.worker = threading.Thread(target=self.keep_following, daemon=True)
        self.worker.start()

    @property
    def context(self):
        return self.session.context

    @property
    def questions(self):
        return self.session.questions

    def snapshot(self):
        with self.lock:
            return self.snapshot_locked()

    def snapshot_locked(self):
        seconds = self.seconds
        if self.state == 'running':
            seconds += time.monotonic() - self.started
        context = self.context.stored() if self.context else None
        message = self.message or (self.missing_locked() if self.session.missing else '')
        return {'live': context is not None, 'context': context, 'state': self.state,
                'generation': self.generation, 'seconds': seconds, 'input': self.source,
                # Seconds left to say that somebody is still there; None while nobody has to.
                'stillThere': None if self.asked_there is None else max(0, STILL_THERE - (time.monotonic() - self.asked_there)),
                'processing': bool(self.reviewing.intersection(self.questions)),
                'lastText': self.last_text, 'message': ' '.join(filter(None, (t(self.unsaved), retold(message)))),
                'questions': [{**question.public(), 'note': retold(question.note)} for question in reversed(self.questions.values())],
                'session': self.session.id, 'name': self.session.name,
                'sessions': [session.summary() for session in self.sessions.values()],
                'agents': {key: agent.name for key, agent in self.agents.items()},
                'models': {key: getattr(agent, 'model', None) or '' for key, agent in self.agents.items()},
                'unlinked': [key for key, agent in self.agents.items() if not getattr(agent, 'links', True)],
                'web': [key for key, agent in self.agents.items() if getattr(agent, 'web', False)],
                'system': system.NAME, 'arch': system.ARCH,
                'transcriber': bool(self.transcript_path or self.capture.automatic)}

    @property
    def language(self):
        return self.context.language if self.context else self.unsaved_speech[0]

    @property
    def vocabulary(self):
        return self.context.vocabulary if self.context else self.unsaved_speech[1]

    def detect_agents(self):
        """Looks for the agents again, to recognize one just installed without restarting the panel."""
        found = self.detect() if self.detect else {}
        with self.lock:
            # An agent already detected is kept while its program is where it was: another folder may hold it now.
            self.agents = {**found, **{key: agent for key, agent in self.agents.items() if installed(agent)}}
        return self.snapshot()

    def models_of(self, key):
        """The models of an agent. Outside the lock: an agent may take seconds to give them."""
        agent, context = self.agents.get(key) if isinstance(key, str) else None, self.context
        if agent is None:
            raise ValueError(t('That agent is not installed on this computer.'))
        return self.catalog.read(key, agent, bool(context) and 'extensions' in context.allow)

    def create_session(self, name=None):
        with self.lock:
            self.require_idle_locked()
            number = len(self.sessions) + 1
            names = {session.name for session in self.sessions.values()}
            while not name and t('Session {number}', number=number) in names:
                number += 1
            session = Session.new(name or t('Session {number}', number=number))
            self.sessions[session.id] = session
            self.activate_locked(session)
            return self.snapshot_locked()

    def select_session(self, session_id):
        with self.lock:
            self.require_idle_locked()
            if session_id not in self.sessions:
                raise ValueError(t('The session no longer exists.'))
            self.sessions[session_id].reopen()  # Its disk may be connected again.
            self.activate_locked(self.sessions[session_id])
            return self.snapshot_locked()

    def rename_session(self, session_id, name):
        with self.lock:
            if session_id not in self.sessions:
                raise ValueError(t('The session no longer exists.'))
            self.sessions[session_id].name = clean_name(name)
            self.persist_locked()
            return self.snapshot_locked()

    def save_context(self, workspace, agent=None, agent_session=None, vocabulary=None, language=None, sources=None,
                     allow=None, reply=None, model=None, session_id=None):
        with self.lock:
            self.require_session_locked(session_id)
            self.require_idle_locked()
            context = Context.from_values(workspace, agent_session, agent=agent, vocabulary=vocabulary,
                                          language=language, sources=sources, allow=allow, reply=reply, model=model)
            if context.agent not in self.agents:
                raise ValueError(t('That agent is not installed on this computer.'))
            agent = self.agents[context.agent]
            if context.session and not getattr(agent, 'links', True):
                raise ValueError(t('{agent} cannot query a conversation without changing it. '
                                   'Leave the linked conversation empty.', agent=agent.name))
            if context.sources != 'folder' and not getattr(agent, 'web', False):
                raise ValueError(t('{agent} cannot search the web from the panel yet. '
                                   'Choose "Folder only" or another agent.', agent=agent.name))
            self.session.context, self.session.missing = context, None
            self.message = ''
            self.persist_locked()
            return self.snapshot_locked()

    def delete_session(self, session_id):
        with self.lock:
            self.require_idle_locked()
            session = self.sessions.pop(session_id, None)
            if not session:
                raise ValueError(t('The session no longer exists.'))
            self.pending = deque(item for item in self.pending if item[1] is not session)
            if not self.sessions:
                replacement = Session.new(t('Session {number}', number=1))
                self.sessions[replacement.id] = replacement
            if session is self.session:
                self.activate_locked(next(reversed(self.sessions.values())))
            else:
                self.persist_locked()
            stopped, state = self.queries_locked(session.questions), self.snapshot_locked()
        self.stop_queries(stopped)
        return state

    def delete_question(self, question_id):
        with self.lock:
            question = self.questions.pop(question_id, None)
            if question:
                self.pending = deque(item for item in self.pending if item[0] is not question)
                self.persist_locked()
            stopped, state = self.queries_locked([question_id] if question else []), self.snapshot_locked()
        self.stop_queries(stopped)
        return state

    def queries_locked(self, questions):
        return [self.queries[key] for key in questions if key in self.queries]

    def stop_queries(self, queries):
        """Nobody will read their answers. Outside the lock: on Windows, stopping an agent may take seconds."""
        for query in queries:
            query.stop()

    def export(self, session_id):
        """Returns the file name and the Markdown summary of a session."""
        with self.lock:
            session = self.sessions.get(session_id)
            if not session:
                raise ValueError(t('The session no longer exists.'))
            return filename(session), markdown(session)

    def ask(self, question_id):
        """Asks by hand a question the panel left unasked, or asks again one that got no answer."""
        with self.lock:
            question = self.questions.get(question_id)
            if not question or question.status not in ASKABLE:
                raise ValueError(t('That question is no longer waiting to be asked.'))
            if not self.agent_locked():
                raise ValueError(self.missing_locked())
            question.status, question.agent = 'queued', self.context.agent
            question.note, question.translation, question.needs_permission = '', '', False
            self.message = ''
            self.pending.append((question, self.session, self.context))
            self.persist_locked()
            return self.snapshot_locked()

    def follow_up(self, question_id):
        """Returns the agent, the context and the question to continue it outside the panel."""
        with self.lock:
            question = self.questions.get(question_id)
            agent = self.agent_locked()
            if not question:
                raise ValueError(t('That question is no longer in the session.'))
            if not agent:
                raise ValueError(t('Save a context folder to open the agent.'))
            return agent, self.context, question

    def require_idle_locked(self):
        if self.state != 'idle':
            raise ValueError(t('Stop listening before changing sessions.'))

    def require_session(self, session_id):
        with self.lock:
            self.require_session_locked(session_id)

    def require_session_locked(self, session_id):
        """A tab names the session it shows: until its next check it does not know that another tab opened a different one."""
        if session_id is not None and session_id != self.session.id:
            raise ValueError(t(OTHER_SESSION))

    def activate_locked(self, session):
        self.session = session
        self.last_text = ''
        self.seconds = 0
        self.message = ''
        self.persist_locked()

    def persist_locked(self):
        if not self.save:
            return
        try:
            self.save(list(self.sessions.values()), self.session.id)
            self.unsaved = ''
        except Exception as error:  # Whatever it is, the panel goes on, says it and tries again.
            if not self.unsaved:
                system.log(cleaned(error) if isinstance(error, NotSaved) else f'{t(UNSAVED)} {type(error).__name__}: {cleaned(error)}')
            self.unsaved = str(error) if isinstance(error, NotSaved) else UNSAVED
            self.save_again = time.monotonic() + SAVE_AGAIN

    def agent_locked(self):
        self.session.reopen()  # Its disk may be connected again.
        return self.agents.get(self.context.agent) if self.context else None

    def missing_locked(self):
        """Why there is nobody to answer: the context is missing or the saved agent is not on this computer."""
        folder = (self.session.missing or {}).get('workspace')
        if folder and not self.context:
            return t(MISSING_CONTEXT, folder=folder)
        return t(NO_AGENT if self.context else NO_CONTEXT)

    def command(self, action, source='meeting', session_id=None, language=None, vocabulary=None):
        check_speech(language, vocabulary)
        with self.lock:
            self.require_session_locked(session_id)
            if action == 'start' and self.state != 'idle':
                # Another tab started it: both would send what they hear.
                raise ValueError(t('Listening is already on, maybe in another tab. Stop it before starting again.'))
            if action == 'start' and source == 'meeting' and not self.agent_locked():
                if self.session.missing:
                    raise ValueError(self.missing_locked())
                raise ValueError(t('Choose a folder and check that the agent is available in the terminal.'))
            if action == 'start' and self.state == 'idle':
                self.unsaved_speech = (language or 'es', clean_vocabulary(vocabulary))
                self.start_locked(source)
            elif action == 'pause' and self.state == 'running':
                self.pause_locked(t('Analysis paused.'))
            elif action == 'stay' and self.state == 'running':
                self.heard_something_locked()
            elif action == 'resume' and self.state == 'paused':
                self.started = time.monotonic()
                self.heard_something_locked()
                self.state = 'running'
                self.message = t('Listening again.')
            elif action == 'stop' and self.state != 'idle':
                self.finish_locked(t('Listening stopped.'))
            if not (action == 'start' and source == 'meeting' and self.capture.automatic and not self.transcript_path):
                return self.snapshot_locked()
            generation = self.generation
        return self.open_capture(generation)

    def open_capture(self, generation):
        """Opening Meeting Transcriber takes seconds: without the lock, the panel goes on answering and can be stopped."""
        with self.opening:
            ready, message = self.capture.start()
            with self.lock:
                if self.state == 'idle':  # It was stopped meanwhile: what was just opened is stopped too.
                    self.finish_locked(self.message)
                elif generation == self.generation and not ready:
                    self.finish_locked(message)
                elif generation == self.generation and self.state == 'running':
                    self.message = message
                return self.snapshot_locked()

    def start_locked(self, source):
        self.generation += 1
        self.source = source
        self.seconds = 0
        self.inbox.clear()
        self.started = time.monotonic()
        self.state = 'running'
        self.heard_something_locked()
        if source == 'meeting':
            if self.transcript_path:
                # After stopping and listening again, the file is still where it was: rereading it would duplicate the history.
                self.file_transcript = self.file_transcript or Transcript(time.time_ns(), self.transcript_path, self.positions)
            self.transcript = self.file_transcript or Transcript(time.time_ns())
            if self.transcript_path:
                self.message = t('Waiting for new phrases from the transcript file.')
            elif self.capture.automatic:
                self.message = t('Waiting for the transcript from Meeting Transcriber.')
            else:
                _ready, self.message = self.capture.start()
        else:
            self.transcript = None
            self.message = t('Waiting for a question.') if self.agent_locked() else self.missing_locked()
            self.heard[self.generation] = Heard(self.session, self.language, self.vocabulary)

    @contextmanager
    def transcribing(self, generation, end=None):
        """Holds the turn of listening open while one of its phrases is transcribed. `end`: second of the recording it ends at."""
        with self.lock:
            heard = self.heard_locked(generation)
            # Another tab stopped it and this one has not noticed yet: what it goes on recording is not accepted.
            if heard.stopped is not None and end is not None and end > heard.stopped + LAST_PHRASES:
                raise ValueError(t('Audio listening is no longer active.'))
            heard.transcribing += 1
        try:
            yield heard
        finally:
            with self.lock:
                heard.transcribing -= 1
                heard.latest = time.monotonic()

    def accept_mic_text(self, generation, text, start=None, end=None):
        """`start` and `end`: seconds of the recording between which there is voice."""
        with self.lock:
            heard = self.heard_locked(generation)
            if text.strip() and heard.stopped is None:
                self.heard_something_locked()
            questions = heard.fragments.scan(text, heard.language, start, end)
            self.ask_heard_locked(heard, questions)
            return {'text': questions[-1] if questions else '', 'continuation': bool(heard.fragments.pending)}

    def heard_locked(self, generation):
        heard = self.heard.get(generation)
        if not heard or heard.done or (heard.stopped is None and self.state != 'running'):
            raise ValueError(t('Audio listening is no longer active.'))
        return heard

    def ask_heard_locked(self, heard, questions):
        for question in questions:
            if heard.stopped is None:
                self.inbox.append({'type': 'question', 'channel': 'mic', 'text': question})
            elif heard.session.id in self.sessions:
                heard.session.reopen()
                # Said before there was a context: the one saved since then answers it, as its "Ask" button would.
                self.enqueue_locked(question, heard.session, heard.context or heard.session.context)

    def settle_heard_locked(self, closing=False):
        """Asks the openings whose rest never came, and closes the turns of listening that have nothing left to send."""
        for generation, heard in list(self.heard.items()):
            if heard.done or closing:
                self.ask_heard_locked(heard, heard.fragments.expired(at_once=True))
                del self.heard[generation]
            elif not heard.transcribing:
                self.ask_heard_locked(heard, heard.fragments.expired())

    def heard_something_locked(self):
        self.last_word, self.asked_there = time.monotonic(), None

    def watch_silence_locked(self):
        """Listening forgotten on is stopped: first the panel asks, and it always waits the whole minute for the answer."""
        now = time.monotonic()
        if self.state != 'running' or any(heard.transcribing for heard in self.heard.values()):
            return
        if self.asked_there is None:
            if now - self.last_word >= SILENCE:
                self.asked_there = now
        elif now - self.asked_there >= STILL_THERE:
            self.finish_locked(t(NOBODY))

    def pause_locked(self, message):
        self.seconds += time.monotonic() - self.started
        self.state = 'paused'
        self.asked_there = None
        self.inbox.clear()
        self.message = message

    def finish_locked(self, message):
        self.asked_there = None
        if self.state == 'running':
            self.seconds += time.monotonic() - self.started
            self.read_the_last_locked()
            # A question heard right before stopping still waits in the inbox: it is not lost.
            for event in self.inbox:
                if event.get('type') == 'question' and isinstance(event.get('text'), str):
                    self.enqueue_locked(event['text'])
        self.inbox.clear()
        self.state = 'idle'
        self.leave_the_last_locked()
        heard = self.heard.get(self.generation)
        if heard and heard.stopped is None:
            heard.stopped, heard.latest = self.seconds, time.monotonic()
        self.message = message
        try:
            self.capture.stop()
        except (OSError, ValueError, subprocess.SubprocessError):
            self.message += ' ' + t('Check the recording in Meeting Transcriber.')

    def keep_following(self):
        while not self.closed.is_set():
            try:
                self.follow()
            except Exception as error:  # Without this thread no question would be asked again, and nobody would know why.
                system.log(f'{type(error).__name__}: {cleaned(error)}')

    def follow(self):
        while not self.closed.wait(.3):
            with self.lock:
                if self.unsaved and time.monotonic() >= self.save_again:
                    self.persist_locked()
                self.settle_heard_locked()
                if self.state != 'idle':
                    self.read_questions_locked()
                self.watch_silence_locked()
                self.take_in_locked()
                # What was already heard is asked even while listening is paused: the pause stops hearing, not answering.
                while self.pending and len(self.reviewing) < 2:
                    # With the context it was heard with: a later change of folder, agent or permissions does not apply to it.
                    question, session, context = self.pending.pop()
                    question.status = 'processing'
                    self.reviewing.add(question.id)
                    self.queries[question.id] = system.Query()
                    try:
                        threading.Thread(target=self.review, args=(question, session, context),
                                         daemon=True).start()
                    except RuntimeError:  # The system has no room for another thread: this one fails and the rest go on.
                        self.reviewing.discard(question.id)
                        self.queries.pop(question.id, None)
                        question.status = 'error'
                        self.persist_locked()

    def read_questions_locked(self):
        try:
            events = self.transcript.read() if self.transcript else list(self.inbox)
        except OSError:
            self.finish_locked(t('The transcript is no longer available.'))
            return
        if self.transcript and any(str(event.get('text') or '').strip() for event in events):
            self.heard_something_locked()
        self.inbox.clear()
        self.unread.extend((event, self.session, self.transcript) for event in events
                           if self.state != 'paused' or event.get('type') == 'end')

    def read_the_last_locked(self):
        """What the transcript got right before stopping, which the next turn would only read on listening again."""
        try:
            events = self.transcript.read() if self.transcript else []
        except OSError:
            return
        self.unread.extend((event, self.session, self.transcript) for event in events if event.get('type') != 'end')

    def leave_the_last_locked(self):
        if len(self.unread) > LEFT_ON_STOP:  # The unfinished phrases, which nobody reads, do not count.
            said = [heard for heard in self.unread if heard[0].get('type') in ('final', 'question')]
            self.unread = deque(said[-LEFT_ON_STOP:])

    def take_in_locked(self):
        until = time.monotonic() + TAKE_IN
        while self.unread and time.monotonic() < until:
            if self.state == 'idle':  # One text may bring many questions.
                self.leave_the_last_locked()
            event, session, transcript = self.unread.popleft()
            kind, text = event.get('type'), event.get('text')
            if kind == 'end':
                if self.state != 'idle' and transcript is self.transcript:
                    self.unread.clear()
                    self.finish_locked(t('The meeting ended.'))
                continue
            if not isinstance(text, str) or kind not in ('final', 'question'):
                continue
            try:
                if kind == 'final':
                    found = [({'type': 'question', 'text': question}, session, transcript)
                             for question in extract_questions(text, self.language)]
                    self.unread.extendleft(reversed(found))
                elif session is self.session:
                    self.enqueue_locked(text)
                elif session.id in self.sessions:
                    session.reopen()
                    self.enqueue_locked(text, session, session.context)
            except Exception as error:  # The rest of what was heard is still read.
                system.log(f'{type(error).__name__}: {cleaned(error)}')

    def has_room_locked(self):
        """Whether the panel can still ask on its own in this hour."""
        return len(self.asked) < MAX_AN_HOUR or time.monotonic() - self.asked[0] >= 3600

    def enqueue_locked(self, text, session=None, context=None):
        """Without `session`, the question belongs to the open one and its context."""
        if session is None:
            self.session.reopen()
            session, context = self.session, self.context
        here = session is self.session
        same = [question for question in session.questions.values() if plain(question.text) == plain(text)]
        # A question already waiting for its query or its "Ask" button does not add another card when repeated.
        ready = bool(context and context.agent in self.agents)
        waiting = next((question for question in same if question.status in ('queued', 'processing', 'held')), None)
        if waiting:
            # One held by the limit of the hour, and not for being a filler, is asked if it is heard again when there is room.
            if waiting.status == 'held' and waiting.note and ready and self.has_room_locked():
                waiting.status, waiting.note, waiting.agent = 'queued', '', context.agent
                self.asked.append(time.monotonic())
                self.pending.append((waiting, session, context))
                self.persist_locked()
            return
        # Without an agent there is nothing new to do with a question already on the list.
        if not ready and any(question.status == 'detected' for question in same):
            return
        if here:
            self.last_text = text
        # A filler or a question without a subject is not asked on its own: it stays in the list with its "Ask" button.
        held = lacks_a_subject(text)
        question = Question(self.next_question, text, time.time(), 'held' if held else 'queued' if ready else 'detected',
                            agent=context.agent if context else 'claude')
        self.next_question += 1
        session.questions[question.id] = question
        # A repeated question shows the answer already in the history, without another query.
        # Only if it came from this same context: another folder or other permissions would give another answer.
        # A "no evidence" counts too, but only for a few minutes: the answer may show up later.
        # The time runs from the real query, not from the last time the question was repeated.
        origin = context.public() if context else None
        known = next((earlier for earlier in reversed(same) if origin and earlier.origin
                      # An answer from before the model could be chosen came from the default one.
                      and {'model': '', **earlier.origin} == origin
                      and (earlier.status == 'answered' or earlier.status == 'no_answer'
                           and question.captured_at - (earlier.checked or 0) < NO_ANSWER_LASTS)), None)
        if known:
            question.status, question.suggestion, question.agent = known.status, known.suggestion, known.agent
            question.translation, question.origin, question.checked = known.translation, origin, known.checked
        elif held:
            pass
        elif ready and not self.has_room_locked():
            question.status, question.note = 'held', t(TOO_MANY)
        elif ready:
            self.asked.append(time.monotonic())
            if here:
                self.message = ''
            self.pending.append((question, session, context))
        elif here:
            self.message = self.missing_locked()
        self.persist_locked()

    def review(self, question, session, context):
        suggestion = tokens = None
        status, note, error_seen, translation = 'error', '', None, ''
        try:
            with self.queries[question.id]:
                reply = self.agents[context.agent].ask(context, question.text)
            # An agent may return the answer alone, without the token count.
            suggestion, tokens, written = reply if isinstance(reply, Reply) else (reply, None, '')
            if not suggestion and written and context.translates:
                translation = redact(written)
            suggestion = shown(suggestion, context)
            if suggestion and context.translates:
                suggestion = {**suggestion, 'lang': context.reply}
                # The card shows the translated question and, below it, the one heard, if it really changed.
                if plain(suggestion['question']) != plain(question.text):
                    suggestion['original'] = question.text
            status = 'answered' if suggestion else 'no_answer'
        except system.Stopped:
            pass  # Its question was deleted.
        except Exception as error:  # An unexpected one leaves this question in error, like any other failure.
            error_seen = error
            status = 'timeout' if isinstance(error, subprocess.TimeoutExpired) else 'error'
            tokens = getattr(error, 'tokens', None)
            # The error of a timeout quotes the whole command, which may carry the question.
            reason = f'TimeoutExpired, {error.timeout:g} s' if status == 'timeout' else cleaned(error)
            if not isinstance(error, (RuntimeError, OSError, subprocess.TimeoutExpired)):
                reason = f'{type(error).__name__}: {reason}'
            system.log(t('Question {id} got no answer: {error}', id=question.id, error=reason))
            if isinstance(error, RuntimeError):
                note = cleaned(error)[:400]  # The card says what happened (missing permission, quota, login) instead of failing silently.
            elif not context.workspace.is_dir():
                note = t('The context folder does not exist.')
            elif isinstance(error, FileNotFoundError) or context.agent not in self.agents:
                note = t(NO_AGENT)  # It was uninstalled while the panel was open.
        finally:
            with self.lock:
                self.reviewing.discard(question.id)
                self.queries.pop(question.id, None)
                session.spend(tokens)
                if question.id in session.questions:
                    question.origin, question.checked = context.public(), time.time()
                    question.status = status
                    question.note = note
                    question.needs_permission = isinstance(error_seen, NeedsPermission)
                    question.translation = translation
                    if isinstance(error_seen, NeedsPermission) and session is self.session:
                        self.message = note
                    question.suggestion = suggestion
                    question.tokens = tokens
                self.persist_locked()

    def close(self):
        self.closed.set()
        with self.lock:
            self.finish_locked(t('Listening stopped.'))
            self.settle_heard_locked(closing=True)
            if self.unsaved:
                self.persist_locked()
        with self.opening:
            pass  # If Meeting Transcriber was being opened, it is left as it was.


def installed(agent):
    """False if its program was moved or uninstalled after it was found."""
    program = getattr(agent, 'executable', None)
    return not program or not os.path.isabs(program) or os.path.isfile(program)
