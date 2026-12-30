"""What changes between macOS, Linux and Windows: where the data lives and how to open what the panel does not draw."""
import os
import platform
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path

from .i18n import N_, t


NAME = 'windows' if sys.platform == 'win32' else 'macos' if sys.platform == 'darwin' else 'linux'
ARCH = 'arm64' if platform.machine().lower() in ('arm64', 'aarch64') else 'x64'
# With the full path: by its name, Windows would look for it first in the folder the panel was opened from.
POWERSHELL = str(Path(os.environ.get('SystemRoot') or 'C:/Windows') / 'System32/WindowsPowerShell/v1.0/powershell.exe')
PROMPT = N_('Select the context folder for Meet in Tune')


def powershell_environment(environ=None):
    """The environment for Windows PowerShell 5.1 without the module path of PowerShell 7.

    Started from PowerShell 7, the panel inherits its PSModulePath, and 5.1 then loads the modules of 7 and fails on
    commands as basic as Add-Type, Expand-Archive or Get-FileHash. Without the variable, 5.1 uses its own.
    """
    environ = dict(os.environ if environ is None else environ)
    for key in [key for key in environ if key.upper() == 'PSMODULEPATH']:
        del environ[key]
    return environ


# Opening a file with it fails if the name is a symbolic link. Windows does not have it.
NO_LINK = getattr(os, 'O_NOFOLLOW', 0)
RUNNING = set()
# Seconds the programs an agent leaves behind have to end on their own once it ended.
LEFT_BEHIND = 1


class Stopped(RuntimeError):
    """The query was stopped on purpose: nobody is waiting for its answer."""


class Query:
    """What the agents started inside `with query:` belong to, so that another thread can stop them and only them."""

    current = threading.local()

    def __init__(self):
        self.lock = threading.Lock()
        self.stopped, self.process = False, None

    def __enter__(self):
        self.current.query = self
        return self

    def __exit__(self, *_error):
        self.current.query = None

    def runs(self, process):
        """Notes the agent to stop, or None if there is none; fails if the query was already stopped."""
        with self.lock:
            if self.stopped:
                raise Stopped('The query was stopped')
            self.process = process

    def ended(self):
        with self.lock:
            self.process = None

    def stop(self):
        with self.lock:
            self.stopped = True
            if self.process:
                stop_tree(self.process)


def run_agent(command, given=None, stdin=None, cwd=None, timeout=None, env=None):
    """Runs an agent and returns its output. On a timeout it stops the agent and every program the agent started.

    `subprocess.run` only stops the first program: an agent launched by a wrapper would keep spending in the background.
    """
    apart = {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP} if NAME == 'windows' else {'start_new_session': True}
    query = getattr(Query.current, 'query', None) or Query()
    query.runs(None)
    # To files without a name and not through pipes: a pipe only ends when every program the agent started closes it, and
    # one left behind would hold back an answer that is already there.
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        with subprocess.Popen(command, stdin=stdin if given is None else subprocess.PIPE, stdout=output, stderr=errors,
                              cwd=cwd, env=env, encoding='utf-8', errors='replace', **apart) as process:
            RUNNING.add(process)
            try:
                query.runs(process)
                process.communicate(given, timeout=timeout)
                query.runs(None)
            except BaseException:
                stop_tree(process)
                raise
            finally:
                RUNNING.discard(process)
                query.ended()
        stop_left_behind(process)
        return subprocess.CompletedProcess(command, process.returncode, written(output), written(errors))


def written(file):
    file.seek(0)
    # A stray byte in the output does not lose the whole answer.
    return file.read().decode('utf-8', 'replace').replace('\r\n', '\n').replace('\r', '\n')


def stop_left_behind(process):
    """Stops what an agent that already ended left running in its group. Windows no longer knows who started it."""
    if NAME == 'windows':
        return
    end = time.monotonic() + LEFT_BEHIND
    try:
        while time.monotonic() < end:
            os.killpg(process.pid, 0)
            time.sleep(.02)
        os.killpg(process.pid, signal.SIGKILL)
    except OSError:
        pass  # Nothing is left.


def stop_tree(process):
    try:
        if NAME == 'windows':
            taskkill = Path(os.environ.get('SystemRoot') or 'C:/Windows') / 'System32/taskkill.exe'
            subprocess.run([str(taskkill), '/T', '/F', '/PID', str(process.pid)], capture_output=True, timeout=10)
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass  # It had already ended.
    process.kill()


def stop_agents():
    """Closing the panel leaves no query running: in their own group, Ctrl+C does not reach the agents."""
    for process in list(RUNNING):
        stop_tree(process)


PREVIOUS = 'Sintonia'  # The data folder before the project was renamed.


