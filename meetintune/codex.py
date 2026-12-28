import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from .answer import SCHEMA, SECRET_FILES, TIMEOUT, AgentError, count, explained, instructions_for, reason_from, reply_from, request_for, spent
from .i18n import t
from .models import LIST_TIMEOUT, lines_of, option
from .system import own_root, run_agent


# Codex sometimes answers show=false without opening any file; with this line it searches before giving up.
SEARCH_FIRST = ('Before setting show=false run at least one search in the folder (for example `rg`) with the '
                'words of the question and their translations, and read the most related file.')

# Codex searches the web unless told otherwise, and that search runs at OpenAI: no rule of the sandbox stops it.
# With the folder it reads an index of pages: opening a live address built with content from the folder would take
# that content out. Without a folder there is nothing to take out, and live results are more recent.
WEB_SEARCH = {'folder': 'disabled', 'both': 'cached', 'web': 'live'}
# They reach accounts, pages and programs of the person outside the sandbox, or do more than read.
OUTSIDE_TOOLS = ('apps', 'plugins', 'browser_use', 'browser_use_external', 'in_app_browser', 'computer_use',
                 'remote_plugin', 'image_generation', 'hooks')
# Without a folder there is nothing to read on this computer.
LOCAL_TOOLS = ('shell_tool', 'unified_exec', 'view_image')
# Codex refuses to start with the name of a tool its version does not have.
UNKNOWN_TOOL = re.compile(r'unknown configuration field `features\.(\w+)`')


# Outside the home folder there are also files unrelated to the project: temporary ones, other disks and what
# accounts share. Denying the whole disk does not work: Codex needs to read the system programs to search.
SHARED = ('/tmp', '/private/tmp', '/var/tmp', '/Volumes', '/Users/Shared', '/mnt', '/media', '/run/media')


def outside():
    """Folders of this computer a query does not read, except the part that is the context folder."""
    folders = [Path.home(), Path(tempfile.gettempdir()), *(Path(folder) for folder in SHARED)]
    # A home folder may be a link to another disk: both the link and the real folder are denied.
    return list(dict.fromkeys(place for folder in folders if folder.is_dir() for place in (folder, folder.resolve())))


def permissions(context, denied=None):
    """Codex permission profile for a query, in TOML: read only and the context folder only.

    The `read-only` mode of Codex prevents writing, but lets it read the whole disk. This profile also denies the
    home folder and the others in `outside`, except the context folder, and without the session permission, the
    secret files.
    """
    folder = Path(context.workspace)
    inside = {'"."': '"read"'}
    if 'secrets' not in context.allow:
        inside.update({json.dumps(pattern): '"deny"' for pattern in SECRET_FILES})
    rules = {'":workspace_roots"': '{' + ', '.join(f'{key}={value}' for key, value in inside.items()) + '}'}
    # A folder that is the context or lies inside it is not denied: with "Broad folder" it may be the home folder.
    apart = [place for place in (outside() if denied is None else denied)
             if not any(folder == real or folder in real.parents for real in (place, place.resolve()))]
    rules = {**{json.dumps(str(place)): '"deny"' for place in apart}, **rules}
    return '{extends=":read-only", filesystem={' + ', '.join(f'{key}={value}' for key, value in rules.items()) + '}}'


