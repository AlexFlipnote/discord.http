import json
import logging
import secrets


from discord_http import (
    Context, Client, AllowedMentions, Modal, errors,
    utils, TextStyles, User, TextInputComponent,
    FileUploadComponent, commands,
    View, ActionRow, Button, SectionComponent, ContainerComponent,
    TextDisplayComponent, OverflowMenuComponent, OverflowMenuGroup,
    MenuActionItem, MenuActionItemStyles, MessageFlags,
    CollapsibleComponent, CollapsibleItem, ColourPickerComponent,
    ThumbnailComponent, ThumbnailSize, SeparatorComponent,
    MediaGalleryComponent, Colour, Select, RadioComponent,
    CheckboxGroupComponent
)

with open("./config_v2.json") as f:
    config = json.load(f)

client = Client(
    token=config["token"],
    debug_events=config["debug_events"],
    guild_id=config.get("guild_id", None),
    logging_level=logging.DEBUG,
    allowed_mentions=AllowedMentions(
        everyone=False, roles=False, users=True
    )
)


@client.command()
@commands.describe(file="Nice file test yes yes")
async def test_command(ctx: Context):
    """ Nice test command """
    return ctx.response.send_message(
        view=View(
            TextDisplayComponent("Hi there"),
            ActionRow(Button(
                label="Please edit me",
                custom_id="edit_me_please"
            ))
        ),
        flags=MessageFlags.is_components_v2
    )


@client.interaction("edit_me_please")
async def int_test_command(ctx: Context):
    async def call_after():
        try:
            return await ctx.edit_original_response(content="Hi there", view=None)
        except Exception as e:
            return await ctx.edit_original_response(
                view=View(TextDisplayComponent(str(e))),
                flags=MessageFlags.is_components_v2
            )

    return ctx.response.defer(call_after=call_after)


@client.command()
async def test_modal(ctx: Context):
    """ Nice test command """
    modal = Modal(title="Testing...", custom_id="test_modal_test")
    for g in range(2):
        modal.add_item(TextInputComponent(
            label=f"Test {g}",
            custom_id=f"test_modal:{g}",
            default=secrets.token_hex(6),
            style=TextStyles.random(),
        ))
    modal.add_item(FileUploadComponent(
        label="Nice test",
        file_types=["audio", ".pdf"]
    ))

    return ctx.response.send_modal(modal)


def _overflow_view(status: str) -> View:
    """ Builds a view with an overflow menu in both allowed places. """
    return View(
        ContainerComponent(
            SectionComponent(
                "## Overflow menu test\n"
                "The ⋯ beside this text is a section accessory.",
                accessory=OverflowMenuComponent(
                    OverflowMenuGroup(
                        MenuActionItem(
                            label="Edit", custom_id="overflow:edit",
                            description="A default item with a description", emoji="✏️"
                        ),
                        MenuActionItem(
                            label="Delete", custom_id="overflow:delete",
                            style=MenuActionItemStyles.danger, emoji="🗑️"
                        ),
                        label="Manage",
                    ),
                    OverflowMenuGroup(
                        MenuActionItem(
                            label="Disabled item", custom_id="overflow:disabled",
                            disabled=True
                        ),
                        MenuActionItem(
                            label="Open discord.com", url="https://discord.com",
                            style=MenuActionItemStyles.link
                        ),
                        label="The dumb menu",
                    ),
                ),
            ),
            TextDisplayComponent(f"-# {status}"),
        ),
        ActionRow(
            Button(label="Normal button", custom_id="overflow:button"),
            OverflowMenuComponent(
                OverflowMenuGroup(
                    MenuActionItem(label="Row item A", custom_id="overflow:row_a"),
                    MenuActionItem(label="Row item B", custom_id="overflow:row_b"),
                ),
            ),
        ),
        ActionRow(
            Button(label="Normal button, v2", custom_id="overflow:button2"),
            OverflowMenuComponent(
                MenuActionItem(label="This has", custom_id="overflow:row_a2"),
                MenuActionItem(label="no groups in code", custom_id="overflow:row_b2"),
            ),
        ),
    )


@client.command()
async def test_overflow_menu(ctx: Context):
    """ Test overflow menus (type 25) and menu action items (type 26) """
    return ctx.response.send_message(
        view=_overflow_view("Nothing clicked yet"),
        flags=MessageFlags.is_components_v2,
    )


@client.interaction(r"^overflow:", regex=True)
async def int_overflow_menu(ctx: Context):
    print(ctx._data)
    print(f"Overflow click: custom_id={ctx.custom_id!r} user={ctx.user} values={ctx.select_values.strings}")
    return ctx.response.edit_message(
        view=_overflow_view(f"Last clicked: `{ctx.custom_id}` by {ctx.user}"),
        flags=MessageFlags.is_components_v2,
    )


