"""Finds the files related to a question, for an agent that can read files but not search among them."""
import fnmatch
import math
import os
import re
import time
import unicodedata
from collections import Counter

from .answer import SECRET_FILES, redact
from .questions import EMPTY_WORDS


# Copies of other people's code and generated files: they fill the results and rarely answer a question.
SKIPPED = frozenset('_site node_modules vendor bower_components dist build out target coverage __pycache__ venv env tmp log logs'.split())
SECONDS = 4
MAX_FILES = 20_000
MAX_BYTES = 200_000
SHOWN_FILES = 25
SHOWN_LINES = 3
# Enough to choose what to open; each query pays for this text.
MAX_TEXT = 12_000
# A name with a line break would write lines of its own in the message for the agent.
CONTROL = re.compile(r'[\x00-\x1f\x7f-\x9f\u2028\u2029]')
MARKS = re.compile(r'[\u0300-\u036f]')
SECRETS = tuple(pattern.replace('**/', '*/').lower() for pattern in SECRET_FILES)


def plain(text):
    """In lower case and without accents, so that a question finds a word however each one is written."""
    return text.lower() if text.isascii() else MARKS.sub('', unicodedata.normalize('NFD', text.casefold()))


def stems(question):
    """The start of each word that names something: "retries" also finds `retry` and "webhooks" finds `Webhook`."""
    words = re.findall(r'[a-z0-9]+', plain(question))
    return list(dict.fromkeys(word[:max(4, round(len(word) * .6))] for word in words if len(word) > 2 and word not in EMPTY_WORDS))


def is_secret(name):
    return any(fnmatch.fnmatchcase(f'/{name.lower()}', pattern) for pattern in SECRETS)


def files(folder, secrets, deadline):
    """Files of the folder, the closest ones first, without following links or entering hidden folders."""
    pending, seen = [''], 0
    while pending:
        below = []
        for place in pending:
            try:
                entries = sorted(os.scandir(os.path.join(folder, place)), key=lambda entry: entry.name)
            except OSError:
                continue
            for entry in entries:
                seen += 1
                if seen > MAX_FILES or time.monotonic() > deadline:
                    return
                name = f'{place}/{entry.name}' if place else entry.name
                if (CONTROL.search(entry.name) or entry.is_symlink() or getattr(entry, 'is_junction', bool)()
                        or (not secrets and is_secret(name))):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if not entry.name.startswith('.') and entry.name.lower() not in SKIPPED:
                        below.append(name)
                elif entry.is_file(follow_symlinks=False):
                    yield name
        pending = below


def read(path):
    try:
        with open(path, 'rb') as handle:
            data = handle.read(MAX_BYTES)
    except OSError:
        return ''
    return '' if b'\0' in data else data.decode('utf-8', 'replace')


def related(folder, question, secrets=False):
    """The most related files, one per line, each with the lines that name what is asked; the rest only by name."""
    deadline, wanted = time.monotonic() + SECONDS, stems(question)
    found, spread, others = {}, Counter(), []
    for name in files(folder, secrets, deadline):
        path, text = plain(name), plain(read(os.path.join(folder, name)))
        hits = {stem: 3 * (stem in path) + (stem in text) for stem in wanted if stem in path or stem in text}
        if hits:
            found[name] = hits
            spread.update(hits.keys())
        else:
            others.append(name)
    # A word that is everywhere says little about which file answers.
    total = len(found) + len(others)
    score = {name: sum(times * math.log(1 + total / spread[stem]) for stem, times in hits.items()) for name, hits in found.items()}
    best = sorted(found, key=lambda name: (-score[name], len(name)))
    lines = []
    for name in best[:SHOWN_FILES]:
        lines.append(name)
        shown = [(number, line.strip()) for number, line in enumerate(read(os.path.join(folder, name)).splitlines(), 1)
                 if any(stem in plain(line) for stem in found[name])]
        # Hidden before cutting: half a credential no longer looks like one.
        lines += [f'  {number}: {line[:160] if secrets else redact(line[:1000])[:160]}' for number, line in shown[:SHOWN_LINES]]
    text = ''
    for line in [*lines, *best[SHOWN_FILES:], *others]:
        if len(text) + len(line) >= MAX_TEXT:
            break
        text += line + '\n'
    return text.rstrip('\n')
