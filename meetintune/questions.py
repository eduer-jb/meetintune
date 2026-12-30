import re
import time
import unicodedata


SENTENCE_END = re.compile(r'(?<=[.!?])\s+|\n+')
# The period of "Dr. Brown" or "EE. UU." does not end the sentence. After initials only a lowercase letter tells it.
TITLE = re.compile(r'(?:^|[\s¿(])(?:Mr|Mrs|Ms|Dr|Dra|Sr|Sra|Srta|Ing|Lic|Prof|St|EE)\.$')
INITIALS = re.compile(r'(?:^|[\s¿(])(?:UU|(?:[A-Z]\.)+[A-Z]|p|ej|vs|e\.g|i\.e)\.$')
ANNOTATION = re.compile(r'\[[^\[\]\n]{1,60}\]|\((?:música|aplausos|risas|silencio|ruido)\)', re.IGNORECASE)
LEAD_IN = re.compile(
    r'^(?:(?:(?:bueno|oye|oigan|a ver|una pregunta|tengo una (?:duda|pregunta)|por cierto|también|tambien|entonces|ahora|pero|pues|'
    r'o sea|ok|okay|eh+|em+|mm+|aj[aá]|perd[oó]n|disculp(?:a|e|en))\s*[,;:…]?'
    # These also start an ordinary sentence ("este servicio…"): they are a filler only before a comma.
    r'|(?:este|mira|miren|digamos|claro|listo|bien|s[ií]|no)\s*[,…]'
    # And these, an indirect question: "una duda es qué pasa si…".
    r'|(?:tengo\s+)?(?:una|otra)\s+(?:duda|consulta|pregunta)(?:\s+m[aá]s)?\s*[,;:…])\s+)+',
    re.IGNORECASE,
)
INTERROGATIVE = re.compile(
    r'^(?:y\s+)?(?:(?:a|de|en|con|para|por|sobre)\s+)?'
    r'(?:qué|cuál(?:es)?|cuánt[oa]s?|cuándo|dónde|adónde|cómo|quién(?:es)?)\b'
    r'|^(?:y\s+)?(?:(?:en|a|de|para|por) que\s|qu[eé]\s+(?:cambia|afecta|pasa|efecto|impacto|falta|ocurre|hace)\b)'
    r'|^(?:y\s+)?(?:alguien\s+(?:sabe|(?:me|nos)\s+puede\s+(?:decir|explicar|confirmar))|saben?s?\s+si|me\s+pregunto\s+si|'
    r'podr[ií]a[sn]?\s+(?:decir[mn]os?|decirme|(?:explicar|confirmar|contar|mostrar|aclarar|recordar)(?:me|nos)?)|'
    r'(?:me|nos)\s+(?:puede[sn]?|podr[ií]a[sn]?)\s+(?:decir|explicar|confirmar|contar|mostrar|aclarar|recordar)|'
    r'quisi[eé]ra(?:mos)?\s+(?:saber|preguntar)|quer[ií]a(?:mos)?\s+preguntar|'
    r'ser[aá]\s+que\s+(?:puede[sn]?|podemos|se\s+puede|hay|tenemos))\b'
    # Indirect question: "quisiéramos saber a qué hora…", "es importante saber qué jobs…", "mi duda es qué pasa…".
    r'|^(?:y\s+)?(?:(?:quisi[eé]ra(?:mos)?|quer[ií]a(?:mos)?|queremos|quiero|necesit(?:o|amos)|(?:me|nos)\s+(?:gustar[ií]a|interesa)|podemos|puedo|se\s+puede|'
    r'(?:es|ser[ií]a)\s+(?:importante|bueno|clave|necesario)|falta|hay\s+que)\s+'
    r'(?:saber|entender|conocer|confirmar|validar|revisar)|(?:mi|la|una|otra)\s+(?:pregunta|duda|consulta)\s+(?:es|ser[ií]a))\s+'
    r'(?!que\s+(?:el|la|los|las|un|una|ya|no|se|esto|eso|hay|es|son|est[aá]n?|tod[oa]s?|nada|nadie|cada)\b)(?:(?:a|en|de|por|con)\s+)?'
    r'(?:qu[eé]|cu[aá]l(?:es)?|c[oó]mo|cu[aá]ndo|d[oó]nde|qui[eé]n(?:es)?|cu[aá]nt[oa]s?|si)\b'
    # An order that asks: "dime cuántas réplicas…", "explícame cómo…". "Dime cuando termines" and "dime si necesitas
    # algo" ask for a favor instead: "cuando" needs its accent, and "si" cannot speak to the listener.
    r'|^(?:y\s+)?(?:d[ií](?:me|nos|game|ganme|ganos|gannos)|(?:expl[ií]ca|expl[ií]que|expl[ií]quen|cu[eé]nta|cu[eé]nte|cu[eé]nten|'
    r'mu[eé]stra|mu[eé]stre|mu[eé]stren|recu[eé]rda|recu[eé]rde|acl[aá]ra)(?:me|nos))\s+(?:(?:a|en|de|por|con)\s+)?'
    r'(?:qué|cu[aá]l(?:es)?|c[oó]mo|cuándo|d[oó]nde|qui[eé]n(?:es)?|cu[aá]nt[oa]s?|por\s+que'
    r'|si\s+(?!(?:te|les?|necesitas?n?|quiere[sn]?|puede[sn]?|tiene[sn]?|prefiere[sn]?)\b))\b'
    # The interrogative may also come further on: "sería bueno saber la paginación, cuántos registros…".
    r'|^(?:y\s+)?(?:quisi[eé]ra(?:mos)?|queremos|quiero|necesit(?:o|amos)|(?:me|nos)\s+gustar[ií]a|'
    r'(?:es|ser[ií]a)\s+(?:importante|bueno|clave|necesario))\s+(?:saber|entender|conocer|confirmar)\b.*'
    r'\b(?:qué|cuál(?:es)?|cómo|cuándo|dónde|quién(?:es)?|cuánt[oa]s?)\b'
    r'|^(?:y\s+)?(?:como|cual(?:es)?|cuantos?|cuando|donde|quien(?:es)?)\s+'
    r'(?:se|es|son|fue|funciona|afecta|queda|cambia|podr[ií]a|puede|tiene|hay|est[aá](?:n)?)\b'
    # Whisper sometimes leaves out both the marks and the accents: "que job reintenta los webhooks", "quien aprobó el
    # cambio", "donde validamos la llave". Without them only what a statement hardly starts with counts: `que` right
    # before the name of a thing (even as an exclamation, "¡Que job reintenta los webhooks!"), and no "es" or "fue" further on ("quien aprobó el cambio fue Ana").
    r'|^¡?(?:y\s+)?(?:qu[eé]\s+(?:jobs?|apis?|endpoints?|servicios?|versi[oó]n(?:es)?|tablas?|archivos?|m[oó]dulos?|clases?|'
    r'm[eé]todos?|funci[oó]n(?:es)?|colas?|librer[ií]as?|flags?|variables?|par[aá]metros?|campos?|eventos?|procesos?|'
    r'permisos?|roles|rol|errores|error|l[ií]mites?|formatos?|reglas?|base\s+de\s+datos)'
    r'|quien(?:es)?\s+[a-záéíóúñ]+(?:ó|aron|ieron)|donde\s+[a-záéíóúñ]+[aei]mos)\s+'
    r'(?!(?:tan|m[aá]s)\b)(?!.*\b(?:es|son|fue|fueron|era|eran|ser[aá]|est[aá]|debe)\b)',
    re.IGNORECASE,
)
# "Qué bueno que ya quedó listo" is an exclamation. Whisper writes it without its marks or, at times, with those of a
# question. "Qué buenas prácticas…" does ask.
EXCLAMATION = re.compile(
    r'^(?:(?:y|ay|uy)\s+)?qu[eé]\s+(?:buen[oa]?s?|gran|bien|mal[oa]?s?|pena|l[aá]stima|ric[oa]|lind[oa]s?|bonit[oa]s?|hermos[oa]s?|fe[oa]s?|'
    r'ch[eé]vere|gusto|alegr[ií]a|verg[uü]enza|maravilla|susto|rar[oa]s?|dif[ií]cil|f[aá]cil|interesante|desastre|lent[oa]s?|r[aá]pid[oa]s?|'
    r'cansancio|alivio|tristeza|triste|calor|fr[ií]o|cosa\s+tan|locura|suerte|dolor|incre[ií]ble|complicad[oa]s?|chistos[oa]|gracios[oa]|'
    r'[eé]xito(?=$|\s+(?:el|la|los|las)\b)|orgullo|emoci[oó]n|belleza|horror|horrible|terrible|aburrid[oa]|pereza|caos|nervios|sorpresa|milagro|genial|excelente|coincidencia)\b'
    r'(?!\s+(?:pr[aá]cticas?|opci[oó]n|opciones|alternativas?|uso)\b)', re.IGNORECASE)
