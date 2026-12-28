"""Hides credentials in what is shown and saved: known formats, and values assigned to the name of a secret."""
import re
import unicodedata

from .i18n import N_, t


# Second barrier, the same for every agent: whatever looks like a credential is hidden before it is shown.
SECRET = re.compile(
    r'-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----.*?(?:-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----|$)'
    r'|\b(?:sk|pk|rk)-(?:ant-|proj-|live_|test_)?[A-Za-z0-9_-]{20,}'
    r'|\b(?:sk|pk|rk)_(?:live|test)_[A-Za-z0-9]{10,}|\bwhsec_[A-Za-z0-9]{16,}'
    r'|\bglpat-[A-Za-z0-9_-]{20,}|\bnpm_[A-Za-z0-9]{30,}|\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}'
    r'|\bhooks\.slack\.com/services/[A-Za-z0-9/]+|\bdiscord(?:app)?\.com/api/webhooks/\d+/[A-Za-z0-9_-]+'
    r'|\bhf_[A-Za-z0-9]{30,}|\bya29\.[A-Za-z0-9_-]{20,}'
    r'|\bgh[pousr]_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{30,}'
    r'|\bxox[abprs]-[A-Za-z0-9-]{10,}|\bA(?:KI|SI)A[0-9A-Z]{16}\b|\bAIza[0-9A-Za-z_-]{30,}'
    r'|\beyJ[A-Za-z0-9_-]{10,4096}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}'
    # "Basic authentication" is not a credential: one in base64 has digits or capitals in the middle.
    r'|(?<=\b[Bb]earer )[A-Za-z0-9._~+/-]{16,}=*|(?<=\b[Bb]asic )(?=[A-Za-z/]*(?:[0-9+=]|[a-z/][A-Z]|[A-Z]{2}))[A-Za-z0-9+/]{12,}=*'
    # Up to the last @: a password may have one.
    r'|(?<![A-Za-z0-9+.-])[A-Za-z0-9+.-]*[A-Za-z0-9]://[^\s:/@]*:[^\s/]{3,}@'
    r'|(?<=--password )(?=\S*\d)[^\s<$]{6,}|(?<=--token )(?=\S*\d)[^\s<$]{6,}',
    re.DOTALL)
# What a command takes without the name of a secret: `mysql -pS3cret99` and `curl -u admin:S3cret99`. Between the program and
# the option go others, also in the next line after a backslash and with `&` inside quotes.
OPTIONS = r"""(?:"[^"\n]{0,300}"|'[^'\n]{0,300}'|\\\r?\n|\\[^\r\n]|[^\n|;&"'\\]){0,300}?"""
WORD_OF_SHELL = r"""(?!['"]?[$<{])(?:'(?![,\s)\]}])[^'\n]*'|"(?![,\s)\]}])[^"\n]*"|\\[^\r\n]|[^\s'"`\\])+"""
DATABASE = re.compile(r'(\b(?:mysql\w*|mariadb(?:-\w+)?)\b' + OPTIONS + r'\s-p(?!ort\b|assword\b|rint0?\b|erm\b|ath\b|rune\b|rogress\b|(?:\d[\d.]*:)?\d+:\d)|\bsshpass\s+-p\s*)(?:' + WORD_OF_SHELL + ')')
LOGIN = re.compile(
    r'(\b(?:(?:curl|wget)\b' + OPTIONS + r'\s(?:-[A-Za-z]{0,6}[uU]|--(?:proxy-)?user)|https?(?=\s)' + OPTIONS + r'\s(?:-a|--auth))(?:\s|=|\\\r?\n){0,8})'
    r"""(?:(['"])([^'"\n:]{0,80}):((?:(?!\2)[^\n])*)\2|([^\s:'"]{0,80}):(""" + WORD_OF_SHELL + r')?)')
# "La clave del wifi es Oficina2024": what the secret opens goes between its name and the value, all in the same line.
OF_SOMETHING = re.compile(
    r"""(\b(passw(?:or)?d|passcode|contrase[nñ]a|clave|secret|secreto|token|api[ ]key|pin)[ \t]+(?:del?|para|of|for|to)[ \t]+"""
    r"""((?:[^\s.,;:=]+[ \t]+){0,5}?[^\s.,;:=]+)[ \t]*(?:\b(?:es|is)\b|[:=])[ \t]*[`'"*]*)(?!//|https?:)([^\s`'",;]{4,})""", re.IGNORECASE)
KEY_OF_DATA = re.compile(r'cach[eé]|idempotenc|primari|for[aá]ne|partici[oó]n|\borden(?:amiento)?\b|b[uú]squeda|primary|foreign|partition|\bsort\b|routing|'
                         r'[eé]xito|success|negocio', re.IGNORECASE)
# `process_v2(data)`, `v1.2.3-beta`, `PROJ-1234` and `PostgreSQL16`: the key of something, and not a password.
NAME_OF_SOMETHING = re.compile(r'[\w.]+\(.*|v?\d+(?:\.\d+)+[\w.-]*|(?-i:[A-Z]{2,10})-\d+|(?:postgres(?:ql)?|mysql|python|node|java|ruby|rails|php|windows)[\d.]+', re.IGNORECASE)
# `password: abc`, alone in its line: there even a short value is one.
ALONE = re.compile(r"""(?im)^([ \t]*['"]?((?:[\w.-]*[_.-])?(?:passw(?:or)?d|pwd|contrase[nñ]a))['"]?[ \t]*[:=][ \t]*)(['"]?)([^\s'"$<{,;]{3,5})\3(?=[ \t]*,?[ \t]*\r?$)""")
# `<password>S3cret99</password>`, as Maven and other files in XML write it.
ELEMENT = re.compile(r'(<((?:[\w.-]{0,40}[_.-])?(?:password|passphrase|secret|token|api[_-]?key|(?:private|access|secret)[_-]?key|\w{1,20}(?:Password|Passphrase|Secret|Token|Key)))(?:\s[^<>\n]{0,200})?>\s*(?:<!\[CDATA\[)?)([^\s<$][^\s<]{3,})(?=\s*</\2>)', re.IGNORECASE)
# A name, its separator and the quotes that open the value; the name may be in bold or in the cell of a table. The name is
# read whole and only once: starting again from each of its parts takes seconds on a long text with many hyphens.
NAMED = re.compile(
    r"""(?<![\w.-])([\w.-]+)(?![\w.-])(?:([`'"*]*\s*(?:=>(?=\s*['"])|(?:\|\||\?\?)(?=\s*['"`])|:=|:-|=|:|\||\bes\b|\bis\b|→))\s*"""
    r"""|(['"]\s*,\s*(?:default\s*=\s*)?)(?=['"]))([`'"*]*)\s*""", re.IGNORECASE)
SENSITIVE = re.compile(
    r'secret|token|passw(?:or)?d|passphrase|contrase[nñ]a|api[_-]?key|private[_-]?key|access[_-]?key|credential|clave'
    r'|(?<![^_.-])(?:db|root|admin|user|smtp|ftp)(?:pass|pwd)(?![^_])'
    r'|(?<![^_.-])(?:pass|pwd)(?![^_])|[\w.-]_(?:auth|key)$', re.IGNORECASE)