def support_folder(name=NAME, home=None, environ=None):
    """Data folder of Meet in Tune: sessions, transcription models and settings.

    Whoever already has the folder with the previous name keeps using it: their sessions and models stay where they are.
    """
    home = Path(home or Path.home())
    environ = os.environ if environ is None else environ
    if name == 'macos':
        base = home / 'Library/Application Support'
    elif name == 'windows':
        # Local and not Roaming: the models weigh hundreds of megabytes and must not travel with the profile.
        base = Path(environ.get('LOCALAPPDATA') or home / 'AppData/Local')
    else:
        base = Path(environ.get('XDG_DATA_HOME') or home / '.local/share')
    return base / PREVIOUS if (base / PREVIOUS).is_dir() else base / 'MeetInTune'


SUPPORT = support_folder()


def install_folders(name=NAME, home=None, environ=None):
    """Folders where installers leave the programs and that may be missing from the PATH of the panel."""
    home = Path(home or Path.home())
    environ = os.environ if environ is None else environ
    if name == 'windows':
        local = Path(environ.get('LOCALAPPDATA') or home / 'AppData/Local')
        return (home / '.local/bin', local / 'Programs/OpenAI/Codex/bin', local / 'agy/bin',
                local / 'Microsoft/WinGet/Links', Path(environ.get('ProgramFiles') or 'C:/Program Files') / 'WinGet/Links',
                home / '.opencode/bin')
    return (home / '.local/bin', home / '.opencode/bin', Path('/opt/homebrew/bin'), Path('/usr/local/bin'),
            Path('/home/linuxbrew/.linuxbrew/bin'))


def saved_path(name=NAME, read=None):
    """Folders of the PATH that Windows keeps in the registry, absolute ones only.

    An installer that adds its folder there (an MSI such as the one of Copilot, winget, Codex) changes only the PATH
    of the terminals opened afterwards, not that of the panel. Reading it again finds the program without restarting.
    """
    if name != 'windows':
        return ()
    if read is None:
        read = read_registry_path
    folders = []
    for value in read():
        for entry in os.path.expandvars(value or '').split(';'):
            entry = entry.strip().strip('"')
            if entry and os.path.isabs(entry):
                folders.append(Path(entry))
    return tuple(folders)


def read_registry_path():
    """The PATH of the user and that of the computer, as the registry holds them."""
    try:
        import winreg
    except ImportError:
        return []
    values = []
    for root, key in ((winreg.HKEY_CURRENT_USER, 'Environment'),
                      (winreg.HKEY_LOCAL_MACHINE, r'SYSTEM\CurrentControlSet\Control\Session Manager\Environment')):
        try:
            with winreg.OpenKey(root, key) as opened:
                values.append(str(winreg.QueryValueEx(opened, 'Path')[0]))
        except OSError:
            continue
    return values


def find_program(program, name=NAME, which=shutil.which, folders=None):
    """Path of an installed program, or None.

    On Windows only an `.exe` counts: a `.cmd` or `.bat` shim goes through `cmd.exe`, which would interpret the
    text of the question again as part of the command. With an `.exe` the arguments arrive as they are.
    """
    file = f'{program}.exe' if name == 'windows' else program
    found = which(file)
    # On Windows the search starts in the folder the panel was opened from: someone else's program may be there.
    if found and os.path.isabs(found):
        return found
    folders = (*install_folders(name), *saved_path(name)) if folders is None else folders
    return next((str(folder / file) for folder in folders if (folder / file).is_file()), None)


def keep_absolute_path(environ=None):
    """Leaves in `PATH` only the absolute folders, for the panel and for every program it starts.

    With "." or an empty entry, a repository could bring its own `git` or `xdg-open` and they would run in its folder.
    """
    environ = os.environ if environ is None else environ
    if environ.get('PATH'):
        entries = environ['PATH'].split(os.pathsep)
        environ['PATH'] = os.pathsep.join(entry for entry in entries if os.path.isabs(entry.strip('"')))
    # Windows looks first in the current folder even when `PATH` does not name it.
    environ['NoDefaultCurrentDirectoryInExePath'] = '1'


def open_url(url):
    """Opens a page in the default browser."""
    if NAME == 'linux' and not any(os.environ.get(name) for name in ('DISPLAY', 'WAYLAND_DISPLAY', 'BROWSER', 'WSL_DISTRO_NAME')):
        return False  # Without a desktop, Python would open a browser of the terminal, and the panel would wait for it to close.
    return webbrowser.open(url)


def own_root(folder):
    """Makes a temporary folder the root of a repository, so that an agent opened in it does not look in the ones above.

    On Linux they are shared: another account could leave there files that make the agent run its programs.
    """
    git = Path(folder) / '.git'
    for name in ('objects', 'refs'):
        (git / name).mkdir(parents=True)
    (git / 'HEAD').write_text('ref: refs/heads/main\n', encoding='utf-8')


