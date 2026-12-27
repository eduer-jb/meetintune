"""Translations of the messages the server and the terminal show.

English is the source language: the code holds the English message and `locales/<language>.json` maps it to its
translation. A message without a translation is shown in English.
"""
import json
import locale
import os
import re
from functools import lru_cache
from pathlib import Path


LANGUAGES = ('en', 'es')
LOCALES = Path(__file__).resolve().parent / 'locales'
catalogs = {}
# One person uses the panel, so one language for the whole process is enough: the panel sends its own on every request.
selected = 'en'


def use(language):
    global selected
    if language in LANGUAGES:
        selected = language
    return selected


def current():
    return selected


def catalog(language):
    if language not in catalogs:
        path = LOCALES / f'{language}.json'
        catalogs[language] = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    return catalogs[language]


def t(message, **values):
    """Translates `message` to the language in use and fills in its `{name}` values."""
    text = message if selected == 'en' else catalog(selected).get(message, message)
    return text.format(**values) if values else text


def retold(text):
    """A saved message of the program in the language in use; one it does not recognize stays as it is.

    A note is saved as it was shown, perhaps in the other language, so its message is looked for in the catalogs.
    """
    return translated(text, selected) if text else text


@lru_cache(maxsize=512)
def translated(text, language):
    for message, pattern in patterns():
        found = pattern.fullmatch(text)
        if found:
            template, values = message if language == 'en' else catalog(language).get(message, message), found.groupdict()
            return template.format(**values) if values else template
    return text


@lru_cache(maxsize=1)
def patterns():
    """Each message with a pattern of its text in each language, the ones with more words of their own first."""
    found = []
    for language in LANGUAGES[1:]:
        for message, translation in catalog(language).items():
            for template in (message, translation):
                words = re.split(r'\{(\w+)\}', template)  # Text and names of values, in turns.
                fixed, pattern, seen = ''.join(words[::2]), re.escape(words[0]), set()
                for name, following in zip(words[1::2], words[2::2]):
                    pattern += (f'(?P={name})' if name in seen else f'(?P<{name}>.*)') + re.escape(following)
                    seen.add(name)
                if len(fixed) > 12:  # With only a few signs around its values, it would match any text.
                    found.append((len(fixed), message, re.compile(pattern, re.DOTALL)))
    return [(message, pattern) for _length, message, pattern in sorted(found, key=lambda item: -item[0])]


def N_(message):
    """Marks a message kept in a constant, so the tests find it; `t()` translates it when it is shown."""
    return message


def system_language():
    """The language of the terminal: the one the messages use until the panel says its own."""
    for name in ('LC_ALL', 'LC_MESSAGES', 'LANG'):
        value = os.environ.get(name)
        if value:
            break
    else:
        try:
            value = locale.getlocale()[0]
        except ValueError:
            value = None
    return 'es' if (value or '').lower().startswith(('es', 'spanish')) else 'en'
