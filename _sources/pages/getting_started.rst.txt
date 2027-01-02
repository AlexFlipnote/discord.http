Getting started
===============
``discord.http`` is built around Discord's HTTP interactions.
Instead of keeping a connection open, Discord sends every slash command, button click and modal submit
to your bot as an ``HTTP POST`` request, which your bot then answers.
When you need more, like knowing when a message is sent or a member joins,
the gateway (websocket) can be turned on alongside it.

How your bot connects
---------------------
On boot, the library checks your bot's "Interactions Endpoint URL" and your ``intents``,
then logs which of these modes it runs in:

.. list-table::
  :header-rows: 1

  * - Mode
    - Interactions
    - Gateway events
    - When
  * - ``HTTP``
    - Over HTTP
    - None
    - The endpoint URL is set
  * - ``HTTP+WS``
    - Over HTTP
    - Yes
    - The endpoint URL is set, with ``intents``
  * - ``WS``
    - Over the gateway
    - None
    - No endpoint URL, and no ``intents``
  * - ``WS+``
    - Over the gateway
    - Yes
    - No endpoint URL, with ``intents``

The HTTP server starts in every mode, unless ``disable_http_server=True`` is passed to the client.
That always picks ``WS`` or ``WS+``, even with an endpoint URL set, for bots that only handle
gateway events while something else answers the URL (Discord keeps sending interactions there).

The HTTP modes are recommended, the first reply to a command is sent back on the same request
and no connection has to be kept open just to answer commands.
The WS modes need no public HTTPS endpoint, which is great for local development, see :ref:`ws-mode` below.

Requirements
------------

Python
~~~~~~
First of all you need Python to be installed, you can get `python here <https://www.python.org/downloads/>`_.
We recommend that you use Python 3.11 or higher, lower versions may not work.

After that, you need to install the library, you can do so by using ``pip install discord.http`` in the terminal.

.. note::
  Some systems might have ``pip3`` instead of ``pip``, if that is the case,
  use ``pip3 install discord.http`` instead. In some rare cases if that does not work,
  try ``python -m pip install discord.http`` or ``python3 -m pip install discord.http``.

Want voice? Install with ``pip install "discord.http[voice]"`` instead, it adds `davey <https://pypi.org/project/davey/>`_
for the end-to-end encryption Discord requires in voice channels. Playing audio also needs
`FFmpeg <https://ffmpeg.org/download.html>`_ on your PATH, and `libopus <https://opus-codec.org/downloads/>`_ is only needed
for volume control, raw PCM audio and decoding received audio, like recording to WAV.

Discord bot
~~~~~~~~~~~
If you do not have a bot already on Discord, next step is to create one. (Can also use an existing bot if you have one)
You can do so by going to the `Discord developer page <https://discord.com/developers/applications>`_.

.. image:: ../_static/images/getting_started/discord_portal_intro.png

After that, copy the bot's token from the bot page, it is the only thing the client needs.
The application ID and public key are fetched automatically when the bot boots.
You will still need the application ID to invite the bot, as shown below.

.. note::
  Make sure you copy the application ID, not the client ID.
  There is a difference between the two, notably when it comes to older bots that have two different IDs.

To invite the bot to your or other servers, you will need something called an OAuth2 URL.
Creating one for your own bot can be done by using this URL:

.. code-block::

  https://discord.com/oauth2/authorize?client_id=APPLICATION_ID&scope=bot+applications.commands

When running over HTTP only, the bot will appear to be "offline" on your server, even while it is running.
This is due to the fact that the bot is not using the websocket, which is what makes the bot appear online.
However you are able to use the bot as normal, and it will respond to slash commands and other interactions.

.. note::
  Make sure to replace ``APPLICATION_ID`` with the actual application ID of your bot.

HTTP Server
~~~~~~~~~~~
Needed for the HTTP modes, and to save the "Interactions Endpoint URL",
as Discord verifies it against your running bot first.
Depending on the approach you take, there are multiple ways to host the HTTP server.
For local testing, a tunnel like `ngrok <https://ngrok.com/>`_ or
`Cloudflare Tunnel <https://developers.cloudflare.com/tunnel/>`_ gives your computer a public HTTPS address.

Hosting it on a server of your own? Put a reverse proxy in front of the bot, which handles HTTPS for it.
`Caddy <https://caddyserver.com/>`_ is the easiest one to start with, as it takes care of the certificate itself.
`NGINX <https://nginx.org/>`_ and `Apache2 <https://httpd.apache.org/>`_ work just as well.
There is a config for all of them in :ref:`hosting-examples`.

.. _ws-mode:

No HTTPS endpoint? (WS mode)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Hosting a public HTTPS endpoint is recommended, but not required.
If the "Interactions Endpoint URL" in your bot's application page is left empty,
Discord sends interactions over the gateway instead, and the library detects this on boot:

- The gateway is enabled automatically to receive interactions, with a warning in the log
- The HTTP server still starts, so the URL can be set at any time,
  Discord sends a request to it to verify it before saving it
- Your commands do not change, ``return ctx.response.send_message(...)`` works the same way

Not planning to use an HTTP endpoint at all? Pass ``disable_http_server=True`` to the client
to run on the gateway alone, without starting the HTTP server.

This is great for local development and for bots that do not want to deal with hosting,
but it does give up what makes HTTP mode lean:

- The first reply to a command costs an extra request to Discord, so it is slightly slower
- The bot needs a gateway connection running at all times

.. note::
  The automatically enabled gateway connects without any intents, which is all interactions need.
  If you also want gateway events, like ``message_create``, pass your desired ``intents``,
  see :ref:`discord.http/gateway <gateway-section>` below.

Quick example
-------------
After installing everything, you can make a very simple ``/ping`` bot with the following code:

.. include:: ../../README.md
  :start-after: <!-- DOCS: quick_example -->
  :end-before: ```
  :literal:


By default, the library will be hosting on ``127.0.0.1`` to prevent external access
while using the port ``8080``. You're free to change it to your liking, but be careful
if you choose to use ``0.0.0.0`` and only use it if you know what you are doing.

If you wish to change the default behaviour, you can do so by using the ``host`` and ``port`` parameters in the Client.start()

.. code-block:: python

  client.start(
      host="127.0.0.1",
      port=8080
  )

.. note::
  ``127.0.0.1`` is the same as ``localhost``, so only you can access it locally or through a reverse proxy.

  ``0.0.0.0`` means that you wish to broadcast the HTTP server to the internet, which is not recommended if you are not using a reverse proxy.

After booting up your bot, next step will be to register the chosen URL
in to your `bot's application page <https://discord.com/developers/applications>`_.
Inside the bot configuration page, you will see a section called "Interactions Endpoint URL",
paste your URL there and save the settings.

The URL you paste in there is the root URL, there's no need to add ``/interactions`` or similar to the end of it.
So if your domain is ``example.com``, you put that inside the bot's interaction URL setting.

.. image:: ../_static/images/getting_started/interaction_url.png

.. note::
  If the page refuses to save, it means that your bot is not running or not exposed to the correct URL.
  Discord attempts to ping with the URL you provided, and if it fails, it will not save.
  This is also why the HTTP server keeps running when no URL is set yet, unless ``disable_http_server=True`` is used.

  If the Discord developer page saved successfully, you should see your bot printed an ``[ INFO ]`` message
  telling what has happened. This simply means that you did it all correctly and can now start using the bot.

After all these steps, you should see the following in your terminal:

.. image:: ../_static/images/getting_started/terminal_output.png

This what the ``[ INFO ]`` messages mean:

1. Showing if the bot has successfully synced commands with Discord API (it will not show if you have syncing disabled).
2. Showing that the bot is now ready to receive interactions from Discord API, and the host and port it is serving on.
3. Confirming that the URL you provided in the bot's application page is correct, working and Discord API can reach it.

.. tip::
  Want to see how a full bot is put together? Have a look at `discord_bot.py <https://github.com/AlexFlipnote/discord_bot.py>`_,
  a ready-to-use example bot built with discord.http. It uses cogs, events, config files and comes with Docker and pm2 setups,
  so it is a great starting point for your own bot.

.. _components-section:

Buttons, selects and modals
---------------------------
There are two ways to react when someone uses a component:

- ``@client.interaction("custom_id")`` is a handler for that ``custom_id``. It works for every message that has it,
  also the ones sent before a restart. Use this one for anything that should keep working.
- ``await view.wait(ctx)`` pauses your code until someone clicks, handy for a quick "Are you sure?".
  Call it inside ``call_after``, so the message is there to click on.

.. note::
  ``view.wait()`` only lives in the process that called it. After a restart nobody is waiting any more,
  and if you run the bot in several processes behind one URL, the click can end up at the wrong one.
  Use ``@client.interaction()`` in both cases.

Checks
~~~~~~
These decorators work on ``@client.interaction()`` handlers just like on commands:
``check``, ``guild_only``, ``has_permissions``, ``bot_has_permissions``, ``cooldown``, ``before_invoke`` and ``after_invoke``.
If one says no, the user gets an ephemeral message and your handler does not run.

.. code-block:: python

  from discord_http import BucketType, Client, Context, commands

  client = Client(token="BOT_TOKEN")

  @client.interaction("close_ticket")
  @commands.has_permissions("manage_threads")
  @commands.cooldown(1, 5.0, type=BucketType.user)
  async def close_ticket(ctx: Context):
      return ctx.response.edit_message(content="Ticket closed", view=None)

  client.start()

