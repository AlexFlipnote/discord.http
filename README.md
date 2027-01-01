![discord.http](https://raw.githubusercontent.com/AlexFlipnote/discord.http/master/.github/branding/banner.png)

An HTTP-first Python library for Discord bots, running on HTTP interactions, the gateway, or both, with full cache control.

- Runs over HTTP, the gateway or both, the library detects which on boot.
- Nothing is cached unless you ask for it, and what is cached is stored compactly, even in thousands of servers.
- Act on anything by ID without fetching it first.
- Offline mode for scripts and cron jobs, use the API without running a bot at all.
- Plain Python types like `str`, `int` and `datetime`, with builders only where it is genuinely complex, like embeds or components.
- Supports guild and user installs, fully type-hinted and kept in sync with the Discord API.
- Voice support, play and receive audio with Discord's end-to-end encryption (DAVE) built in.
- Small, deliberate dependency set, every dependency has to earn its place.
- Familiar if you come from [discord.py](https://github.com/Rapptz/discord.py), the [migration guide](https://discordhttp.org/pages/migrating.html) shows what is different.

## Requirements
- Python 3.11 to 3.14
- Recommended: a public HTTPS endpoint for Discord to send interactions to, usually a reverse proxy (nginx, apache2, etc.) in front of your bot. Without one, interactions arrive over the gateway instead, see [connection modes](#connection-modes) below.
- For voice: [FFmpeg](https://ffmpeg.org/download.html) on your PATH to play audio. [libopus](https://opus-codec.org/downloads/) is only needed for volume control, raw PCM audio and decoding received audio, like recording to WAV.

## Installing
Install with `pip install discord.http` (or `python -m pip install discord.http` if `pip` is not on your path).

Want voice? Install with `pip install "discord.http[voice]"` instead, it adds [davey](https://pypi.org/project/davey/) for the end-to-end encryption Discord requires in voice channels.

> [!NOTE]
> Want to test the latest changes before the next release? Install the beta with `git+https://github.com/AlexFlipnote/discord.http@master` instead of `discord.http`. It can be unstable and unreliable, so use it at your own risk.

## Connection modes
On boot, the library picks a mode from your bot's Interactions Endpoint URL and the `intents` you pass, and logs it.

| Mode | Interactions | Gateway events | When |
|---|---|---|---|
| `HTTP` | Over HTTP | No | Endpoint URL set |
| `HTTP+WS` | Over HTTP | Yes | Endpoint URL set, with `intents` |
| `WS` | Over the gateway | No | No endpoint URL, or `disable_http_server=True` |
| `WS+` | Over the gateway | Yes | Same as `WS`, with `intents` |

The HTTP server runs in every mode unless `disable_http_server=True` is passed. With that flag and an endpoint URL still set, Discord keeps sending interactions to the URL, so this bot only handles gateway events.

## Quick example
```py <!-- DOCS: quick_example -->
from discord_http import Context, Client

client = Client(
    token="Your bot token here"
)

@client.command()
async def ping(ctx: Context):
    """ A simple ping command """
    return ctx.response.send_message("Pong!")

client.start()
```

### With the gateway
Want to also listen to gateway events? Pass your desired `intents` to the client, which starts the gateway.

```py <!-- DOCS: gateway_example -->
from discord_http import Client, Message
from discord_http.gateway import Intents

client = Client(
    token="Your bot token here",
    intents=Intents.guild_messages
)

@client.listener()
async def on_message_create(msg: Message):
    print(f"{msg.author} sent a message in {msg.channel}")

client.start()
```

### With voice
Voice runs on the gateway, so it needs the `guilds` and `guild_voice_states` intents, and caching them so the bot knows which channel you are in. Install it with `pip install "discord.http[voice]"` and have FFmpeg on your PATH.

```py <!-- DOCS: voice_example -->
from discord_http import Context, Client
from discord_http.gateway import Intents, GatewayCacheFlags

client = Client(
    token="Your bot token here",
    intents=Intents.guilds | Intents.guild_voice_states,
    gateway_cache=GatewayCacheFlags.guilds | GatewayCacheFlags.voice_states
)

@client.command()
async def play(ctx: Context):
    """ Join your voice channel and play a song """
    voice_state = ctx.guild.get_member_voice_state(ctx.user.id)
    if voice_state is None or voice_state.channel is None:
        return ctx.response.send_message("Join a voice channel first")

    async def call_after():
        vc = await voice_state.channel.connect()
        vc.play("song.mp3")

    return ctx.response.send_message("Now playing!", call_after=call_after)

client.start()
```

### Offline mode
Not every job needs a running bot. `offline_run()` logs in, runs your function once and exits, with no HTTP server, no gateway connection and no public endpoint needed. Great for cron jobs, one-off scripts and admin tools.

```py <!-- DOCS: offline_example -->
from discord_http import Client

client = Client(
    token="Your bot token here"
)

async def main():
    channel = client.get_partial_channel(123456789012345678)
    await channel.send("Nightly backup finished!")

client.offline_run(main)
```

Need help with hosting or the endpoint URL? See the [getting started guide](https://discordhttp.org/pages/getting_started.html).

## Contributing
Contributions are welcome! Have a look at the [contributing guide](https://discordhttp.org/pages/contribute.html) and the [style guide](https://discordhttp.org/pages/format.html) before opening a pull request.

Automated tests use Python's built-in `unittest` module, run them from the project root with:
- `make test`
- or `python -m unittest discover -s tests -p "test_*.py"`

## Resources
- [Library documentation](https://discordhttp.org)
- [Coming from discord.py](https://discordhttp.org/pages/migrating.html)
- [Discord API documentation](https://docs.discord.com/developers/intro)
- [Discord server](https://discord.gg/yqb7vATbjH)
- [discord.http Bot example](https://github.com/AlexFlipnote/discord_bot.py)