# Code is full of these: `masterKey: Boolean(status)`. Only a value with letters and digits is one.
KEY_IN_CODE = re.compile(r'(?:encryption|master|signing|account)key$', re.IGNORECASE)
# And not one of these: `SigningKeyV2Config`, and without quotes `Boolean(status1)` or `varchar(255)`.
OF_CODE = re.compile(r'(?:[A-Z][a-z]+|V\d+)+')
CALLED = re.compile(r'([A-Za-z_$][\w$.]*)\(.*')
# `customer_id_v2`: each part is a word that may end in a number, or a short number such as the one in `oauth_2fa_id`.
WORDS = re.compile(r'(?:[A-Za-z]+\d{0,4}|\d{1,4}[A-Za-z]{0,2})(?:_+(?:[A-Za-z]+\d{0,4}|\d{1,4}[A-Za-z]{0,2}))+')
# A comma only ends a value before a space or another name: `password=x7,Kq9z` is one value.
VALUE = r"""(?:[^\s`'",;]|[,;](?![\s,;`'"]|[\w.-]+\s*[=:]|$))"""
WHOLE, START = re.compile(f'{VALUE}+'), re.compile(VALUE + '{6,400}')
SPOKEN = re.compile(r'\b(?:es|is)\b|\|', re.IGNORECASE)
# "max_tokens = 100000" is a number, but "PASSWORD=12345678" is a password.
NUMBERS = re.compile(r'[\d\-–:.,]+')
ITSELF = re.compile(r'(?:passw(?:or)?d|pass|pwd|contrase[nñ]a|secret|clave|token|api[_-]?key)$', re.IGNORECASE)
AMOUNT = re.compile(r'max|min|num|count|total|limit', re.IGNORECASE)
PASSWORD = re.compile(r'(?:passw(?:or)?d|passphrase|pass|pwd|contrase[nñ]a|secret)$', re.IGNORECASE)
# "settings/base.py:12" after the name of a secret is where it lives, not its value.
CODE_FILE = (r'\.(?:py|pyi|rb|rake|erb|js|cjs|mjs|jsx|ts|tsx|vue|svelte|go|rs|java|kt|kts|scala|swift|m|c|h|cc|cpp|hpp|cs|php|ex|exs|'
             r'erl|clj|lua|dart|pl|r|jl|sh|bash|zsh|ps1|sql|graphql|proto|css|scss|html|haml|slim|md|mdx|rst|adoc|ipynb|gradle|'
             r'ya?ml|json|jsonc|toml|xml|tf|hcl)')
DATA_FILE = r'\.(?:env|txt|csv|ini|cfg|conf|properties|lock|log|pem|key|crt|cer|pub|jks|p12|pfx|tfvars|tfstate|plist|service)'
CITATION = re.compile(rf'[\w./\\-]*(?:(?:{CODE_FILE}|{DATA_FILE})(?::\d+(?:[-–]\d+)?)?|\.[A-Za-z]{1,5}(?:\.\w+)?:\d+(?:[-–]\d+)?)',
                      re.IGNORECASE)
# "token_service.py:create_token" cites a function and "token.ts:L12" a line.
IN_FILE = re.compile(rf'{CODE_FILE}$', re.IGNORECASE)
PLACE = re.compile(r':?[^\W\d][\w$]*(?:(?:[.#:]|::)[\w$]+)*[?!]?(?:\(\))?(?:-L?\d+)?')
# `process.env.API_KEY` or `${API_KEY}` say where the value comes from, not the value.
ENVIRONMENT = re.compile(r'process\.env\b|os\.(?:environ|getenv)\b|import\.meta\.env\b|ENV[.\[]|(?:System\.)?getenv\(|(?:env|config)\(')
REFERENCE = re.compile(r'(?:process\.env|os\.environ|import\.meta\.env)\b.*|\$\{[A-Za-z_][\w.]*\}|\$\{\{.*|\$[A-Z_]+|<[A-Za-z_ -]+>')
# Code that reads or makes the value: a call, or a field of one of the usual objects.
CALL = re.compile(r'((?:[a-z_$]|[A-Z]\w*[a-z_.:][A-Z.:])[\w$]*(?:(?:\?\.|\.|::|->)[A-Za-z_$][\w$]*)*[?!]?)\(')
FIELD = re.compile(r'(?:(?:self|this|cls|settings|config|conf|env|req|request|res|response|session|options|opts|params|props|state|ctx|'
                   r'context|args|kwargs|data|user|app|event|payload|body|form|headers|cookies|result|Rails|ENV|System)'
                   r'(?:\??\.[A-Za-z_$][\w$]*)+(?:[\[(].*)?'
                   # Of any other object only what no password looks like: `resolved.value`, `account.refreshToken`, `a?.b`.
                   r'|[A-Za-z_]+(?:\.[A-Za-z_]+)*\.(?:[A-Za-z_]{1,5}|'
                   r'(?=\w*(?:[Ss]ecret|[Tt]oken|[Pp]assw|[Kk]ey|[Cc]redential))[A-Za-z][a-z]*(?:[A-Z_][a-z]+)+)'
                   r'|(?=[^?]*\?\.)[a-z_][A-Za-z_]*(?:\??\.[a-z_][A-Za-z_]*)+)[,;)}\]]*')
