# Cómo ejecutar Meet in Tune

[English](setup.md) · Español

Meet in Tune es un panel local que escucha una reunión, detecta las preguntas y las responde con Claude Code, Codex, Antigravity, Copilot u OpenCode usando una carpeta de tu equipo como contexto. Todo corre en tu equipo: el audio se transcribe con Whisper local y al agente solo se envían las preguntas detectadas.

## Requisitos

- macOS, Linux o Windows, con un navegador actual. Compartir el audio de una pestaña requiere Chrome, Edge u otro navegador basado en Chromium; en Firefox o Safari, la reunión se oye a través de un dispositivo de audio virtual (mira **Escuchar reunión**, más abajo).
- Python 3.9 o posterior. En macOS viene con las herramientas de línea de comandos de Xcode (`xcode-select --install`). El proyecto no usa paquetes de pip.
- Al menos un agente instalado, con la sesión iniciada y actualizado: Claude Code, Codex, Antigravity CLI, GitHub Copilot CLI u OpenCode. El panel usa opciones que solo aceptan las versiones recientes, así que actualiza el agente antes de la primera reunión (mira el paso 2).

## Instalación

Cuatro pasos, en este orden. Los comandos son los de macOS; donde Linux o Windows cambian, el paso lo dice.

### 1. Descarga el proyecto

En la terminal, ve a la carpeta donde quieras guardarlo y ejecuta:

```sh
git clone --branch v1.0.0 https://github.com/eduer-jb/meetintune.git
cd meetintune
```

### 2. Instala el agente, inicia sesión y actualízalo

Si todavía no tienes un agente, abre el panel (mira **Abrir el panel**, más abajo): en **Agente que responde** muestra el comando de instalación de cada uno para tu sistema.

Inicia sesión con `claude auth login`, `codex login`, `agy login`, `copilot login` u `opencode auth login`.

**Actualiza el agente a su versión actual.** Un agente instalado hace meses no conoce las opciones que el panel le pasa: la lista **Modelo** queda vacía y cada pregunta termina en un error de consulta como `unknown option '--restricted'`. Para Claude Code:

```sh
claude update
claude --version
```

El panel se probó con Claude Code 2.1.347, Codex 0.177.4, Antigravity CLI 1.5.31, Copilot CLI 1.0.126 y OpenCode 2.5.1. Una versión anterior a esas no está soportada.

### 3. Instala Whisper

