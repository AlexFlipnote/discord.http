import asyncio
import io
import unittest

from unittest import mock

from discord_http import (
    ActionRow, Button, ButtonStyles, CheckboxGroupComponent, ComponentOption,
    ContainerComponent, File, Link, Modal, Premium, RadioComponent, SectionComponent, Select,
    TextDisplayComponent, View,
)
from discord_http.enums import (
    ComponentType, InteractionType, MenuActionItemStyles, SeparatorSpacingType, ThumbnailSize,
)
from discord_http.role import PartialRole
from discord_http.view import (
    AttachmentComponent, ChannelSelect, CheckpointComponent, CollapsibleComponent, CollapsibleItem,
    ColorPickerComponent, ColourPickerComponent, FileComponent, FileUploadComponent, LabelComponent,
    MediaGalleryComponent, MediaGalleryItem, MentionableSelect, MenuActionItem, OverflowMenuComponent,
    OverflowMenuGroup, RoleSelect, SeparatorComponent, TextInputComponent, ThumbnailComponent,
    UnknownComponent, UserSelect,
)


class TestButtonStyleCoercion(unittest.TestCase):
    def test_enum_style_passed_through(self) -> None:
        button = Button(style=ButtonStyles.danger)
        self.assertEqual(button.style, ButtonStyles.danger)

    def test_int_style_converted_to_enum(self) -> None:
        button = Button(style=2)
        self.assertEqual(button.style, ButtonStyles.secondary)

    def test_valid_str_style_converted_to_enum(self) -> None:
        button = Button(style="danger")
        self.assertEqual(button.style, ButtonStyles.danger)

    def test_invalid_str_style_falls_back_to_primary(self) -> None:
        button = Button(style="not_a_real_style")
        self.assertEqual(button.style, ButtonStyles.primary)

    def test_unrecognized_type_falls_back_to_primary(self) -> None:
        button = Button(style=3.5)  # type: ignore[arg-type]
        self.assertEqual(button.style, ButtonStyles.primary)

    def test_link_style_forces_custom_id_none(self) -> None:
        button = Button(style=ButtonStyles.link, custom_id="x", url="https://example.com")
        self.assertIsNone(button.custom_id)

    def test_premium_style_forces_custom_id_none(self) -> None:
        button = Button(style=ButtonStyles.premium, custom_id="x", sku_id=123)
        self.assertIsNone(button.custom_id)


class TestButtonToDict(unittest.TestCase):
    def test_link_without_url_raises(self) -> None:
        button = Button(style=ButtonStyles.link)
        with self.assertRaises(ValueError):
            button.to_dict()

    def test_premium_without_sku_id_raises(self) -> None:
        button = Button(style=ButtonStyles.premium)
        with self.assertRaises(ValueError):
            button.to_dict()

    def test_sku_id_requires_premium_style(self) -> None:
        button = Button(style=ButtonStyles.primary)
        button.sku_id = 123
        with self.assertRaises(ValueError):
            button.to_dict()

    def test_sku_id_present_ignores_label_and_custom_id(self) -> None:
        button = Premium(sku_id=123)
        payload = button.to_dict()
        self.assertEqual(payload, {
            "type": int(button.type),
            "style": int(ButtonStyles.premium),
            "disabled": False,
            "sku_id": "123",
        })

    def test_custom_id_and_url_together_raises(self) -> None:
        button = Button(custom_id="x")
        button.url = "https://example.com"
        with self.assertRaises(ValueError):
            button.to_dict()

    def test_label_over_80_chars_raises(self) -> None:
        button = Button(label="x" * 81)
        with self.assertRaises(ValueError):
            button.to_dict()

    def test_url_over_512_chars_raises(self) -> None:
        button = Link(url="https://example.com/" + ("x" * 500))
        with self.assertRaises(ValueError):
            button.to_dict()

    def test_link_to_dict_contains_url_not_custom_id(self) -> None:
        button = Link(url="https://example.com", label="hi")
        payload = button.to_dict()
        self.assertEqual(payload["url"], "https://example.com")
        self.assertNotIn("custom_id", payload)


class TestSelectToDict(unittest.TestCase):
    def test_min_values_out_of_range_raises(self) -> None:
        select = Select(min_values=26)
        with self.assertRaises(ValueError):
            select.to_dict()

    def test_max_values_out_of_range_raises(self) -> None:
        select = Select(max_values=0)
        with self.assertRaises(ValueError):
            select.to_dict()

    def test_option_label_over_100_chars_raises(self) -> None:
        select = Select()
        select.add_item(label="x" * 101, value="v")
        with self.assertRaises(ValueError):
            select.to_dict()

    def test_validation_happens_at_to_dict_not_add_item(self) -> None:
        # add_item() itself has no length checks - only to_dict() validates.
        select = Select()
        select.add_item(label="x" * 101, value="v")
        self.assertEqual(len(select._options), 1)

    def test_more_than_25_options_raises(self) -> None:
        select = Select()
        for i in range(25):
            select.add_item(label=str(i), value=str(i))
        with self.assertRaises(ValueError):
            select.add_item(label="26", value="26")


class TestRadioComponentToDict(unittest.TestCase):
    def test_fewer_than_2_options_raises(self) -> None:
        radio = RadioComponent(
            ComponentOption(label="a", value="a"),
            custom_id="r",
        )
        with self.assertRaises(ValueError):
            radio.to_dict()

    def test_2_to_10_options_is_valid(self) -> None:
        radio = RadioComponent(
            ComponentOption(label="a", value="a"),
            ComponentOption(label="b", value="b"),
            custom_id="r",
        )
        payload = radio.to_dict()
        self.assertEqual(len(payload["options"]), 2)

    def test_more_than_10_options_raises_on_add(self) -> None:
        radio = RadioComponent(custom_id="r")
        for i in range(10):
            radio.add_item(value=str(i), label=str(i))
        with self.assertRaises(ValueError):
            radio.add_item(value="10", label="10")


class TestCheckboxGroupMutationRegression(unittest.TestCase):
    """ Regression test: to_dict() used to permanently cache a computed
    max_values onto self.max_values the first time it ran, so a later
    add_item() call that grew the option list was never reflected in
    subsequent to_dict() calls. """

    def test_max_values_reflects_options_added_after_a_prior_to_dict_call(self) -> None:
        group = CheckboxGroupComponent(
            ComponentOption(label="a", value="a"),
            ComponentOption(label="b", value="b"),
            ComponentOption(label="c", value="c"),
        )
        first = group.to_dict()
        self.assertEqual(first["max_values"], 3)

        group.add_item(value="d", label="d")
        second = group.to_dict()
        self.assertEqual(second["max_values"], 4)

        # self.max_values itself must never have been mutated
        self.assertIsNone(group.max_values)

    def test_explicit_max_values_is_not_overridden(self) -> None:
        group = CheckboxGroupComponent(
            ComponentOption(label="a", value="a"),
            ComponentOption(label="b", value="b"),
            max_values=1,
        )
        payload = group.to_dict()
        self.assertEqual(payload["max_values"], 1)

    def test_zero_options_raises(self) -> None:
        group = CheckboxGroupComponent()
        with self.assertRaises(ValueError):
            group.to_dict()


class TestActionRowToDict(unittest.TestCase):
    def test_rejects_unsupported_component_type(self) -> None:
        row = ActionRow(TextDisplayComponent(content="hi"))  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            row.to_dict()

    def test_empty_row_raises(self) -> None:
        row = ActionRow()
        with self.assertRaises(ValueError):
            row.to_dict()

    def test_more_than_5_components_raises(self) -> None:
        row = ActionRow(*[Button(custom_id=str(i)) for i in range(6)])
        with self.assertRaises(ValueError):
            row.to_dict()

    def test_select_cannot_share_row_with_another_component(self) -> None:
        row = ActionRow(Select(), Button(custom_id="x"))
        with self.assertRaises(ValueError):
            row.to_dict()

    def test_single_select_alone_is_valid(self) -> None:
        row = ActionRow(Select())
        payload = row.to_dict()
        self.assertEqual(len(payload["components"]), 1)

    def test_from_dict_coerces_url_component_to_link_regardless_of_type(self) -> None:
        row = ActionRow.from_dict({
            "type": 1,
            "components": [
                {"type": 2, "style": 1, "url": "https://example.com", "label": "hi"},
            ],
        })
        self.assertIsInstance(row.components[0], Link)


class TestContainerComponentToDict(unittest.TestCase):
    def test_rejects_unsupported_component_type(self) -> None:
        container = ContainerComponent(TextInputComponent(custom_id="x"))
        with self.assertRaises(ValueError):
            container.to_dict()

    def test_add_item_rejects_nested_container(self) -> None:
        container = ContainerComponent()
        with self.assertRaises(ValueError):
            container.add_item(ContainerComponent())

    def test_add_item_over_40_raises(self) -> None:
        container = ContainerComponent()
        for _ in range(40):
            container.add_item(TextDisplayComponent(content="x"))
        with self.assertRaises(ValueError):
            container.add_item(TextDisplayComponent(content="x"))

    def test_valid_items_serialize(self) -> None:
        container = ContainerComponent(TextDisplayComponent(content="hi"))
        payload = container.to_dict()
        self.assertEqual(len(payload["components"]), 1)


class TestStringShortcuts(unittest.TestCase):
    def test_view_and_container_turn_strings_into_text_displays(self) -> None:
        view = View("hello", ContainerComponent("inside", colour=1))
        view.add_item("added")
        container = view.items[1]
        container.add_item("also added")

        self.assertIsInstance(view.items[0], TextDisplayComponent)
        self.assertIsInstance(view.items[2], TextDisplayComponent)
        self.assertEqual(view.to_dict(), [
            {"type": 10, "content": "hello"},
            {"type": 17, "accent_color": 1, "components": [
                {"type": 10, "content": "inside"},
                {"type": 10, "content": "also added"},
            ]},
            {"type": 10, "content": "added"},
        ])

    def test_add_item_returns_the_text_display(self) -> None:
        item = View().add_item("hi")
        self.assertIsInstance(item, TextDisplayComponent)

    def test_strings_appended_to_items_directly_still_serialize(self) -> None:
        view = View()
        view.items.append("raw")  # type: ignore[arg-type]
        self.assertEqual(view.to_dict(), [{"type": 10, "content": "raw"}])


class TestLooseComponentRows(unittest.TestCase):
    def _types(self, payload: list[dict]) -> list:
        return [
            (g["type"], [c.get("custom_id") for c in g["components"]]) if g["type"] == 1 else g["type"]
            for g in payload
        ]

    def test_buttons_next_to_each_other_share_a_row(self) -> None:
        view = View("Pick:", Button(custom_id="a"), Button(custom_id="b"), "after", Button(custom_id="c"))
        self.assertEqual(self._types(view.to_dict()), [10, (1, ["a", "b"]), 10, (1, ["c"])])

    def test_more_than_5_buttons_start_a_new_row(self) -> None:
        view = View(*[Button(custom_id=str(i)) for i in range(7)])
        self.assertEqual(self._types(view.to_dict()), [
            (1, ["0", "1", "2", "3", "4"]), (1, ["5", "6"]),
        ])

    def test_select_always_gets_its_own_row(self) -> None:
        view = View(Button(custom_id="a"), Select(custom_id="s"), Button(custom_id="b"))
        self.assertEqual(self._types(view.to_dict()), [(1, ["a"]), (1, ["s"]), (1, ["b"])])

    def test_explicit_action_row_is_never_merged_into(self) -> None:
        view = View(ActionRow(Button(custom_id="a")), Button(custom_id="b"))
        self.assertEqual(self._types(view.to_dict()), [(1, ["a"]), (1, ["b"])])

    def test_overflow_menu_shares_a_row_with_buttons(self) -> None:
        view = View(Button(custom_id="a"), OverflowMenuComponent(MenuActionItem(label="x", custom_id="m")))
        payload = view.to_dict()
        self.assertEqual(len(payload), 1)
        self.assertEqual([c["type"] for c in payload[0]["components"]], [2, 25])

    def test_works_in_containers_and_collapsibles(self) -> None:
        container = ContainerComponent("hi", Button(custom_id="a"), Button(custom_id="b"))
        self.assertEqual(self._types(container.to_dict()["components"]), [10, (1, ["a", "b"])])

        item = CollapsibleItem("x", Button(custom_id="a"), Select(custom_id="s"))
        self.assertEqual(self._types(item.to_dict()["components"]), [(1, ["a"]), (1, ["s"])])

    def test_items_keep_what_was_passed_and_helpers_still_work(self) -> None:
        button = Button(custom_id="a")
        view = View(button)
        view.to_dict()
        self.assertEqual(view.items, [button])
        self.assertIs(view.find_custom_id("a"), button)
        view.disable_all()
        self.assertTrue(view.to_dict()[0]["components"][0]["disabled"])


class TestChannelSelectTypes(unittest.TestCase):
    def test_channel_types_optional_and_left_out(self) -> None:
        select = ChannelSelect(custom_id="c")
        self.assertEqual(select.channel_types, [])
        self.assertNotIn("channel_types", select.to_dict())

    def test_channel_types_one_by_one(self) -> None:
        self.assertEqual(ChannelSelect(0, custom_id="c").to_dict()["channel_types"], [0])
        self.assertEqual(ChannelSelect(0, 2, custom_id="c").to_dict()["channel_types"], [0, 2])

    def test_list_still_accepted(self) -> None:
        self.assertEqual(ChannelSelect([0, 2], custom_id="c").to_dict()["channel_types"], [0, 2])
        self.assertEqual(ChannelSelect([0], 2, custom_id="c").to_dict()["channel_types"], [0, 2])

    def test_channel_types_keyword_raises(self) -> None:
        with self.assertRaises(TypeError):
            ChannelSelect(channel_types=[0], custom_id="c")  # type: ignore[call-arg]

    def test_from_dict_without_channel_types(self) -> None:
        row = ActionRow.from_dict({"type": 1, "components": [{"type": 8, "custom_id": "c"}]})
        self.assertIsInstance(row.components[0], ChannelSelect)
        self.assertNotIn("channel_types", row.to_dict()["components"][0])

    def test_from_dict_with_channel_types(self) -> None:
        row = ActionRow.from_dict({"type": 1, "components": [
            {"type": 8, "custom_id": "c", "channel_types": [0, 2], "default_values": [{"id": "5", "type": "channel"}]},
        ]})
        select = row.components[0]
        self.assertEqual([int(c) for c in select.channel_types], [0, 2])
        self.assertEqual(select.to_dict()["default_values"], [{"id": "5", "type": "channel"}])