def _shortcuts_view(status: str) -> View:
    """ Builds a view using only shortcuts, no action rows or text display classes. """
    menu = OverflowMenuComponent()
    menu.add_item("Edit", custom_id="shortcut:edit")
    menu.add_item("Delete", custom_id="shortcut:delete", style="danger")

    return View(
        "## Shortcut test",
        "Three buttons and a menu, should all share one row:",
        Button(label="A", custom_id="shortcut:a"),
        Button(label="B", custom_id="shortcut:b"),
        Button(label="C", custom_id="shortcut:c"),
        menu,
        "A select, always on its own row:",
        Select(custom_id="shortcut:select", options=["Red", "Green", "Blue"]),
        ContainerComponent(
            "Seven buttons in a container, should split 5 + 2:",
            *[Button(label=str(i), custom_id=f"shortcut:n{i}") for i in range(7)],
            SeparatorComponent(spacing=2),
            f"-# {status}",
        ),
        Button(label="Open modal", custom_id="shortcut:modal", style=3),
    )


@client.command()
async def test_shortcuts(ctx: Context):
    """ Test loose buttons, string options and other shortcuts """
    return ctx.response.send_message(
        view=_shortcuts_view("Nothing clicked yet"),
        flags=MessageFlags.is_components_v2,
    )


@client.interaction(r"^shortcut:", regex=True)
async def int_shortcuts(ctx: Context):
    if ctx.custom_id == "shortcut:modal":
        modal = Modal(title="Shortcut modal", custom_id="shortcut_modal")
        modal.add_item("Plain text at the top of the modal.")
        modal.add_item(RadioComponent("Yes", "No", custom_id="radio"), label="Radio from strings")
        modal.add_item(CheckboxGroupComponent("A", "B", "C", custom_id="checks"), label="Checkboxes from strings")
        modal.add_item(TextInputComponent(custom_id="text", style=2), label="Paragraph from int style")
        return ctx.response.send_modal(modal)

    picked = ctx.select_values.strings if ctx.custom_id == "shortcut:select" else []
    print(f"Shortcut click: custom_id={ctx.custom_id!r} values={picked}")
    return ctx.response.edit_message(
        view=_shortcuts_view(f"Last clicked: `{ctx.custom_id}` {picked or ''}"),
        flags=MessageFlags.is_components_v2,
    )


@client.interaction("shortcut_modal")
async def int_shortcut_modal(ctx: Context):
    print(f"Shortcut modal submit: {ctx.modal_values}")
    return ctx.response.send_message(
        view=View(ContainerComponent("## Modal values", *[f"`{k}` → `{v!r}`" for k, v in ctx.modal_values.items()])),
        flags=MessageFlags.is_components_v2,
    )


def _collapsible_view(status: str) -> View:
    """ Builds a view with collapsibles at the root and inside a container. """
    return View(
        CollapsibleComponent(
            CollapsibleItem(
                "Plain text (starts expanded)",
                "Strings are turned into text displays.",
                "-# This one has `expanded=True`",
                description="A description under the label",
                expanded=True,
            ),
            CollapsibleItem(
                "Buttons inside",
                TextDisplayComponent("Click one, the message gets edited with the result."),
                ActionRow(
                    Button(label="Inside collapsible", custom_id="collapsible:button"),
                    Button(label="Disable all", custom_id="collapsible:disable"),
                ),
            ),
            CollapsibleItem(
                "Section + separator + gallery",
                SectionComponent(
                    "A section with a small thumbnail",
                    accessory=ThumbnailComponent(
                        "https://cdn.discordapp.com/embed/avatars/0.png",
                        size=ThumbnailSize.small,
                    ),
                ),
                SeparatorComponent(),
                MediaGalleryComponent(
                    "https://cdn.discordapp.com/embed/avatars/1.png",
                    "https://cdn.discordapp.com/embed/avatars/2.png",
                ),
            ),
            CollapsibleItem("No description", "Just text in here."),
        ),
        ContainerComponent(
            TextDisplayComponent("## Inside a container"),
            CollapsibleComponent(
                CollapsibleItem("Does this work in a container?", "If you see this, yes."),
            ),
            colour=0x5865F2,
        ),
        TextDisplayComponent(f"-# {status}"),
    )


@client.command()
async def test_collapsible(ctx: Context):
    """ Test collapsible components (type 24) """
    return ctx.response.send_message(
        view=_collapsible_view("Nothing clicked yet"),
        flags=MessageFlags.is_components_v2,
    )


@client.interaction(r"^collapsible:", regex=True)
async def int_collapsible(ctx: Context):
    # Check that the message we got back parses into collapsibles again
    parsed = ctx.message.view if ctx.message else None
    print(f"Collapsible click: custom_id={ctx.custom_id!r} parsed={parsed}")

    view = _collapsible_view(f"Last clicked: `{ctx.custom_id}` by {ctx.user}")
    if ctx.custom_id == "collapsible:disable":
        view.disable_all()

    return ctx.response.edit_message(
        view=view,
        flags=MessageFlags.is_components_v2,
    )