**macOS**, con [Homebrew](https://brew.sh):

```sh
brew install whisper-cpp
```

**macOS 13 o anterior, o si ese comando empieza a compilar.** Homebrew solo tiene paquetes ya compilados para las versiones más recientes de macOS. En una anterior compila whisper.cpp y decenas de dependencias (LLVM, Rust) desde el código fuente: tarda horas, puede fallar y por el camino puede cambiar el `python3` de tu sistema. Detenlo con Ctrl+C y compila solo whisper.cpp, que tarda cerca de un minuto con el compilador que macOS ya trae. Necesita [CMake](https://cmake.org/download/):

```sh
git clone --depth 1 --branch v1.9.6 https://github.com/ggml-org/whisper.cpp.git
cd whisper.cpp
cmake -B build -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF
cmake --build build -j --target whisper-cli
mkdir -p ~/Library/Application\ Support/MeetInTune/whisper
cp build/bin/whisper-cli ~/Library/Application\ Support/MeetInTune/whisper/
```

El panel encuentra `whisper-cli` en esa carpeta por sí solo; no se instala nada fuera de ella y la carpeta `whisper.cpp` se puede borrar después.

**Debian o Ubuntu.** Whisper es la versión oficial de whisper.cpp descomprimida en la carpeta de datos; solo su biblioteca del sistema necesita `sudo` (usa `whisper-bin-ubuntu-arm64` en ARM):

```sh
sudo apt install -y libgomp1
mkdir -p "${XDG_DATA_HOME:-$HOME/.local/share}/MeetInTune/whisper" && cd "$_"
curl -fL https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-ubuntu-x64.tar.gz | tar -xz
```

**Windows y otros sistemas Linux.** Abre el panel y sigue **Cómo activarlo**, en **Transcripción**: muestra los comandos para tu sistema, listos para copiar.

### 4. Descarga el modelo

El modelo de transcripción (487 MB) y el detector de voz (menos de 1 MB).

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

**Windows**, desde PowerShell:

```powershell
mkdir -Force "$env:LOCALAPPDATA\MeetInTune\models" | Out-Null; cd "$env:LOCALAPPDATA\MeetInTune\models"
curl.exe -L -O https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.bin
curl.exe -L -O https://huggingface.co/ggml-org/whisper-vad/resolve/main/ggml-silero-v5.1.2.bin
Get-FileHash *.bin
```

La última línea muestra el hash de cada archivo: compáralo con los de [SECURITY.md](../SECURITY.md#verify-what-you-download), en inglés.

## Abrir el panel

Desde la carpeta `meetintune` del paso 1:

```sh
python3 assistant.py --profile --open
```

En Windows, desde PowerShell, esa línea es `python assistant.py --profile --open`.

Si lo instalaste con `pipx` o `uvx` (mira el [README](../README.es.md)), el comando es `meetintune --profile --open` desde cualquier carpeta.

El panel está en `http://127.0.0.1:8767/`. La primera vez, ábrelo con el enlace completo que muestra la terminal: le da a tu navegador la clave de acceso de tu equipo. Cada enlace sirve una sola vez; si se abrió en otro navegador, copia el enlace nuevo que la terminal muestra debajo. Para cerrarlo, pulsa Ctrl+C en la terminal.

En macOS también puedes hacer doble clic en `Open Meet in Tune.command`. Si macOS lo bloquea por venir de un archivo descargado, usa el comando de la terminal.

## Primer uso

1. En **Sesiones**, pulsa **Nueva** y ponle un nombre, por ejemplo el de la reunión o el del proyecto.
2. Pulsa **Elegir carpeta** y selecciona el repositorio sobre el que te van a preguntar. Una carpeta con un solo repositorio da respuestas más rápidas y precisas que una con muchos proyectos.
3. Elige el agente que responde entre los que tienes instalados. En **Vocabulario** escribe los nombres propios del proyecto (productos, módulos, siglas), separados por comas. Elige el **Idioma de la reunión** (español, inglés o automático). Guarda el contexto.
4. Pulsa **Escuchar micrófono**, acepta el permiso del navegador y haz una pregunta en voz alta para probar. La pregunta aparece como una tarjeta y la respuesta llega cuando el agente termina.
5. En una llamada, pulsa **Escuchar reunión**, elige la pestaña de Meet, Zoom o Teams y deja activado «Compartir también el audio de la pestaña». Usa auriculares para que tu micrófono no repita la voz de los demás.

### Escuchar reunión en cualquier navegador, o una app de escritorio

Firefox y Safari comparten una pestaña sin su audio, y un Zoom o Teams de escritorio no tiene pestaña que compartir. En esos casos un dispositivo de audio virtual recibe el sonido de la llamada y el panel lo lee como un micrófono:

- **macOS:** `brew install --cask blackhole-2ch`. En Configuración de Audio MIDI, crea un Dispositivo de salida múltiple con tus parlantes o auriculares y BlackHole 2ch, y elígelo como salida en Ajustes del Sistema, Sonido.
- **Windows:** instala [VB-CABLE](https://vb-audio.com/Cable/) y elige CABLE Input como altavoz de la reunión. Para seguir oyéndola, activa «Escuchar este dispositivo» en las propiedades de CABLE Output.
- **Linux:** PipeWire y PulseAudio ya ofrecen cada salida como una entrada llamada «Monitor of …». Firefox la muestra; Chrome no. En Chrome, comparte la pestaña con su audio, o instala `pavucontrol` y, mientras el panel escucha, elige el monitor para Chrome en su pestaña **Grabación**.

Después elige **Dispositivo de audio** en **Audio de la reunión**, selecciona ese dispositivo (BlackHole 2ch, CABLE Output o el monitor) y pulsa **Escuchar reunión**.

Cada tarjeta se puede plegar, copiar, eliminar o continuar en la terminal con **Profundizar**. La flecha de cada sesión descarga un resumen en Markdown con sus preguntas y respuestas.

La primera vez que usas **Profundizar** en una carpeta, Claude Code pregunta si confías en ella. Lee la pregunta y elige que sí, si el proyecto es tuyo: con la opción que viene marcada, se cierra.

Si pasa una hora sin oír ni una palabra mientras el panel escucha, pregunta **¿Sigues ahí?** y te da un minuto para responder. Sin respuesta, la escucha se detiene.

## Gasto de tokens

Escuchar y transcribir no gastan tokens. Cada pregunta detectada, en cambio, es una consulta completa al agente, de decenas de miles de tokens, aunque sea una pregunta de conversación que nada tiene que ver con el proyecto. El total de cada sesión aparece en la lista de sesiones. Detén la escucha cuando la reunión no trate del proyecto.

## Si algo falla

- **`brew install whisper-cpp` lleva mucho tiempo compilando:** tu macOS ya no recibe paquetes compilados de Homebrew. Detenlo con Ctrl+C y compila solo whisper.cpp, como dice el paso 3 de **Instalación**.
- **La lista Modelo solo ofrece «Predeterminado»**, y el panel dice que el agente no dio los modelos de tu cuenta: lo más frecuente es que el agente sea demasiado antiguo para aceptar las opciones que usa el panel, no un problema de tu cuenta. Actualízalo (`claude update` en Claude Code) y vuelve al panel: pide la lista de nuevo.
- **El panel dice que Whisper local todavía no está disponible:** falta el programa `whisper-cli` o el archivo `ggml-small.bin` no está en la subcarpeta `models` de la carpeta de datos (en macOS, `~/Library/Application Support/MeetInTune/models/`). El panel lo indica en **Transcripción**, con los pasos para tu sistema.
- **El panel dice «Falta la clave de acceso»:** ese navegador todavía no tiene la clave. Pasa en otro navegador, en una ventana privada y después de borrar los datos del sitio. Copia en él el enlace más reciente que muestra la terminal: después de cada uso imprime uno nuevo bajo «Enlace para otro navegador». Una ventana privada olvida la clave al cerrarse.
- **El puerto 8767 está en uso:** lo más probable es que Meet in Tune ya esté abierto. Usa ese panel, o ciérralo con Ctrl+C en su terminal y ábrelo de nuevo. Solo un panel a la vez puede usar tus sesiones guardadas: un segundo con `--profile` no se abre, y dice dónde está el primero. Si otro programa tiene el puerto, elige uno distinto: `python3 assistant.py --profile --open --port 8770` (en Windows, `python`).
- **Un error de consulta en cada tarjeta:** el agente no tiene la sesión iniciada o su versión es antigua. Si la tarjeta dice `unknown option`, actualiza el agente (`claude update` en Claude Code). Si no, pruébalo en la terminal dentro de la carpeta de contexto.
- **No detecta las preguntas:** abre el panel con `--log-phrases` y mira en la terminal qué frases está transcribiendo.

## Desinstalar

1. Cierra el panel con Ctrl+C.
2. Quita el programa: `pipx uninstall meetintune` si lo instalaste con pipx, o borra la carpeta `meetintune` si lo descargaste.
3. Tus datos quedan en la carpeta de datos (`~/Library/Application Support/MeetInTune` en macOS, `~/.local/share/MeetInTune` en Linux y `%LOCALAPPDATA%\MeetInTune` en Windows): las sesiones con sus preguntas y respuestas, la clave de acceso y los modelos de transcripción. Borra esa carpeta si ya no los quieres. Si usaste el proyecto cuando se llamaba Meet Sintonía, la carpeta se llama `Sintonia`.

Los agentes y Whisper son programas aparte: siguen instalados.

`README.es.md` explica el resto de las opciones: la carpeta de datos en cada sistema, la conversación vinculada, Meeting Transcriber y las pruebas.