VARIABLE = re.compile(r'[A-Za-z]+[A-Za-z0-9]*(?:_[A-Za-z0-9]+)+')
# A text inside that code: what is used when there is no value, or an argument.
LITERAL = re.compile(r"""(\|\||\?\?|\bor\b|\bdefault\s*[=:]|[,(])\s*(['"`])([^'"`\n]{6,})\2""")
GETTER = re.compile(r"""(?:get|getenv|fetch|env|config)\(\s*['"]$""", re.IGNORECASE)
# Names that end in `key` and hold the name of a column or a field, not a credential. Some also name real keys, as
# `primary_key` in the encryption of Rails: only a value that reads as a name is left in sight.
STRUCTURAL = re.compile(r'(?i)(?:.*[_.-])?(?:foreign|primary|public|unique|composite|partition|sort|hash|range|shard|cache|'
                        r'routing|idempotency|natural|surrogate)_key')
IDENTIFIER = re.compile(r'[A-Za-z_][A-Za-z_.]*')
OF_A_SECRET = re.compile(r'secret|token|passw|credential|encryption', re.IGNORECASE)
# What describes a secret instead of being one, after a colon.
DESCRIPTION = frozenset('string str text varchar char number integer boolean binary buffer bytes object unknown undefined null none '
                        'nullable required optional hashed encrypted hidden redacted masked missing invalid incorrect '
                        'obligatoria obligatorio opcional requerida requerido oculta oculto cifrada cifrado inválida inválido '
                        'incorrecta incorrecto nil true false yes no none auto env vault prompt bytea uuid any bool int value pwd data todo tbd'.split())
TYPE = re.compile(r'(?:[A-Z][a-z]+)+(?:Service|Client|Manager|Provider|Type|Config|Options|Request|Response|Str|String|Dto|Model|'
                  r'Repository|Factory|Handler|Store|Storage|Info|Data|Payload|Props|State|Schema|Entity|Validator|Generator|'
                  r'Encoder|Hasher|Pair|Claims|Spec)(?:<.*|\[\])?')
# The name of a format or an algorithm has digits too.
ALGORITHM = re.compile(r'(?:base|utf-?|sha-?|aes-?|rsa-?|hmac-?|pbkdf|oauth|iso-?|md)\d[\w-]*', re.IGNORECASE)
# "Palabra clave: …" and "All tests pass: …": there the word does not name a secret.
NOT_A_NAME = re.compile(r'(?:\b(?:palabra|punto|idea|dato|concepto|aspecto|factor|elemento|pieza|parte|pregunta|paso|momento|fecha|'
                        r't[eé]rmino|tema|decisi[oó]n|mensaje)(?:e?s)?\s+claves?'
                        r'|\b(?:(?:test|check|spec|build|suite|case)s?|all|they|must|should|will|not|to)\s+pass)$', re.IGNORECASE)
# "El token: generado al entrar", "La clave: mantener el orden": a word of the language with more words after it. A password
# can be a word too, so "clave", which also is one, only takes the endings a password does not have.
WORD = r'(?!\w*[bcdfghjklmnñpqrstvwxz]{4})[^\W\d_]+'
PROSE = {'token': re.compile(r'(?!\w{16})' + WORD + r'(?:[ai]d[oa]s?|ed|ing|es|tion|ción|sión|mente|encia|ancia|dad)', re.IGNORECASE),
         'clave': re.compile(r'(?!\w{12})' + WORD + r'(?:ar|er|ir|ción|sión|mente|encia|ancia|dad)', re.IGNORECASE)}
