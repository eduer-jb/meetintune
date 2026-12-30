import _thread
import argparse
import errno
import os
import signal
import subprocess
import sys
import threading
from pathlib import Path

from . import __version__, i18n
from .antigravity import Antigravity
from .claude import Claude
from .codex import Codex
from .context import AGENTS, Context
from .copilot import Copilot
from .i18n import t
from .meeting import Meeting
from .opencode import OpenCode
from .sessions import ProfileLock, Session, SessionStore
from .system import SUPPORT, access_key, find_program, keep_absolute_path, open_url, stop_agents
from .server import Entry, serve
from .transcriber import Transcriber


# Isolated (-I), Python does not look for modules in the folder where the terminal is: a repository with its own `argparse.py`
# would run as soon as the panel opens there. `-m` does look there first, and `-P` only exists since Python 3.11.
RELAUNCH = 'import sys; sys.path.insert(0, sys.argv.pop(1)); from meetintune.cli import main; main(int(sys.argv.pop(1)))'


def relaunched(arguments):
    """The command that starts the panel again in UTF-8 mode, from this same package however it was started."""
    package = str(Path(__file__).resolve().parent.parent)
    return [sys.executable, '-I', '-X', 'utf8', '-c', RELAUNCH, package, str(os.getpid()), *arguments]


def in_utf8():
    """On Windows, Python reads files and programs with the regional code page unless it runs in UTF-8 mode.

    Sessions, models and agents speak UTF-8: without that mode, "¿Qué?" would arrive broken. The mode is only
    turned on at start, so the panel relaunches itself once with it.
    """
    if sys.platform != 'win32' or sys.flags.utf8_mode:
        return
    try:
        sys.exit(subprocess.run(relaunched(sys.argv[1:])).returncode)
    except KeyboardInterrupt:
        sys.exit(0)


def close_with(process):
    """On Windows, ending the first process from the Task Manager leaves this one open without a window: it closes too."""
    if sys.platform != 'win32':
        return
    import ctypes
    kernel = ctypes.WinDLL('kernel32')
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = kernel.OpenProcess(0x00100000, False, process)  # SYNCHRONIZE: only to wait for its end.

    def wait():
        kernel.WaitForSingleObject(ctypes.c_void_p(handle), 0xFFFFFFFF)
        _thread.interrupt_main()  # Like Ctrl+C.

    if handle:
        threading.Thread(target=wait, daemon=True).start()


def close_on_signals():
    """Closing the terminal window or asking the process to end closes the panel like Ctrl+C, without leftovers."""
    def close(*_signal):
        raise KeyboardInterrupt

    for name in ('SIGTERM', 'SIGHUP'):
        number = getattr(signal, name, None)
        if number and signal.getsignal(number) is signal.SIG_DFL:  # With `nohup`, SIGHUP stays ignored.
            signal.signal(number, close)


def hold_sessions(browser):
    """Reserves the saved sessions for this panel, or tells where they are already open and ends.

    The browser opens at the address alone: one that has the access key gets in, and the page tells any other how to.
    """
    lock = ProfileLock()
    try:
        if lock.take():
            return lock
    except OSError as error:
        print(t('The sessions could not be reserved for this panel: do not open another one with --profile at the same '
                'time. {error}', error=error), file=sys.stderr, flush=True)
        return lock
    address = f'http://127.0.0.1:{lock.port}/' if lock.port else ''
    print(t('Meet in Tune is already open with your saved sessions at {address}', address=address) if address else
          t('Meet in Tune is already open with your saved sessions in another terminal.'))
    print(t('This one was not opened: two panels would erase questions from each other. Use the one that is open, or '
            'close it with Ctrl+C in its terminal and try again.'), flush=True)
    if browser and address:
        open_url(address)
        sys.exit(0)
    sys.exit(1)


