import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .context import escaping_link, repository
from .answer import AS_JSON, TIMEOUT, AgentError, NeedsPermission, count, explained, instructions_for, parse_object, reason_from, reply_from, request_for, spent
from .i18n import t
from .models import LIST_TIMEOUT, lines_of, option
from .system import own_root, run_agent


# OpenCode edits, runs commands and reads outside the folder if nothing stops it, and only takes rules from
# settings files. Each query uses a temporary copy of the global settings with these rules
# added; the settings of the user do not change.
DENIED = ('edit', 'shell', 'webfetch', 'websearch', 'subagent', 'skill', 'generate_image', 'external_directory',
          'execute', 'question', 'automation', 'browser')
# The only tools of a query with a folder; without one there is nothing to read on this computer.
LOCAL = ('read', 'glob', 'grep', 'list')
# OpenCode also has tools to create worktrees, move or rename its sessions, make videos… and each version brings more:
# whatever is not named in a rule is denied. The rules that come later win: the files with credentials go after those of the person.
NOTHING_ELSE = {'action': '*', 'resource': '*', 'effect': 'deny'}
CREDENTIALS = [{'action': 'read', 'resource': resource, 'effect': effect}
               for resource, effect in (('*.env', 'deny'), ('*.env.*', 'deny'), ('*.env.example', 'allow'))]
# The query runs as an agent of its own: the permissions the person gave to theirs, as `build`, would win over these rules.
AGENT = 'meetintune'
THEIR_AGENTS = ('agent', 'agents', 'mode', 'modes')
# With the MCP servers of the person, whose tools have any name, only its own are denied.
OWN_TOOLS = ('opencode_*', 'classify', 'generate_video')
# OpenCode searches through another company, and without one it stops to ask which: this one needs no account.
SEARCH = {'provider': 'exa'}
# OpenCode loads both, in this order: the second one wins.
SETTINGS = ('opencode.json', 'opencode.jsonc')
# The context folder may bring its own `opencode.json` and plugins in `.opencode/`, which OpenCode
# would run on start, before applying any rule. A query loads nothing from the folder.
# OpenCode looks at the new name of the variable first and then at the old one: both are set.
WITHOUT_PROJECT_SETTINGS = {'OPENCODE_CONFIG_PROJECT_DISABLE': '1', 'OPENCODE_DISABLE_PROJECT_CONFIG': '1'}
# Variables that would replace the read-only settings with others.
OVERRIDES = ('OPENCODE_CONFIG', 'OPENCODE_CONFIG_CONTENT', 'OPENCODE_CLI_CONFIG_CONTENT', 'OPENCODE_CONFIG_DIR')
# What makes OpenCode run programs of the person. It runs them without asking, so a query only has them with the
# "Hooks and MCP servers" permission of the session. `plugin` is the earlier name of `plugins`.
EXTENSION_KEYS = ('mcp', 'plugin', 'plugins', 'lsp', 'formatter')
EXTENSION_ENTRIES = ('plugin', 'plugins', 'cli.json', 'tui.json')
# The same as a policy, for the ones that do not come from the files of the person, as those of an organization.
WITHOUT_EXTENSIONS = [{'action': action, 'resource': '*', 'effect': 'deny'} for action in ('plugin.use', 'mcp.use')]


