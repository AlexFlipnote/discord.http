HTTP backend
============
The HTTP backend is a simple HTTP server that listens for incoming requests and
manages all the communication received by Discord HTTP POST requests.
However since this is essentially based on aiohttp, you are free to intervean and
add your own componenets to the server.

.. code-block:: python

  from discord_http import Context, Client

  client = Client(
      token="Your bot token here"
  )

With this simple code, you have the ability to interact with aiohttp API using ``client.backend``.
If you need help with aiohttp, please refer to the `aiohttp documentation <https://docs.aiohttp.org/en/stable/web.html>`_.
Essentially you are able to add your very own paths to the server.

By default, the library adds a GET and POST listener to ``/`` of the domain` (aka. the root of the domain).
The ``POST`` is responsible for handling all the incoming requests from Discord
(We **STRONGLY** recommend you do not change the default behaviour of this, unless you know what you are doing).
``GET`` is used for you to verify that the bot is online and working, which shows a simple
debug information about your bot and nothing more.

GET Path
--------
By default, the library provides you with a debug GET path that you can use to verify that the bot is online.
It shows something like this when accessing it through your browser or any other tools:

.. image:: ../_static/images/backend/get_path.png

If you want to as well, you could theoretically make this a way to show your bot being online,
by having your main website ping this source and then be able to see if the bot is online or not.

Don't like the default behaviour, you can simply change it by doing the following:

.. code-block:: python

  client = Client(
      ...
      disable_default_get_path=True
  )

Instead of then showing the default JSON value in there, it will then instead return ``HTTP 405: Method not allowed``.


.. _error-messages:

Error messages
--------------
When a check, permission or cooldown refuses a command, button, select or modal,
the user gets an ephemeral message that says why. Any other error only shows Discord's own failure message.

Overwrite ``error_messages`` to change that, and return ``None`` for errors you do not want to show:

.. code-block:: python

  from discord_http import CheckFailed, Client, CommandOnCooldown, Context, DiscordHTTP, MessageResponse

  class CustomBackend(DiscordHTTP):
      def error_messages(self, ctx: Context, e: Exception) -> MessageResponse | None:
          if isinstance(e, CommandOnCooldown):
              return ctx.response.send_message(f"Slow down, {e.retry_after:.0f}s left", ephemeral=True)
          if isinstance(e, CheckFailed):
              return ctx.response.send_message(str(e), ephemeral=True)
          return ctx.response.send_message("Something broke, sorry!", ephemeral=True)

  client = Client(token="Your bot token here")
  client.set_backend(cls=CustomBackend)

``ctx.command`` is ``None`` for buttons, selects and modals. Call ``set_backend()`` before adding your own paths,
as it replaces the whole server.

Size limit
----------
Interactions and webhook events over 2 MiB are refused with ``HTTP 413``.
Files are never part of them, so Discord should not come close. If it does, you get a warning in the log
and can raise ``max_body_size``:

.. code-block:: python

  from discord_http import Client, DiscordHTTP

  class CustomBackend(DiscordHTTP):
      max_body_size = 5 * 1024 * 1024  # In bytes

  client = Client(token="Your bot token here")
  client.set_backend(cls=CustomBackend)

The paths you add yourself are not affected by this.

Adding paths
------------
A very simplified example of how you can add your own paths to the server.
Keep in mind that there are many more methods, but this is just a simple example.
Code example will be taking the code above as an expantion of the code.

.. code-block:: python

  from aiohttp import web

  async def simple_test(request: web.Request) -> web.Response:
      return web.json_response({"hello": "world"})

  client.backend.router.add_get(
      "/test", simple_test
  )

This code would essentially add a new path to the server called ``/test`` that
returns a JSON response with the key ``hello`` and the value ``world``.
Of course you can do much more than this, but this is more of an idea of what you could do.