CONTINUES = re.compile(r'[^\S\n]+[^\W\d_]')
ENDS = re.compile(r"""['"`*]*[\s,}\])]*(?:\n|$)""")
REDACTED = N_('[hidden]')


def mixed(value):
    return len(value) >= 8 and any(letter.isdigit() for letter in value) and any(letter.isalpha() for letter in value)


def wordy(value):
    """It reads as the name of something: `oauth2_token`, and not `a8f3k29dkq02`."""
    return all(len(re.findall(r'\d+', part)) < 2 for part in re.split(r'[^A-Za-z0-9]+', value))


def names_code(value, quoted):
    """After a name that code also uses, `value` is a call, a type, an algorithm or the name of something."""
    bare = value.rstrip('.,;:)]}')
    call = None if quoted else CALLED.fullmatch(value)
    return bool(call and wordy(value) or OF_CODE.fullmatch(bare) or ALGORITHM.fullmatch(bare) and wordy(bare)
                or TYPE.fullmatch(bare) or WORDS.fullmatch(bare))


def is_code(name, separator, value):
    """The value is the code that gets it. In `API_KEY=…`, as a file of variables writes it, there is no code."""
    if name.isupper() and separator == '=':
        return False
    call = CALL.match(value)
    return bool(ENVIRONMENT.match(value) or call and wordy(call.group(1)) or FIELD.fullmatch(value) and wordy(value))


def is_default(literal, code):
    """The text of that code is a value: the one to use if there is none, or an argument that looks like one."""
    separator, _quote, value = literal.groups()
    if separator not in ',(' or separator == ',' and ENVIRONMENT.match(code):
        return True
    about = CITATION.fullmatch(value) or ALGORITHM.fullmatch(value) or VARIABLE.fullmatch(value) and wordy(value)
    return mixed(value) and not re.search(r'\s', value) and not about


def is_secret(name, separator, value, quoted, before, after):
    """Whether `value` is the secret that `name` announces, or something about it."""
    bare = value.rstrip('.,;:)]}!?*_…')
    if IN_FILE.search(name) and wordy(value) and PLACE.fullmatch(bare):
        return False
    if REFERENCE.fullmatch(value) or CITATION.fullmatch(bare):
        return False
    if NUMBERS.fullmatch(value):
        return bool(ITSELF.search(name)) and not AMOUNT.search(name) and ('=' in separator or bare.isdigit())
    if STRUCTURAL.fullmatch(name) and IDENTIFIER.fullmatch(value) and not OF_A_SECRET.search(name):
        return False
    operator = separator.strip('\'"`*\n ')
    if ',' in operator:  # `os.environ.get('SECRET_KEY', '…')`; without the call it may be a list of names.
        return bool(GETTER.search(before))
    if '=' in operator or operator in ('||', '??', ':-'):  # An assignment: the value is the secret, whatever it looks like.
        return True
    if SPOKEN.search(operator):  # "la clave es …": in a sentence or a table only what looks like a value is hidden.
        return mixed(value)
    # A sentence may follow a colon or an arrow: a word that is not a value is not hidden.
    if any(letter.isdigit() for letter in value):
        return True
    if bare.casefold() in DESCRIPTION or '\n' in separator and re.fullmatch(r'[\w-]+:', value):  # Below, in YAML, goes another name.
        return False
    if len(value) < 8:  # `password: hunter`, alone in its line.
        return bool(PASSWORD.search(name) and ENDS.match(after))
    if quoted:
        return True
    if TYPE.fullmatch(bare) or NOT_A_NAME.search(before + name):
        return False
    if PASSWORD.search(name):
        return True
    if bare != name and bare.casefold() == name.casefold():  # `accessToken: AccessToken`
        return False
    if not CONTINUES.match(after):
        return True
    word = name.lower().rstrip('s')
    prose = PROSE.get('clave' if word == 'secreto' else word)
    return not (prose and prose.fullmatch(bare))


