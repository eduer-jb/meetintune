import json
import os
import re
import stat
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .answer import NeedsPermission
from .i18n import t
from .system import NAME, SUPPORT, choose_folder  # noqa: F401 (the server imports it from here)


AGENTS = ('claude', 'codex', 'antigravity', 'copilot', 'opencode')
MAX_VOCABULARY = 400
MAX_PROJECTS = 30
MAX_MODEL = 200
# Meeting language: it sets the transcription, the question detector and the language of the answer.
LANGUAGES = ('es', 'en', 'auto')
# Where the agent gets the answer from: the folder only, the folder and web searches, or the web only.
SOURCES = ('folder', 'both', 'web')
# Without a context folder the agent works in an empty folder: there are no files it can read.
EMPTY = SUPPORT / 'web'

# Permissions the person grants per session. Off by default: the panel says which one is needed instead of
# blocking with no way out.
# Reply language: that of the meeting or a fixed one, to read in Spanish a meeting in English (or the other way round).
REPLIES = ('same', 'es', 'en')
PERMISSIONS = ('secrets', 'links', 'extensions', 'broad')
# Limit when checking links: a larger folder cannot be checked in time before each query.
MAX_ENTRIES = 300_000
LINK_CHECKS = {}
# The settings of a repository are far smaller.
MAX_SETTINGS = 1_000_000
WORKTREE = re.compile(r'(?im)(?:^|\])[^\S\n]*worktree[^\S\n]*=([^\n]*)')


# Files with which a repository tells an agent to run programs: hooks, plugins, and MCP and language servers.
HOOK_SETTINGS = ('.github/copilot/settings.json', '.github/copilot/settings.local.json',
                 '.claude/settings.json', '.claude/settings.local.json')
HOOK_KEYS = ('hooks', 'mcpServers', 'enabledPlugins', 'extraKnownMarketplaces')
# Each agent reads its own files; the ones in HOOK_SETTINGS only count for Copilot, and with one of HOOK_KEYS.
BROUGHT = {
    # Copilot also reads the hooks in the subfolders of its folder.
    'copilot': ('.github/hooks/*.[jJ][sS][oO][nN]', '.github/hooks/*/*', '.github/extensions/*/*', '.mcp.json', '.github/mcp.json', '.github/lsp.json'),
    'antigravity': tuple(f'{folder}/{name}' for folder in ('.agents', '.agent', '_agents', '_agent')
                         for name in ('hooks.json', 'mcp_config.json', 'plugins.json', 'plugins/*')),
}


def readable(text):
    """The text without halves of a character, as `\\ud83d` alone: they cannot be written to disk or sent to an agent."""
    return text.encode('utf-16', 'surrogatepass').decode('utf-16', 'replace')


def small_text(path):
    """Text of an ordinary file. Reading a pipe would never end, and a huge file would fill the memory: an archive can bring both."""
    about = path.stat()
    if not stat.S_ISREG(about.st_mode) or about.st_size > MAX_SETTINGS:
        raise ValueError(f'{path.name} is not an ordinary file')
    return path.read_text(encoding='utf-8')


def is_data(git, shared=None):
    """Whether the folder `git` has what git asks of a repository; the objects of a worktree are in the `shared` one."""
    shared = shared or git
    # Git does not accept a `HEAD` that is a link, unless it points to a branch, nor folders it cannot enter.
    return (not (git / 'HEAD').is_symlink() and bool(re.match(r'ref: refs/\S|[0-9a-f]{40}', small_text(git / 'HEAD')))
            and all((shared / name).is_dir() and os.access(shared / name, os.X_OK) for name in ('objects', 'refs')))


def on_this_computer(path):
    """The path a repository names. On Windows, just looking at one such as `//server/x` sends that server the login of the person."""
    if re.match(r'[\\/]{2}', path):
        raise ValueError('It names another computer')
    return path


def other_roots(git):
    """The folders that the settings in `git` name as a root, in any section: which one counts is for git to say."""
    texts = [small_text(git / name) for name in ('config', 'config.worktree') if os.path.lexists(git / name)]
    return [on_this_computer(found.strip().strip('"')) for text in texts for found in WORKTREE.findall(text)]


def is_a_root(git):
    """Whether git takes `git` for the data of a repository whose root is the folder it is in.

    An empty one, a half made one, or one that names another folder as its root (`core.worktree`) does not end the search of git,
    nor that of Copilot: they go on to the folders above. A downloaded archive can bring any of them.
    """
    try:
        if git.is_dir():
            return is_data(git) and not os.path.lexists(git / 'commondir') and not other_roots(git)
        # A worktree or a submodule keeps its data in another folder, which names this one too.
        found = re.fullmatch(r'gitdir: ([^\n]+)\s*', small_text(git))
        data = git.parent / on_this_computer(found.group(1)) if found else git
        if (data / 'gitdir').is_file():
            back = data / on_this_computer(small_text(data / 'gitdir').strip())
            return (os.path.realpath(back) == os.path.realpath(git) and not other_roots(data)
                    and is_data(data, data / on_this_computer(small_text(data / 'commondir').strip())))
        named = other_roots(data)
        return (bool(named) and all(os.path.realpath(data / name) == os.path.realpath(git.parent) for name in named)
                and is_data(data))
    except (OSError, ValueError):
        return False


def repository(workspace):
    """Root of the repository the folder belongs to; the folder itself if it is in none."""
    root = folder = Path(workspace)
    for place in (folder, *folder.parents):
        if (place / '.git').exists():
            root = place
            if is_a_root(place / '.git'):
                break
    return root


def brought_extensions(workspace, agent='copilot'):
    """First file that brings programs for `agent`, from the folder up to the root of its repository; None if none.

    An agent that loads them runs programs chosen by whoever wrote the repository, before any read-only rule applies.
    """
    folder, root = Path(workspace), repository(workspace)
    # The agent looks for its settings in every folder between the two, not only at both ends.
    for base in (place for place in (folder, *folder.parents) if place == root or root in place.parents):
        for pattern in BROUGHT[agent]:
            try:
                if any(base.glob(pattern)):
                    return pattern.split('/*')[0]
            except OSError:
                return pattern  # Unreadable here does not mean the agent cannot read it.
        for name in HOOK_SETTINGS if agent == 'copilot' else ():
            try:
                settings = json.loads(small_text(base / name))
            except FileNotFoundError:
                continue
            except (OSError, ValueError):
                return name
            if isinstance(settings, dict) and any(settings.get(key) for key in HOOK_KEYS):
                return name
    return None


def needs_extensions(context, agent, name):
    """Asks for the session permission when the folder brings programs that `agent` could run."""
    found = None if 'extensions' in context.allow or context.sources == 'web' else brought_extensions(context.workspace, agent)
    if found:
        raise NeedsPermission(t('{agent} did not run the query: the folder brings hooks or MCP servers in "{found}" and '
                                '{agent} could run them. To allow it, turn on "Hooks and MCP servers" in Session '
                                'permissions, or choose another agent.', agent=name, found=found))


def leads_outside(link, root, name=None):
    """Whether a link of the folder leads out of it. On Windows it is read and not followed: following one to a server signs in to it."""
    if (name or NAME) != 'windows':
        target = os.path.realpath(link)
    else:
        # The links it may go through are in the folder too, so each one is checked on its own.
        try:
            written = os.readlink(link)
        except OSError:
            return True
        written = written[4:] if re.match(r'\\\\\?\\[A-Za-z]:', written) else written
        target = os.path.normpath(os.path.join(os.path.dirname(link), written))
    inside = os.path.normcase(root)
    if os.path.normcase(target) == inside or os.path.normcase(target).startswith(inside + os.sep):
        return False
    if (name or NAME) != 'windows' or target.startswith('\\\\'):
        return True
    # The same folder may be written in its short form (C:\Users\ANAMAR~1): from the disk down, so nothing past the folder is opened.
    try:
        return not any(os.path.samefile(above, root) for above in [*reversed(Path(target).parents), target])
    except OSError:
        return True


def escaping_link(workspace, ttl=None):
    """First symbolic link of the folder that points outside it; None if there is none; '' if it is too large.

    Some agents compare the written path and not its target: a link inside the folder lets them read outside.
    """
    # The check repeats on every query; only a folder that is slow to walk reuses the result for a moment.
    known = LINK_CHECKS.get(workspace)
    if known and time.monotonic() - known[0] < (known[2] if ttl is None else ttl):
        return known[1]
    began = time.monotonic()
    root, found, seen, pending = os.path.realpath(workspace), None, 0, [str(workspace)]
    while pending and found is None:
        folder = pending.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            # An archive can bring a folder that cannot be listed but can be entered: a link in it is followed by its name.
            if NAME != 'windows' and os.access(folder, os.X_OK):
                found = os.path.relpath(folder, workspace).replace(os.sep, '/')
            continue
        for entry in entries:
            seen += 1
            # On Windows a directory junction leads outside just like a symbolic link.
            if entry.is_symlink() or getattr(entry, 'is_junction', bool)():
                if leads_outside(entry.path, root):
                    found = os.path.relpath(entry.path, workspace).replace(os.sep, '/')
                    break
            elif entry.is_dir(follow_symlinks=False):
                pending.append(entry.path)
        if seen > MAX_ENTRIES:
            found = ''
    LINK_CHECKS[workspace] = (time.monotonic(), found, min(60, 20 * (time.monotonic() - began)))
    return found


# System folders of macOS, Linux and Windows: settings, programs and data of other accounts.
SYSTEM = tuple(Path(folder) for folder in (
    '/etc', '/private/etc', '/System', '/Library', '/usr', '/bin', '/sbin', '/private/var/db', '/private/var/root',
    '/root', '/boot', '/proc', '/sys', '/dev', '/var/lib', '/var/log',
    os.environ.get('SystemRoot') or 'C:/Windows', os.environ.get('ProgramData') or 'C:/ProgramData',
    os.environ.get('ProgramFiles') or 'C:/Program Files', os.environ.get('ProgramFiles(x86)') or 'C:/Program Files (x86)'))
# Where other disks are mounted and where the temporary files of every program live: their subfolders are fine, they are not.
SHARED = tuple(Path(folder) for folder in (
    '/Volumes', '/mnt', '/media', '/run/media', '/tmp', '/private/tmp', '/var/tmp', '/private/var/folders'))
# Inside the home folder: settings and keys of each system (besides the ones that start with a dot).
PRIVATE = ('library', 'appdata')


def identity(folder):
    """What tells a folder apart on disk, however it is written (`/USERS` is `/Users` on macOS)."""
    try:
        found = os.stat(folder)
    except OSError:
        return folder
    return found.st_dev, found.st_ino


def beyond_a_project(path, home):
    """The whole home folder, the disk, and the folders of settings and keys (~/.ssh, ~/Library, /etc)."""
    chain = [identity(folder) for folder in (path, *path.parents)]
    if path == Path(path.anchor) or chain[0] in [identity(folder) for folder in (home, *home.parents)]:
        return True
    if identity(home) in chain:
        first = path.parts[-chain.index(identity(home))]
        return first.startswith('.') or first.lower() in PRIVATE
    if chain[0] in [identity(folder) for folder in (*SHARED, Path(tempfile.gettempdir()))]:
        return True
    # A system folder, what is inside it, or one that contains it (`/private` contains `/private/etc`).
    return any(identity(folder) in chain or chain[0] in [identity(parent) for parent in folder.parents]
               for folder in SYSTEM)


# Characters of a folder path that Windows does not let a program start in.
LONGEST = 258


def unquoted(path):
    """The path without the quotes around it that the file explorer of Windows adds when copying it."""
    path = path.strip()
    return path[1:-1] if len(path) > 2 and path[0] == path[-1] and path[0] in '"\'' else path


def check_speech(language, vocabulary):
    if vocabulary is not None and not isinstance(vocabulary, str):
        raise ValueError(t('Write the vocabulary as text, with the terms separated by commas.'))
    if language is not None and language not in LANGUAGES:
        raise ValueError(t('Choose Spanish, English or automatic as the language.'))


def clean_vocabulary(vocabulary):
    return ' '.join(readable(vocabulary or '').split())[:MAX_VOCABULARY]