INCOMPLETE = re.compile(r'\b(?:cuando|si|que|porque|de|en|para|con|el|la|los|las|un|una|del|al)\s*[.?,…]*$', re.IGNORECASE)
# With its closing mark, a question may end in one of those words: "¿dos réplicas o solo una?", "¿eso para cuando?".
COMPLETE = re.compile(r'\b(?:una|porque|(?:por|o)\s+que|(?:para|desde|hasta|de|y|o|sab\w+|dij\w+|dic\w+)\s+cuando)$', re.IGNORECASE)
GENERAL_OPENING = re.compile(r'^(?:y\s+)?qu[eé]\s+(?:pasa|ocurre|sucede)(?:\s+entonces)?\s*[.?,…]*$', re.IGNORECASE)
CONTINUATION = re.compile(r'^(?:cuando|si|al|con|en)\b(?!\s+(?:qu[eé]|cu[aá]l(?:es)?|qui[eé]n(?:es)?)\b)', re.IGNORECASE)
# Verbs that tell a question of its own from the end of the previous one. Without those that are also common nouns.
VERB = (
    r'(?:es|son|fue|hay|est[aá]n?|va|van|(?:tiene|puede|debe|hace|usa|funciona|afecta|cambia|queda|falla|'
    r'llega|sale|entra|vence|incluye|lee|cuesta|acepta|soporta|necesita|corre|existe|permite|guarda|env[ií]a|recibe|muestra|sirve|sigue|'
    r'pasa|empieza|termina|tarda|genera|requiere|depende|borra|paga|cobra|crea|vale|viene|trae|lleva|valida|maneja|procesa|actualiza|'
    r'devuelve|elimina|responde|aprueba|revisa|avisa|persiste|reparte|dura|(?<!la\s)carga|reemplaza|aguanta|conecta|cumple|escala|expira|'
    r'consume|escribe|ejecuta|publica|detecta|notifica|mantiene|contiene|ocupa|abre|cierra|sube|crece|pide|exporta|sincroniza|calcula|'
    r'convierte|rechaza|bloquea|reintenta|comparte)n?|[^\W\d_]{2,}(?:ó|aron|ieron|[aei]mos|ab[ao]n?|ían?|ar[aá]n?|er[aá]n?|ir[aá]n?))')
# "¿Si falla avisa a alguien?" and "¿al final contrataron a alguien?" ask on their own: "si" and "cuando" need a second verb.
ALONE = re.compile(r'^(?:cuando|si)\b.*?\b' + VERB + r'\b(?:(?!\b(?:y|o|ni|que)\b).)*\b' + VERB + r'\b|^(?:al|con|en)\b.*\b' + VERB + r'\b', re.IGNORECASE)
# What Whisper writes as a second question may be the end of the first one: "¿en qué podría afectar? ¿la flag del backend?".
# It opens with an article or a preposition and has no verb of its own; an alternative ("¿o lo dejamos?") also belongs to it.
FRAGMENT = re.compile(
    r'^o\s|^(?:y\s+)?(?:el|la|los|las|unos?|unas?|del?|al?|en|con|por|para|sobre|entre|desde|hasta|seg[uú]n|sin|sus?|nuestr[oa]s?|'
    r'est[eao]s?|es[eao]s?)\b'
    r'(?!.*\b(?:no|ya|lo|se|nos|me|te|les?|' + VERB + r')\b)',
    re.IGNORECASE)
MIN_WORDS = 3
DECLARATIVE = re.compile(
    r'^(?:como|cuando|donde)\b[^,]+,\s+\S|^como\s+se\s+puede\s+ver\b'
    r'|^c[oó]mo\s+se\s+puede\s+(?:ver|apreciar|observar)\s+en\s+(?:el|la|esta?)\s+(?:gr[aá]fic[oa]|imagen|pantalla|diapositiva|tabla|figura|diagrama)\b'
    r'(?!.*\b(?:qu[eé]|cu[aá]l(?:es)?|cu[aá]nt[oa]s?|cu[aá]ndo|d[oó]nde|qui[eé]n(?:es)?|si)\b).*\b' + VERB + r'\b'
    # "Me puedes decir Juan, no hay problema" and "de que funciona no tengo duda".
    r'|^(?:me|nos)\s+puede[sn]?\s+decir\s+(?-i:[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+),\s+(?:no|gracias|tranquil[oa])\b(?!.*\b(?:si|qu[eé]|cu[aá]l(?:es)?|cu[aá]nt[oa]s?|cu[aá]ndo|c[oó]mo|d[oó]nde|qui[eé]n(?:es)?)\b)'
    r'|^de\s+que\b.*\bno\s+(?:tengo|tenemos|hay|cabe)\b.*\bdudas?\b|^en\s+qu[eé]\s+(?:est[aá]bamos|[ií]bamos)\s*(?:,|$)', re.IGNORECASE)
# What opens a part of the same question: "cómo sabemos si es seguro", "cómo sabemos cuánto es el descuento".
LINK = (r'\b(?:si|que|qué|cu[aá]l(?:es)?|cu[aá]nt[oa]s?|cu[aá]ndo|c[oó]mo|d[oó]nde|qui[eé]n(?:es)?|cuy[oa]s?|porque|mientras|'
        r'seg[uú]n|aunque|y|o)\b')
