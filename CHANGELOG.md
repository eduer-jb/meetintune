# Changelog

Versions follow [SemVer](https://semver.org/). Before 1.0.0, a minor version could change behavior.

## 1.0.0 — 2026-12-27

The first stable version.

- **Each session can choose the model of its agent.** The panel lists the ones your account has, as the agent itself gives them, and goes before the model given in the terminal.
- **Antigravity no longer searches the web with "Folder only".** Its own search was available in every query and its permission rules do not stop it. Now each query only has the tools for its sources.
- **"Folder and web" looks in the folder first**, and searches the web only when the folder does not have the answer. Claude Code sometimes searched both at once, or searched to confirm what it had already found.
- **Antigravity can search the web** too, with "Folder and web" or "Web only"; with the latter it cannot read files.
- Antigravity receives the question through its input and no longer as an argument, so other accounts on the computer cannot see it in the process list.
- Antigravity says why it refused a query when it only wrote the reason among its errors, such as a model it does not know.
- The information icon under the session form is round again.
- A sessions file that cannot be read is never saved over: a copy is set aside even when its text is damaged, and if no copy can be made the file stays as it was.
- A session whose folder is missing for a while, such as one on an external disk, keeps its context and opens it again when the folder is back.
- **Ask** also appears on a question that failed, timed out or got no evidence, to ask it again.
- When a query runs out of time, or the panel closes, the agent stops with every program it started. It used to keep running, and spending, in the background.
- If the graphics card fails, Whisper transcribes the phrase without it instead of losing it.
- **Meeting audio** keeps the chosen device while it is unplugged, does not choose the microphone on its own as the audio of the call, and asks for a device before listening instead of opening the tab picker.
- Listening does not start if you stopped sharing the call while the browser asked for the microphone.
- **Codex no longer searches the web with "Folder only".** Its search is on by default and the panel did not turn it off. The apps and plugins of the ChatGPT account and the browser are off in every query too.
- **Copilot no longer has access to your earlier conversations.** It carries a tool that searches all of them, from any project, and a query did not take it away. Now a query only has the tools for reading the folder.
- With "Folder only", an answer that cites a web page is not shown: nobody opened that page, so it came from the memory of the agent.
- The panel now finds every file with which a repository brings programs, in all the folders up to its root: plugins and language servers for Copilot, and hooks, plugins and MCP servers for Antigravity, which was not checked. They ask for the same "Hooks and MCP servers" permission.
- With OpenCode and a subfolder as context, the links of the whole repository are checked, because OpenCode reads all of it.
- The commands Codex runs no longer receive the variables of the terminal where the panel was opened.
- **OpenCode can search the web** too, through Exa or the company your OpenCode settings name.
- **Codex can search the web** with "Folder and web" (an index of pages, without opening live addresses) and "Web only" (live results, without access to files).
- Antigravity answers again from the folder: its current version cannot search without the terminal, so the panel searches for it and hands over the related files, without secret files or links.
- When an agent fails, the card says the reason the agent gave, such as a usage limit, and not only to check its login.
- An answer from Copilot or OpenCode is no longer lost because the agent left out a field of the format or wrote text around it.
- The card says when the agent or the folder is gone. A question repeated while there is no agent is listed once.
- Spanish questions that Whisper writes without marks or accents are detected ("Que job reintenta los webhooks", "Quien aprobó el cambio"), and "Qué bueno que ya quedó listo" is no longer taken as a question.
- "¿Usamos Redis?", "¿Hay tests?" and other two-word questions with a subject are detected in Spanish.
- The summary of a session shows the HTML of an answer as text, so opening it fetches nothing, also after a block of code left open.
- An error under the session form no longer looks like a success.
- The reason of a failed query is shown without credentials or terminal codes, for every agent.
- Hugging Face, Google and Discord credentials are hidden too, as well as passwords in bold, in a table or after `--password`, and names such as `foreign_key` or `cache_key` no longer hide the column next to them, unless what follows looks like a key.
- `http://localhost:8767` leads to the panel, and an invalid request or port gets a clear message.

## 0.5.0 — 2026-12-21

- **Meeting audio** chooses where the call comes from: **Browser tab** (Chrome, Edge, Brave and other Chromium-based browsers), or **Audio device**, a device that carries the call. With a virtual audio device (BlackHole on macOS, VB-CABLE on Windows, the output monitor on Linux) the meeting is heard in any browser, Firefox and Safari included, and from desktop Zoom or Teams. The device list puts the virtual ones first and chooses one on its own; the panel shows the steps for each system.
- In a browser that does not share tab audio, the panel says so before opening the share picker, instead of failing after it.
- The texts no longer ask for Chrome: the panel works in any current browser.
- On Linux, Whisper is now installed from the official whisper.cpp build into the data folder, with `sudo apt install libgomp1` as its only system step. The guide used to ask for Homebrew, which most Linux systems do not have.
- The setup guides are now tested: every change checks their commands, and every week a workflow runs them on Linux, Windows and macOS and transcribes a spoken question with each engine.
- The panel, the README and the site remind you to tell the people in the call that Meet in Tune transcribes what they say. The site footer says that GitHub Pages logs visitors' IP addresses and that the software comes without warranty.
- Without the access key, the panel says where the link is (the last one in the terminal where Meet in Tune runs) and what to do if that terminal was closed.
- The logo of the panel opens the project site, in the language of the panel.
- New logos: the waves symbol in its square and the wordmark, for dark and light backgrounds, with favicon and phone icon. The README shows the version that matches the GitHub theme.

## 0.4.0 — 2026-12-21

The project is now called **Meet in Tune** (it was Meet Sintonía): the name says what it is for, a meeting in tune with the code.

- The repository is `eduer-jb/meetintune`, the command and the package are `meetintune`, and the Python package folder is `meetintune/`. Reinstall with `pipx install git+https://github.com/eduer-jb/meetintune.git@v0.4.0`; `python3 assistant.py` works as before.
- The data folder is now `MeetInTune`. If you already have the `Sintonia` folder, it keeps being used and nothing is moved; to adopt the new name, close the panel and rename the folder.
- Each browser needs the entry link once more: the saved access key and the panel language are stored under the new name.
- New wordmark with the new name, set in Red Hat Display; the icon does not change.
- The project has a site: https://eduer-jb.github.io/meetintune/
- The screenshots show the panel at work, with demo data.

## 0.3.2 — 2026-12-21

- A browser without the access key now says so where you look: "Access key needed" on the main button and the steps in the questions area, instead of an "Open local panel" button that only reloaded the page.
- The setup guide names that message and says where the new link appears.

## 0.3.1 — 2026-12-21

After a security review for the public release.

- New session permission **Hooks and MCP servers**. Without it, Copilot is not queried in a folder that brings hooks or MCP servers (the panel says which file), and OpenCode runs without the MCP servers and plugins of your configuration.
- More files count as secret files: `.envrc`, `.dev.vars`, `.git-credentials`, `id_ecdsa*`, `*.jks`, Terraform state and variables, `kubeconfig` and service-account keys.
- The Markdown summary leaves images in an answer as text.
- The data folder is closed to other accounts from the first start.
- README: new section "What leaves your computer"; the read-only claim no longer says more than each agent enforces. SECURITY: corrected what Codex, Go deeper and the access key do, and listed what secret redaction misses.
- The install command pins the version.

## 0.3.0 — 2026-12-17

- English is now the source language of the code, the docs and the file names. The Spanish README is in `README.es.md`.
- The panel and server texts are translated (English and Spanish). The panel opens in the browser's language and a **Panel language** selector switches it; the terminal follows the system language.
- Files and folders renamed to English: the setup guide is now `docs/setup.md`; the screenshots are in `docs/screenshots/` (`panel.png`, `answers.png`, `reply-language.png`); the macOS launcher is `Open Meet Sintonia.command`; the brand folder holds `GUIDE.txt`, `icon.svg`, `logo-on-light.svg` and `logo-on-dark.svg`.

## 0.2.0 — 2026-12-17

- It installs with `pipx` or `uvx` and provides the `meetsintonia` command; `python3 assistant.py` still works from the folder.
- The panel (HTML, CSS, JavaScript, fonts and logos) moves to `sintonia/panel/` to travel inside the package.
- `--version` shows the version.

## 0.1.0 — 2026-12-17

First tagged version.

- Local panel that listens to the meeting or the microphone from Chrome, transcribes on the machine and detects the questions.
- Answers with Claude Code, Codex, Antigravity, Copilot or OpenCode, in read-only mode and with the source cited.
- Answer from the folder, from the web or from both.
- Transcription with Whisper small, Whisper turbo or Parakeet v3.
- Spanish and English; the reply language is chosen separately from the meeting language.
- Sessions with their folder, their agent, their history, their token spend and a Markdown summary.
- Per-session permissions for secret files, links that leave the folder and broad folders.
- Access key for the local API, delivered with a single-use link.
- macOS, Linux and Windows.