@dataclass(frozen=True)
class Context:
    workspace: Path
    session: Optional[str] = None
    name: Optional[str] = None
    agent: str = 'claude'
    vocabulary: str = ''
    language: str = 'es'
    sources: str = 'folder'
    allow: tuple = ()
    reply: str = 'same'
    # Model of the agent; empty, the one given in the terminal or the default of the agent.
    model: str = ''
    # With "Web only", the folder the form gets back on leaving it. It is only kept: no agent receives it.
    resting: str = ''

    @classmethod
    def from_values(cls, workspace, session=None, name=None, agent=None, vocabulary=None, language=None,
                    sources=None, empty=EMPTY, allow=None, reply=None, model=None):
        if reply is not None and reply not in REPLIES:
            raise ValueError(t('Choose the reply language: same as the meeting, Spanish or English.'))
        if allow is not None and (not isinstance(allow, (list, tuple)) or any(key not in PERMISSIONS for key in allow)):
            raise ValueError(t('Unknown session permission.'))
        allow = tuple(key for key in PERMISSIONS if key in (allow or ()))
        if sources is not None and sources not in SOURCES:
            raise ValueError(t('Choose where the answer comes from: the folder, the folder and the web, or the web only.'))
        sources, resting = sources or SOURCES[0], ''
        if sources == 'web':
            if session:
                raise ValueError(t('A linked conversation needs a context folder.'))
            empty.mkdir(parents=True, exist_ok=True)
            resting = str(workspace).strip() if isinstance(workspace, (str, Path)) else ''
            workspace, name = empty, 'web'
        if not isinstance(workspace, (str, Path)) or not str(workspace).strip():
            raise ValueError(t('Choose a context folder.'))
        if isinstance(workspace, str):
            workspace = unquoted(workspace)
            if NAME == 'windows' and len(workspace) >= LONGEST:
                raise ValueError(t('That path is too long for the programs of Windows. Choose a folder with a shorter path.'))
        try:
            path = Path(workspace).expanduser().resolve()
            found = path.is_dir()
        except (OSError, RuntimeError, ValueError):  # `~nobody`, a path too long or one with a null character.
            found = False
        if not found:
            raise ValueError(t('The context folder does not exist.'))
        home = Path.home().resolve()
        if sources != 'web' and 'broad' not in allow and beyond_a_project(path, home):
            # The whole home folder includes keys, sessions and documents unrelated to the project.
            raise ValueError(t('That folder is your whole home folder, the disk or a system folder: the agent '
                               'could read keys and documents unrelated to the project. To use it, turn on "Broad folder" '
                               'in Session permissions.'))
        if session is not None and (not isinstance(session, str) or len(session) > 240 or session.lstrip().startswith('-')):
            raise ValueError(t('Use the name or ID of an agent session.'))
        # The name goes to the agent as an argument: it cannot pass for an option. Each agent has its own names.
        model = model.strip() if isinstance(model, str) else model
        if model and (not isinstance(model, str) or len(model) > MAX_MODEL or model.startswith('-') or not model.isprintable()):
            raise ValueError(t('Write the name of the model as the agent gives it.'))
        if agent is not None and agent not in AGENTS:
            raise ValueError(t('Choose one of the agents in the panel.'))
        check_speech(language, vocabulary)
        session_name = readable(session.strip()) if session else ''
        return cls(path, session_name or None, name or path.name, agent or AGENTS[0], clean_vocabulary(vocabulary),
                   language or LANGUAGES[0], sources, allow, reply or REPLIES[0], model or '', resting)

    def public(self):
        return {'workspace': '' if self.sources == 'web' else str(self.workspace), 'session': self.session or '',
                'project': self.name, 'agent': self.agent, 'vocabulary': self.vocabulary, 'language': self.language,
                'sources': self.sources, 'allow': list(self.allow), 'reply': self.reply, 'model': self.model}

    def stored(self):
        """What the form and the disk keep: `public()`, which tells whether two answers share a context, plus the folder at rest."""
        return {**self.public(), 'workspace': self.resting} if self.sources == 'web' else self.public()

    @property
    def translates(self):
        """The answer is asked for in a fixed language other than that of the meeting."""
        return self.reply != 'same' and self.reply != self.language

    def projects(self):
        """Main subfolders of the context, without the working copies `<project>-<branch>`.

        With many copies of a repository, a search over the whole folder takes too long
        and returns the same file repeated: the agent receives this list to choose where to search.
        """
        if self.sources == 'web':
            return []
        try:
            # Without following links: on Windows, one of the folder may lead to a server, and looking at it connects to it.
            with os.scandir(self.workspace) as entries:
                names = sorted(entry.name for entry in entries
                               if entry.is_dir(follow_symlinks=False) and not entry.name.startswith('.'))
        except OSError:
            return []
        if len(names) <= MAX_PROJECTS:
            return []
        main = [name for name in names if not any(name.startswith(other + '-') for other in names if other != name)]
        return main[:MAX_PROJECTS]