class TestSmallShortcuts(unittest.TestCase):
    def test_modal_add_item_accepts_str(self) -> None:
        modal = Modal(title="t")
        item = modal.add_item("Some info")
        self.assertIsInstance(item, TextDisplayComponent)
        self.assertEqual(modal.to_dict()["components"], [{"type": 10, "content": "Some info"}])

    def test_thumbnail_accepts_file(self) -> None:
        thumb = ThumbnailComponent(File(io.BytesIO(b"x"), filename="a.png"), size=4)
        self.assertEqual(thumb.to_dict()["media"], {"url": "attachment://a.png"})

    def test_text_input_and_separator_accept_ints(self) -> None:
        self.assertEqual(TextInputComponent(custom_id="t", style=2).to_dict()["style"], 2)
        separator = SeparatorComponent(spacing=2)
        self.assertIs(separator.spacing, SeparatorSpacingType.large)
        self.assertEqual(separator.to_dict()["spacing"], 2)

    def test_select_options_accept_str_component_option_and_dict(self) -> None:
        select = Select(custom_id="s", options=[
            "Red",
            ComponentOption(label="Blue", value="blue", description="d"),
            {"label": "Green", "value": "green"},
        ])
        select.add_item(label="Yellow", value="yellow", emoji="🟡")
        options = select.to_dict()["options"]
        self.assertEqual([(o["label"], o["value"]) for o in options], [
            ("Red", "Red"), ("Blue", "blue"), ("Green", "green"), ("Yellow", "yellow"),
        ])
        self.assertEqual(options[1]["description"], "d")
        self.assertIn("emoji", options[3])

    def test_select_add_item_is_keyword_only(self) -> None:
        with self.assertRaises(TypeError):
            Select(custom_id="s").add_item("A", "a")  # type: ignore[misc]

    def test_component_option_emoji_in_select(self) -> None:
        select = Select(custom_id="s", options=[ComponentOption(label="A", value="a", emoji="🔴")])
        select.add_item(label="B", value="b", emoji="🔵", description="d")
        options = select.to_dict()["options"]
        self.assertEqual([o["emoji"]["name"] for o in options], ["🔴", "🔵"])
        self.assertEqual(options[1]["description"], "d")

    def test_component_option_emoji_rejected_outside_select(self) -> None:
        option = ComponentOption(label="A", value="a", emoji="🔴")
        with self.assertRaises(ValueError):
            RadioComponent(option, "B", custom_id="r").to_dict()
        with self.assertRaises(ValueError):
            CheckboxGroupComponent(option, custom_id="c").to_dict()

    def test_select_keyword_add_item_still_works(self) -> None:
        select = Select(custom_id="s")
        select.add_item(label="A", value="a")
        self.assertEqual(select.to_dict()["options"][0]["value"], "a")

    def test_select_str_option_validated_at_to_dict(self) -> None:
        select = Select(custom_id="s", options=["x" * 101])
        with self.assertRaises(ValueError):
            select.to_dict()

    def test_radio_and_checkbox_group_accept_str(self) -> None:
        radio = RadioComponent("Yes", ComponentOption(label="No", value="no"), custom_id="r")
        radio.add_item(label="Maybe", value="maybe")
        self.assertEqual(
            [(o["label"], o["value"]) for o in radio.to_dict()["options"]],
            [("Yes", "Yes"), ("No", "no"), ("Maybe", "maybe")],
        )

        group = CheckboxGroupComponent("A", custom_id="c")
        group.add_item(label="B", value="b")
        self.assertEqual(
            [(o["label"], o["value"]) for o in group.to_dict()["options"]],
            [("A", "A"), ("B", "b")],
        )

    def test_option_add_item_is_keyword_only(self) -> None:
        with self.assertRaises(TypeError):
            RadioComponent(custom_id="r").add_item("Yes", "yes")  # type: ignore[misc]
        with self.assertRaises(TypeError):
            CheckboxGroupComponent(custom_id="c").add_item("Yes", "yes")  # type: ignore[misc]

    def test_overflow_add_item_accepts_label(self) -> None:
        menu = OverflowMenuComponent()
        item = menu.add_item("Delete", custom_id="delete", style="danger")
        self.assertIsInstance(item, MenuActionItem)
        self.assertEqual(item.style, MenuActionItemStyles.danger)

        group = OverflowMenuGroup(label="g")
        group.add_item("Edit", custom_id="edit")
        self.assertEqual(group.to_dict()["components"][0]["custom_id"], "edit")

        with self.assertRaises(TypeError):
            menu.add_item(123)  # type: ignore[arg-type]


class TestSectionComponent(unittest.TestCase):
    URL = "https://cdn.example/a.png"

    def test_accessory_is_sent(self) -> None:
        section = SectionComponent("hi", accessory=Button(custom_id="b"))
        self.assertIs(section.type, ComponentType.section)
        payload = section.to_dict()
        self.assertEqual(payload["type"], 9)
        self.assertEqual(payload["accessory"]["custom_id"], "b")

    def test_media_shortcut_is_sent_as_thumbnail(self) -> None:
        payload = SectionComponent("hi", accessory=self.URL).to_dict()
        self.assertEqual(payload["accessory"], {"type": 11, "media": {"url": self.URL}})

    def test_no_accessory_raises(self) -> None:
        with self.assertRaises(ValueError):
            SectionComponent("Just text", accessory=None).to_dict()  # type: ignore[arg-type]

    def test_view_helpers_see_the_accessory(self) -> None:
        button = Button(custom_id="b")
        view = View(SectionComponent("hi", accessory=button))
        self.assertIn(button, list(view.walk()))
        self.assertIs(view.find_custom_id("b"), button)

    def test_replace_accessory(self) -> None:
        old, new = Button(custom_id="old"), Button(custom_id="new")
        section = SectionComponent("hi", accessory=old)
        self.assertIs(View(section).replace_custom_id("old", new), old)
        self.assertIs(section.accessory, new)
        self.assertEqual(section.to_dict()["accessory"]["custom_id"], "new")


class TestSectionFromDict(unittest.IsolatedAsyncioTestCase):
    def _parse(self, raw: dict) -> SectionComponent:
        return View.from_dict(state=None, data={"components": [raw]}).items[0]  # type: ignore[arg-type,return-value]

    async def test_button_round_trip(self) -> None:
        section = self._parse({"type": 9, "id": 1, "components": [{"type": 10, "content": "hi"}], "accessory": {
            "type": 2, "id": 2, "style": 1, "label": "Catch", "custom_id": "catch",
        }})
        self.assertIsInstance(section.accessory, Button)
        payload = section.to_dict()
        self.assertEqual(payload["type"], 9)
        self.assertEqual(payload["accessory"]["custom_id"], "catch")

    async def test_overflow_menu_accessory(self) -> None:
        section = self._parse({"type": 9, "components": [{"type": 10, "content": "hi"}], "accessory": {
            "type": 25, "groups": [{"components": [{"type": 26, "style": 1, "label": "x", "custom_id": "m"}]}],
        }})
        self.assertIsInstance(section.accessory, OverflowMenuComponent)
        self.assertEqual(section.to_dict()["type"], 9)


class TestThumbnailSize(unittest.TestCase):
    def test_size_omitted_by_default(self) -> None:
        self.assertNotIn("size", ThumbnailComponent("https://x").to_dict())

    def test_int_size_coerced_to_enum(self) -> None:
        thumb = ThumbnailComponent("https://x", size=3)
        self.assertIs(thumb.size, ThumbnailSize.medium)
        self.assertEqual(thumb.to_dict()["size"], 3)

    def test_large_responsive_zero_is_still_sent(self) -> None:
        thumb = ThumbnailComponent("https://x", size=ThumbnailSize.large_responsive)
        self.assertEqual(thumb.to_dict()["size"], 0)


class TestCollapsibleComponent(unittest.TestCase):
    def test_serializes_items_and_wraps_strings(self) -> None:
        comp = CollapsibleComponent(
            CollapsibleItem("Rules", "be nice", ActionRow(Button(custom_id="b")), description="d", expanded=True),
            CollapsibleItem("FAQ", "ask"),
        )
        payload = comp.to_dict()
        self.assertEqual(payload["type"], 24)
        first, second = payload["items"]
        self.assertEqual(first["label"], "Rules")
        self.assertEqual(first["description"], "d")
        self.assertTrue(first["expanded"])
        self.assertEqual(first["components"][0], {"type": 10, "content": "be nice"})
        self.assertEqual(first["components"][1]["type"], 1)
        self.assertEqual(second, {"label": "FAQ", "components": [{"type": 10, "content": "ask"}]})

    def test_add_item_shortcut_builds_item(self) -> None:
        comp = CollapsibleComponent()
        item = comp.add_item("Rules", "be nice", description="d", expanded=True)
        self.assertIsInstance(item, CollapsibleItem)
        self.assertEqual(comp.to_dict()["items"][0], {
            "label": "Rules", "description": "d", "expanded": True,
            "components": [{"type": 10, "content": "be nice"}],
        })

    def test_add_item_accepts_item_but_not_extra_components(self) -> None:
        comp = CollapsibleComponent()
        item = CollapsibleItem("x", "y")
        self.assertIs(comp.add_item(item), item)
        with self.assertRaises(TypeError):
            comp.add_item(CollapsibleItem("x", "y"), "z")

    def test_rejects_unsupported_component(self) -> None:
        comp = CollapsibleComponent(CollapsibleItem("x", ContainerComponent()))  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            comp.to_dict()

    def test_empty_raises(self) -> None:
        with self.assertRaises(ValueError):
            CollapsibleComponent().to_dict()

    def test_item_component_count_limits(self) -> None:
        with self.assertRaises(ValueError):
            CollapsibleComponent(CollapsibleItem("x")).to_dict()
        with self.assertRaises(ValueError):
            CollapsibleComponent(CollapsibleItem("x", *["y"] * 41)).to_dict()
        CollapsibleComponent(CollapsibleItem("x", *["y"] * 40)).to_dict()

    def test_allowed_at_root_and_in_container(self) -> None:
        comp = CollapsibleComponent(CollapsibleItem("x", "y"))
        View(comp).to_dict()
        ContainerComponent(comp).to_dict()

    def test_view_helpers_see_inside_collapsibles(self) -> None:
        button = Button(custom_id="inner")
        view = View(CollapsibleComponent(CollapsibleItem("x", ActionRow(button))))
        self.assertIs(view.find_custom_id("inner"), button)
        view.disable_all()
        self.assertTrue(button.disabled)
        self.assertIs(view.remove_custom_id("inner"), button)
        # The emptied row, item and collapsible are all cleaned up
        self.assertEqual(view.items, [])

    def test_remove_keeps_items_that_still_have_components(self) -> None:
        view = View(CollapsibleComponent(
            CollapsibleItem("a", "text", ActionRow(Button(custom_id="b"))),
            CollapsibleItem("c", ActionRow(Button(custom_id="d"))),
        ))
        view.remove_custom_id("b")
        view.remove_custom_id("d")
        collapsible = view.items[0]
        self.assertEqual([i.label for i in collapsible.items], ["a"])
        self.assertEqual(collapsible.items[0].components, ["text"])
        view.to_dict()