# "Cómo lo resolvimos fue con una cola" and "Quién hizo ese cambio ya no trabaja aquí" answer themselves: a verb, and then
# another one for the whole sentence. "Quién lo aprueba es Laura o Pedro" and "los usuarios ya no activos" still ask.
ANSWERED = re.compile(
    r'^(?:y\s+)?(?:c[oó]mo|cu[aá]ndo|d[oó]nde|qui[eé]n(?:es)?)\s+(?:(?!' + LINK + r')[^,])*?'
    r'\b(?:' + VERB + r'|hizo|hicieron|hace[ns]?|dijo|dijeron|puso|trajo|tuvo|pudo)\s+(?:(?!' + LINK + r'|\bno\b)[^,])*?'
    r'\b(?:(?:es|son|fue|fueron|era|eran)\s+(?!.*\so\s)\S|ya\s+no\s+(?!\w+(?:[aei]d[oa]s?|iv[oa]s?|ntes?|bles?|os|as)\b)\S)', re.IGNORECASE)
# Without marks or accents, "cuando se activa la flag" asks and "cuando se activa la flag el caché se limpia" states. What
# tells them apart is a second clause after the first verb: another verb, or an article right after a noun.
UNACCENTED = re.compile(
    r'^(?:y\s+)?(?:(?:como|cuando|donde|quien(?:es)?)\s+(?:(?:se|podr[ií]a|puede)\s+)*\w+'
    r'|para\s+que\s+(?:(?:no|se)\s+)*\w+|(?:en|a|de|por)\s+que\s+(?:\w+\s+)?(?:(?:no|se)\s+)*\w+)', re.IGNORECASE)
SECOND_VERB = re.compile(r'\b(?:no|ya|lo|se|nos|me|te|les?|es|son|fue|hay|est[aá]n?|tienen?|quedan?|deben?|va|van|nadie|nunca|\w{2,}(?:[aei]mos|ó|aron|ieron))\b', re.IGNORECASE)
BEFORE_ARTICLE = re.compile(r'(\w+)\s+(?:el|la|los|las|un|una)\s', re.IGNORECASE)
LINKS = frozenset('de a en con por para y o que sobre entre desde hasta según segun sin todo toda todos todas ambos ambas'.split())


def states(body):
    """Tells a Spanish statement from a question when it came without its marks."""
    opening = UNACCENTED.match(body)
    rest = body[opening.end():] if opening else ''
    return bool(DECLARATIVE.match(body) or ANSWERED.match(body) or SECOND_VERB.search(rest)
                or any(word.lower() not in LINKS and not word.lower().endswith(('ar', 'er', 'ir')) for word in BEFORE_ARTICLE.findall(rest)))


# The same rules for English. Whisper nearly always ends a question with "?", so these
# expressions mostly cover the question that arrives without the mark or split by a pause.
LEAD_IN_EN = re.compile(
    r"^(?:(?:(?:so|well|okay|ok|hey|also|and|but|now|right|actually|by the way|quick question|one question|"
    r"i have a question|just|uh+|um+|er+m?|h?mm+|oh|sorry|excuse me)\s*[,;:…]?"
    # These also start an ordinary sentence ("you know the answer"): they are a filler only before a comma.
    r"|(?:you know|i mean|like|yeah|yes|no|guys|please)\s*[,…])\s+)+",
    re.IGNORECASE,
)
ASKS_EN = r'(?:what|which|how|when|where|who|why|if|whether)'
# "Let me know when you are done" and "tell me if you need anything" ask for a favor, not for an answer.
TELLS_EN = r'(?:what(?!\s+you\b)|which|how|where|who|why|whether)'
AUXILIARY = r"(?:is|are|am|was|were|do|does|did|can|could|will|would|should|shall|has|have|had|may|might|must)(?:n't)?"
INTERROGATIVE_EN = re.compile(
    r"^(?:(?:in|on|at|for|with|about|to|from|by)\s+)?(?:what|which|when|where|why|who|whom|whose|how)\b"
    r"|^(?:does|did|is|are|was|were|can|could|will|would|should|has|had|may|might)(?:n't)?\s+"
    r"(?:we|you|it|they|this|that|these|those|there|the|a|an|our|your|my|i|he|she|"
    r"any(?:one|body)?|some(?:one|body)?|every(?:one|body)?)\b"
    # "Do the migration first" and "Have a nice day" are orders: without "?", do and have need a subject.
    r"|^(?:do|have)(?:n't)?\s+(?:we|you|it|they|these|those|there|i|any(?:one|body)?|some(?:one|body)?|every(?:one|body)?)\b"
    r"|^(?:does\s+)?any(?:one|body)\s+knows?\b"
    # Indirect question: "we'd like to know what time…", "it's important to know which jobs…".
    r"|^(?:i|we)(?:'d|\s+would)?\s+(?:like|love|want|need|wanted|needed)\s+to\s+"
    r"(?:know|ask|understand|confirm|check|validate)\s+(?:(?:in|on|at|for|with|about|to)\s+)?" + ASKS_EN + r"\b"
    r"|^(?:it(?:'s|\s+is|\s+would\s+be|'d\s+be))\s+(?:important|good|useful|key|helpful|great|nice)\s+to\s+"
    r"(?:know|understand|confirm)\b.*\b" + ASKS_EN + r"\b"
    r"|^(?:i'm|we're|i\s+am|we\s+are|i\s+was|we\s+were)\s+wondering\b|^(?:i|we)\s+wonder\b|^wondering\s+" + ASKS_EN + r"\b"
    r"|^(?:my|the|our|one|another)\s+question\s+is\s+(?:(?:in|on|at|for|with|about|to)\s+)?" + ASKS_EN + r"\b"
    r"|^(?:i'm|i\s+am|i\s+was)\s+curious\s+(?:about\s+)?" + ASKS_EN + r"\b"
    r"|^(?:let\s+(?:me|us)\s+know|help\s+(?:me|us)\s+understand|(?:walk|talk)\s+(?:me|us)\s+through|(?:show|remind)\s+(?:me|us))\s+" + TELLS_EN + r"\b"
    r"|^(?:tell|explain\s+to)\s+(?:me|us)\s+(?:" + TELLS_EN + r"|if(?!\s+you\b)|when(?!\s+(?:you\b|(?:it|that|this)(?:'s|\s+is)\b)))\b",
    re.IGNORECASE,
)
# In English a complete question may end in a preposition ("What is this flag for?"): they do not count as a cut.
# The article is never a capital letter there: "plan A" is complete.
INCOMPLETE_EN = re.compile(r'\b(?:when|if|because|the|(?-i:a)|an|and|or|but)\s*[.?,…]*$', re.IGNORECASE)
# With its closing mark, "do we know when?" is complete and "what happens when?" is not.
COMPLETE_EN = re.compile(r'\b(?:(?:know|knows|since|by|until|till|say|says|said|sure|and|or|exactly|decided?)\s+when'
                         r'|(?:plan|option|version|team|phase|group|type)\s+a)$', re.IGNORECASE)