def config_folder(environ=None):
    """Where OpenCode keeps the global settings of the person, on every system."""
    environ = os.environ if environ is None else environ
    own = environ.get('OPENCODE_CONFIG_DIR')
    return Path(own) if own else Path(environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'opencode'


def environment(home, inherited=None):
    """Environment of a query: the read-only settings in `home` and nothing from the context folder."""
    inherited = os.environ if inherited is None else inherited
    kept = {name: value for name, value in inherited.items() if name.upper() not in OVERRIDES}
    return {**kept, 'XDG_CONFIG_HOME': home, **WITHOUT_PROJECT_SETTINGS}


def read_only(settings, sources='folder', extensions=False, secrets=False):
    denied = [action for action in DENIED if action != 'websearch' or sources == 'folder'] + [*(LOCAL if sources == 'web' else ())]
    rules = [{'action': action, 'resource': '*', 'effect': 'deny'} for action in denied]
    policies = [{'action': 'tool.use', 'resource': f'{action}:*', 'effect': 'deny'} for action in denied]
    if sources != 'folder':
        rules.append({'action': 'websearch', 'resource': '*', 'effect': 'allow'})
        settings = {'websearch': SEARCH, **settings}
    own = {key: settings[key] if isinstance(settings.get(key), list) else [] for key in ('permissions', 'policies')}
    if extensions:
        if secrets and sources != 'web':  # OpenCode asks before reading an `.env`, and in a query nobody can answer.
            rules.append({'action': 'read', 'resource': '*', 'effect': 'allow'})
        rules += [{'action': action, 'resource': '*', 'effect': 'deny'} for action in OWN_TOOLS]
        if not secrets:
            rules += [rule for rule in CREDENTIALS if rule['effect'] == 'deny']
    else:
        allowed = LOCAL if sources != 'web' else ()
        # `.env.example` is a file like the others: with some reading denied by the person, nothing allows it again.
        limits = any(isinstance(rule, dict) and rule.get('action') in ('read', '*') and rule.get('effect') != 'allow' for rule in own['permissions'])
        rules = [NOTHING_ELSE, *({'action': action, 'resource': '*', 'effect': 'allow'} for action in allowed),
                 # What the person denies is still denied; what they allow does not add tools to a query.
                 *(rule for rule in own['permissions'] if isinstance(rule, dict) and
                   (rule.get('effect') == 'deny' or rule.get('action') in allowed)),
                 *(() if secrets or sources == 'web' else CREDENTIALS if not limits else CREDENTIALS[:2]), *rules]
        own['permissions'] = []
    # Its automations run prompts and commands on a timer: a query does not start the ones that are due.
    permissions = [*own['permissions'], *rules]
    settings = {key: value for key, value in settings.items() if key not in (*THEIR_AGENTS, 'default_agent')}
    return {**settings, 'automations': False, 'permissions': permissions,
            'agents': {AGENT: {'mode': 'primary', 'permissions': permissions}},
            'policies': [*own['policies'], *policies, *([] if extensions else WITHOUT_EXTENSIONS)]}


# A quoted text, a comment, or a comma before closing: what OpenCode accepts and JSON does not.
JSONC = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/|,(?=\s*[}\]])', re.DOTALL)


def without_comments(text):
    """JSON out of JSONC: removes comments and trailing commas without touching what goes between quotes."""
    return JSONC.sub(lambda found: found.group(0) if found.group(0).startswith('"') else '', text)


def bring(entry, target):
    """Leaves a file or folder of the settings of the person in the ones of the query."""
    try:
        target.symlink_to(entry, target_is_directory=entry.is_dir())
    except OSError:  # Windows only lets some accounts create links; the copy goes away with the folder.
        try:
            if entry.is_dir():
                shutil.copytree(entry, target, copy_function=shutil.copyfile)
            else:
                shutil.copyfile(entry, target)
        except OSError:
            pass  # One unreadable entry does not take the rest away.


def prepare(home, source=None, extensions=False, sources='folder', secrets=False):
    """Leaves in `home` the settings of the user (providers, model) with the read-only rules.

    Their MCP servers, plugins and other programs come along only with `extensions`.
    """
    source = config_folder() if source is None else source
    folder = Path(home) / 'opencode'
    folder.mkdir()
    try:
        entries = list(source.iterdir())
    except OSError:
        entries = []  # Without readable global settings, the query uses the OpenCode defaults.
    # In lower case: on macOS and Windows `Plugins` is also the folder OpenCode looks for.
    left_out = (*SETTINGS, *THEIR_AGENTS, *(() if extensions else EXTENSION_ENTRIES))
    for entry in entries:
        if entry.name.lower() not in left_out:
            bring(entry, folder / entry.name)
    found = []
    for name in SETTINGS:
        try:
            settings = json.loads(without_comments((source / name).read_text(encoding='utf-8-sig')))
        except (OSError, ValueError):
            continue
        if isinstance(settings, dict):
            found.append(settings if extensions else {key: value for key, value in settings.items() if key not in EXTENSION_KEYS})
    search = [settings['websearch'] for settings in found if 'websearch' in settings]
    if search:  # The one chosen in a file is not replaced by the default one of the other.
        found = [{**settings, 'websearch': search[-1]} for settings in found]
    # What one file denies, the rules of the panel in the other would allow again: both carry the ones of the two.
    denied = [rule for settings in found if isinstance(settings.get('permissions'), list) for rule in settings['permissions']]
    found = [{**settings, 'permissions': denied} for settings in found]
    # One file for each: OpenCode puts them together its own way.
    for name, settings in zip(SETTINGS, found or [{}]):
        (folder / name).write_text(json.dumps(read_only(settings, sources, extensions, secrets)), encoding='utf-8')