class TestColourPickerComponent(unittest.TestCase):
    def test_minimal_payload(self) -> None:
        self.assertEqual(
            ColourPickerComponent(custom_id="c").to_dict(),
            {"type": 28, "custom_id": "c", "required": True},
        )

    def test_default_accepts_colour_and_zero(self) -> None:
        from discord_http import Colour
        self.assertEqual(ColourPickerComponent(custom_id="c", default=Colour(0xFF0000)).to_dict()["default"], 0xFF0000)
        self.assertEqual(ColourPickerComponent(custom_id="c", default=0).to_dict()["default"], 0)

    def test_default_out_of_range_raises(self) -> None:
        with self.assertRaises(ValueError):
            ColourPickerComponent(custom_id="c", default=0x1000000).to_dict()

    def test_wrapped_in_label_by_modal(self) -> None:
        modal = Modal(title="t")
        modal.add_item(ColourPickerComponent(custom_id="c"), label="Pick a color")
        payload = modal.to_dict()["components"][0]
        self.assertEqual(payload["type"], 18)
        self.assertEqual(payload["component"]["type"], 28)

    def test_color_alias(self) -> None:
        picker = ColorPickerComponent(custom_id="c", default=1)
        self.assertIsInstance(picker, ColourPickerComponent)
        self.assertEqual(picker.to_dict(), {"type": 28, "custom_id": "c", "required": True, "default": 1})
        self.assertEqual(repr(picker), "<ColorPickerComponent custom_id='c'>")


class TestViewToDict(unittest.IsolatedAsyncioTestCase):
    # View subclasses InteractionStorage, which requires a running event loop.

    async def test_rejects_component_not_allowed_at_root(self) -> None:
        view = View(TextInputComponent(custom_id="x"))
        with self.assertRaises(ValueError):
            view.to_dict()

    async def test_action_row_at_root_is_valid(self) -> None:
        view = View(ActionRow(Button(custom_id="x")))
        payload = view.to_dict()
        self.assertEqual(len(payload), 1)

    async def test_inaccessible_component_types_skip_validation(self) -> None:
        view = View(CheckpointComponent())
        payload = view.to_dict()
        self.assertEqual(len(payload), 1)

    async def test_more_than_40_items_raises(self) -> None:
        view = View(*[ActionRow(Button(custom_id=str(i))) for i in range(41)])
        with self.assertRaises(ValueError):
            view.to_dict()


class TestViewFromDictUnfurledMedia(unittest.IsolatedAsyncioTestCase):
    def _media(self, **overrides) -> dict:
        data = {"url": "https://cdn.example/a.png", "proxy_url": "https://proxy.example/a.png"}
        data.update(overrides)
        return data

    async def test_file_keeps_attachment_id_and_spoiler(self) -> None:
        view = View.from_dict(state=None, data={"components": [  # type: ignore[arg-type]
            {"type": 13, "id": 1, "file": self._media(attachment_id="55"), "spoiler": True, "name": "a.png", "size": 3},
        ]})
        file = view.items[0]
        self.assertIsInstance(file, FileComponent)
        self.assertTrue(file.spoiler)
        self.assertEqual(file.file.attachment_id, 55)

    async def test_missing_proxy_url_and_attachment_id(self) -> None:
        view = View.from_dict(state=None, data={"components": [  # type: ignore[arg-type]
            {"type": 13, "file": {"url": "https://example.com/a.png"}},
        ]})
        self.assertIsNone(view.items[0].file.proxy_url)
        self.assertIsNone(view.items[0].file.attachment_id)

    async def test_section_thumbnail_keeps_description_and_spoiler(self) -> None:
        view = View.from_dict(state=None, data={"components": [  # type: ignore[arg-type]
            {"type": 9, "components": [{"type": 10, "content": "hi"}], "accessory": {
                "type": 11, "media": self._media(), "description": "alt", "spoiler": True,
            }},
        ]})
        accessory = view.items[0].accessory
        self.assertIsInstance(accessory, ThumbnailComponent)
        self.assertEqual(accessory.to_dict(), {
            "type": 11, "media": {"url": "https://cdn.example/a.png"},
            "description": "alt", "spoiler": True,
        })

    async def test_section_thumbnail_keeps_size(self) -> None:
        view = View.from_dict(state=None, data={"components": [  # type: ignore[arg-type]
            {"type": 9, "components": [{"type": 10, "content": "hi"}], "accessory": {
                "type": 11, "media": self._media(), "size": 4,
            }},
        ]})
        self.assertEqual(view.items[0].accessory.size, ThumbnailSize.small)
        self.assertEqual(view.items[0].accessory.to_dict()["size"], 4)

    async def test_collapsible_round_trip(self) -> None:
        raw = {"type": 24, "id": 3, "items": [
            {"label": "Rules", "description": "read me", "expanded": True, "components": [
                {"type": 10, "content": "be nice"},
                {"type": 1, "components": [{"type": 2, "style": 1, "label": "ok", "custom_id": "ok"}]},
            ]},
            {"label": "FAQ", "components": [{"type": 14, "divider": True, "spacing": 1}]},
        ]}
        view = View.from_dict(state=None, data={"components": [raw]})  # type: ignore[arg-type]
        collapsible = view.items[0]
        self.assertIsInstance(collapsible, CollapsibleComponent)
        self.assertEqual([i.label for i in collapsible.items], ["Rules", "FAQ"])
        self.assertTrue(collapsible.items[0].expanded)
        self.assertEqual(collapsible.items[0].description, "read me")
        self.assertIsNotNone(view.find_custom_id("ok"))


    async def test_gallery_items_keep_their_attachment(self) -> None:
        view = View.from_dict(state=None, data={"components": [  # type: ignore[arg-type]
            {"type": 12, "items": [{"media": self._media(), "description": "alt"}]},
        ]})
        item = view.items[0].items[0]
        self.assertIsInstance(item.url, AttachmentComponent)
        self.assertEqual(item.url.proxy_url, "https://proxy.example/a.png")
        self.assertEqual(item.to_dict()["media"], {"url": "https://cdn.example/a.png"})


class TestMediaGalleryFiles(unittest.TestCase):
    def test_file_item_points_at_the_attachment(self) -> None:
        file = File(io.BytesIO(b"x"), filename="a.png")
        self.assertEqual(MediaGalleryItem(file).to_dict()["media"], {"url": "attachment://a.png"})
        self.assertEqual(
            MediaGalleryComponent(file).to_dict()["items"][0]["media"],
            {"url": "attachment://a.png"},
        )


class TestLabelComponentToDict(unittest.TestCase):
    def test_no_label_anywhere_raises_type_error(self) -> None:
        label = LabelComponent(label=None, component=TextInputComponent())
        with self.assertRaises(TypeError):
            label.to_dict()

    def test_wrapper_label_takes_priority_over_component_label(self) -> None:
        text_input = TextInputComponent(label="inner")
        label = LabelComponent(label="outer", component=text_input)
        self.assertEqual(label.label, "outer")

    def test_label_over_45_chars_raises(self) -> None:
        label = LabelComponent(label="x" * 46, component=TextInputComponent())
        with self.assertRaises(ValueError):
            label.to_dict()

    def test_description_over_100_chars_raises(self) -> None:
        label = LabelComponent(
            label="hi", description="x" * 101, component=TextInputComponent()
        )
        with self.assertRaises(ValueError):
            label.to_dict()

    def test_unsupported_component_type_raises(self) -> None:
        # LabelComponent's whitelist check only runs in to_dict(), not __init__,
        # so a duck-typed stand-in avoids the AttributeError a real Button would
        # hit in __init__ (Button has no .description attribute).
        class _FakeComponent:
            type = None
            label = "hi"
            description = None

        fake = _FakeComponent()
        fake.type = Button(custom_id="x").type
        label = LabelComponent(label="hi", component=fake)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            label.to_dict()