GENERAL_OPENING_EN = re.compile(r'^what\s+happens(?:\s+then)?\s*[.?,…]*$', re.IGNORECASE)
# "When does it ship?" is a question of its own; "when the build fails" goes on with the previous one.
CONTINUATION_EN = re.compile(r"^(?:when(?!'s|\s+" + AUXILIARY + r"\b)|if|once|after|with|in)\b(?!\s+(?:what|which|who)\b)", re.IGNORECASE)
FRAGMENT_EN = re.compile(
    r"^or\s|^(?:and\s+)?(?:the|an?|our|your|their|my|this|that|these|those|for|of|to|from|on|at|with|in|about|by|like|between|under|during|"
    r"after|before|without|only|maybe|including)\b"
    r"(?!.*\b(?:" + AUXILIARY + r"|i|we|you|they|he|she|it|(?:need|get|goe?|work|run|expire|read|fail|break|use|take|cost|depend)s?|(?:pay|own|send|store|handle|support|include|allow|require|return|create|delete|keep|come|persist|load|scale|replace|connect|write|warn|sync)s|"
    r"(?<!the\s)(?<!a\s)(?<!our\s)\w{3,}ed)\b)", re.IGNORECASE)
# "If it fails does it warn anyone?": the auxiliary before the subject asks on its own.
ALONE_EN = re.compile(r"\b" + AUXILIARY + r"\s+(?:we|you|it|they|i|he|she|the|this|that|there|any(?:one|body)?|some(?:one|body)?)\b", re.IGNORECASE)
# Without its mark, an English question puts the auxiliary before the subject: "when do we deploy". "When we deploy, the job
# runs", "what we need is…", "which means…" and "who approved it was Ana" are statements.
DECLARATIVE_EN = re.compile(
    r"^(?:when|where|why)\s+(?!(?:exactly|else|not)\b|" + AUXILIARY + r"\b)"
    r"|^how\s+(?!(?:many|much|often|long|far|come|to|about|exactly|else)\b|(?:(?!(?:we|i|you|they|it|he|she|this|that|these|those|things)\b)\w+\s+)?" + AUXILIARY + r"\b)"
    r"|^what\s+(?:we|i|you|they|it|he|she|this|that|the|an?|our|my|your|their)\b"
    r"|^what\s+(?:matters?|worries|worried|concerns?|surprise[sd]|helps?|helped|happened|counts?|remains?|changed|bothers?|bothered|hurts?|works?)"
    r"\b.*\b(?:is|was|are|were)\b"
    r"|^which\s+(?:means|meant|leaves?|left|brings?|brought|reminds?|makes?|made|explains?|gives|leads|is\s+(?:why|what|how|good|great|fine|nice|bad))\b"
    r"|^who\s+(?!(?:is|are|was|were)\b)\w+\s+(?:(?!if\b|whether\b|when\b|what\b|how\b|why\b|that\b)\w+\s+){1,4}(?:is|was)\b"
    r"|^who\s+(?:made|did|built|sent|broke|created|opened|fixed|pushed|merged|deployed|changed)\s+(?:that|this)\s+\w+\s+(?:is|was)\b"
    r"|^(?:what|who)\b(?!\s+" + AUXILIARY + r"\b)[^,]+,\s+\S|^while\b[^,]+,\s+\S", re.IGNORECASE)