def on_path(program):
    """Path of a program of the system. A relative entry of `PATH` would take it from the folder the panel was opened in."""
    return shutil.which(program, path=os.pathsep.join(filter(os.path.isabs, os.get_exec_path())))


# Seconds the folder picker stays open. Whoever left it there did not choose: it counts as cancelled.
PICKING = 900


def choose_folder(name=NAME, run=subprocess.run, which=on_path):
    try:
        return pick_folder(name, run, which)
    except subprocess.TimeoutExpired:
        return ''


def pick_folder(name, run, which):
    """Shows the folder picker of the system and returns the chosen path ('' if it was cancelled).

    Raises OSError if the system offers no picker: the panel then asks to type the path.
    """
    prompt = t(PROMPT)
    if name == 'macos':
        script = ('try\n'
                  f'POSIX path of (choose folder with prompt "{prompt}")\n'
                  'on error number -128\n'
                  'return ""\n'
                  'end try')
        return run(['/usr/bin/osascript', '-e', script], capture_output=True, text=True, timeout=PICKING,
                   check=True).stdout.strip()
    if name == 'windows':
        script = ('Add-Type -AssemblyName System.Windows.Forms; '
                  '[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; '
                  '$dialog = New-Object System.Windows.Forms.FolderBrowserDialog; '
                  f"$dialog.Description = '{prompt}'; "
                  "if ($dialog.ShowDialog() -eq 'OK') { $dialog.SelectedPath }")
        return run([POWERSHELL, '-NoProfile', '-STA', '-Command', script], capture_output=True, text=True,
                   encoding='utf-8', timeout=PICKING, check=True, env=powershell_environment()).stdout.strip()
    for program, arguments in (('zenity', ['--file-selection', '--directory', f'--title={prompt}']),
                               ('kdialog', ['--getexistingdirectory', str(Path.home()), '--title', prompt])):
        executable = which(program)
        if executable:
            # Both return 1 on cancel: it is not an error.
            return run([executable, *arguments], capture_output=True, text=True, timeout=PICKING).stdout.strip()
    # Nobody reads this one: the server answers with its own message.
    raise OSError('This system has no folder picker (zenity or kdialog).')


# Common terminal emulators on Linux and how each one takes the command to run.
TERMINALS = (('x-terminal-emulator', ['-e']), ('gnome-terminal', ['--']), ('konsole', ['-e']),
             ('xfce4-terminal', ['-x']), ('kitty', []), ('alacritty', ['-e']), ('xterm', ['-e']))


def terminal_command(script, name=NAME, which=on_path):
    """Command that opens a terminal window and runs the given script in it (macOS and Linux)."""
    if name == 'macos':
        # macOS opens .command files in Terminal without asking for automation permission.
        return ['/usr/bin/open', str(script)]
    for program, prefix in TERMINALS:
        executable = which(program)
        if executable:
            return [executable, *prefix, str(script)]
    raise OSError('No terminal emulator was found.')


def open_terminal(target, workspace=None, name=NAME):
    """Opens a terminal and returns without waiting for the person to close it.

    On macOS and Linux `target` is the script to run. On Windows it is the full command of the agent, which starts
    in a new console without going through any shell: the arguments reach the program as they are.
    """
    if name == 'windows':
        subprocess.Popen(target, cwd=workspace, creationflags=subprocess.CREATE_NEW_CONSOLE)
    elif name == 'macos':
        subprocess.run(terminal_command(target, name), check=True, capture_output=True, timeout=15)
    else:
        # Several emulators do not return until the window closes: they are left in their own session.
        subprocess.Popen(terminal_command(target, name), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)


def access_key(folder=None):
    """Key the panel asks for on every call: it is created once and stored for your user only.

    It is always the same so the browser that already has it keeps getting in after the panel restarts.
    """
    folder = SUPPORT if folder is None else folder
    file = folder / 'access-key'
    try:
        key = file.read_text().strip()
        if len(key) >= 32 and key.isascii() and key.isprintable():
            return key
    except (OSError, ValueError):  # ValueError: a damaged file. A new key takes its place, and each browser enters again.
        pass
    key = secrets.token_urlsafe(32)
    folder.mkdir(parents=True, exist_ok=True)
    if folder == SUPPORT:
        folder.chmod(0o700)  # It will hold the key and the questions of the meetings: closed from the first start.
    if file.is_symlink():
        file.unlink()  # The key is never written where a link leads.
    with open(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | NO_LINK, 0o600), 'w') as handle:
        handle.write(key)
    file.chmod(0o600)
    return key


def log(text):
    """Writes in the terminal. The panel goes on when the window it was opened from is closed."""
    try:
        print(text, file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass
