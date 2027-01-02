Coming from discord.py
======================
Know `discord.py <https://github.com/Rapptz/discord.py>`_ already? Then most of this library will look familiar:
clients, cogs, extensions, embeds, tasks and ``discord.File`` all have a counterpart that works much the same.
This page covers the parts that do not, so you can port a bot without finding them out one by one.

Before you start, have a look at `What is not here`_. If your bot depends on prefix commands like ``!ping``,
you would have to turn those into slash commands first.

Return your answer
------------------
This is the big one. In discord.py you *await* a response, here you *return* it.
The first answer goes back on the same request Discord sent the command with, so your function hands it to the library.

.. code-block:: python

  # discord.py
  @bot.tree.command()
  async def ping(interaction: discord.Interaction):
      """ A simple ping command """
      await interaction.response.send_message("Pong!", ephemeral=True)

.. code-block:: python

  # discord.http
  from discord_http import Client, Context

  client = Client(token="BOT_TOKEN")

  @client.command()
  async def ping(ctx: Context):
      """ A simple ping command """
      return ctx.response.send_message("Pong!", ephemeral=True)

  client.start()

The same goes for buttons, selects, modals and autocomplete: every handler returns something from ``ctx.response``.
Forgot the ``return``? Then the command fails, and the log tells you it must return a response object.

What is called what
-------------------

.. list-table::
  :header-rows: 1

  * - discord.py
    - discord.http
  * - ``commands.Bot(command_prefix=..., intents=...)``
    - ``Client(token=..., intents=...)``, where ``intents`` are optional
  * - ``bot.run(token)``
    - ``client.start()``
  * - ``await bot.tree.sync()``
    - Done on every boot, turn it off with ``Client(sync=False)``
  * - ``interaction.user``
    - ``ctx.user``, **not** ``ctx.author``. That one is the author of the message
      a button or message command was used on, and ``None`` in a slash command
  * - ``interaction.client``
    - ``ctx.bot``
  * - ``await interaction.response.send_message(...)``
    - ``return ctx.response.send_message(...)``
  * - ``await interaction.response.edit_message(...)``
    - ``return ctx.response.edit_message(...)``
  * - ``await interaction.response.send_modal(modal)``
    - ``return ctx.response.send_modal(modal)``
  * - ``await interaction.response.defer()``
    - ``return ctx.response.defer(thinking=True, call_after=...)``, see `Answering later`_
  * - ``bot.get_user(id)``, ``bot.get_partial_messageable(id)``
    - ``client.get_partial_user(id)``, ``client.get_partial_channel(id)``. Partials can do anything
      that only needs an ID, like sending a message, without fetching first
  * - ``@bot.event``
    - ``@client.listener()``, and any number of them for the same event
  * - ``bot.wait_for("message")``
    - ``client.wait_for("message_create")``
  * - ``@loop.before_loop``, ``@loop.error``
    - ``@loop.before_loop()``, ``@loop.on_error()``

Decorators always need their parentheses. ``@client.command`` without them raises a ``TypeError``.

Commands
--------
``commands.command()`` makes a **slash command** here, both in a cog and on the client.
Options come from the type hints, just like ``app_commands``.

.. list-table::
  :header-rows: 1

  * - discord.py
    - discord.http
  * - ``@app_commands.command()`` in a cog
    - ``@commands.command()``
  * - ``@tree.context_menu()``
    - ``@client.user_command()`` or ``@client.message_command()``
  * - ``app_commands.Group(name="tag", ...)``
    - ``client.add_group("tag")``, or ``@commands.group()`` in a cog
  * - ``@app_commands.guilds(id)``
    - ``@client.command(guild_ids=[id])``
  * - ``app_commands.Range[int, 1, 10]``
    - ``commands.Range[int, 1, 10]``
  * - ``app_commands.Transformer``
    - ``commands.Converter``, with ``async def convert(self, ctx, value)``
  * - ``@app_commands.default_permissions(ban_members=True)``
    - ``@commands.default_permissions("ban_members")``
  * - ``@app_commands.checks.has_permissions(ban_members=True)``
    - ``@commands.has_permissions("ban_members")``
  * - ``@app_commands.checks.cooldown(1, 5.0)``
    - ``@commands.cooldown(1, 5.0, type=BucketType.user)``

.. warning::
  Without a ``type``, a cooldown is shared by everyone, while ``app_commands`` counts per user.

Choices are a plain ``dict`` of the value your code gets and the text the user sees.
A ``commands.Choice`` therefore has ``key`` for your value and ``value`` for the text, so mind those two when porting:

.. code-block:: python

  from discord_http import BucketType, Client, Context, commands

  client = Client(token="BOT_TOKEN")

  @client.command()
  @commands.describe(colour="The colour to paint with", item="What to paint")
  @commands.choices(colour={"r": "Red", "b": "Blue"})
  @commands.cooldown(1, 5.0, type=BucketType.user)
  async def paint(ctx: Context, colour: commands.Choice[str], item: str):
      """ Paint something """
      return ctx.response.send_message(f"{item} is now {colour.value} ({colour.key})")

  @paint.autocomplete("item")
  async def paint_item(ctx: Context, current: str):
      items = {"fence": "The fence", "house": "The whole house"}
      return ctx.response.send_autocomplete({
          key: name for key, name in items.items()
          if current.lower() in name.lower()
      })

  client.start()

Answering later
---------------
Discord wants the first answer within 3 seconds. Anything slower goes in ``call_after``,
a function that runs once the answer is out:

.. code-block:: python

  import asyncio

  from discord_http import Client, Context

  client = Client(token="BOT_TOKEN")

  @client.command()
  async def report(ctx: Context):
      """ Something that takes a while """
      async def call_after():
          await asyncio.sleep(5)  # The slow part
          await ctx.edit_original_response(content="Here is your report")
          await ctx.create_followup_response("And one more thing", ephemeral=True)

      return ctx.response.defer(thinking=True, call_after=call_after)

  client.start()

.. list-table::
  :header-rows: 1

  * - discord.py
    - discord.http
  * - ``interaction.followup.send(...)``, first one after a defer
    - ``ctx.edit_original_response(...)``
  * - ``interaction.followup.send(...)``, after that
    - ``ctx.create_followup_response(...)``
  * - ``interaction.edit_original_response(...)``
    - ``ctx.edit_original_response(...)``
  * - ``interaction.original_response()``
    - ``ctx.original_response()``
  * - ``interaction.delete_original_response()``
    - ``ctx.delete_original_response()``

.. warning::
  Commands need ``thinking=True`` in ``ctx.response.defer()``. discord.py fills that in for you, this library does not.
  For a button you can leave it out, which means "I got the click, nothing new to show".

Really want to send the first answer yourself? Return ``ctx.response.send_empty(call_after=...)``
and use ``await ctx.send(...)`` or ``await ctx.defer(...)`` inside it.
The 3 seconds still count, and ``ctx.send()`` only works for that first answer.

Buttons, selects and modals
---------------------------
A ``View`` is only a layout here, there are no ``@discord.ui.button`` callbacks and no classes to subclass.
You decide where the click goes:

.. list-table::
  :header-rows: 1

  * - discord.py
    - discord.http
  * - A persistent view with ``bot.add_view()``
    - ``@client.interaction("custom_id")``, which also works after a restart
  * - ``discord.ui.DynamicItem``
    - ``@client.interaction(r"^vote:", regex=True)``
  * - ``await view.wait()``, ``True`` when it timed out
    - ``await view.wait(ctx)``, ``None`` when it timed out, or the ``Context`` of the click
  * - ``interaction_check()`` in the view
    - ``users=[...]`` in ``view.wait()``, or a check on the ``@client.interaction()`` handler
  * - ``self.my_input.value`` in a modal
    - ``ctx.modal_values["custom_id"]``
  * - ``select.values``
    - ``ctx.select_values.strings``, ``.members``, ``.roles`` and so on
  * - ``discord.ui.LayoutView``
    - The same ``View``, Components V2 are detected for you