def main(first=None):
    """`first`: on Windows, the process that opened this one in UTF-8 mode."""
    keep_absolute_path()
    in_utf8()
    if first:
        close_with(first)
    # The terminal speaks the language of the system; the panel says its own on every request.
    i18n.use(i18n.system_language())
    parser = argparse.ArgumentParser(prog='meetintune', description=t('Local Meet in Tune panel'))
    parser.add_argument('--version', action='version', version=f'Meet in Tune {__version__}')
    parser.add_argument('--workspace', type=Path, help=t('Context folder'))
    parser.add_argument('--agent', choices=AGENTS, help=t('Answering agent'))
    parser.add_argument('--session', help=t('Name or ID of an agent session'))
    parser.add_argument('--project', help=t('Visible name of the session'))
    parser.add_argument('--model', help=t('Claude Code model'))
    parser.add_argument('--codex-model', help=t('Codex model'))
    parser.add_argument('--antigravity-model', help=t('Antigravity model'))
    parser.add_argument('--copilot-model', help=t('Copilot model'))
    parser.add_argument('--opencode-model', help=t('OpenCode model, as provider/model'))
    parser.add_argument('--whisper-model', type=Path,
                        help=t('Your own Whisper model; without this option the panel offers its own'))
    parser.add_argument('--transcript', type=Path, help=t('The _live.jsonl file of a call already in progress'))
    parser.add_argument('--auto-capture', action='store_true', help=t('Use the local Meeting Transcriber API'))
    parser.add_argument('--port', type=int, default=8767)
    parser.add_argument('--open', action='store_true', help=t('Open the default browser'))
    parser.add_argument('--profile', action='store_true', help=t('Load and save the sessions'))
    parser.add_argument('--setup', action='store_true', help=t('Open the panel in a new session'))
    parser.add_argument('--log-phrases', action='store_true',
                        help=t('Print each transcribed phrase to the terminal and whether a question was detected'))
    options = parser.parse_args()

    store = SessionStore() if options.profile or options.setup else None
    lock = hold_sessions(options.open) if store else None
    initial_message = ''
    sessions, active = [], None
    try:
        if store:
            sessions, active = store.read()
            initial_message = store.notice
        if options.workspace:
            context = Context.from_values(options.workspace, options.session, agent=options.agent,
                                          language=i18n.system_language())
            # Same folder, conversation and agent: the saved vocabulary, language or permissions do not make it another one.
            same = lambda saved: saved and (saved.workspace, saved.session, saved.agent) == (context.workspace, context.session, context.agent)
            session = next((item for item in sessions if same(item.context)), None)
            if not session:
                session = Session.new(options.project or context.name, context)
                sessions.append(session)
            active = session.id
        elif options.session:
            parser.error(t('Pass --workspace when using --session.'))
        elif options.setup:
            sessions.append(Session.new(t('New session')))
            active = sessions[-1].id
    except (ValueError, OSError) as error:
        initial_message = ' '.join(filter(None, (initial_message, str(error))))

    def detect():
        agents = {}
        for key, program, adapter, model in (('claude', 'claude', Claude, options.model),
                                             ('codex', 'codex', Codex, options.codex_model),
                                             ('antigravity', 'agy', Antigravity, options.antigravity_model),
                                             ('copilot', 'copilot', Copilot, options.copilot_model),
                                             ('opencode', 'opencode', OpenCode, options.opencode_model)):
            executable = find_program(program)
            if executable:
                agents[key] = adapter(executable, model)
        return agents

    try:
        entry = Entry(access_key())
    except OSError as error:
        parser.exit(1, t('The access key could not be saved in the MeetInTune data folder. {error}', error=error) + '\n')
    transcript = options.transcript.expanduser().resolve() if options.transcript else None
    meeting = Meeting(detect(), sessions, active, store.save if store else None, transcript, options.auto_capture,
                      detect, SUPPORT / 'transcripts.json' if store else None)
    meeting.message = initial_message
    close_on_signals()
    try:
        custom = options.whisper_model.expanduser() if options.whisper_model else None
        with serve(meeting, options.port, Transcriber.local(custom), options.log_phrases, entry.key, entry) as server:
            def link():
                # The code goes after `#`: the browser does not send it in the address, and it works only once.
                # `entry` is the name the panel reads it by.
                return f'http://127.0.0.1:{server.server_port}/#entry={entry.code}'

            entry.announce = lambda: print(t('Link for another browser: {link}', link=link()), flush=True)
            if lock:
                lock.tell(server.server_port)
            print(t('Meet in Tune is available at {link}\nThe link gives your browser the access key of this computer and '
                    'works only once. Press Ctrl+C to close.', link=link()), flush=True)
            try:
                if options.open:
                    open_url(link())
                server.serve_forever()
            finally:
                if lock:
                    lock.tell(None)  # Once the port is free, another program may take it: nobody is sent there.
    except KeyboardInterrupt:
        pass
    except (OSError, OverflowError) as error:  # OverflowError: a port above 65535.
        reason = t('The panel could not be opened on 127.0.0.1:{port}. {error}', port=options.port, error=error)
        if getattr(error, 'errno', None) == errno.EADDRINUSE:
            reason += '\n' + t('That port is in use. If it is another Meet in Tune, use that one or close it first; if it is '
                               'another program, choose another port with --port.')
        parser.exit(1, reason + '\n')
    finally:
        meeting.close()
        stop_agents()

