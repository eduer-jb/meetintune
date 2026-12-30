# How to run Meet in Tune

English · [Español](setup.es.md)

Meet in Tune is a local panel that listens to a meeting, detects the questions and answers them with Claude Code, Codex, Antigravity, Copilot or OpenCode using a folder on your machine as context. Everything runs on your machine: the audio is transcribed with local Whisper and only the detected questions are sent to the agent.

## Requirements

- macOS, Linux or Windows, with a current browser. Sharing the audio of a tab needs Chrome, Edge or another Chromium-based browser; in Firefox or Safari, the meeting is heard through a virtual audio device (see **Listen to meeting**, below).
- Python 3.9 or later. On macOS it comes with the Xcode command line tools (`xcode-select --install`). The project uses no pip packages.
- At least one agent installed, signed in and up to date: Claude Code, Codex, Antigravity CLI, GitHub Copilot CLI or OpenCode. The panel uses options that only recent versions accept, so update the agent before the first meeting (see step 2).

## Installation

Four steps, in this order. The commands are the ones for macOS; where Linux or Windows differ, the step says so.

### 1. Download the project

In the terminal, go to the folder where you want to keep it and run:

```sh
git clone --branch v1.0.0 https://github.com/eduer-jb/meetintune.git
cd meetintune
```

### 2. Install the agent, sign in and update it

If you do not have an agent yet, open the panel (see **Open the panel**, below): under **Answering agent** it shows the install command of each one for your system.

Sign in with `claude auth login`, `codex login`, `agy login`, `copilot login` or `opencode auth login`.

**Update the agent to its current version.** An agent installed months ago does not know the options the panel passes to it: the **Model** list stays empty and every question ends in a query error such as `unknown option '--restricted'`. For Claude Code:

```sh
claude update
claude --version
```

The panel was tested with Claude Code 2.1.347, Codex 0.177.4, Antigravity CLI 1.5.31, Copilot CLI 1.0.126 and OpenCode 2.5.1. A version older than those is not supported.

### 3. Install Whisper

