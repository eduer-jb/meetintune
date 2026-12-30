# Changelog

Versions follow [SemVer](https://semver.org/). Before 1.0.0, a minor version could change behavior.

## Unreleased

What the tests on real Linux and Windows computers found, and a notice for listening forgotten on.

- **"Are you still there?"** After an hour of listening without a word, the panel asks and waits a minute. Without an answer, listening stops on its own.
- **On Windows, a user name with an accent or an "ñ" no longer leaves the panel without transcription.** Whisper closed when the path of its model had one.
- **The linked conversation counts as evidence.** An answer that was only in it, and in no file, came back as "no evidence" with the smallest Claude model.
- **A question nobody asked no longer appears.** With Whisper small, a phrase in another language than the one of the meeting could come out as a question of the hint that Whisper receives.
- Claude Code no longer adds the branch, the git name and the latest commits of the folder to each query.
- What a transcript file gets right before stopping is read then, not on listening again.
- "Una duda, …" and "Otra pregunta, …" open a question even without question marks.
- The folder picker waits 15 minutes instead of 2, and leaving it open counts as cancelling.
- A folder path pasted with quotes, as Windows copies it, is accepted, and one too long for Windows says so.
- On Windows, ending the first process of the panel from the Task Manager closes the whole panel.
- A link of the folder that leads to a server is not followed when the panel lists its projects or, on Windows, when it checks the links for OpenCode.
- Programs are no longer taken from the current folder when `PATH` has a relative entry, and the access key is not written through a link.
- The guides install `bzip2` for Parakeet on Linux, offer the ARM programs on Windows and give the model commands of each system.

## 1.0.0 — 2026-12-27

The first stable version.

- **The install steps are in order and in one place.** The README opens with the four steps, and `docs/setup.md` follows them: download the project, have an up-to-date agent, install Whisper, download the model. The guide is also in Spanish, in `docs/setup.es.md`.
- The guides say to update the agent before the first meeting: an old Claude Code does not accept the options the panel uses, so the **Model** list stays empty and the queries fail.
- **On macOS 13 or earlier**, where `brew install whisper-cpp` builds dozens of dependencies from source for hours, the guide and the panel point to building whisper.cpp alone into the data folder, in about a minute.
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
- On Linux without a desktop, `--open` leaves the link in the terminal instead of opening a text browser in it.
- What you share is released if the panel lost its local process while you were choosing it.
- Listening does not start if you stopped sharing the call while the browser asked for the microphone.
- **Codex no longer searches the web with "Folder only".** Its search is on by default and the panel did not turn it off. The apps and plugins of the ChatGPT account and the browser are off in every query too.
- **Copilot no longer has access to your earlier conversations.** It carries a tool that searches all of them, from any project, and a query did not take it away. Now a query only has the tools for reading the folder.
- With "Folder only", an answer that cites a web page is not shown: nobody opened that page, so it came from the memory of the agent.
- The panel now finds every file with which a repository brings programs, in all the folders up to its root: plugins and language servers for Copilot, and hooks, plugins and MCP servers for Antigravity, which was not checked. They ask for the same "Hooks and MCP servers" permission.
- With a subfolder as context, OpenCode no longer reads the rest of the repository, nor the folder that the settings of a downloaded repository name as its root, which could be your home folder.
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

**Hearing the questions**

- Without a long pause, the audio is cut at a gap between sentences instead of every 11 seconds, so questions are no longer split.
- **Stop**, unplugging the microphone or ending the share no longer loses the last question. It goes to the session it was said in.
- A question with a pause is joined however long its second part is, and two questions in a row get a card each.
- More indirect and two-word questions are detected, and fewer statements, exclamations and greetings reach the agent.
- Both channels of a stereo call are heard. "Dr." and "U.S." no longer split a question, and C, C++ and C# are different questions.
- Restarting with `--transcript` and saved sessions goes on where it was, and a transcript that was cut or written again is read again.
- Without the voice detector, a phrase that resembles the hint Whisper receives is listened to once more without the hint, instead of being dropped as noise.
- A browser that cannot capture the microphone at the rate of the transcription, as Firefox with some devices, captures at its own and the panel converts it.
- The language and the vocabulary of the form are used without a saved folder, and a new session proposes the language of the panel.

**The panel**

- In Safari, deleting a session and saving its name work with the mouse.
- A new question no longer moves the page, closes the name being typed, or takes away the focus or the selected text.
- The name of a session is kept on leaving its field, and unsaved changes come back with their session.
- With two tabs, an action is refused if the other one opened a different session, only one can start listening, and unsaved changes never bring back a permission or a folder that the other one changed.
- The answer you are reading stays on its page when new questions arrive.
- A single failed check no longer turns off the microphone, and a lost connection keeps the answers on screen.
- "Web only" keeps the folder for later without giving it to the agent.
- Messages appear next to the control that caused them, and saved error notes follow the language of the panel.
- Code blocks, excerpts, long paths and dashes in answers, the edge of the controls, and agents that are no longer installed are shown right.
- "Folder and web" says that keeping the content of files out of searches is an instruction to the agent, not a technical barrier.

**Sessions**

- Only one panel at a time can use the saved sessions: two erased questions from each other. The second one says where the first is, and with `--open` takes the browser there.
- A damaged character no longer stops the panel or the saving, and an unexpected failure leaves only its own question in error.
- When the sessions cannot be saved, the panel says so and keeps trying. A damaged `sessions.json` opens with everything readable, and a copy is set aside. The panel also opens with a full disk, and goes on when its terminal is closed.
- "Check again" recognizes an agent reinstalled elsewhere or uninstalled, and "Go deeper" names the agent that gave the answer and its folder.

**The agents**

- **OpenCode only gets the tools for reading and, if the session asks for it, searching.** It could create worktrees and rename its sessions, and an agent of yours that allowed everything opened the rest. It no longer runs the plugins, language servers, formatters and automations of your settings without the permission, and "Secret files" now works with it: reading a `.env` stays off even if your settings allow it.
- Codex is also denied the real home folder when yours is a link to another disk, and a notice among the messages of Copilot no longer hides its models.
- `mysql -p…`, `curl -u user:…`, "the password for the wifi is …" and short passwords alone in their line are hidden.
- Passwords with commas, `@` or only digits, and the default values in code, are hidden. Citations such as `token_service.py:create_token` and ordinary sentences are not.
- Deleting a question or a session stops its agent and frees its turn. An answer is no longer lost because the agent left a program running.
- The card says why an agent failed instead of showing a Python error.
- Copilot no longer starts what a repository brings in four more cases: extensions in `.github/extensions/`, a hook in a subfolder of `.github/hooks/` or whose name ends in `.JSON`, and a false `.git` in a subfolder that hid the files above it.
- The panel asks at most 60 questions an hour on its own. The rest wait in the list for **Ask**. **Stop** also leaves out a flood of questions still to be read, except the last ones.
- More secret files are kept from the agent, such as `prod.env`, `secret.yml` or `.pgpass`, and more credentials are hidden: `encryptionKey`, `AccountKey=`, `passphrase:` and `<password>…</password>`.
- The downloaded summary leaves diagrams as text, and one more way of writing an image: some viewers fetched what they name.
- A transcript or an answer with thousands of brackets no longer stops the panel.
- On Linux, the folder picker and the terminal are never taken from the folder where the panel was opened.
- On Windows, opening the panel from the folder of a repository no longer runs a Python file of that repository, such as its own `argparse.py`.
- The search for Antigravity finds words with accents, "Go deeper" opens OpenCode with the chosen model, and Codex answers keep their accents on Windows.

## 0.5.0 — 2026-12-21

- **Meeting audio** chooses where the call comes from: **Browser tab** (Chrome, Edge, Brave and other Chromium-based browsers), or **Audio device**, a device that carries the call. With a virtual audio device (BlackHole on macOS, VB-CABLE on Windows, the output monitor on Linux) the meeting is heard in any browser, Firefox and Safari included, and from desktop Zoom or Teams. The device list puts the virtual ones first and chooses one on its own; the panel shows the steps for each system.
- In a browser that does not share tab audio, the panel says so before opening the share picker, instead of failing after it.
- The texts no longer ask for Chrome: the panel works in any current browser.
- On Linux, Whisper is now installed from the official whisper.cpp build into the data folder, with `sudo apt install libgomp1` as its only system step. The guide used to ask for Homebrew, which most Linux systems do not have.
- The setup guides are now tested: every change checks their commands, and every week a workflow runs them on Linux, Windows and macOS and transcribes a spoken question with Whisper small and Parakeet.
- The panel, the README and the site remind you to tell the people in the call that Meet in Tune transcribes what they say. The site footer says that GitHub Pages logs visitors' IP addresses and that the software comes without warranty.
- Without the access key, the panel says where the link is (the last one in the terminal where Meet in Tune runs) and what to do if that terminal was closed.
- The logo of the panel opens the project site, in the language of the panel.
- New logos: the waves symbol in its square and the wordmark, for dark and light backgrounds, with favicon and phone icon. The README shows the version that matches the GitHub theme.

## 0.4.0 — 2026-12-21

The project is now called **Meet in Tune** (it was Meet Sintonía): the name says what it is for, a meeting in tune with the code.

- The repository is `eduer-jb/meetintune`, the command and the package are `meetintune`, and the Python package folder is `meetintune/`. Reinstall it with `pipx`; `python3 assistant.py` works as before.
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