Checks on the command that sent the button are **not** used for its clicks, anyone who sees the button can press it.
The same goes for ``Client.add_global_cmd_check()``, which is only for commands.
Clicks caught by ``view.wait()`` skip these decorators as well, pass ``users=[ctx.user]`` to it to decide who may click.
Autocomplete runs without any checks too, so look at ``ctx.user`` in there if the suggestions are private.

Editing a message with files
----------------------------
``attachments`` is the full list of files the message has after the edit, so anything you leave out is removed.
Pass the ones you want to keep along with the new ones:

.. code-block:: python

  import io

  from discord_http import Client, File, Message

  client = Client(token="BOT_TOKEN")

  async def add_notes(msg: Message):
      notes = File(io.BytesIO(b"Hello!"), filename="notes.txt")
      await msg.edit(attachments=[*msg.attachments, notes])

Do not pass ``attachments`` at all to leave the files alone, or pass ``[]`` to remove them all.

Loops
-----
Use ``tasks.loop`` to run something over and over. A loop does nothing until you start it,
and it needs the bot to be booting, so ``setup_hook`` is the place for that:

.. code-block:: python

  from discord_http import Client, tasks

  @tasks.loop(minutes=5)
  async def cleanup():
      print("Cleaning up...")

  @cleanup.before_loop()
  async def before_cleanup():
      await client.wait_until_ready()

  class CustomClient(Client):
      async def setup_hook(self):
          cleanup.start()

  client = CustomClient(token="BOT_TOKEN")
  client.start()

In a cog, start it in ``cog_load``. It is stopped for you when the cog is unloaded:

.. code-block:: python

  from discord_http import Client, commands, tasks

  class Cleaner(commands.Cog):
      def __init__(self, bot: Client):
          self.bot = bot

      async def cog_load(self):
          self.cleanup.start()

      @tasks.loop(minutes=5)
      async def cleanup(self):
          print(f"Cleaning up for {self.bot.user}")

      @cleanup.before_loop()
      async def before_cleanup(self):
          await self.bot.wait_until_ready()

  async def setup(bot: Client):
      await bot.add_cog(Cleaner(bot))

Offline mode
------------
Not every job needs a running bot. ``Client.offline_run()`` logs in, runs your function once and then exits,
without starting the HTTP server or connecting to the gateway, so none of the hosting steps above are needed.
This is great for cron jobs, one-off scripts and admin tools:

.. include:: ../../README.md
  :start-after: <!-- DOCS: offline_example -->
  :end-before: ```
  :literal:

Keep in mind that offline mode can only talk to the Discord API, it does not receive any interactions or events.

Voice
-----
Voice runs on the gateway, so it needs the ``guilds`` and ``guild_voice_states`` intents,
and caching them so the bot knows which channel you are in.
Install it with ``pip install "discord.http[voice]"`` and have FFmpeg on your PATH:

.. include:: ../../README.md
  :start-after: <!-- DOCS: voice_example -->
  :end-before: ```
  :literal:

``play()`` takes a file path, URL, bytes or a file object, and FFmpeg turns it into audio Discord understands.

If you need libopus (volume control, raw PCM audio or decoding received audio), it is loaded
automatically the first time it is needed. On Linux, installing ``libopus0`` (or your distro's
equivalent) is enough. On macOS and Windows it is often not found on its own, so load it yourself
before connecting:

.. code-block:: python

  from discord_http.voice import load_opus

  load_opus("/opt/homebrew/lib/libopus.dylib")  # macOS (Homebrew)
  load_opus("C:/path/to/opus.dll")  # Windows

Playing files and URLs with ``play()`` never needs libopus, FFmpeg handles the encoding.

Python logging
--------------
The library uses Python's built-in logging module to log messages.
If you want to use it to have the same output as the library, you can do so by using the following code:

.. code-block:: python

  import logging

  _log = logging.getLogger("discord_http")
  _log.info("Hello World!")

By default, the library runs in the ``INFO`` logging level, which means you can use all the default logging levels except ``DEBUG``.
However if you do want to use ``DEBUG``, you can do so by setting the logging level directly in the Client:

.. code-block:: python

  import logging

  client = Client(
      ...
      logging_level=logging.DEBUG
  )

.. note::
  Be aware that enabling ``DEBUG`` logging level will produce a lot of output since discord.http uses it extensively for debugging purposes.
  It is recommended to only use it for debugging purposes and not in production.


.. _gateway-section:

discord.http/gateway
--------------------

If you want to use the gateway, pass the ``intents`` you need to the Client, which starts it

.. code-block:: python

  from discord_http.gateway import Intents

  client = Client(
      ...
      intents=Intents.guild_messages
  )

.. note::
  Sharding is done automatically by the library, so you do not have to worry about that.
  It also uses ``max_concurrency`` automatically to determine how many shards to launch at once to speed up the boot process.