**macOS**, with [Homebrew](https://brew.sh):

```sh
brew install whisper-cpp
```

**macOS 13 or earlier, or if that command starts compiling.** Homebrew only has ready-made packages for the most recent versions of macOS. On an older one it builds whisper.cpp and dozens of dependencies (LLVM, Rust) from source: it takes hours, may fail, and may change the `python3` of your system on the way. Stop it with Ctrl+C and build whisper.cpp alone, which takes about a minute with the compiler macOS already has. It needs [CMake](https://cmake.org/download/):

```sh
git clone --depth 1 --branch v1.9.6 https://github.com/ggml-org/whisper.cpp.git
cd whisper.cpp
cmake -B build -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF
cmake --build build -j --target whisper-cli
mkdir -p ~/Library/Application\ Support/MeetInTune/whisper
cp build/bin/whisper-cli ~/Library/Application\ Support/MeetInTune/whisper/
```

The panel finds `whisper-cli` in that folder on its own; nothing is installed outside it and the `whisper.cpp` folder can be deleted afterwards.

**Debian or Ubuntu.** Whisper is the official whisper.cpp build unpacked in the data folder; only its system library needs `sudo` (use `whisper-bin-ubuntu-arm64` on ARM):

```sh
sudo apt install -y libgomp1
mkdir -p "${XDG_DATA_HOME:-$HOME/.local/share}/MeetInTune/whisper" && cd "$_"
curl -fL https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-ubuntu-x64.tar.gz | tar -xz
```

**Windows and other Linux systems.** Open the panel and follow **How to set it up**, under **Transcription**: it shows the commands for your system, ready to copy.

### 4. Download the model

The transcription model (487 MB) and the voice detector (less than 1 MB).

**macOS:**

```sh
mkdir -p ~/Library/Application\ Support/MeetInTune/models
cd ~/Library/Application\ Support/MeetInTune/models
curl -fL -O https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.bin
curl -fL -O https://huggingface.co/ggml-org/whisper-vad/resolve/main/ggml-silero-v5.1.2.bin
shasum -a 256 *.bin
```

**Linux:**

```sh
mkdir -p "${XDG_DATA_HOME:-$HOME/.local/share}/MeetInTune/models" && cd "$_"
curl -fL -O https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.bin
curl -fL -O https://huggingface.co/ggml-org/whisper-vad/resolve/main/ggml-silero-v5.1.2.bin
sha256sum *.bin
```

**Windows**, from PowerShell:

```powershell
mkdir -Force "$env:LOCALAPPDATA\MeetInTune\models" | Out-Null; cd "$env:LOCALAPPDATA\MeetInTune\models"
curl.exe -L -O https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.bin
curl.exe -L -O https://huggingface.co/ggml-org/whisper-vad/resolve/main/ggml-silero-v5.1.2.bin
Get-FileHash *.bin
```

The last line shows the hash of each file: compare it with the ones in [SECURITY.md](../SECURITY.md#verify-what-you-download).

## Open the panel

From the `meetintune` folder of step 1:

```sh
python3 assistant.py --profile --open
```

On Windows, from PowerShell, that line is `python assistant.py --profile --open`.

If you installed it with `pipx` or `uvx` (see the [README](../README.md)), the command is `meetintune --profile --open` from any folder.

The panel is at `http://127.0.0.1:8767/`. The first time, open it with the full link that Terminal shows: it gives your browser your machine's access key. Each link works only once; if it was opened in another browser, copy the new link that Terminal shows below it. To close it, press Ctrl+C in Terminal.

On macOS you can also double-click `Open Meet in Tune.command`. If macOS blocks it because it comes from a downloaded file, use the Terminal command.

## First use

1. In **Sessions**, press **New** and give it a name, for example that of the meeting or the project.
2. Press **Choose folder** and select the repository you will be asked about. A folder with a single repository gives faster and more precise answers than a folder with many projects.
3. Choose the answering agent among the ones you have installed. In **Vocabulary** type the project's proper names (products, modules, acronyms), separated by commas. Choose the **Meeting language** (Spanish, English or automatic). Save the context.
4. Press **Listen to microphone**, accept the browser's permission and ask a question out loud to test. The question appears as a card and the answer arrives when the agent finishes.
5. In a call, press **Listen to meeting**, choose the Meet, Zoom or Teams tab and leave "Also share tab audio" turned on. Use headphones so that your microphone does not repeat the voices of the others.

### Listen to meeting in any browser, or to a desktop app

Firefox and Safari share a tab without its audio, and a desktop Zoom or Teams has no tab to share. In those cases a virtual audio device receives the sound of the call, and the panel reads it like a microphone:

- **macOS:** `brew install --cask blackhole-2ch`. In Audio MIDI Setup, create a Multi-Output Device with your speakers or headphones and BlackHole 2ch, and choose it as the output in System Settings, Sound.
- **Windows:** install [VB-CABLE](https://vb-audio.com/Cable/) and choose CABLE Input as the speaker of the meeting. To keep hearing it, turn on "Listen to this device" in the properties of CABLE Output.
- **Linux:** PipeWire and PulseAudio already offer each output as an input named "Monitor of …". Firefox lists it; Chrome does not. In Chrome, share the tab with its audio, or install `pavucontrol` and, while the panel listens, choose the monitor for Chrome in its **Recording** tab.

Then choose **Audio device** in **Meeting audio**, pick that device (BlackHole 2ch, CABLE Output or the monitor) and press **Listen to meeting**.

Each card can be collapsed, copied, deleted or continued in Terminal with **Go deeper**. The arrow on each session downloads a Markdown summary with its questions and answers.

The first time you use **Go deeper** in a folder, Claude Code asks whether you trust it. Read the question and choose yes if the project is yours: with the option that comes selected, it closes.

If an hour goes by without a word while the panel listens, it asks **Are you still there?** and gives you a minute to answer. Without an answer, listening stops.

## Token spend

Listening and transcribing spend no tokens. Each detected question, however, is a full query to the agent, of tens of thousands of tokens, even if it is a conversational question that has nothing to do with the project. The total of each session appears in the session list. Stop listening when the meeting is not about the project.

## If something fails

- **`brew install whisper-cpp` has been compiling for a long time:** your macOS no longer gets ready-made packages from Homebrew. Stop it with Ctrl+C and build whisper.cpp alone, as step 3 of **Installation** says.
- **The Model list only offers "Default"**, and the panel says the agent did not give the models of your account: most often the agent is too old to accept the options the panel uses, not a problem with your account. Update it (`claude update` for Claude Code) and come back to the panel: it asks for the list again.
- **The panel says local Whisper is not available yet:** the `whisper-cli` program is missing or the file `ggml-small.bin` is not in the `models` subfolder of the data folder (on macOS, `~/Library/Application Support/MeetInTune/models/`). The panel says so under **Transcription**, with the steps for your system.
- **The panel says "Access key needed":** that browser does not have the key yet. It happens in another browser, in a private window and after clearing the site's data. Copy into it the most recent link that Terminal shows: after each use Terminal prints a new one under "Link for another browser". A private window forgets the key when it closes.
- **Port 8767 is in use:** Meet in Tune is probably already open. Use that panel, or close it with Ctrl+C in its terminal and open it again. Only one panel at a time can use your saved sessions: a second one with `--profile` does not open, and says where the first one is. If another program has the port, choose a different one: `python3 assistant.py --profile --open --port 8770` (on Windows, `python`).
- **A query error on every card:** the agent is not signed in or its version is old. If the card says `unknown option`, update the agent (`claude update` for Claude Code). Otherwise, try it in Terminal inside the context folder.
- **It does not detect the questions:** open the panel with `--log-phrases` and look in Terminal at which phrases it is transcribing.

## Uninstall

1. Close the panel with Ctrl+C.
2. Remove the program: `pipx uninstall meetintune` if you installed it with pipx, or delete the `meetintune` folder if you downloaded it.
3. Your data stays in the data folder (`~/Library/Application Support/MeetInTune` on macOS, `~/.local/share/MeetInTune` on Linux and `%LOCALAPPDATA%\MeetInTune` on Windows): the sessions with their questions and answers, the access key and the transcription models. Delete that folder if you no longer want them. If you used the project when it was called Meet Sintonía, the folder is named `Sintonia`.

The agents and Whisper are separate programs: they stay installed.

`README.md` explains the rest of the options: the data folder on each system, the linked conversation, Meeting Transcriber and the tests.
