import subprocess
import time
import unittest

from meetintune import i18n
from meetintune.answer import reason_from
from meetintune.redaction import redact


# Example credentials, fake on purpose. Those of a known format are put together here so that no scanner takes them for real.
RANDOM = 'a1B2c3D4e5'
# A text and the part of it nobody may see.
SECRETS = [
    ('<password encoding="plain">S3cret99</password>', 'S3cret99'), ('<password><![CDATA[S3cret99]]></password>', 'S3cret99'),
    ('masterKey: "Password1x"', 'Password1x'),
    ('OPENAI_API_KEY=sk-proj-' + RANDOM * 4, 'sk-proj'), ('sk-ant-api03-' + RANDOM * 4, RANDOM), ('usa ghp_' + RANDOM * 4, RANDOM),
    ('github_pat_' + RANDOM * 4, RANDOM), ('gho_' + RANDOM * 4, RANDOM), ('glpat-' + RANDOM * 2, RANDOM),
    ('AKIAIOSFODNN7EXAMPLE', 'IOSFODNN7'), ('AIza' + RANDOM * 4, RANDOM), ('xoxb-123456789012-' + RANDOM, RANDOM),
    ('sk_live_' + RANDOM * 2, RANDOM), ('whsec_' + RANDOM * 3, RANDOM), ('npm_' + RANDOM * 4, RANDOM),
    ('SG.' + RANDOM * 2 + '.' + RANDOM * 4, RANDOM), ('hf_' + RANDOM * 4, RANDOM), ('ya29.' + RANDOM * 3, RANDOM),
    ('eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N', 'dozjg'), ('Authorization: Bearer ' + RANDOM * 2, RANDOM),
    ('Authorization: Basic dXN1YXJpbzpjbGF2ZQ==', 'dXN1'), ('Authorization: Basic YWRtaW46YWRtaW4=', 'YWRt'),
    ('Basic dXNlcjpwYXNz', 'dXNl'), ('-----BEGIN RSA PRIVATE KEY-----\nMIIEow\nabc\n-----END RSA PRIVATE KEY-----', 'MIIE'),
    ('https://hooks.slack.com/services/T000/B000/XXXXXXXX', 'XXXX'), ('https://discord.com/api/webhooks/1/Ab-c', 'Ab-c'),
    ('postgres://admin:hunter22@db.local/app', 'hunter22'), ('postgres://user:p@ssw0rd@host/db', 'ssw0rd'),
    ('redis://:hunter2x@cache:6379/0', 'hunter2x'), ('mysql://root:a@b@c1@10.0.0.1:3306/x', 'c1'), ('amqps://u:p:w@h/v', 'p:w'),
    ('DATABASE_URL="postgresql+psycopg2://u:s3cr3t@h/db"', 's3cr3t'),
    # What a command takes, and a value said in a sentence about something.
    ('mysql -u root -pS3cret99 app', 'S3cret'), ("mysqldump -p'a b c1' app", 'b c1'), ('curl -s -u admin:S3cret99 https://x.co/a', 'S3cret'),
    ('mysql -h db \\\n  -pS3cret99 app', 'S3cret'),
    ("mysql -pS3c'ret99' app", 'ret99'), ('{"run": "mysql -pS3cret99", "b": 1}', 'S3cret'), ('sshpass -p S3cret99 ssh x', 'S3cret'),
    ('curl https://x.co/a \\\n  -u admin:S3cret99', 'S3cret'), ('curl "https://x.co/?a=1&b=2" -su "admin:S3cret 99"', '99'), ('curl -u S3cret99: https://x.co', 'S3cret'), ('curl -uadmin:S3cret99 https://x.co', 'S3cret'),
    ('curl -u admin:S3cr\\!et99 https://x.co', 'et99'), ('mysql -pS3cr\\$et99 app', 'et99'),
    ('La clave del wifi es Oficina2024', 'Oficina'), ('La clave del ordenador es Oficina2024', 'Oficina'), ('La clave de la alarma es 4829135791', '4829'), ('The password for the staging database is Hunter2024x.', 'Hunter'),
    # Alone in its line, even a short one.
    ('password: abc', 'abc'), ('PASSWORD=abc12', 'abc12'), ('password: abc\r\nuser: ana', 'abc'), ('  "password": "abc",', 'abc'), ('user: ana\npassword: 12345\nport: 1', '12345'),
    # Assigned to the name of a secret.
    ('DB_PASSWORD=supersecretpass', 'supersecret'), ('MYSQL_ROOT_PASSWORD: rootroot', 'rootroot'), ('ADMIN_PASS=letmeinnow', 'letmein'),
    ('api_key: abcdefghijklmn', 'abcdef'), ('password: correcthorse', 'correct'), ('DB_PASSWORD=x7,Kq9zLm2p', 'Kq9z'),
    ('DB_PASSWORD=x7;Kq9zLm2p', 'Kq9z'), ("password = 'x7,Kq9zLm2p'", 'Kq9z'), ('PASSWORD=12345678', '12345678'),
    ('password: 12345678', '12345678'), ('La contraseña es 12345678', '12345678'), ('| DB_PASSWORD | 12345678 |', '12345678'),
    ('token = 123456', '123456'), ('password = Sup3rS3cret.Pass', 'Sup3r'), ('password: Sup3rS3cret.Pass', 'Sup3r'),
    ('password: hunter', 'hunter'), ('  password: hunter\n  user: ana', 'hunter'), ('"password": "hunter",', 'hunter'),
    ('MYSQL_ROOT_PASS=abc123xyz', 'abc123'), ('"password": "hunter2abc"', 'hunter2'), ("{'api_key': 'abc123def456ghi'}", 'abc123'),
    ('DB_PASS=Sup3rSecreta99', 'Sup3r'), ('pwd = "Xk92mfLq0aZ"', 'Xk92'), ('El valor de CLAVE_PRUEBA es `valor-falso-12345`.', 'falso'),
    ('primary_key: EGY8WhulUOXixybod7ZWwMIL68R9o5kC', 'EGY8'), ('hash_key = "k3yS3cr3tValue99"', 'k3yS'),
    ('SECRET_HASH_KEY=valueWithoutDigits', 'valueW'), ('STRIPE_LIVE_KEY=abc123def', 'abc123'), ('**DB_PASSWORD**: hunter2x', 'hunter2x'),
    ('**DB_PASSWORD:** hunter2x', 'hunter2x'), ('| DB_PASSWORD | hunter2x |', 'hunter2x'), ("password => 'hunter2x'", 'hunter2x'),
    ('password := "hunter2x"', 'hunter2x'), ('mysql --password hunter2x', 'hunter2x'), ('--token abc123def', 'abc123'),
    ('La contraseña es hunter2x y ya', 'hunter2x'), ('The password is hunter2x.', 'hunter2x'), ('la clave: supersecreta', 'supersecreta'),
    ('La clave: correcthorse para entrar', 'correcthorse'), ('contraseña: bienvenido para entrar', 'bienvenido'),
    ('auth_token: supersecrettoken', 'supersecret'), ('secrets.yml:password: hunter2', 'hunter2'), ('token.txt:correcthorse', 'correct'),
    ('token.txt:abc123def', 'abc123'), ('PASSWORD="correct horse battery staple"', 'correct'), ('PASSWORD=Secret(123)', 'Secret'),
    ('db.password=correcthorse', 'correct'), ('spring.datasource.password=hunter2x', 'hunter2x'),
    ('Server=db;Password=hunter2x;Database=app', 'hunter2x'), ('password=abc123def,user=ana', 'abc123'),
    ('password:\n  hunter2x', 'hunter2x'), ('refresh_token → a1b2c3d4e5', 'a1b2'), ('config.token:abc123def', 'abc123'),
    ('curl "https://x.com/?token=abc123def"', 'abc123'), ('contrasena=correcthorse', 'correct'), ('aws pass: correcthorse', 'correct'),
    ('token: a8f3k29dkq02 caduca', 'a8f3'), ("SecretKey = 'django-insecure-9x8y7z6w5v'", 'django'),
    ('client_secret: "abcdefghijk"', 'abcdef'),
    # Names written together, in XML, and with the tilde of the ñ as a character of its own.
    ('masterKey: "kP9x(Qw7zL2m"', 'kP9x'), ('accountKey: "prod_7fKqLmZxWvTr"', '7fKq'), ('signingKey: whk_9aBcDeFgHiJkLm', '9aBc'),
    ('masterKey: Md5Xk29fLqZ8r', 'Md5X'), ('encryptionKey: "a8f3k29dkq02"', 'a8f3'), ('masterKey = "a8f3k29dkq02"', 'a8f3'), ("signingKey: 'a8f3k29dkq02'", 'a8f3'),
    ('AccountName=x;AccountKey=a8f3k29dkq02==;EndpointSuffix=core', 'a8f3'), ('passphrase: hunter2x', 'hunter2x'), ('dbpass=hunter2x', 'hunter2x'),
    ('<password>hunter2x</password>', 'hunter2x'), ('<password>correcthorse</password>', 'correct'), ('<accessToken>a8f3k29dkq02</accessToken>', 'a8f3'),
    ('contrasen\u0303a: hunter2x', 'hunter2x'), ('La contrasen\u0303a es hunter2x', 'hunter2x'),
    # The value used when the variable is missing, and texts inside the code that makes the value.
    ("SECRET_KEY = os.environ.get('SECRET_KEY', 'django-insecure-9x8y7z6w5v')", 'insecure'),
    ("SECRET_KEY = os.environ.get('SECRET_KEY', 'changeme')", 'changeme'), ("process.env.API_KEY || 'a8f3k29dkq02'", 'a8f3'),
    ("const apiKey = process.env.API_KEY || 'a8f3k29dkq02';", 'a8f3'), ("apiKey: process.env.API_KEY ?? 'supersecret',", 'supersecret'),
    ('os.getenv("DB_PASSWORD", "hunter2x")', 'hunter2x'), ("ENV.fetch('SECRET_KEY_BASE', 'correcthorse')", 'correct'),
    ("config('SECRET_KEY', default='correcthorse')", 'correct'), ("secret = os.getenv('FOO') or 'correcthorse'", 'correct'),
    ("const jwtSecret = process.env.JWT || 'correcthorse'", 'correct'), ('password: ${DB_PASSWORD:-hunter22}', 'hunter22'),
    ('DB_PASSWORD=${DB_PASSWORD:-changeme}', 'changeme'), ('${db.password:changeit}', 'changeit'),
    ("token = jwt.encode(payload, 's3cr3tK3y99', algorithm='HS256')", 's3cr3t'), ("password = hash_password('hunter2x')", 'hunter2x'),
    ("env('APP_KEY', 'base64:abc123def456')", 'abc123'),
]
# What a person needs to read: where the answer comes from, code without values, and sentences.
NORMAL = [
    'encryptionKey: AES-256-GCM', '| masterKey | varchar(255) |', 'signingKey: SigningKeyV2Config', 'accountKey: "customer_id_v2"',
    'masterKey: Boolean(status1)', 'accountKey: "oauth_2fa_id"', 'signingKey: sha256(user1)',
    'src/auth/token_service.py:create_token', 'src/auth/token.ts:L120-L135', 'src/auth/token.ts:120',
    'app/services/token_service.rb:TokenService#create', 'auth/password.go:HashPassword()', 'auth/password.go:HashPassword:42',
    'tests/test_token.py::test_creates_token', 'src/auth/token_service.py:create_token, línea 40',
    '(src/auth/token_service.py:create_token).', '`src/auth/token_service.py`:`create_token`', 'config/credentials.yml:production',
    'token_service.py: genera el identificador', 'El secret_key: settings/base.py:12 lo define', 'refresh_token → services/auth2.py',
    'meetintune/tokens.py:120-135', '`SECRET_KEY`: `.env:12`', 'password: config/database.yml:8',
    'Palabra clave: idempotencia. El reintento usa la misma.', 'Palabras clave: reintentos, idempotencia',
    'csrf_token = get_token(request)', 'token = jwt.encode(payload, key, algorithm="HS256")', 'private tokenService: TokenService',
    'constructor(private passwordHasher: PasswordHasherService) {}', 'password: SecretStr', 'All tests pass: verified in CI.',
    'Basic authentication', 'Usa Basic authentication con TLS', 'Basic Authentication', 'El token: expira en una hora',
    'El token: generado por el servidor en cada inicio', 'The token: expires after one hour',
    'La clave: mantener el orden de los mensajes', 'password: string;', 'password: required', 'La contraseña: obligatoria',
    'access_token: string | null', 'El token es generado por TokenService y la clave es obligatoria.',
    'La contraseña se valida en auth.py:40', 'max_tokens = 100000', 'max_tokens: 100000', 'TOKEN_LIMIT=2000000',
    'ACCESS_TOKEN_EXPIRE_SECONDS=864000', "foreign_key: 'customer_id'", 'primary_key = account_uuid', 'user_cache_key: user_profile',
    'api_key: process.env.API_KEY', 'api_key = process.env.API_KEY;', "api_key = os.environ['API_KEY']", 'api_key: ${API_KEY}',
    'password: ${{ secrets.DB_PASSWORD }}', '| token | validated |', 'token => validate(token)', 'La llave de caché: usuario42',
    'primary key: user_id2', 'La clave es sincronizacion_nocturna_job', 'password = request.form["password"]', 'token = self.token',
    'const token = req.headers.authorization;', 'password = getpass()', 'token: req.body.token,', 'http://localhost:3000/@vite/client',
    'http://localhost:8080 y escribe a ana@example.com', 'http://127.0.0.1:8765', 'la clave primaria es user_id',
    'secret_key = settings.SECRET_KEY', "permit('token', 'username')", "['password', 'username']", 'Authorization: Token',
    'credentials:\n  username: ana', 'The access key is stored in the keychain', '¿El secreto está en Vault? Sí: lo lee deploy.sh.',
    'El job corre a las 06:00 y reintenta 3 veces.', 'max_tokens is 128000 in this model', 'Las contraseñas: se guardan con bcrypt',
    'The passing tests: verified', 'compass: northwest', 'bypass: enabled', 'keyboard: qwertyuiop', 'monkey = capuchin',
    'def create_token(self, user): return self.sign(user)', 'const { token } = useSession();', 'if token == expected:',
    'El secreto → rotación cada 90 días',
    'mysql -p app', 'mysql -h db -P 3306', 'curl -s https://api.x.co:8080/v1', 'curl -u $USER:$PASS https://x.co', 'curl http://localhost:3000/a:b',
    'La clave de caché es usuario4242', 'El token de acceso es oauth2_token', 'La contraseña del panel es auth.py:40',
    '# token for each user\nuser_id = lookup_user2(name)', '// secret to use\nconst region = "us-east-1"', '# password for staging\nhost: db01.internal',
    'The token for the API: https://docs.example.com/v2/auth', 'La clave de la función es process_v2(data)', 'La clave del release es v1.2.3-beta',
    'La clave del sprint es PROJ-1234', 'docker run --name mysql -p3306:3306', 'docker run --name=mysql -p127.0.0.1:3306:3306 x',
    'find /var/lib/mysql -perm 600', 'find /etc/mysql -print0 | xargs ls', 'docker run --rm curlimages/curl -u 1000:1000', 'curl --user-agent foo:bar1 x', 'http-server -a localhost:8080', 'mysql -h db -port 3306',
    'mysql -p"$DB_PASS" app', 'curl -u ana:"$PASS" https://x.co', 'password: bool', 'max_password: 128', 'self._password = value',
    '<password>${env.DB_PASSWORD}</password>', '<password>string</password>', '<token>opaque</token>', '<monkey>capuchin1</monkey>',
    'MasterKey = "master_key",', 'signingKey: Boolean(status?.hasSigning),', 'type SigningKey = CertSigningKey | RsaSigningKey;',
    'masterKey = os.environ["MASTER_KEY"]', 'encryptionKey: string;', 'passphrase: required', 'const signingKey = await loadKey();',
    'La clave del cifrado es AES-256-GCM', 'password: str', '  password: nil', 'password: text',
]
# They get through, and SECURITY.md says so.
KNOWN_LIMITS = [
    'the database password is hunter', 'Authorization: Token abcdefgh', 'key = a8f3k29dkq02', 'postgres://user:pa/ss@host/db', 'el token es abc12',
    'the password (hunter2x)', 'password = getpass(correcthorse)', 'the password is correcthorse',
]


class RedactionTest(unittest.TestCase):
    def setUp(self):
        i18n.use('en')

    def test_hides_every_credential_of_the_table(self):
        for text, secret in SECRETS:
            with self.subTest(text):
                self.assertIn(secret, text)
                self.assertNotIn(secret, redact(text))
                self.assertIn('[hidden]', redact(text))

    def test_leaves_citations_code_and_sentences_whole(self):
        for text in NORMAL:
            with self.subTest(text):
                self.assertEqual(redact(text), text)

    def test_hides_only_the_value(self):
        for text, expected in (
                ("SECRET_KEY = os.environ.get('SECRET_KEY', 'django-insecure-9x8y7z6w5v')", "SECRET_KEY = os.environ.get('SECRET_KEY', '[hidden]')"),
                ("const key = process.env.API_KEY || 'a8f3k29dkq02';", "const key = process.env.API_KEY || '[hidden]';"),
                ('postgres://user:p@ssw0rd@host/db', '[hidden]host/db'),
                ('Server=db;Password=hunter2x;Database=app', 'Server=db;Password=[hidden];Database=app'),
                ('src/auth/token.py:create_token usa DB_PASSWORD=x7,Kq9zLm2p aquí', 'src/auth/token.py:create_token usa DB_PASSWORD=[hidden] aquí'),
                ('credentials:\n  username: ana\n  password: hunter2x\n', 'credentials:\n  username: ana\n  password: [hidden]\n')):
            self.assertEqual(redact(text), expected)
            self.assertEqual(redact(redact(text)), expected)

    def test_the_limits_of_the_documentation_are_the_real_ones(self):
        for text in KNOWN_LIMITS:
            self.assertEqual(redact(text), text)

    def test_a_long_odd_text_does_not_stop_the_answer(self):
        began = time.monotonic()
        for part in ('a-', 'a.', 'token', 'token:', 'token=', 'token = f(', 'a://b:', 'eyJ-', 'eyJaaaaaaaaaaa.', '-----BEGIN ', 'token   ', 'token=a,',
                     'mysql ', 'mysql -p ', 'curl -u ', 'clave de ', 'password: \n', 'token=a.a.a.', 'token: Aa', 'token || "aaaaaa" ', '`"', 'token.py:a.', '<password>', '<password>a</', ' ', '_key', 'Aa', '"token", '):
            for before in ('', 'token: ', 'x://'):
                redact(before + part * (20_000 // len(part)))
        reason_from(subprocess.CompletedProcess([], 1, '', 'a-' * 10_000))
        # One of them alone took eleven seconds.
        self.assertLess(time.monotonic() - began, 8)


if __name__ == '__main__':
    unittest.main()