Intents
~~~~~~~
By default, there are no intents enabled, which means you would have a gateway, but it would essentially do nothing.
You can use the :class:`Intents` flag to enable certain events that you desire to listen to.


.. warning::
  Some intents does require extra permissions if you are using a verified bot, such as ``message_content``, ``guild_members`` and ``guild_presences``.
  If you do not have the required permissions, the library will raise an exception when you try to start the bot.

  You can check `Privileged Intents <https://discord.com/developers/docs/events/gateway#privileged-intents>`_ for more information.

.. code-block:: python

  from discord_http.gateway import Intents

  client = Client(
      ...
      intents=(
        Intents.guilds |
        Intents.guild_members |
        ...
    )
  )

Cache
~~~~~
By default, cache is completely disabled, this is an opt-in feature.
You can use the :class:`GatewayCacheFlags` flag to enable certain cache flags as you desire.
Mostly this is useful if you wish to reduce the amount of data needing to be requested from Discord API.

Goal of this is to make sure that you are in full control of what you want to cache and what not.
Not to mention that this will also reduce the amount of RAM usage, as the library will not cache everything by default.

.. code-block:: python

  from discord_http.gateway import GatewayCacheFlags

  client = Client(
      ...
      gateway_cache=(
        GatewayCacheFlags.guilds |
        GatewayCacheFlags.channels |
        ...
    )
  )


.. _hosting-examples:

Hosting examples
----------------
Discord only accepts an ``https://`` address with a valid certificate.
In all of these, replace ``example.com`` with your own domain, and ``8080`` if your bot runs on another port.

Caddy
~~~~~
The shortest config of them all, and Caddy gets the certificate for you.
Point your domain at the server, then put this in your ``Caddyfile``:

.. code-block:: text

    example.com {
      reverse_proxy 127.0.0.1:8080
    }

NGINX
~~~~~
NGINX needs a certificate first. `Certbot <https://certbot.eff.org/>`_ gives you one for free,
and the paths below are where it stores them.

.. code-block:: nginx

    server {
      listen 443 ssl;
      listen [::]:443 ssl;
      server_name example.com;

      ssl_certificate /etc/letsencrypt/live/example.com/fullchain.pem;
      ssl_certificate_key /etc/letsencrypt/live/example.com/privkey.pem;

      location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;
      }
    }

Run ``nginx -t`` to check the config before you reload it.

Apache2
~~~~~~~
Apache needs a certificate too, see NGINX above, and a few modules.
On Debian and Ubuntu, ``a2enmod ssl proxy proxy_http headers`` turns them on.

.. code-block:: apache

    <VirtualHost *:443>
        ServerName example.com

        SSLEngine on
        SSLCertificateFile /etc/letsencrypt/live/example.com/fullchain.pem
        SSLCertificateKeyFile /etc/letsencrypt/live/example.com/privkey.pem

        ProxyPreserveHost On
        ProxyPass / http://127.0.0.1:8080/
        ProxyPassReverse / http://127.0.0.1:8080/

        RequestHeader set X-Forwarded-Proto "https"
    </VirtualHost>

Run ``apachectl configtest`` to check the config before you reload it.

.. warning::
  Do not turn on client certificates (``ssl_verify_client`` or ``SSLVerifyClient``), Discord's requests would be refused.
  The library already checks that every request really comes from Discord.

ngrok
~~~~~
Great for testing on your own computer. `Install ngrok <https://ngrok.com/download>`_, then run this in a second terminal:

.. code-block:: text

    ngrok http 8080

It prints the ``https://`` address to use. Have a look at their plans before using it for a bot that is always online.

Cloudflare Tunnel
~~~~~~~~~~~~~~~~~
Works without opening any ports, and without an account for testing.
Install `cloudflared <https://developers.cloudflare.com/tunnel/downloads/>`_ and run:

.. code-block:: text

    cloudflared tunnel --url http://127.0.0.1:8080

You get a random ``trycloudflare.com`` address that changes every time you start it.
For a bot that stays online, make a named tunnel with your own domain instead.

Restarting your bot
-------------------
When you stop the bot, commands and ``call_after`` functions that are still running get 8 seconds to finish.
Change that with ``shutdown_timeout``, where ``0`` means not waiting at all:

.. code-block:: python

  from discord_http import Client

  client = Client(
      token="BOT_TOKEN",
      shutdown_timeout=20
  )

  client.start()

Whatever runs your bot has a limit of its own and simply kills it after that, so keep that one higher.
Docker waits 10 seconds by default (``docker stop --timeout``, or ``stop_grace_period`` in Compose),
and pm2 only 1.6 seconds (``kill_timeout``).

Loops and event listeners are not waited for. A ``call_after`` that never ends holds up every restart
until the time runs out, so use a loop for that instead.
