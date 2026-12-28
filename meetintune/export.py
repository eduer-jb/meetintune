"""Summary of a session in Markdown: its questions and answers, from the first to the last."""
import re
import time
import unicodedata

from .i18n import N_, retold, t


AGENTS = {'claude': 'Claude Code', 'codex': 'Codex', 'antigravity': 'Antigravity', 'copilot': 'Copilot',
          'opencode': 'OpenCode'}
UNANSWERED = {
    'detected': N_('Not asked: the session had no agent or folder.'),
    'held': N_('Not asked: it looks like a filler or it lacks a subject.'),
    'no_answer': N_('{agent} did not find enough evidence to answer.'),
    'timeout': N_('{agent} took too long on this query.'),
    'error': N_('The query to {agent} failed.'),
}
IN_PROGRESS = N_('The query to {agent} was still running when the summary was downloaded.')
# How each language writes a date and groups thousands.
MOMENT = N_('%Y-%m-%d %H:%M')
THOUSANDS = N_(',')


def filename(session, now=None):
    name = unicodedata.normalize('NFKD', session.name).encode('ascii', 'ignore').decode().lower()
    slug = re.sub(r'[^a-z0-9]+', '-', name).strip('-') or t('session')
    return f'meetintune-{slug}-{time.strftime("%Y-%m-%d", time.localtime(now))}.md'


def markdown(session, now=None):
    questions = sorted(session.questions.values(), key=lambda question: question.id)
    answered = sum(question.status == 'answered' for question in questions)
    count = len(questions)
    facts = [t('Downloaded on {moment}', moment=moment(now or time.time())),
             t('{count} question', count=count) if count == 1 else t('{count} questions', count=count)]
    if questions:
        facts.append(t('{count} answered', count=answered))
    if session.context:
        facts.insert(1, t('{agent} in {folder}', agent=AGENTS.get(session.context.agent, session.context.agent),
                          folder=code(session.context.workspace.name)))
    total = sum(session.tokens.values())
    if total:
        facts.append(t('{total} tokens', total=f'{total:,}'.replace(',', t(THOUSANDS))))
    parts = [f'# {without_images(one_line(session.name))}', ' · '.join(facts)]
    if not questions:
        parts.append(t('This session has no questions yet.'))
    # A block of code an answer leaves open would end where the next excerpt starts, and show that excerpt as Markdown.
    blocks = any(re.search('```|~~~', question.suggestion['answer']) for question in questions if question.suggestion)
    for number, question in enumerate(questions, 1):
        parts.extend(entry(number, question, blocks))
    return '\n\n'.join(parts) + '\n'


def entry(number, question, blocks=False):
    agent = AGENTS.get(question.agent, question.agent)
    asked = moment(question.captured_at) if question.captured_at else t('No time recorded')
    parts = [f'## {number}. {without_images(one_line(question.text))}', f'{asked} · {agent}']
    answer = question.suggestion if question.status == 'answered' else None
    if not answer:
        if question.translation:
            parts.append(t('Translated question: {question}', question=without_images(one_line(question.translation))))
        held = question.status == 'held' and question.note  # Another reason than the usual one.
        parts.append(retold(question.note) if held else t(UNANSWERED.get(question.status, IN_PROGRESS), agent=agent))
        return parts
    if answer.get('original'):
        # The answer was asked for in another language: the heading is the question heard and the translated one goes here.
        parts.append(t('Translated question: {question}', question=without_images(one_line(answer['question']))))
    parts.append(without_images(without_drawings(lines(answer['answer']).strip())))
    if answer.get('source'):
        parts.append(t('Source: {source}', source=code(answer['source'])))
    excerpt = lines(answer.get('excerpt') or '').strip('\n')
    if excerpt.strip():
        excerpt = IMAGE.sub(r'!\1&#91;', without_drawings(without_tags(excerpt))) if blocks else excerpt
        # The fence is longer than any run of backticks in the excerpt, so the excerpt does not cut it.
        fence = '`' * max(3, 1 + longest_backticks(excerpt))
        parts.append(f'{fence}\n{excerpt}\n{fence}')
    return parts


def moment(seconds):
    return time.strftime(t(MOMENT), time.localtime(seconds))


# Code within a line, which a viewer shows as it is. An escaped backtick does not open code.
CODE_SPAN = re.compile(r'(?<![`\\])(`+)(?!`)[^\n]*?(?<!`)\1(?!`)')


# Viewers do not agree on where code starts: within it, a tag that could load something is left as text too.
LOADING = re.compile(r'\\*<(?=[A-Za-z][\w:-]*[\s/]|(?:style|script)\b)', re.IGNORECASE)


# With `!\\[`, some viewers still see an image when the bracket closes a link around it.
IMAGE = re.compile(r'!(\\*)\[')
# What may go before a block in its line: the marks of a quote, a list, a task or a footnote.
BEFORE = r'(?:[ \t>*+\-\d.)]|\[[ xX]\][ \t]|\[\^[^\]\n]+\]:)*'
# The line that opens a block of code, and what follows its marks.
FENCE = re.compile(r'^(' + BEFORE + r'(?:`{3,}(?=[^`\n]*$)|~{3,}))[^\S\n]*(\S[^\n]*)$', re.MULTILINE)
LANGUAGE = re.compile(r'\w[\w+#.-]*')
DRAWN = re.compile(r'mermaid|plantuml|puml|graphviz|kroki', re.IGNORECASE)
# `::: mermaid`, which the preview of VS Code draws too.
COLONS = re.compile(r'^(' + BEFORE + r'):(?=::[^\n]*(?:' + DRAWN.pattern + '))', re.IGNORECASE | re.MULTILINE)


def without_drawings(text):
    """Leaves the diagrams as text: a viewer that draws them would fetch the images they name."""
    def opening(found):
        language = LANGUAGE.match(found.group(2))
        return found.group(1) + (language.group() if language and not DRAWN.search(found.group(2)) and '&' not in found.group(2) else 'text')
    return COLONS.sub(r'\1&#58;', FENCE.sub(opening, text))


def without_images(text):
    """Leaves `![…](…)` and HTML tags as text: a viewer would fetch what they point to, and tell its address, on opening."""
    parts, end = [], 0
    for span in CODE_SPAN.finditer(text):
        parts += [without_tags(text[end:span.start()]), LOADING.sub('&lt;', span.group(0))]
        end = span.end()
    return IMAGE.sub(r'!\1&#91;', ''.join([*parts, without_tags(text[end:])]))


def lines(text):
    """A lone carriage return also ends a line for a viewer, and with it the code that was open."""
    return re.sub(r'\r\n?', '\n', text)


# As an entity and not after a backslash: some viewers take the backslash as part of an address that comes before.
def without_tags(text):
    return re.sub(r'\\*<(?=[A-Za-z/!?])', '&lt;', text)


def one_line(text):
    return ' '.join(str(text).split())


def longest_backticks(text):
    return max(map(len, re.findall(r'`+', text)), default=0)


def code(text):
    text = one_line(text)
    fence = '`' * (1 + longest_backticks(text))
    return f'{fence} {text} {fence}' if len(fence) > 1 else f'`{text}`'
