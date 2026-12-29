"""The site and the documents: everything they point to inside the repository exists."""
import importlib.util
import re
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
HOME = 'https://eduer-jb.github.io/meetintune/'
DOCUMENTS = ('README.md', 'README.es.md', 'SECURITY.md', 'CONTRIBUTING.md', 'CHANGELOG.md', 'docs/setup.md',
             'docs/setup.es.md')


def local(address):
    """The path inside the repository or the site, or None for another site or an anchor of the same page."""
    parts = urlsplit(address)
    return None if parts.scheme or parts.netloc or not parts.path else unquote(parts.path)


class SiteTests(unittest.TestCase):
    def test_the_site_builds_and_its_pages_only_point_to_files_it_has(self):
        spec = importlib.util.spec_from_file_location('site_build', ROOT / 'site/build.py')
        site = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(site)
        with tempfile.TemporaryDirectory() as temporary:
            output = site.build(Path(temporary) / 'site')
            missing = []
            for page in output.rglob('*.html'):
                text = page.read_text(encoding='utf-8')
                addresses = re.findall(r'(?:href|src)="([^"]+)"', text)
                # The address of the image for sharing is absolute: the site it names is this one.
                addresses += ['/' + found for found in re.findall(rf'content="{re.escape(HOME)}([^"]+\.png)"', text)]
                for address in addresses:
                    path = local(address)
                    if path is None:
                        continue
                    target = output / path.lstrip('/') if path.startswith('/') else page.parent / path
                    if not (target / 'index.html' if target.is_dir() else target).is_file():
                        missing.append(f'{page.relative_to(output)}: {address}')
            for sheet in output.glob('*.css'):
                for address in re.findall(r'url\(["\']?([^"\')]+)', sheet.read_text(encoding='utf-8')):
                    if not address.startswith(('data:', '#')) and not (sheet.parent / address).is_file():
                        missing.append(f'{sheet.name}: {address}')
        self.assertEqual(missing, [])

    def test_the_documents_only_link_to_files_of_the_repository(self):
        missing = []
        for name in DOCUMENTS:
            page = ROOT / name
            text = re.sub(r'`[^`\n]+`', '', page.read_text(encoding='utf-8'))  # An example between backticks is not a link.
            for address in re.findall(r'\]\(([^)\s]+)\)', text) + re.findall(r'(?:src|srcset|href)="([^"]+)"', text):
                path = local(address)
                if path is not None and not (page.parent / path).exists():
                    missing.append(f'{name}: {address}')
        self.assertEqual(missing, [])

    def test_the_install_commands_name_the_current_version(self):
        source = (ROOT / 'meetintune/__init__.py').read_text(encoding='utf-8')
        version = re.search(r"__version__ = '([^']+)'", source).group(1)
        pages = DOCUMENTS + ('site/index.html', 'site/es/index.html')
        named = {(name, found) for name in pages
                 for found in re.findall(r'(?:meetintune\.git@|git clone --branch )v([\w.]+\w)', (ROOT / name).read_text(encoding='utf-8'))}
        self.assertEqual({found for _, found in named}, {version}, named)


if __name__ == '__main__':
    unittest.main()