# "What a mess", "how nice that it is ready" and "what great news" never ask, whatever mark they end with.
EXCLAMATION_EN = re.compile(
    r"^what\s+(?:an?|luck)\b|^how\s+(?:nice|cool|great|funny|sad|lovely|awesome|weird|strange|kind|exciting|terrible|wonderful)\s*(?:$|(?:that|of|it|is\s+that)\b)"
    r"|^what\s+(?:great|good|bad|terrible|awful|lovely|beautiful|amazing|wonderful|horrible|nice|fantastic|awesome)\s+\w+\b(?!.*\b" + AUXILIARY + r"\b)",
    re.IGNORECASE)


# Two words are enough, with the question mark, when they name something: "¿Usamos Redis?", "¿Quién aprueba?", "Why Kafka?".
SHORT = re.compile(
    r'^(?:(?:qu[eé]|cu[aá]l(?:es)?|cu[aá]nt[oa]s?|cu[aá]ndo|d[oó]nde|c[oó]mo|qui[eé]n(?:es)?|usamos|tenemos|hay|est[aá]n?|'
    r'(?:usa|tiene|existe|soporta|necesita|incluye|permite|acepta|requiere|guarda|afecta)n?)'
    r"|(?:what|which|who|whose|when|where|why|how)(?:'s|'re)?|any|(?:support|use|need|require|include|allow|handle)s?)\s+[\w+#.-]{3,}$",
    re.IGNORECASE)


class Rules:
    """Rules of a language to recognize a question and to write it."""

    def __init__(self, lead_in, interrogative, incomplete, complete, general_opening, continuation, fragment, alone, states, exclamation, write):
        self.lead_in, self.interrogative = lead_in, interrogative
        self.incomplete, self.complete = incomplete, complete
        self.general_opening, self.continuation = general_opening, continuation
        self.fragment, self.alone = fragment, alone
        self.states, self.exclamation, self.write = states, exclamation, write

    def body(self, fragment, marked):
        body = self.lead_in.sub('', fragment.partition('?')[0]).strip(' .,!…')
        closed = '?' in fragment
        # One or two words ("¿Qué?", "¿Cómo así?") are not enough to query the project and usually come from noise.
        short = closed and SHORT.match(body) and not lacks_a_subject(body)
        if len(body.split()) < MIN_WORDS and not short and not self.cut(body, closed) and not self.general_opening.match(body):
            return None
        if self.exclamation.match(body):
            return None
        if marked or closed or (self.interrogative.match(body) and not self.states(body)):
            return body.lstrip('¡')
        return None

    def cut(self, body, closed):
        """Tells whether a pause left the question halfway: "¿Qué pasa cuando"."""
        return bool(self.incomplete.search(body)) and not (closed and self.complete.search(body))

    def starts(self, fragment):
        """Tells whether it begins a question of its own, and not the rest of the previous one."""
        body = self.lead_in.sub('', fragment)
        return bool(self.interrogative.match(body)) and not self.continuation.match(body)

    def belongs(self, fragment):
        """Tells whether what Whisper wrote as another question is the end of the previous one."""
        return bool(self.fragment.match(fragment)
                    or (self.continuation.match(fragment) and ',' not in fragment and not self.alone.search(fragment)))


def capital(body):
    return f'{body[:1].upper()}{body[1:1498]}'


RULES = {
    'es': Rules(LEAD_IN, INTERROGATIVE, INCOMPLETE, COMPLETE, GENERAL_OPENING, CONTINUATION, FRAGMENT, ALONE, states, EXCLAMATION,
                lambda body: f'¿{capital(body)}?'),
    'en': Rules(LEAD_IN_EN, INTERROGATIVE_EN, INCOMPLETE_EN, COMPLETE_EN, GENERAL_OPENING_EN, CONTINUATION_EN, FRAGMENT_EN, ALONE_EN,
                DECLARATIVE_EN.match, EXCLAMATION_EN, lambda body: f'{capital(body)}?'),
}
LANGUAGES = (*RULES, 'auto')
SPANISH = frozenset('el la los las un una de del que qué en es y por para con se no lo como cómo cuál cuándo dónde '
                    'quién esto eso hay al su más pero si'.split())
ENGLISH = frozenset('the a an of to in is are and for with it that this what which how when where who why does do '
                    'did can will would should we you they there if on has have had could was were been not any anyone '
                    'anybody someone somebody our your my i he she be at from by about'.split())


