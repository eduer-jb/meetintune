import json
import os
import tempfile

from .answer import SCHEMA, SECRET_FILES, TIMEOUT, AgentError, cleaned, count, explained, instructions_for, parse_object, reason_from, reply_from, request_for, spent
from .i18n import t
from .models import LIST_TIMEOUT, claude_models
from .system import own_root, run_agent


# Tools by the sources of the session. The web is the search engine alone: without WebFetch the agent cannot
# open an address built with content from the folder.
TOOLS = {'folder': 'Read,Glob,Grep', 'both': 'Read,Glob,Grep,WebSearch', 'web': 'WebSearch'}

# Denies reading and searching inside secret files, even when they are in the context folder.
NO_SECRET_FILES = {'permissions': {'deny': [f'Read({pattern})' for pattern in SECRET_FILES]}}
# On its own, Claude Code adds to each query the branch, the name set in git and the latest commits of the folder.
NO_GIT = {'includeGitInstructions': False}


def environment():
    return {name: value for name, value in os.environ.items() if name != 'CLAUDECODE'}


class Claude:
    name = 'Claude Code'
    web = True

    def __init__(self, executable, model=None):
        self.executable = executable
        self.model = model

    def models(self, extensions=False):
        # There is no command for the list: this is the first message of the Agent SDK, with no question behind it.
        command = [self.executable, '-p', '--no-session-persistence', '--restricted', '--strict-mcp-config', '--tools', '',
                   '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose']
        request = {'type': 'control_request', 'request_id': '1', 'request': {'subtype': 'initialize'}}
        with tempfile.TemporaryDirectory(prefix='meetintune-models-') as empty:
            own_root(empty)
            run = run_agent(command, given=json.dumps(request) + '\n', cwd=empty, timeout=LIST_TIMEOUT, env=environment())
        return claude_models(run.stdout)

    def interactive(self, context):
        """Command that opens a conversation to follow up on a question; the opening message goes last."""
        # The first message carries text from the meeting: the conversation asks for approval of each action, even
        # if the settings of the person approve them on their own. It can be changed inside the conversation.
        command = [self.executable, '--permission-mode', 'default']
        if context.session:
            command.extend(['--resume', context.session, '--fork-session'])
        model = context.model or self.model
        if model:
            command.extend(['--model', model])
        return command

    def ask(self, context, question):
        command = [self.executable, '-p', '--no-session-persistence', '--restricted',
                   '--strict-mcp-config', '--permission-mode', 'dontAsk', '--permission-prompts', 'none',
                   '--tools', TOOLS.get(context.sources, TOOLS['folder']), '--no-chrome', '--effort', 'low',
                   '--max-turns', '20', '--output-format', 'json',
                   '--json-schema', json.dumps(SCHEMA), '--append-system-prompt', instructions_for(context)]
        command.extend(['--settings', json.dumps(NO_GIT if 'secrets' in context.allow else {**NO_GIT, **NO_SECRET_FILES})])
        if context.sources != 'folder':
            # In dontAsk mode the search is denied unless it is allowed explicitly.
            command.append('--allowedTools=WebSearch')
        if context.session:
            command.extend(['--resume', context.session, '--fork-session'])
        model = context.model or self.model
        if model:
            command.extend(['--model', model])
        run = run_agent(command, given=request_for(context, question),
                        cwd=context.workspace, timeout=TIMEOUT, env=environment())
        response = tokens = None
        try:
            try:
                response = json.loads(run.stdout)
            except ValueError:  # It failed before writing its result: the reason is among its errors.
                raise ValueError(reason_from(run) or cleaned(' '.join(run.stdout.split()))[:200]) from None
            tokens = read_tokens(response)
            if run.returncode or response.get('is_error'):
                # With an error, `result` says it in words: an expired login, the usage limit.
                raise ValueError(cleaned(response.get('result') or '')[:200] or reason_from(run))
            output = response.get('structured_output')
            # Without it, the answer may still be in the text of the result.
            return reply_from(output if isinstance(output, dict) else parse_object(str(response.get('result') or '')), question, tokens)
        except (KeyError, TypeError, AttributeError, ValueError) as error:
            reason = response.get('subtype') if isinstance(response, dict) else None
            raise AgentError(t('Claude Code did not answer correctly ({reason}, code {code}, {error}). '
                               'Check its login, the model and the selected context.', reason=reason or t('invalid output'),
                               code=run.returncode, error=explained(error)), tokens) from error


def read_tokens(response):
    usage = response.get('usage') if isinstance(response, dict) else None
    if not isinstance(usage, dict):
        return None
    # Writing to cache is billed as fresh input; only the cache read goes apart.
    fresh = count(usage.get('input_tokens')) + count(usage.get('cache_creation_input_tokens'))
    return spent(fresh, usage.get('cache_read_input_tokens'), usage.get('output_tokens'))
