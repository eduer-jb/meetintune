"""The models the account of the person has in each agent, for the list of the panel.

Reading them asks no question to any model. Without the list of the account there is no list: names the account may not
have would fail in the middle of a meeting.
"""
import json
import subprocess
import threading
import time

# Seconds an agent has to give its list: Antigravity asks for it over the network.
LIST_TIMEOUT = 15
# Seconds a list is reused, and a failed one before asking again: the person may sign in or change the account.
LIST_LASTS, FAILURE_LASTS = 60, 5


def option(model, name=None, more=False):
    return {'id': model, 'name': name if isinstance(name, str) and name.strip() else model, 'more': bool(more)}


def lines_of(run):
    if run.returncode:
        raise ValueError('The agent did not give its models')
    return [line.strip() for line in run.stdout.splitlines() if line.strip()]


def claude_models(output):
    """The answer to the `initialize` request, the one the Agent SDK reads for its list of models."""
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get('type') == 'control_response':
            # `default` is the empty option of the panel.
            return [option(model['value'], model.get('displayName'), model.get('overflow'))
                    for model in event['response']['response']['models'] if model['value'] != 'default']
    raise ValueError('Claude Code did not give its models')


class Catalog:
    """Keeps the list of each agent for a while: the panel asks for it every time it opens."""

    def __init__(self):
        self.lock = threading.Lock()
        self.reading, self.kept = {}, {}

    def read(self, key, agent, extensions=False):
        """`extensions`: the session lets the agent use the plugins of the person, which may bring their own models."""
        place = (key, extensions)
        with self.lock:
            reading = self.reading.setdefault(place, threading.Lock())
        with reading:  # Two tabs do not start the same agent twice.
            kept = self.kept.get(place)
            if kept and time.monotonic() < kept[0]:
                return kept[1]
            try:
                found = {}
                for model in agent.models(extensions):
                    name = model['id']
                    if isinstance(name, str) and name.strip() and name.isprintable() and not name.startswith('-'):
                        found.setdefault(name, model)
                models, listed = list(found.values()), bool(found)
            except (OSError, subprocess.SubprocessError, KeyError, TypeError, AttributeError, ValueError):
                models, listed = [], False
            result = {'agent': key, 'models': models, 'listed': listed}
            self.kept[place] = (time.monotonic() + (LIST_LASTS if listed else FAILURE_LASTS), result)
            return result