def rules_for(language, text=''):
    """Rules of the session language; in automatic, those of the language the text looks most like."""
    if language in RULES:
        return RULES[language]
    if '¿' in text or '¡' in text:
        return RULES['es']
    words = re.findall(r"[a-záéíóúüñ']+", text.lower())
    spanish = sum(word in SPANISH for word in words) + sum(any(letter in 'áéíóúñ' for letter in word) for word in words)
    return RULES['en'] if sum(word in ENGLISH for word in words) > spanish else RULES['es']


class QuestionFragments:
    """Joins the parts of a question that a pause in speech left apart.

    Whisper writes the pause as two sentences ("¿En qué podría afectar? ¿La flag del backend?") or the
    microphone sends it in two audio chunks ("¿Qué pasa cuando" and then "se activa la flag").
    """

    # Seconds of silence after which the rest of a question is no longer expected.
    WAIT = 8
    # The rest arrives transcribed: besides the silence, the longest audio chunk, its closing pause and the transcription.
    PATIENCE = WAIT + 20

    def __init__(self):
        # The opening kept: its text, whether it is only a general one ("¿Qué pasa?"), when it ended, when it arrived and its language.
        self.pending = None

    def scan(self, text, language='es', start=None, end=None):
        """Returns the questions of a transcribed text. `start` and `end` are the seconds of the recording where its voice is:
        the wait for the rest of a question counts only the silence, not what the rest or its transcription take."""
        now = time.monotonic()
        start, end = now if start is None else start, now if end is None else end
        rules = rules_for(language, f'{self.pending[0] if self.pending else ""} {text}')
        questions = []
        previous = None
        for position, (fragment, marked) in enumerate(fragments(text)):
            candidate = rules.body(fragment, marked)
            tail = fragment.strip(' .,!?…')
            own = rules.starts(tail)
            if self.pending:
                opening, general, ended, *_rest = self.pending
                if start - ended < self.WAIT and not own and (not general or rules.continuation.match(tail)):
                    candidate = f'{opening} {lowercase_start(tail)}'
                    self.pending = None
                else:
                    questions.extend(self.flush())
            elif candidate and not own and previous == position - 1 and rules.belongs(tail):
                candidate = f'{questions.pop()} {lowercase_start(candidate)}'
            if not candidate:
                continue
            general = bool(rules.general_opening.match(candidate))
            if general or rules.cut(candidate, '?' in fragment):
                self.pending = (candidate[:250], general, end, now, rules)
            else:
                questions.append(candidate)
                previous = position
            start = end  # The next sentence of the same text follows without a silence worth counting.
        return [rules.write(question) for question in questions]

    def expired(self, at_once=False):
        """The opening whose rest did not arrive in time, or that nobody will complete, written as a question."""
        if not self.pending or not (at_once or time.monotonic() - self.pending[3] >= self.PATIENCE):
            return []
        rules = self.pending[4]
        return [rules.write(question) for question in self.flush()]

    def flush(self):
        """Lets go of the opening kept: it is still a question if it names something ("¿Qué pasa cuando" does not)."""
        opening, self.pending = self.pending, None
        return [opening[0]] if opening and not lacks_a_subject(opening[0]) else []


def lowercase_start(text):
    first = text.split(' ', 1)[0]
    # An acronym ("API") and the English pronoun "I" keep the capital letter.
    keep = (first.isupper() and len(first) > 1) or first == 'I' or first.startswith("I'")
    return text if keep else text[:1].lower() + text[1:]


def extract_questions(text, language='es'):
    rules = rules_for(language, text)
    for fragment, marked in fragments(text):
        question = rules.body(fragment, marked)
        if question:
            yield rules.write(question)


def fragments(text):
    cleaned = ANNOTATION.sub(' ', text).replace('\r', '\n')
    segments = []
    for segment in SENTENCE_END.split(cleaned):
        if segments and (TITLE.search(segments[-1]) or INITIALS.search(segments[-1]) and segment[:1].islower()):
            segments[-1] += f' {segment}'
        else:
            segments.append(segment)
    for segment in segments:
        for index, fragment in enumerate(segment.split('¿')):
            fragment = ' '.join(fragment.split())
            if fragment and any(letter.isalpha() for letter in fragment):
                yield fragment, bool(index)