class TestModalAddItem(unittest.IsolatedAsyncioTestCase):
    # Modal subclasses InteractionStorage, which requires a running event loop.

    async def test_text_display_added_directly_without_wrapping(self) -> None:
        modal = Modal(title="t")
        item = modal.add_item(TextDisplayComponent(content="hi"))
        self.assertIsInstance(item, TextDisplayComponent)
        self.assertIs(modal.items[0], item)

    async def test_other_components_are_wrapped_in_label_component(self) -> None:
        modal = Modal(title="t")
        item = modal.add_item(TextInputComponent(), label="hi")
        self.assertIsInstance(item, LabelComponent)

    async def test_more_than_5_items_raises(self) -> None:
        modal = Modal(title="t")
        for i in range(5):
            modal.add_item(TextInputComponent(), label=str(i))
        with self.assertRaises(ValueError):
            modal.add_item(TextInputComponent(), label="6")

    async def test_to_dict_round_trip(self) -> None:
        modal = Modal(title="t", custom_id="m")
        modal.add_item(TextInputComponent(custom_id="a"), label="hi")
        payload = modal.to_dict()
        self.assertEqual(payload["title"], "t")
        self.assertEqual(payload["custom_id"], "m")
        self.assertEqual(len(payload["components"]), 1)



class TestButtonCustomIdGeneration(unittest.TestCase):
    def test_link_and_premium_do_not_generate_ids(self) -> None:
        with mock.patch("discord_http.view._garbage_id", side_effect=AssertionError("generated")):
            self.assertIsNone(Button(style=ButtonStyles.link, url="https://example.com").custom_id)
            self.assertIsNone(Button(style=ButtonStyles.premium, sku_id=1).custom_id)

    def test_regular_button_still_gets_random_id(self) -> None:
        custom_id = Button(label="x").custom_id
        self.assertIsInstance(custom_id, str)
        self.assertEqual(len(custom_id), 32)

    def test_explicit_custom_id_is_kept(self) -> None:
        self.assertEqual(Button(label="x", custom_id="mine").custom_id, "mine")


class _FakeCtx:
    def __init__(self, bot, id_: int = 1):
        self.bot = bot
        self.id = id_
        self.message = None

    async def original_response(self):
        raise RuntimeError("no message")


class _FakeBot:
    def __init__(self):
        self._view_storage: dict = {}


class TestViewWaitStorage(unittest.IsolatedAsyncioTestCase):
    async def test_no_timeout_watcher_when_timeout_is_none(self) -> None:
        bot = _FakeBot()
        view = View()
        waiter = asyncio.create_task(view.wait(_FakeCtx(bot), timeout=None))
        await asyncio.sleep(0)
        self.assertIsNone(view._timeout_expiry)
        self.assertIs(bot._view_storage[1], view)
        view._update_event(True)
        await waiter
        self.assertNotIn(1, bot._view_storage)

    async def test_does_not_pop_another_views_entry(self) -> None:
        bot = _FakeBot()
        first, second = View(), View()
        waiter = asyncio.create_task(first.wait(_FakeCtx(bot), timeout=None))
        await asyncio.sleep(0)

        # A second view re-used the same key before the first one finished
        bot._view_storage[1] = second
        first._update_event(True)
        await waiter
        self.assertIs(bot._view_storage[1], second)

    async def test_early_return_leaves_nothing_behind(self) -> None:
        bot = _FakeBot()
        view = View()
        tasks_before = asyncio.all_tasks()
        with mock.patch("discord_http.view.asyncio.sleep", new=mock.AsyncMock()):
            result = await view.wait(_FakeCtx(bot), original_response=True, timeout=60)
        self.assertIsNone(result)
        self.assertEqual(asyncio.all_tasks(), tasks_before)
        self.assertEqual(bot._view_storage, {})


class TestViewWaitTimeout(unittest.IsolatedAsyncioTestCase):
    async def test_waiting_starts_no_extra_task(self) -> None:
        view = View()
        tasks_before = len(asyncio.all_tasks())
        waiter = asyncio.create_task(view.wait(_FakeCtx(_FakeBot()), timeout=60))
        await asyncio.sleep(0)
        self.assertEqual(len(asyncio.all_tasks()), tasks_before + 1)  # Only the waiter itself
        view._update_event(True)
        await waiter

    async def test_timeout_calls_on_timeout_and_returns_none(self) -> None:
        calls = []

        class _View(View):
            async def on_timeout(self) -> None:
                calls.append("timeout")
                await super().on_timeout()

        view = _View()
        bot = _FakeBot()
        self.assertIsNone(await asyncio.wait_for(view.wait(_FakeCtx(bot), timeout=0.01), timeout=1))
        self.assertEqual(calls, ["timeout"])
        self.assertTrue(view.is_timeout())
        self.assertEqual(bot._view_storage, {})

    async def test_interaction_before_timeout_skips_on_timeout(self) -> None:
        view = View()
        ctx = _FakeCtx(_FakeBot())
        waiter = asyncio.create_task(view.wait(ctx, timeout=0.05))
        await asyncio.sleep(0)
        view._store_interaction = ctx
        view._update_event(True)
        self.assertIs(await waiter, ctx)
        await asyncio.sleep(0.1)
        self.assertFalse(view.is_timeout())

    async def test_on_timeout_exception_is_logged_and_wait_returns(self) -> None:
        class _View(View):
            async def on_timeout(self) -> None:
                raise RuntimeError("boom")

        view = _View()
        with self.assertLogs("discord_http.view", level="ERROR"):
            await asyncio.wait_for(view.wait(_FakeCtx(_FakeBot()), timeout=0.01), timeout=1)

    async def test_newer_wait_takes_over_the_timeout(self) -> None:
        # Same as the old watcher being cancelled, the first wait's deadline no longer counts
        view = View()
        bot = _FakeBot()
        first = asyncio.create_task(view.wait(_FakeCtx(bot, id_=1), timeout=0.02))
        await asyncio.sleep(0)
        second = asyncio.create_task(view.wait(_FakeCtx(bot, id_=2), timeout=None))
        await asyncio.sleep(0.06)
        self.assertFalse(view.is_timeout())
        self.assertFalse(first.done())

        view._update_event(True)
        await asyncio.wait_for(asyncio.gather(first, second), timeout=1)
        self.assertFalse(view.is_timeout())

    async def test_cancelling_the_waiter_skips_on_timeout(self) -> None:
        view = View()
        waiter = asyncio.create_task(view.wait(_FakeCtx(_FakeBot()), timeout=0.02))
        await asyncio.sleep(0)
        waiter.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await waiter
        await asyncio.sleep(0.05)
        self.assertFalse(view.is_timeout())


class _User:
    def __init__(self, id_: int):
        self.id = id_

    def __int__(self) -> int:
        return self.id


class TestViewWaitUsers(unittest.IsolatedAsyncioTestCase):
    async def _allowed(self, users) -> set[int]:
        view = View()
        await view.wait(_FakeCtx(_FakeBot()), users=users, timeout=0.01)
        return view._user_ids

    async def test_objects_ids_and_any_iterable_are_enforced(self) -> None:
        for users in ([_User(5)], [5], ["5"], (_User(5),), {5}, iter([5])):
            with self.subTest(users=users):
                self.assertEqual(await self._allowed(users), {5})

    async def test_unusable_entries_raise_instead_of_opening_the_view(self) -> None:
        for users in (["bob"], [None], [object()], [True]):
            with self.subTest(users=users), self.assertRaises(TypeError):
                await self._allowed(users)

    async def test_no_users_means_no_restriction(self) -> None:
        self.assertEqual(await self._allowed(None), set())


class _Click(_FakeCtx):
    """ A click on a message, or anything else that carries one. """

    def __init__(self, bot, id_: int, custom_id: str, *, message: int, interaction: int | None = None, user: int = 1):
        super().__init__(bot, id_)
        self.custom_id = custom_id
        self.type = InteractionType.message_component
        self.user = _User(user)
        self.response = mock.Mock()
        self.message = mock.Mock(id=message, interaction=mock.Mock(id=interaction) if interaction else None)


def _button_view(custom_id: str = "go") -> View:
    return View(Button(label="x", custom_id=custom_id))


