# Let a server hear you and speak

Voice in the web UI needs a Mac with an Apple chip, this one or [another one of yours](../features/voice-mode.md#when-another-of-your-computers-hears-you-and-speaks).
A server can take its place: one of your own with a graphics card, your company's, or an online service. This page is for
whoever runs such a server, or has the key of one.

## Tell Kollab about it

1. Open **Settings > Voice > Runs On** and press **Your Own Server** or **Online Service**.
2. For your own server, pick what it **Connects With**: **API** (most speech servers), **LiveKit** or **WebSocket**.
3. Fill in the fields and press **Test**. Kollab has the server speak a sentence, sends the sound back to it, and compares
   the words. When they are the same, voice runs there from now on, for all of your computers.

Nothing is saved while the test does not pass, and voice stays where it was. Once it passes, the computer in front of you
downloads 0.1 GB by itself, only what carries the talk. Your other computers do so when you first press the microphone there.

An address inside your own network may begin with `http://` or `ws://`. Every other address needs `https://` or `wss://`,
because anybody on the way could listen otherwise. `127.0.0.1` and `localhost` are a different computer on each of yours, so
use the server's name when more than one computer shall reach it.

## What the server gets

- Each line that you say, as sound, after you have stopped talking. One request for each line.
- Each sentence that the agent says out loud, as text.
- The key, when you typed one. It goes to the address that you typed it for and to no other, and redirects are not followed.

The rest of the chat does not go there. Your computer keeps the key in its keyring or in Kollab's own secret store, as it
does with the keys of your Providers, and hands it to your other computers over the network's sealed channel. No page of
Kollab shows it again.

Only My Voice, the seven voices and the list of models belong to Kollab's own voice, so they wait until one of your
computers hears you again.

## API

The two addresses that OpenAI made common. A free server that has both is
[Speaches](https://github.com/speaches-ai/speaches). In Kollab the **Address** is the part before `/audio`, usually with
`/v1` at its end.

```text
POST {address}/audio/transcriptions      multipart: file (WAV, 16-bit, 16,000 Hz, mono), model
                                         answer: {"text": "..."}

POST {address}/audio/speech              {"model": "...", "voice": "...", "input": "...", "response_format": "pcm"}
                                         answer: the sound, best in pieces while it is made
```

- The key comes as `Authorization: Bearer <key>`. A field that you left empty in Kollab is not sent.
- Sound is 16-bit and mono. A WAV file may have any rate from 8,000 to 96,000 Hz. Sound without a header is taken as 24,000
  Hz, unless the `Content-Type` says another one, for example `audio/pcm;rate=16000`.
- A server that refuses `pcm` is asked again for `wav`, and from then on only for that.
- An error is shown to you when it comes as JSON with an `error`, `message` or `detail`.

## WebSocket

For a speech model that has no server yet. Kollab opens one connection for each line and one for each sentence, with the key
as `Authorization: Bearer <key>`.

| Address for Hearing | Address for Speaking |
|---|---|
| Kollab: `{"type": "start", "sample_rate": 16000, "encoding": "pcm_s16le"}` | Kollab: `{"type": "speak", "text": "...", "voice": "..."}` |
| Kollab: the sound, in binary messages | Server: `{"type": "start", "sample_rate": 24000}` |
| Kollab: `{"type": "end"}` | Server: the sound in binary messages, 16-bit, mono |
| Server: `{"type": "text", "text": "..."}` | Server: `{"type": "end"}` |

When something goes wrong, send `{"type": "error", "message": "..."}`. The message is shown to the person. Kollab closes the
connection when nobody listens to the sentence any more, for example because the person talks over it.

A whole server, with two places for your models:

```python
"""pip install aiohttp, then: python voice_server.py"""
import hmac

from aiohttp import WSMsgType, web

KEY = "a long key of your own"


async def write_down(sound: bytes) -> str:
    """Your model that hears. The sound is 16-bit, 16,000 Hz, mono."""
    raise NotImplementedError


async def read_aloud(text: str, voice: str):
    """Your model that speaks. Yield the sound while it is made: 16-bit, 24,000 Hz, mono."""
    raise NotImplementedError
    yield b""


async def connected(request):
    if not hmac.compare_digest(request.headers.get("Authorization", ""), f"Bearer {KEY}"):
        raise web.HTTPUnauthorized
    socket = web.WebSocketResponse()
    await socket.prepare(request)
    return socket


async def hear(request):
    socket, sound = await connected(request), b""
    async for message in socket:
        if message.type is WSMsgType.BINARY:
            sound += message.data
        elif message.json()["type"] == "end":
            await socket.send_json({"type": "text", "text": await write_down(sound)})
    return socket


async def speak(request):
    socket = await connected(request)
    asked = await socket.receive_json()
    await socket.send_json({"type": "start", "sample_rate": 24000})
    async for piece in read_aloud(asked["text"], asked["voice"]):
        await socket.send_bytes(piece)
    await socket.send_json({"type": "end"})
    return socket


app = web.Application()
app.router.add_get("/hear", hear)
app.router.add_get("/speak", speak)

if __name__ == "__main__":
    web.run_app(app, port=8000)
```

In Kollab its addresses are then `ws://my-server:8000/hear` and `ws://my-server:8000/speak`.

## LiveKit

For a project of LiveKit Cloud, or a server that answers the messages of
[LiveKit Inference](https://docs.livekit.io/agents/models/) at `{address}/stt` and `{address}/tts`. A LiveKit server alone
only carries sound; it does not hear or speak.

- **Address** is the one of the project, for example `wss://my-project.livekit.cloud`, with its **API Key** and **API Secret**.
- **Hearing Model** and **Speaking Model** are names from LiveKit's lists. Without a hearing model LiveKit picks one.
- **Voice** is the name or the id of a voice that the speaking model has.

LiveKit Cloud bills your project for what is heard and said.

## When it does not work

| Kollab says | What it means |
|---|---|
| voice.example.com does not answer. | The server is off, or its address or port is wrong. |
| voice.example.com takes too long to answer. | The model did not answer within 30 seconds. Its first answer after a start often loads it. Press **Test** again. |
| voice.example.com does not accept this API key. | It answered with 401 or 403. |
| voice.example.com has nothing at /v1/audio/speech. Check the address. | The address is too long or too short. Leave out `/audio/speech`. |
| voice.example.com says: ... | The server's own words, for example about a model that it does not have. |
| voice.example.com sends sound that Kollab cannot play. | It sends MP3, stereo or 24-bit. Kollab needs WAV or PCM, 16-bit mono. |
| voice.example.com sends no sound. | It answered, and with nothing. |
| It speaks, but it heard "..." | The two halves do not fit together, or the voice said something else. Press **Test** again; when it stays, try another model. |
| This computer does not trust the certificate of voice.example.com. | The certificate is self-signed or has ended. |
| voice.example.com does not take an encrypted connection. | Begin the address with `http://` or `ws://`, inside your own network only. |

During a talk the same lines show up at the microphone, and the talk goes on: the next line you say is asked again. When four
sentences in a row could not be spoken, the talk ends.