# Words that name nothing an agent can search for: interrogatives, articles, pronouns, demonstratives,
# catch-all verbs and tags, in Spanish and in English. A question made only of them ("¿No es cierto?",
# "¿Para qué se está usando?", "Does that make sense?") is a filler or lacks a subject.
EMPTY_WORDS = frozenset("""
que cual cuales quien quienes como cuando donde cuanto cuanta cuantos cuantas por para porque
el la los las lo un una unos unas este esta esto estos estas ese esa eso esos esas aquel aquello aqui ahi alli asi
se me te nos le les ello ellos ella ellas yo tu usted ustedes nosotros mi su sus
de del al a en con sin sobre y o pero si no ya mas muy tambien entonces pues bueno
es son era fue ser sera seria esta estan estaba estar estamos hay habia haber ha han he va van voy vamos iba ir
hace hacen hacer hacemos haciendo hizo pasa pasan paso pasar pasando puede pueden podria podemos poder
tiene tienen tener tenemos sirve sirven funciona funcionan usa usan usando usar usamos dice dicen decir
quiere quieren significa debe deben toca queda
cosa cosas tema algo nada todo tipo parte forma manera caso alguna alguno alguien pregunta preguntas duda dudas
cierto verdad claro acuerdo vale ok okay bien entiende entienden explico escuchan escucha oyen oye seguro serio parece
what which who whom whose how when where why is are was were be been being am do does did done doing
have has had it this that these those there here they them he she we you i me us my your our their
the an of to in on for with at by from and or but so then not yes just also too very really
can could would should will shall may might must go going goes gonna get gets got make makes
use uses used using work works happen happens happened happening mean means
thing things stuff something anything everything one ones way kind sort about like any question questions
right sure clear sense hear listening isn t s
""".split())


# What people ask each other in a call, without accents or marks: no folder and no web page has the answer.
SMALL_TALK = re.compile(
    r'^(?:(?:y|si|and|so|(?:hi|hey|hello|hola|good (?:morning|afternoon|evening)|buen[oa]s (?:dias|tardes|noches))'
    r'(?: (?:everyone|everybody|all|team|guys|folks|there|a tod[oa]s|tod[oa]s|equipo|chicos))?) )*(?:'
    r'todo bien(?: por \w+)?$|esperamos a alguien(?: mas)?$|(?:ya )?llego todo el mundo$'
    r'|(?:is )?everything (?:ok|okay|good)(?: (?:over )?there| so far)?$|shall we (?:start|begin|continue)$'
    r'|are we (?:still )?(?:waiting for|missing) (?:anyone|anybody|someone|somebody)(?: else)?$|'
    r'como (?:estas?|estan|vas?|van|vamos|siguen|has estado|han estado)(?: (?:tod[oa]s|ustedes|usted|hoy|chicos|muchachos|equipo))*$'
    r'|como (?:te|les|le) (?:va|fue|ha ido|han ido)\b(?! a \w+[aei]r\b)|como (?:amanec|durmi)\w+|como (?:dices?|dijiste)$'
    r'|que tal(?:$| (?:el|la|las|los|tu|su|sus|tus) (?:fin|dia|semana|vacaciones|viaje|almuerzo|puente|noche)\b)|que mas(?:$| como\b)|que (?:hubo|opinan|piensan|dicen)$'
    r'|(?:me|nos) (?:oyen?|oyes|escuchan?|escuchas|copian?|siguen|sigues|ven?|ves)(?: \w+){0,2}$'
    r'|(?:se )?(?:ven?|escuchan?|oyen?) (?:bien )?(?:mi |la |el )?(?:pantalla|camara|microfono|audio)(?: bien)?$'
    r'|(?:hay |tienen )?(?:alguna |otra )*(?:preguntas?|dudas?|comentarios?)(?: (?:antes|hasta|mas)\b.*)?$'
    r'|(?:ya )?(?:estamos|estan|entraron|llegaron) tod[oa]s$|(?:me |nos )?(?:puedes?|pueden|podrias?) repetir(?: \w+){0,2}$'
    r'|en que (?:estabamos|ibamos)(?: (?:ah|eh|ya|si|bueno|entonces|ayer|hoy)\b.*)?$|quien(?:es)? (?:habla|sigue|falta|faltan|empieza|comienza)$'
    r'|how (?:are|is|s|have) (?:you|things|it|everyone|everybody)(?: (?:all|guys|been|going|doing|feeling|today|everyone|team|so far))*$'
    r'|how (?:was|were) (?:your|the) (?:weekend|trip|vacation|holidays?|day|night|flight|lunch)\b|what s (?:up|new)\b|what (?:else|now)$'
    r'|(?:can|could) (?:you|everyone|everybody|anyone|anybody)(?: all| guys)? (?:hear|see) (?:me|us|my (?:screen|camera|slides)|the screen)\b'
    r'|can you (?:please )?(?:repeat|say) (?:that|it)(?: again| please)*$|(?:is|are) (?:everyone|everybody|we|you)(?: all)? (?:here|there|ready|good|set)$|am i audible$'
    r'|any (?:questions?|comments?|thoughts?|updates?|news|ideas?|luck)(?: (?:before|so far)\b.*)?$'
    r'|who(?: s| is)? (?:next|there|talking|speaking|missing)$'
    r')')


def lacks_a_subject(question):
    """Tells whether the question names nothing to search for: asking it would spend a query with no possible answer."""
    letters = unicodedata.normalize('NFD', question.casefold())
    words = re.sub(r'[^a-z0-9]+', ' ', ''.join(letter for letter in letters if not unicodedata.combining(letter))).split()
    return all(word in EMPTY_WORDS for word in words) or bool(SMALL_TALK.match(' '.join(words)))
