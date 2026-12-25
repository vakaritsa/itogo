<p align="center"><img src="assets/logo.svg" width="96" alt="Itogo"></p>
<h1 align="center">Itogo</h1>
<p align="center"><b>I <s>need</s> to go.</b> The call is over and the summary is ready.</p>

[Русская версия](README.md) · [Download for Windows](../../releases/latest) · [Where your data goes](PRIVACY.md)

Itogo is a free, open-source Windows app that lives in the tray. It records your calls without adding a bot, transcribes them and writes a summary: who said what, decisions and tasks.

- **Any call.** Zoom, Teams, Google Meet, Telegram, WhatsApp, browser calls, in-person talks and phone calls on speaker.
- **Knows who is speaking.** With a Deepgram key, other people are separated by voice. Name a speaker once and Itogo will suggest the name next time.
- **Your own files.** Drag audio or video into the window to get a transcript and a summary.
- **Dictation anywhere.** Hold a shortcut, speak, and the text is typed into the active field.
- **Ask your meetings.** “What price did we agree on?” The answer comes with quotes.
- **Your files stay yours.** Everything is stored on your computer as plain Markdown. Local models can work without the cloud.

## Start

1. Download **ItogoSetup.exe** from [Releases](../../releases/latest) and choose English. The files are not code-signed yet, so Windows may warn you: click **More info → Run anyway**.
2. Get a free key at [console.groq.com/keys](https://console.groq.com/keys) and paste it into Itogo. A [Deepgram](https://console.deepgram.com) key is optional and adds speaker separation.
3. Join a call. Itogo starts recording when both sides speak. You can switch this off in Settings → Call recording.

If your network blocks Groq and Deepgram, turn on **Use system proxy** in Settings. You need an access code from someone who runs [tools/relay](tools/relay); on a work computer, ask your administrator first.

Always tell the other participants that you are recording.

## Good to know about the English version

- The app, messages and new summaries are in English. You can switch the language in Settings → App.
- Meeting files keep a few Russian markers such as `## Решения` (Decisions) and `Вы` (You). Itogo needs them to read the file and shows them in English in the app and in exports.
- Live translation works from English into Russian only.
- Spoken commands such as “new paragraph” and self-corrections are recognised in Russian only for now.