@client.command()
async def test_thumbnail_sizes(ctx: Context):
    """ Test every thumbnail size """
    avatar = ctx.user.display_avatar
    sections = [
        SectionComponent(
            f"### {size.name} ({int(size)})\nSome text so the height difference shows.",
            accessory=ThumbnailComponent(avatar, size=size),
        )
        for size in ThumbnailSize
    ]
    sections.append(SectionComponent(
        "### Not set\nShould look the same as large_responsive.",
        accessory=ThumbnailComponent(avatar),
    ))

    return ctx.response.send_message(
        view=View(ContainerComponent(*sections)),
        flags=MessageFlags.is_components_v2,
    )


@client.command()
async def test_colour_picker(ctx: Context):
    """ Test colour pickers (type 28) in a modal """
    modal = Modal(title="Colour picker test", custom_id="test_colour_picker")
    modal.add_item(ColourPickerComponent(
        custom_id="colour:required",
        label="Required, no default",
    ))
    modal.add_item(ColourPickerComponent(
        custom_id="colour:default",
        label="Default blurple",
        description="Starts on 0x5865F2",
        default=Colour(0x5865F2),
    ))
    modal.add_item(ColourPickerComponent(
        custom_id="colour:optional",
        label="Optional, leave empty",
        required=False,
    ))
    modal.add_item(ColourPickerComponent(
        custom_id="colour:black",
        label="Default black (0)",
        default=0,
    ))

    return ctx.response.send_modal(modal)


@client.interaction("test_colour_picker")
async def int_colour_picker(ctx: Context):
    print(f"Colour picker submit: {ctx.modal_values}")

    lines = [
        f"`{key}` → `{value!r}`" + (f" (`#{int(value):06X}`)" if isinstance(value, Colour) else "")
        for key, value in ctx.modal_values.items()
    ]
    picked = ctx.modal_values.get("colour:required")

    return ctx.response.send_message(
        view=View(ContainerComponent(
            TextDisplayComponent("## Picked colours\n" + "\n".join(lines)),
            colour=picked if isinstance(picked, Colour) else None,
        )),
        flags=MessageFlags.is_components_v2,
    )


def _sections_view(ctx: Context, status: str, caught: bool = False) -> View:
    """ Builds a view with every kind of section, v1 and v2 side by side. """
    avatar = ctx.user.display_avatar

    menu = OverflowMenuComponent()
    menu.add_item("Rename", custom_id="section:rename")
    menu.add_item("Release", custom_id="section:release", style="danger")

    view = View(
        ContainerComponent(
            "## Section v2 test",
            SectionComponent(
                "### Your Pokédex entry",
                "Leading avatar on the left, trailing button on the right.",
                leading_accessory=ThumbnailComponent(avatar, size=ThumbnailSize.medium),
                trailing_accessory=Button(label="Catch", custom_id="section:catch"),
            ),
            SectionComponent(
                "Only a leading thumbnail, size small.",
                leading_accessory=ThumbnailComponent(avatar, size=ThumbnailSize.small),
            ),
            SectionComponent(
                "Only a trailing overflow menu, sent as v2 (explicit trailing_accessory).",
                trailing_accessory=menu,
            ),
            SectionComponent(
                "Leading avatar and a trailing thumbnail, both sides as media.",
                leading_accessory=avatar,
                trailing_accessory="https://cdn.discordapp.com/embed/avatars/1.png",
            ),
            SeparatorComponent(),
            SectionComponent(
                "Section v1 for comparison, the old `accessory=`. "
                "This text should wrap around the button on canary instead of being squeezed into a column.",
                accessory=Button(label="v1 button", custom_id="section:v1"),
            ),
            f"-# {status}",
            colour=0xF8D030,
        ),
    )

    if caught:
        view.replace_custom_id("section:catch", Button(label="Caught!", custom_id="section:caught", style=3, disabled=True))

    return view


@client.command()
async def test_sections(ctx: Context):
    """ Test section v2 (type 29) next to section v1 """
    return ctx.response.send_message(
        view=_sections_view(ctx, "Nothing clicked yet"),
        flags=MessageFlags.is_components_v2,
    )


@client.interaction(r"^section:", regex=True)
async def int_sections(ctx: Context):
    # Check that the message parses back into the right section types
    parsed = ctx.message.view if ctx.message else None
    types = [
        g.type.name for g in (parsed.walk() if parsed else [])
        if isinstance(g, SectionComponent)
    ]
    print(f"Section click: custom_id={ctx.custom_id!r} parsed section types={types}")

    return ctx.response.edit_message(
        view=_sections_view(
            ctx,
            f"Last clicked: `{ctx.custom_id}` by {ctx.user}, parsed back as {types}",
            caught=ctx.custom_id == "section:catch",
        ),
        flags=MessageFlags.is_components_v2,
    )


# @client.listener()
async def on_raw_interaction(data: dict):
    print(data)


# @client.listener()
async def on_interaction_error(ctx: Context, error: errors.DiscordException):
    print(utils.traceback_maker(error))


# @client.listener()
async def on_ready(user: User):
    print(f"Logged in as {user}")


client.start(host="0.0.0.0", port=8080)