class TestViewWaitReuse(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.bot = _FakeBot()

    async def _start(self, view, ctx, **kwargs) -> asyncio.Task:
        waiter = asyncio.create_task(view.wait(ctx, **kwargs))
        await asyncio.sleep(0)
        return waiter

    async def test_reused_for_another_command_moves_to_its_key(self) -> None:
        view = _button_view()
        for id_ in (1, 2):
            waiter = await self._start(view, _FakeCtx(self.bot, id_))
            self.assertEqual(list(self.bot._view_storage), [id_])
            click = _Click(self.bot, 100 + id_, "go", message=50 + id_, interaction=id_)
            await self.bot._view_storage[id_].callback(click)
            self.assertIs(await waiter, click)

    async def test_reused_from_a_shared_panel_moves_to_the_new_click(self) -> None:
        view = _button_view()
        for id_ in (1, 2):
            waiter = await self._start(view, _Click(self.bot, id_, "panel", message=50))
            self.assertEqual(list(self.bot._view_storage), [id_])
            view._update_event(True)
            await waiter

    async def test_timeout_does_not_poison_the_next_wait(self) -> None:
        view = _button_view()
        self.assertIsNone(await view.wait(_FakeCtx(self.bot), timeout=0.01))
        self.assertTrue(view.is_timeout())

        waiter = await self._start(view, _FakeCtx(self.bot))
        self.assertFalse(view.is_timeout())
        click = _Click(self.bot, 2, "go", message=50, interaction=1)
        await view.callback(click)
        self.assertIs(await waiter, click)

    async def test_overridden_on_timeout_still_returns_none(self) -> None:
        class _View(View):
            async def on_timeout(self) -> None:
                pass

        view = _View(Button(label="x", custom_id="go"))
        waiter = await self._start(view, _FakeCtx(self.bot))
        await view.callback(_Click(self.bot, 2, "go", message=50, interaction=1))
        self.assertIsNotNone(await waiter)

        self.assertIsNone(await view.wait(_FakeCtx(self.bot), timeout=0.01))
        self.assertTrue(view.is_timeout())

    async def test_explicit_custom_id_is_kept(self) -> None:
        view = _button_view()
        for id_, kwargs in ((1, {"custom_id": "mine"}), (2, {})):
            waiter = await self._start(view, _FakeCtx(self.bot, id_), **kwargs)
            self.assertEqual(list(self.bot._view_storage), ["mine"])
            view._update_event(True)
            await waiter

    async def test_original_response_only_on_the_first_wait_of_a_loop(self) -> None:
        view = _button_view()
        ctx = _FakeCtx(self.bot)
        ctx.original_response = mock.AsyncMock(return_value=mock.Mock(id=50))

        with mock.patch("discord_http.view.asyncio.sleep", new=mock.AsyncMock()):
            waiter = asyncio.create_task(view.wait(ctx, original_response=True))
        while not self.bot._view_storage:
            await asyncio.sleep(0)

        for id_ in (2, 3, 4):
            self.assertEqual(list(self.bot._view_storage), [50])
            click = _Click(self.bot, id_, "go", message=50)
            await self.bot._view_storage[50].callback(click)
            self.assertIs(await waiter, click)
            waiter = await self._start(view, click if id_ % 2 else ctx)

        self.assertEqual(list(self.bot._view_storage), [50])
        view._update_event(True)
        await waiter

    async def test_same_view_in_a_loop(self) -> None:
        # Like a casino game, the same view over and over with a modal in between
        view = _button_view()
        modal = Modal(title="Guess", custom_id="answer")
        first = latest = _FakeCtx(self.bot, 1)

        for round_ in range(6):
            waiter = await self._start(view, latest if round_ % 2 else first, users=[_User(1)], call_after=mock.AsyncMock())
            self.assertEqual(list(self.bot._view_storage), [1])
            click = _Click(self.bot, 10 + round_, "go", message=50, interaction=1)
            await self.bot._view_storage[1].callback(click)
            self.assertIs(await waiter, click)

            waiter = await self._start(modal, click, custom_id=modal.custom_id, users=[_User(1)])
            self.assertEqual(list(self.bot._view_storage), ["answer"])
            latest = _Click(self.bot, 20 + round_, "answer", message=50, interaction=1)
            latest.type = InteractionType.modal_submit
            await self.bot._view_storage["answer"].callback(latest)
            self.assertIs(await waiter, latest)

        self.assertIsNone(await view.wait(latest, timeout=0.01))
        self.assertEqual(self.bot._view_storage, {})


class TestViewsSharingAKey(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.bot = _FakeBot()

    async def _wait_all(self, *views, **kwargs) -> list[asyncio.Task]:
        ctx = _FakeCtx(self.bot)
        waiters = [asyncio.create_task(g.wait(ctx, **kwargs)) for g in views]
        await asyncio.sleep(0)
        return waiters

    async def test_each_view_gets_its_own_clicks(self) -> None:
        views = [_button_view("a"), _button_view("b"), _button_view("c")]
        waiters = await self._wait_all(*views)

        for custom_id, waiter in zip("bac", (waiters[1], waiters[0], waiters[2]), strict=True):
            click = _Click(self.bot, 2, custom_id, message=50, interaction=1)
            self.assertTrue(self.bot._view_storage[1].accepts(click))
            await self.bot._view_storage[1].callback(click)
            self.assertIs(await waiter, click)

        self.assertEqual(self.bot._view_storage, {})

    async def test_foreign_clicks_are_not_accepted(self) -> None:
        waiters = await self._wait_all(_button_view("a"), _button_view("b"))
        self.assertFalse(self.bot._view_storage[1].accepts(_Click(self.bot, 2, "z", message=50, interaction=1)))
        for waiter in waiters:
            waiter.cancel()
        await asyncio.gather(*waiters, return_exceptions=True)
        self.assertEqual(self.bot._view_storage, {})

    async def test_only_the_last_view_left_is_stored_directly(self) -> None:
        first, second = _button_view("a"), _button_view("b")
        waiters = await self._wait_all(first, second)
        first._update_event(True)
        await waiters[0]
        self.assertIs(self.bot._view_storage[1], second)
        second._update_event(True)
        await waiters[1]

    async def test_shared_modal_custom_id_goes_to_the_right_user_and_newest_wait(self) -> None:
        modals = [Modal(title="x", custom_id="form") for _ in range(3)]
        waiters = []
        for modal, user in zip(modals, (1, 2, 1), strict=True):
            waiters += await self._wait_all(modal, custom_id="form", users=[user])

        for user, waiter in ((2, waiters[1]), (1, waiters[2]), (1, waiters[0])):
            submit = _Click(self.bot, 5, "form", message=50, user=user)
            submit.type = InteractionType.modal_submit
            await self.bot._view_storage["form"].callback(submit)
            self.assertIs(await asyncio.wait_for(waiter, 1), submit)

    async def test_click_while_on_timeout_runs_is_deferred(self) -> None:
        release = asyncio.Event()

        class _Slow(View):
            async def on_timeout(self) -> None:
                await release.wait()

        slow = _Slow(Button(label="x", custom_id="a"))
        waiters = await self._wait_all(slow, timeout=0.01) + await self._wait_all(_button_view("b"))
        await asyncio.sleep(0.05)

        click = _Click(self.bot, 2, "a", message=50, interaction=1)
        self.assertIs(await self.bot._view_storage[1].callback(click), click.response.defer.return_value)

        release.set()
        self.assertIsNone(await waiters[0])
        waiters[1].cancel()


class TestModalRequired(unittest.TestCase):
    def test_required_is_always_sent(self) -> None:
        for required in (True, False):
            for item in (
                RadioComponent("a", "b", custom_id="x", required=required),
                CheckboxGroupComponent("a", "b", required=required),
                TextInputComponent(required=required),
                Select(options=["a"], required=required),
                UserSelect(required=required),
                RoleSelect(required=required),
                MentionableSelect(required=required),
                ChannelSelect(required=required),
                FileUploadComponent(required=required),
                ColourPickerComponent(required=required),
            ):
                with self.subTest(item=type(item).__name__, required=required):
                    self.assertIs(item.to_dict()["required"], required)

    def test_checkbox_group_min_values(self) -> None:
        self.assertEqual(CheckboxGroupComponent("a").to_dict()["min_values"], 1)
        self.assertEqual(CheckboxGroupComponent("a", required=False).to_dict()["min_values"], 0)
        self.assertEqual(CheckboxGroupComponent("a", "b", required=False, min_values=2).to_dict()["min_values"], 2)
        with self.assertRaises(ValueError):
            CheckboxGroupComponent("a", "b", min_values=2, max_values=1).to_dict()

    def test_label_overwrites_the_one_on_the_component(self) -> None:
        item = Modal(title="x").add_item(
            TextInputComponent(label="orig", description="orig"), label="new", description="newer"
        )
        self.assertEqual((item.label, item.description), ("new", "newer"))

    def test_modal_limits(self) -> None:
        Modal(title="x" * 45, custom_id="x" * 100).to_dict()
        with self.assertRaises(ValueError):
            Modal(title="x" * 46).to_dict()
        with self.assertRaises(ValueError):
            Modal(title="x", custom_id="x" * 101).to_dict()


class TestViewV2(unittest.TestCase):
    def test_plain_components_are_not_v2(self) -> None:
        self.assertFalse(View().is_v2())
        self.assertFalse(View(Button(label="x"), Select(options=["a"])).is_v2())
        self.assertFalse(View(ActionRow(Button(label="x"))).is_v2())

    def test_entries_only_discord_sends_are_not_v2(self) -> None:
        view = View.from_dict(state=None, data={"components": [{"type": 16}, {"type": 20}, {"type": 99}]})
        self.assertFalse(view.is_v2())

    def test_v2_components(self) -> None:
        menu = OverflowMenuComponent(MenuActionItem(label="x"))
        for item in ("hello", ContainerComponent(), SeparatorComponent(), menu, ActionRow(menu), CollapsibleComponent()):
            with self.subTest(item=item):
                self.assertTrue(View(item).is_v2())

    def test_nested_components_count_towards_the_limit(self) -> None:
        View(ContainerComponent(*["x"] * 39)).to_dict()
        for view in (
            View(ContainerComponent(*["x"] * 39), "x"),
            View(*[SectionComponent("x", accessory=Button(label="x")) for _ in range(14)]),
            View(CollapsibleComponent(CollapsibleItem("x", *["x"] * 40))),
            View(OverflowMenuComponent(*[MenuActionItem(label="x") for _ in range(39)])),
        ):
            with self.subTest(view=view), self.assertRaises(ValueError):
                view.to_dict()

    def test_collapsible_items_do_not_count(self) -> None:
        View(CollapsibleComponent(*[CollapsibleItem("x", *["x"] * 13) for _ in range(3)])).to_dict()

    def test_duplicate_custom_ids_raise(self) -> None:
        view = View(
            Button(label="x", custom_id="same"),
            SectionComponent("x", accessory=Button(label="x", custom_id="same")),
        )
        with self.assertRaisesRegex(ValueError, "same"):
            view.to_dict()


class TestSelectDefaults(unittest.TestCase):
    def test_mentionable_defaults_keep_their_type(self) -> None:
        select = MentionableSelect(default_values=[PartialRole(state=None, id=1, guild_id=9), _User(2), 3])  # type: ignore[arg-type]
        self.assertEqual(
            [g["type"] for g in select.to_dict()["default_values"]],
            ["role", "user", "user"]
        )

    def test_round_trip_keeps_defaults(self) -> None:
        defaults = [{"id": "1", "type": "role"}, {"id": "2", "type": "user"}]
        raw = {"type": 1, "components": [{"type": 7, "custom_id": "x", "default_values": defaults}]}
        view = View.from_dict(state=None, data={"components": [raw]})
        self.assertEqual(view.disable_all().to_dict()[0]["components"][0]["default_values"], defaults)


class TestFromDictForwardCompatibility(unittest.TestCase):
    MEDIA = {"url": "https://example.com/a.png", "new": 1}

    def _view(self, *components: dict) -> View:
        return View.from_dict(state=None, data={"components": list(components)})  # type: ignore[arg-type]

    def test_unknown_fields_are_ignored(self) -> None:
        button = {"type": 2, "style": 1, "label": "x", "custom_id": "b"}
        text = {"type": 10, "content": "x"}
        thumbnail = {"type": 11, "media": self.MEDIA}
        row = {"type": 1, "components": [button]}

        components = [
            row,
            {"type": 1, "components": [{"type": 2, "style": 5, "label": "x", "url": "https://example.com"}]},
            {"type": 1, "components": [{"type": 2, "style": 6, "sku_id": "5"}]},
            {"type": 1, "components": [{"type": 3, "custom_id": "s", "options": [{"label": "a", "value": "a"}]}]},
            *[{"type": 1, "components": [{"type": t, "custom_id": "s"}]} for t in (5, 6, 7)],
            {"type": 1, "components": [{"type": 8, "custom_id": "s", "channel_types": [0, 2]}]},
            {"type": 1, "components": [{"type": 25, "groups": [{"components": [{"type": 26, "label": "x"}]}]}]},
            text,
            {"type": 9, "components": [text], "accessory": button},
            {"type": 9, "components": [text], "accessory": thumbnail},
            {"type": 12, "items": [{"media": self.MEDIA}]},
            {"type": 13, "file": self.MEDIA},
            {"type": 14, "spacing": 2, "divider": True},
            {"type": 16},
            {"type": 17, "accent_color": 0, "components": [text, row]},
            {"type": 20},
            {"type": 24, "items": [{"label": "x", "components": [text]}]},
        ]

        def _add_new_fields(value: object) -> object:
            if isinstance(value, list):
                return [_add_new_fields(g) for g in value]
            if isinstance(value, dict):
                return {k: _add_new_fields(v) for k, v in value.items()} | ({"new_field": 1, "id": 7} if "type" in value else {})
            return value

        for comp in components:
            with self.subTest(type=comp["type"], comp=comp):
                changed = self._view(_add_new_fields(comp))  # type: ignore[arg-type]
                self.assertNotIsInstance(changed.items[0], UnknownComponent)
                changed.to_dict()
                if comp["type"] not in (16, 20):  # These two keep everything they are given
                    with mock.patch("discord_http.view._garbage_id", return_value="random"):
                        self.assertEqual(
                            self._view(_add_new_fields(comp)).to_dict(),  # type: ignore[arg-type]
                            self._view(comp).to_dict()
                        )

    def test_unknown_types_survive_a_round_trip_anywhere(self) -> None:
        new = {"type": 99, "id": 4, "shiny": True, "items": ["not a component"], "components": ["x"]}
        text = {"type": 10, "content": "x"}

        for path, comp in {
            "root": new,
            "row": {"type": 1, "components": [new]},
            "container": {"type": 17, "components": [new]},
            "section": {"type": 9, "components": [new], "accessory": new},
            "collapsible": {"type": 24, "items": [{"label": "x", "components": [new]}]},
        }.items():
            with self.subTest(path=path):
                view = self._view(comp, text)
                self.assertEqual(view.disable_all().to_dict(), [comp, text])


if __name__ == "__main__":
    unittest.main()


class TestOverflowMenu(unittest.TestCase):
    def _menu(self) -> OverflowMenuComponent:
        from discord_http import MenuActionItem, MenuActionItemStyles, OverflowMenuComponent, OverflowMenuGroup
        return OverflowMenuComponent(
            OverflowMenuGroup(
                MenuActionItem(label="Edit", custom_id="edit", description="Change it"),
                MenuActionItem(label="Delete", style=MenuActionItemStyles.danger, custom_id="delete"),
                label="Manage",
            ),
            OverflowMenuGroup(
                MenuActionItem(label="Docs", style="link", url="https://example.com"),
            ),
        )

    def test_to_dict_matches_api_shape(self) -> None:
        self.assertEqual(self._menu().to_dict(), {
            "type": 25,
            "groups": [
                {
                    "label": "Manage",
                    "components": [
                        {"type": 26, "style": 1, "label": "Edit", "disabled": False,
                         "description": "Change it", "custom_id": "edit"},
                        {"type": 26, "style": 2, "label": "Delete", "disabled": False, "custom_id": "delete"},
                    ],
                },
                {
                    "components": [
                        {"type": 26, "style": 3, "label": "Docs", "disabled": False, "url": "https://example.com"},
                    ],
                },
            ],
        })

    def test_item_style_coercion_and_custom_ids(self) -> None:
        from discord_http import MenuActionItem, MenuActionItemStyles
        self.assertEqual(MenuActionItem(label="a", style=2).style, MenuActionItemStyles.danger)
        self.assertEqual(MenuActionItem(label="a", style="nope").style, MenuActionItemStyles.default)
        self.assertIsNotNone(MenuActionItem(label="a").custom_id)
        self.assertIsNone(MenuActionItem(label="a", style="link", custom_id="x", url="https://x").custom_id)

    def test_invalid_menus_raise(self) -> None:
        from discord_http import MenuActionItem, OverflowMenuComponent, OverflowMenuGroup
        with self.assertRaises(ValueError):
            OverflowMenuComponent().to_dict()
        with self.assertRaises(ValueError):
            OverflowMenuComponent(OverflowMenuGroup()).to_dict()
        with self.assertRaises(ValueError):
            MenuActionItem(label="a", style="link").to_dict()
        with self.assertRaises(ValueError):
            MenuActionItem(label="a", custom_id="x", url="https://x").to_dict()
        with self.assertRaises(TypeError):
            OverflowMenuGroup(Button(label="nope")).to_dict()  # type: ignore[arg-type]

    def test_add_group(self) -> None:
        from discord_http import MenuActionItem, OverflowMenuComponent
        menu = OverflowMenuComponent()
        group = menu.add_group(MenuActionItem(label="a", custom_id="a"), label="g")
        self.assertIs(menu.groups[0], group)
        self.assertEqual(menu.to_dict()["groups"][0]["label"], "g")

    def test_allowed_in_action_row_and_section(self) -> None:
        from discord_http.view import SectionComponent
        menu = self._menu()
        self.assertEqual(ActionRow(Button(label="b"), menu).to_dict()["components"][1]["type"], 25)
        self.assertEqual(SectionComponent("text", accessory=menu).to_dict()["accessory"]["type"], 25)

    def test_round_trips_through_view_from_dict(self) -> None:
        from discord_http.view import OverflowMenuComponent, SectionComponent
        menu = self._menu()
        data = {"components": [
            {"type": 1, "id": 1, "components": [{**menu.to_dict(), "id": 2}]},
            {"type": 9, "id": 3, "components": [{"type": 10, "id": 4, "content": "hi"}],
             "accessory": menu.to_dict()},
        ]}
        view = View.from_dict(state=None, data=data)  # type: ignore[arg-type]
        row, section = view.items
        self.assertIsInstance(row.components[0], OverflowMenuComponent)  # type: ignore[attr-defined]
        self.assertIsInstance(section, SectionComponent)
        self.assertEqual(row.components[0].to_dict(), menu.to_dict())  # type: ignore[attr-defined]
        self.assertEqual(section.accessory.to_dict(), menu.to_dict())  # type: ignore[attr-defined]

    def test_view_accepts_menu_item_custom_ids(self) -> None:
        from types import SimpleNamespace
        from discord_http.enums import InteractionType
        from discord_http.view import SectionComponent
        view = View(
            ActionRow(self._menu()),
            ContainerComponent(SectionComponent("text", accessory=self._menu())),
        )
        for custom_id, expected in (("edit", True), ("delete", True), ("other", False)):
            ctx = SimpleNamespace(type=InteractionType.message_component, custom_id=custom_id)
            self.assertEqual(view.accepts(ctx), expected)  # type: ignore[arg-type]

    def test_loose_items_become_a_single_group(self) -> None:
        from discord_http import MenuActionItem
        a, b = MenuActionItem(label="a", custom_id="a"), MenuActionItem(label="b", custom_id="b")
        menu = OverflowMenuComponent(a, b)
        self.assertEqual(len(menu.groups), 1)
        self.assertEqual(menu.groups[0].components, [a, b])
        self.assertNotIn("label", menu.to_dict()["groups"][0])

    def test_add_item_appends_to_last_group(self) -> None:
        from discord_http import MenuActionItem
        menu = OverflowMenuComponent()
        first = menu.add_item(MenuActionItem(label="a", custom_id="a"))
        group = menu.add_group(label="Second")
        menu.add_item(MenuActionItem(label="b", custom_id="b"))
        self.assertEqual(menu.groups[0].components, [first])
        self.assertEqual([i.custom_id for i in group.components], ["b"])

    def test_add_item_rejects_non_menu_items(self) -> None:
        with self.assertRaises(TypeError):
            OverflowMenuComponent(Button(label="nope"))  # type: ignore[arg-type]


class TestViewFindRemoveCustomId(unittest.TestCase):
    def _view(self) -> View:
        from discord_http import MenuActionItem
        from discord_http.view import SectionComponent
        return View(
            ActionRow(Button(label="a", custom_id="row_a"), Button(label="b", custom_id="row_b")),
            ContainerComponent(
                ActionRow(Select(custom_id="select")),
                SectionComponent("text", accessory=Button(label="c", custom_id="accessory")),
                SectionComponent("text", accessory=OverflowMenuComponent(
                    MenuActionItem(label="x", custom_id="acc_menu_x"),
                    MenuActionItem(label="y", custom_id="acc_menu_y"),
                )),
            ),
            ActionRow(OverflowMenuComponent(MenuActionItem(label="z", custom_id="only_item"))),
        )

    def test_find_reaches_every_level(self) -> None:
        view = self._view()
        for custom_id in ("row_b", "select", "accessory", "acc_menu_y", "only_item"):
            found = view.find_custom_id(custom_id)
            self.assertIsNotNone(found, custom_id)
            self.assertEqual(found.custom_id, custom_id)  # type: ignore[union-attr]
        self.assertIsNone(view.find_custom_id("missing"))

    def test_found_item_edits_in_place(self) -> None:
        view = self._view()
        view.find_custom_id("row_a").disabled = True  # type: ignore[union-attr]
        self.assertTrue(view.to_dict()[0]["components"][0]["disabled"])

    def test_remove_from_row_keeps_row_with_items_left(self) -> None:
        view = self._view()
        removed = view.remove_custom_id("row_a")
        self.assertEqual(removed.custom_id, "row_a")  # type: ignore[union-attr]
        self.assertIsNone(view.find_custom_id("row_a"))
        self.assertEqual(len(view.items), 3)

    def test_remove_last_item_prunes_empty_parents(self) -> None:
        view = self._view()
        view.remove_custom_id("only_item")  # item -> group -> menu -> row all empty now
        self.assertEqual(len(view.items), 2)
        view.remove_custom_id("select")  # row inside the container goes, container stays
        self.assertEqual(len(view.items[1].items), 2)  # type: ignore[attr-defined]
        view.to_dict()

    def test_remove_inside_accessory_menu(self) -> None:
        view = self._view()
        view.remove_custom_id("acc_menu_x")
        self.assertIsNone(view.find_custom_id("acc_menu_x"))
        self.assertIsNotNone(view.find_custom_id("acc_menu_y"))

    def test_remove_accessory_raises(self) -> None:
        with self.assertRaises(ValueError):
            self._view().remove_custom_id("accessory")

    def test_remove_missing_returns_none(self) -> None:
        self.assertIsNone(self._view().remove_custom_id("missing"))

    def test_replace_keeps_position(self) -> None:
        view = self._view()
        new = Button(label="new", custom_id="row_new")
        old = view.replace_custom_id("row_a", new)
        self.assertEqual(old.custom_id, "row_a")  # type: ignore[union-attr]
        self.assertIs(view.items[0].components[0], new)  # type: ignore[attr-defined]

    def test_replace_works_on_accessory(self) -> None:
        view = self._view()
        new = Button(label="new", custom_id="acc_new")
        view.replace_custom_id("accessory", new)
        self.assertIs(view.items[1].items[1].accessory, new)  # type: ignore[attr-defined]
        self.assertIsNone(view.replace_custom_id("missing", new))

    def test_replace_accessory_rejects_invalid_type(self) -> None:
        view = self._view()
        with self.assertRaises(TypeError):
            view.replace_custom_id("accessory", TextDisplayComponent("not an accessory"))
        # The original accessory is left in place
        self.assertIsNotNone(view.find_custom_id("accessory"))

    def test_walk_yields_components_only(self) -> None:
        from discord_http import MenuActionItem
        from discord_http.view import OverflowMenuGroup
        nodes = list(self._view().walk())
        self.assertFalse(any(isinstance(g, OverflowMenuGroup) for g in nodes))
        self.assertEqual(sum(isinstance(g, MenuActionItem) for g in nodes), 3)
        self.assertEqual(sum(isinstance(g, Select) for g in nodes), 1)

    def test_disable_all_and_back(self) -> None:
        view = self._view()
        self.assertIs(view.disable_all(), view)
        toggles = [g for g in view.walk() if hasattr(g, "disabled")]
        self.assertEqual(len(toggles), 7)
        self.assertTrue(all(g.disabled for g in toggles))  # type: ignore[attr-defined]
        view.disable_all(False)
        self.assertFalse(any(g.disabled for g in toggles))  # type: ignore[attr-defined]