def without_login(found, hidden):
    before, quote, user, password = found.group(1), found.group(2) or '', found.group(3) or found.group(5) or '', found.group(4) or found.group(6) or ''
    if password.startswith(('$', '<', '{')) or user.isdigit() and password.isdigit():  # `docker run … -u 1000:1000`
        return found.group()
    if password:
        return f'{before}{quote}{user}:{hidden}{quote}'
    return f'{before}{quote}{hidden}:{quote}' if mixed(user) else found.group()  # `curl -u key:`, as some services ask.


def without_short(found, hidden):
    before, name, quote, value = found.groups()
    return found.group() if value.casefold() in DESCRIPTION or AMOUNT.search(name) else f'{before}{quote}{hidden}{quote}'


def without_element(found, hidden):
    before, name, value = found.groups()
    named = SENSITIVE.search(name) and value.casefold() not in DESCRIPTION and (PASSWORD.search(name) or mixed(value))
    return f'{before}{hidden}' if named and not CITATION.fullmatch(value) else found.group()


def is_said(name, of, value):
    """Whether a sentence such as "la clave del wifi es Oficina2024" gives the value, and not something about it."""
    bare = value.rstrip('.,;:)]}!?*_…')
    if KEY_OF_DATA.search(of):
        return False
    if bare.isdigit():
        return name.casefold() not in ('token', 'secret', 'secreto') and len(bare) >= (4 if name.casefold() == 'pin' else 6)
    return bool(mixed(bare) and not CITATION.fullmatch(bare) and not REFERENCE.fullmatch(value) and not ALGORITHM.match(bare)
                and not NAME_OF_SOMETHING.fullmatch(bare) and not (VARIABLE.fullmatch(bare) and wordy(bare)))


def redact(text):
    """Hides credentials with a known format and values assigned to the name of a secret."""
    hidden = t(REDACTED)
    if '\u0303' in text:  # `contraseña` with the tilde as a character of its own, as macOS writes the names of files.
        text = unicodedata.normalize('NFC', text)
    text = SECRET.sub(hidden, text)
    text = DATABASE.sub(lambda found: f'{found.group(1)}{hidden}', text)
    text = LOGIN.sub(lambda found: without_login(found, hidden), text)
    text = OF_SOMETHING.sub(lambda found: f'{found.group(1)}{hidden}' if is_said(*found.groups()[1:]) else found.group(), text)
    text = ELEMENT.sub(lambda found: without_element(found, hidden), text)
    text = ALONE.sub(lambda found: without_short(found, hidden), text)
    parts, done = [], 0
    for found in NAMED.finditer(text):
        name, start = found.group(1), found.end()
        separator = text[found.end(1):start]
        sensitive = SENSITIVE.search(name)
        value = START.match(text, start) if found.start() >= done and (sensitive or KEY_IN_CODE.search(name)) else None
        quoted = any(mark in found.group(4) for mark in '\'"`')
        if not value or found.group(4) in ("''", '""') or not sensitive and (not mixed(value.group()) or names_code(value.group(), quoted)):
            continue
        before = text[max(0, found.start() - 40):found.start()]
        if not quoted and re.search('[=:]', separator) and is_code(name, separator, value.group()):
            line = text[start:start + 300].split('\n', 1)[0]
            spans = [literal.span(3) for literal in LITERAL.finditer(text, start, start + len(line)) if is_default(literal, value.group())]
        elif is_secret(name, separator, value.group(), quoted, before, text[value.end():value.end() + 80]):
            spans = [(start, WHOLE.match(text, start).end())]
        else:
            continue
        for begin, end in spans:
            parts += text[done:begin], hidden
            done = end
    return ''.join([*parts, text[done:]])