.. code-block:: python

  from discord_http import ActionRow, Button, Client, Context, View

  client = Client(token="BOT_TOKEN")

  @client.command()
  async def vote(ctx: Context):
      """ Vote for something """
      return ctx.response.send_message(
          "Do you like it?",
          view=View(ActionRow(
              Button(label="Yes", custom_id="vote:yes", style="green"),
              Button(label="No", custom_id="vote:no", style="red")
          ))
      )

  @client.interaction(r"^vote:", regex=True)
  async def on_vote(ctx: Context):
      answer = ctx.custom_id.split(":")[1]
      return ctx.response.edit_message(content=f"You voted {answer}", view=None)

  client.start()

:ref:`components-section` explains when to use which, and which checks work on them.

Events
------
Almost all events need the gateway, so pass the ``intents`` you want.
The names follow Discord's own, so a listener with a discord.py name is simply never called.

.. list-table::
  :header-rows: 1

  * - discord.py
    - discord.http
  * - ``on_ready()``
    - ``on_ready(user)``, called once per boot
  * - ``on_message(message)``
    - ``on_message_create(message)``
  * - ``on_message_edit(before, after)``
    - ``on_message_update(message)``
  * - ``on_message_delete(message)``
    - ``on_message_delete(message)``, only a ``PartialMessage`` with IDs
  * - ``on_reaction_add(reaction, user)``
    - ``on_message_reaction_add(reaction)``, see ``reaction.user_id``
  * - ``on_member_join(member)``
    - ``on_guild_member_add(guild, member)``
  * - ``on_member_remove(member)``
    - ``on_guild_member_remove(guild, member)``
  * - ``on_member_update(before, after)``
    - ``on_guild_member_update(guild, member)``
  * - ``on_member_ban(guild, user)``
    - ``on_guild_ban_add(guild, user)``
  * - ``on_guild_join(guild)``
    - ``on_guild_create(guild)``
  * - ``on_guild_remove(guild)``
    - ``on_guild_delete(guild)``
  * - ``on_voice_state_update(member, before, after)``
    - ``on_voice_state_update(before, after)``
  * - ``on_presence_update(before, after)``
    - ``on_presence_update(presence)``
  * - ``on_typing(channel, user, when)``
    - ``on_typing_start(typing)``

Be careful with events that keep their name but take other arguments, like ``on_voice_state_update``.
See :doc:`events` for the full list.

Cache
-----
discord.py keeps servers, channels, members and recent messages in memory for you.
Here nothing is kept unless you ask for it with ``gateway_cache``, and messages are never cached at all.

.. code-block:: python

  from discord_http import Client
  from discord_http.gateway import GatewayCacheFlags, Intents

  client = Client(
      token="BOT_TOKEN",
      intents=Intents.guilds | Intents.guild_members,
      gateway_cache=(
          GatewayCacheFlags.guilds |
          GatewayCacheFlags.channels |
          GatewayCacheFlags.roles |
          GatewayCacheFlags.members
      )
  )

  client.start()

- Without a cache, ``ctx.guild`` is a ``PartialGuild``. You can act on it, but it has no name or member list.
  Use ``await ctx.guild.fetch()`` when you need those.
- ``member.guild_permissions`` needs cached guilds and roles. In a command, use ``ctx.user.resolved_permissions``,
  which Discord sends along every time.

Errors
------
There is no ``@command.error`` or ``tree.error``. Two things replace them:

- The ``on_interaction_error(ctx, error)`` listener, for logging. It replaces the error the library would log.
- ``error_messages(ctx, error)`` on the backend, for what the user sees. See :ref:`error-messages`.

A failed check, permission or cooldown is a ``CheckFailed`` (``CheckFailure`` in discord.py),
and is shown to the user as an ephemeral message unless you change it.

What is not here
----------------
So you know before you start, and not halfway:

- **Prefix commands**, and with them hybrid commands, the help command and ``ext.commands`` converters.
  You can build something small on ``on_message_create``, but the library does not help you with it.
- **A message cache**, so events have no ``before`` for messages, and a deleted message is only its IDs.
- **View and modal classes** with callbacks, as described above.
- **Renaming options** with ``app_commands.rename``. An option is called what the parameter is called.
- **Error handlers for a single command.**
- **A blocking webhook client** like ``SyncWebhook``. For scripts there is ``Client.offline_run()``.

Missing something you need? Tell us on :github:`GitHub </issues>`.