class Codex:
    name = 'Codex'
    web = True
    effort = 'medium'

    def __init__(self, executable, model=None):
        self.executable = executable
        self.model = model

    def models(self, extensions=False):
        with tempfile.TemporaryDirectory(prefix='meetintune-models-') as empty:
            own_root(empty)
            run = run_agent([self.executable, 'debug', 'models'], stdin=subprocess.DEVNULL, cwd=empty, timeout=LIST_TIMEOUT)
        given = json.loads('\n'.join(lines_of(run)))['models']
        # Without a connection Codex gives every model of the program and says nothing: those of the account are the ones
        # it keeps in its cache.
        cache = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex') / 'models_cache.json'
        kept = json.loads(cache.read_text(encoding='utf-8'))['models']
        if {model['slug'] for model in given} != {model['slug'] for model in kept}:
            raise ValueError('Codex did not give the models of the account')
        # It also describes the models it keeps for itself: only these are in its own menu.
        found = [model for model in given if model.get('visibility') == 'list']
        return [option(model['slug'], model.get('display_name')) for model in sorted(found, key=lambda model: model.get('priority') or 0)]

    def interactive(self, context):
        """Command that opens a conversation to follow up on a question; the opening message goes last."""
        command = [self.executable]
        if context.session:
            command.extend(['fork', context.session])
        # The first message carries text from the meeting: the conversation starts read-only and asks for approval
        # of the rest, even if the settings of the person say otherwise. It can be changed inside it.
        command.extend(['-s', 'read-only', '-a', 'on-request'])
        model = context.model or self.model
        if model:
            command.extend(['-m', model])
        return command

    def ask(self, context, question):
        with tempfile.TemporaryDirectory(prefix='meetintune-codex-') as directory:
            schema = Path(directory) / 'schema.json'
            answer = Path(directory) / 'answer.json'
            schema.write_text(json.dumps(SCHEMA), encoding='utf-8')
            command = [self.executable, 'exec']
            if context.session:
                # fork queries a copy of the session; --ephemeral keeps that copy from being saved.
                command.extend(['fork', context.session])
            # --json writes the events of the query to the output; the token count comes from there.
            # --ignore-user-config: a `sandbox_mode` in the global settings would override the permission profile, and
            # its MCP servers and hooks ask for approvals a query with nobody in front of it cannot give.
            command.extend(['--json', '--skip-git-repo-check', '--ephemeral', '--ignore-user-config', '--ignore-rules',
                            '-c', 'default_permissions="meetintune"', '-c', f'permissions.meetintune={permissions(context)}',
                            '-c', 'approval_policy="never"',
                            # Its commands do not see the keys the terminal of the panel may have in its variables.
                            '-c', 'shell_environment_policy.inherit="core"',
                            '-c', f'model_reasoning_effort="{self.effort}"',
                            '-c', f'web_search="{WEB_SEARCH.get(context.sources, "disabled")}"',
                            '--output-schema', str(schema), '-o', str(answer)])
            model = context.model or self.model
            if model:
                command.extend(['-m', model])
            tools = OUTSIDE_TOOLS + (LOCAL_TOOLS if context.sources == 'web' else ())
            instructions = instructions_for(context) + ('' if context.sources == 'web' else f'\n{SEARCH_FIRST}')
            while True:
                off = [part for tool in tools for part in ('-c', f'features.{tool}=false')]
                run = run_agent([*command, *off, '-'], given=f'{instructions}\n\n{request_for(context, question)}',
                                cwd=context.workspace, timeout=TIMEOUT)
                unknown = UNKNOWN_TOOL.search(run.stderr or '') if run.returncode and not run.stdout.strip() else None
                if not unknown or unknown.group(1) not in tools:
                    break
                # A tool this version does not have needs no turning off; it stopped before making the query,
                # so it wrote no event: once there are events, that text could come from what the agent read.
                tools = tuple(tool for tool in tools if tool != unknown.group(1))
            tokens = read_tokens(run.stdout)
            try:
                if run.returncode or not answer.is_file():
                    raise ValueError(reason_from(run))
                # Codex writes in UTF-8 whatever the language of the system.
                return reply_from(json.loads(answer.read_text(encoding='utf-8')), question, tokens)
            except (OSError, KeyError, TypeError, AttributeError, ValueError) as error:
                raise AgentError(t('Codex did not answer correctly (code {code}, {error}). '
                                   'Check its login, the model and the selected context.',
                                   code=run.returncode, error=explained(error)), tokens) from error


def read_tokens(events):
    fresh = cached = output = 0
    found = False
    for line in events.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        usage = event.get('usage') if isinstance(event, dict) and event.get('type') == 'turn.completed' else None
        if isinstance(usage, dict):
            found = True
            hit = count(usage.get('cached_input_tokens'))
            cached += hit
            fresh += max(0, count(usage.get('input_tokens')) - hit)  # input_tokens already includes the cache read.
            output += count(usage.get('output_tokens'))
    return spent(fresh, cached, output) if found else None
