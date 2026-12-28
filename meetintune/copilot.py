import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .answer import AS_JSON, TIMEOUT, AgentError, explained, instructions_for, parse_object, reason_from, reply_from, request_for, spent
from .context import needs_extensions
from .i18n import t
from .models import LIST_TIMEOUT, lines_of, option
from .system import own_root, run_agent


# Copilot edits files and runs commands if it is allowed to. The deny rules hold only for the query
# and beat any saved permission. Without a terminal, what would ask for approval (like reading outside the folder) is denied.
READ_ONLY = ['--deny-tool', 'shell', '--deny-tool', 'write', '--deny-tool', 'memory', '--deny-url', '*',
             '--disable-builtin-mcps', '--disallow-temp-dir', '--no-ask-user']
# A query only has what it needs to read the folder. Among the other tools there is one that searches every earlier
# conversation of the person, of any project, without asking.
READING = ['--available-tools', 'view', 'glob', 'grep']
# With the permission for hooks and MCP servers the tools of those servers are needed too: only the others are taken away.
NOT_READING = ['--excluded-tools', 'session_store_sql', 'sql', 'web_fetch', 'web_search', 'task', 'run_dynamic_workflow']

# It would approve every tool and trust the folder without asking, whatever the rules of the query say.
ALLOW_ALL = 'COPILOT_ALLOW_ALL'
# With it, a query would start the extensions of the repository: programs, like its hooks.
LOAD_EXTENSIONS = 'GITHUB_COPILOT_PROMPT_MODE_EXTENSIONS'


class Copilot:
    name = 'Copilot'
    # Copilot resumes a conversation but does not copy it: querying it would change it.
    links = False

    def __init__(self, executable, model=None):
        self.executable = executable
        self.model = model

    def models(self, extensions=False):
        # The help of Copilot names every model there is; those of the account only come with a new conversation of its
        # protocol for editors. It opens in a temporary home, without the MCP servers of the person, and nothing is asked.
        with tempfile.TemporaryDirectory(prefix='meetintune-copilot-') as home:
            source = Path(os.environ.get('COPILOT_HOME') or Path.home() / '.copilot').absolute()
            for name in ('config.json', 'providers.json'):  # The account and the providers of the person.
                if (source / name).is_file():
                    try:
                        (Path(home) / name).symlink_to(source / name)
                    except OSError:  # Windows only lets some accounts create links; the copy goes away with the folder.
                        shutil.copyfile(source / name, Path(home) / name)
            empty = Path(home) / 'empty'
            empty.mkdir()
            own_root(empty)
            messages = [{'id': 1, 'method': 'initialize', 'params': {'protocolVersion': 1, 'clientCapabilities': {}}},
                        {'id': 2, 'method': 'session/new', 'params': {'cwd': str(empty), 'mcpServers': []}}]
            run = run_agent([self.executable, '--acp', '--no-auto-update', '--disable-builtin-mcps'],
                            given=''.join(json.dumps({'jsonrpc': '2.0', **message}) + '\n' for message in messages),
                            cwd=empty, timeout=LIST_TIMEOUT, env={**os.environ, 'COPILOT_HOME': home})
        for line in lines_of(run):
            try:
                event = json.loads(line)
            except ValueError:
                continue  # A notice among the messages.
            if isinstance(event, dict) and event.get('id') == 2 and 'result' in event:
                return [option(model['modelId'], model.get('name')) for model in event['result']['models']['availableModels']
                        if (model.get('_meta') or {}).get('copilotEnablement', 'enabled') == 'enabled']
        raise ValueError('Copilot did not give its models')

    def interactive(self, context):
        """Command that opens a conversation to follow up on a question; the opening message goes last."""
        command = [self.executable]
        model = context.model or self.model
        if model:
            command.extend(['--model', model])
        return command + ['--interactive']

    def ask(self, context, question):
        # In a folder Copilot trusts, it loads the hooks and MCP servers of the repository: programs that run as the
        # person, which no deny rule of the query stops.
        needs_extensions(context, 'copilot', self.name)
        never = (ALLOW_ALL,) if 'extensions' in context.allow else (ALLOW_ALL, LOAD_EXTENSIONS)
        environment = {name: value for name, value in os.environ.items() if name.upper() not in never}
        with tempfile.TemporaryDirectory(prefix='meetintune-copilot-') as directory:
            usage = Path(directory) / 'usage.json'
            command = [self.executable, '--prompt', f'{instructions_for(context)}\n{AS_JSON}\n\n{request_for(context, question)}',
                       *READ_ONLY, *(NOT_READING if 'extensions' in context.allow else READING), '--output-format', 'json', '--stream', 'off', '--no-auto-update',
                       '--usage-output-file', str(usage)]
            model = context.model or self.model
            if model:
                command.extend(['--model', model])
            run = run_agent(command, stdin=subprocess.DEVNULL,
                            cwd=context.workspace, timeout=TIMEOUT, env=environment)
            tokens = read_tokens(usage)
        try:
            answer = final_message(run.stdout)
            if run.returncode or not answer:
                raise ValueError(reason_from(run))
            return reply_from(parse_object(answer), question, tokens)
        except (KeyError, TypeError, AttributeError, ValueError) as error:
            raise AgentError(t('Copilot did not answer correctly (code {code}, {error}). '
                               'Check its login with `copilot login`, the model and the selected context.',
                               code=run.returncode, error=explained(error)), tokens) from error


def final_message(events):
    """Text of the final answer among the events, one per line, that Copilot writes."""
    answer = ''
    for line in events.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        data = event.get('data') if isinstance(event, dict) else None
        if isinstance(data, dict) and event.get('type') == 'assistant.message' and data.get('phase') == 'final_answer':
            answer = str(data.get('content') or '')
    return answer


def read_tokens(path):
    try:
        details = json.loads(path.read_text(encoding='utf-8'))['tokenDetails']
        amount = lambda key: (details.get(key) or {}).get('tokenCount')
        # Writing to cache is billed as fresh input; only the cache read goes apart.
        return spent((amount('input') or 0) + (amount('cache_write') or 0), amount('cache_read'), amount('output'))
    except (OSError, KeyError, TypeError, AttributeError, ValueError):
        return None