class OpenCode:
    name = 'OpenCode'
    web = True
    # The copy of a conversation only exists in `opencode run`: opening it in the terminal would change it.
    links = False

    def __init__(self, executable, model=None):
        self.executable = executable
        self.model = model

    def models(self, extensions=False):
        with tempfile.TemporaryDirectory(prefix='meetintune-opencode-') as home:
            own_root(home)
            # With the settings of a query, so it lists the providers the query will have.
            prepare(home, extensions=extensions)
            run = run_agent([self.executable, 'models', '--standalone'], stdin=subprocess.DEVNULL,
                            cwd=home, timeout=LIST_TIMEOUT, env=environment(home))
        # `provider/model`: any other line is a message, not a model.
        return [option(line) for line in lines_of(run) if re.fullmatch(r'[^\s/]+/\S+', line)]

    def interactive(self, context):
        """Command that opens a conversation to follow up on a question; the opening message goes last."""
        model = context.model or self.model
        # Only its minimal interface takes a model.
        return [self.executable, *(['mini', '--model', model] if model else []), '--prompt']

    def ask(self, context, question):
        # OpenCode compares the written path and not its target: a link inside the folder lets it read outside.
        # It reads the whole repository the folder belongs to, so the links of all of it count.
        link = None if 'links' in context.allow or context.sources == 'web' else escaping_link(repository(context.workspace))
        if link is not None:
            found = (t('the link "{link}" points outside the folder', link=link) if link
                     else t('the folder is too large to check its links'))
            raise NeedsPermission(t('OpenCode did not run the query: {found} and OpenCode would follow it. To allow it, turn on '
                                    '"Links that leave the folder" in Session permissions, or choose another agent.', found=found))
        with tempfile.TemporaryDirectory(prefix='meetintune-opencode-') as home:
            prepare(home, extensions='extensions' in context.allow, sources=context.sources, secrets='secrets' in context.allow)
            # --standalone: the background service of OpenCode would not see these settings.
            command = [self.executable, 'run', '--standalone', '--format', 'json', '--archived', '--agent', AGENT]
            model = context.model or self.model
            if model:
                command.extend(['--model', model])
            command.append(f'{instructions_for(context)}\n{AS_JSON}\n\n{request_for(context, question)}')
            # OpenCode reads the whole repository that git finds, and the settings of a downloaded one may name the home folder
            # as its root: this is the only root it takes.
            run = run_agent(command, stdin=subprocess.DEVNULL, cwd=context.workspace, timeout=TIMEOUT,
                            env={**environment(home), 'GIT_WORK_TREE': str(context.workspace)})
        text, tokens = read_events(run.stdout)
        try:
            if run.returncode or not text:
                raise ValueError(reason_from(run))
            return reply_from(parse_object(text), question, tokens)
        except (KeyError, TypeError, AttributeError, ValueError) as error:
            raise AgentError(t('OpenCode did not answer correctly (code {code}, {error}). '
                               'Check its provider with `opencode auth login`, the model and the selected context.',
                               code=run.returncode, error=explained(error)), tokens) from error


def read_events(events):
    """Returns the last text of the agent and the tokens added up over all its steps."""
    text, fresh, cached, output, found = '', 0, 0, 0, False
    for line in events.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        part = event.get('part') if isinstance(event, dict) else None
        if not isinstance(part, dict):
            continue
        if event.get('type') == 'text':
            text = str(part.get('text') or '')
        tokens = part.get('tokens') if event.get('type') == 'step_finish' else None
        if isinstance(tokens, dict):
            found = True
            cache = tokens.get('cache') if isinstance(tokens.get('cache'), dict) else {}
            fresh += count(tokens.get('input')) + count(cache.get('write'))
            cached += count(cache.get('read'))
            output += count(tokens.get('output')) + count(tokens.get('reasoning'))
    return text, spent(fresh, cached, output) if found else None
