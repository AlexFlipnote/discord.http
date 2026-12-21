Snowflake
=========

Every user, guild, channel, message, role and so on in Discord has an ID called a *snowflake*:
a 64-bit integer that is unique across the platform and has its creation time built in.

In discord.http, :class:`~discord_http.Snowflake` is the shared base class of every object that has an ID.
``PartialUser``, ``Guild``, ``Message`` and the rest all inherit from it,
so they all have ``id``, ``created_at``, comparison and hashing for free.

What it gives you
-----------------

- ``id``: the ID as an ``int``.
- ``created_at``: a timezone-aware ``datetime`` of when the object was created, read from the ID itself.
- ``int(obj)`` returns the ID.
- Equality and hashing go by ID, so ``user == 123`` works,
  and a partial and full version of the same object count as equal in sets and dict keys.
- Ordering (``<``, ``>``, ``<=``, ``>=``) goes by ID, which also means by creation time.

Using it on its own
-------------------

Most methods that need another object accept ``Snowflake | int``.
When all you have is an ID, you can pass the ``int`` directly,
or wrap it in a ``Snowflake`` when you want ``created_at`` or a value that reads like an object:

.. code-block:: python

  import discord_http

  member = discord_http.Snowflake(id=123456789012345678)
  perms = await channel.fetch_member_permissions(member)

  print(member.created_at)  # 2015-12-07 16:13:12.216000+00:00

``Snowflake`` accepts an ``int`` or a numeric ``str``, and raises ``TypeError`` for anything else.

API reference
-------------

.. autoclass:: discord_http.Snowflake
  :members:
  :undoc-members:
