"""Light entities.

Logix 3: one per RGB LED. The LED is "on" in any state other than off. Its effect is the state
it shows (single, double, triple or hold), and its color is the color saved for that state, so
changing the color edits that slot. Brightness is shared by all LEDs on the device.

Logix Vent, Logix RGB Plug and Logix GR: one ordinary RGB light with brightness, transitions and
pulse effects. The vent's is a status light, the plug's is its night light, named "Light", and
the Logix GR's is the LED in its button, named "Button light". The Logix Night Plug's night light
is the same light without color (statusLight type "dimmer"): brightness, transitions and effects.

Logix Fixture: the whole LED strip is one light named after the device, with brightness, color
and the device's animated effects ("Solid" is no effect). The effect speed is a number entity.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_EFFECT,
    ATTR_RGB_COLOR,
    ATTR_TRANSITION,
    EFFECT_OFF,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_platform
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import slugify
import voluptuous as vol

from .api import FixtureState, LogixError, OutletState, StatusLight, VentState, rgb_to_hex
from .const import DOMAIN, LOGGER, SERVICE_SET_LED_COLORS
from .coordinator import LogixConfigEntry, LogixCoordinator
from .entity import LogixEntity

PARALLEL_UPDATES = 1

RGB_SCHEMA = vol.All(vol.ExactSequence((cv.byte, cv.byte, cv.byte)), vol.Coerce(tuple))
ATTR_OFF_COLOR = "off_color"

# Logix Fixture firmware 1.2.0's effects, used if GET /api/effects fails during setup.
FIXTURE_EFFECTS = (
    "Solid",
    "Breathe",
    "Rainbow",
    "Rainbow Cycle",
    "Color Wipe",
    "Theater Chase",
    "Twinkle",
    "Comet",
    "Candle",
    "Christmas",
)


def _color_attr(action: str) -> str:
    return f"{action}_color"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LogixConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up LED lights."""
    coordinator = entry.runtime_data
    entities: list[LightEntity] = [
        LogixLed(coordinator, led) for led in range(1, coordinator.capabilities.get("leds", 0) + 1)
    ]
    if "statusLight" in coordinator.capabilities:
        entities.append(LogixStatusLight(coordinator))
    if isinstance(coordinator.data, FixtureState):
        try:
            effects = await coordinator.client.get_effects()
        except LogixError as err:
            LOGGER.debug("Using the built-in effect list for %s: %s", coordinator.device_uid, err)
            effects = list(FIXTURE_EFFECTS)
        entities.append(LogixFixtureLight(coordinator, effects))
    async_add_entities(entities)

    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(
        SERVICE_SET_LED_COLORS,
        {
            vol.Optional(_color_attr(action)): RGB_SCHEMA
            for action in ("single", "double", "triple", "hold", "off")
        },
        "async_set_led_colors",
    )


class LogixLed(LogixEntity, LightEntity):
    """One RGB LED."""

    _attr_color_mode = ColorMode.RGB
    _attr_supported_color_modes = {ColorMode.RGB}
    _attr_supported_features = LightEntityFeature.EFFECT
    _attr_translation_key = "led"

    def __init__(self, coordinator: LogixCoordinator, led: int) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, f"led_{led}")
        self._led = led
        self._attr_effect_list = coordinator.actions
        self._attr_translation_placeholders = {"led": str(led)}

    @property
    def _state(self) -> str:
        return self.coordinator.data.leds[self._led - 1].state

    @property
    def is_on(self) -> bool:
        """LED is showing one of its action colors."""
        return self._state != "off"

    @property
    def effect(self) -> str | None:
        """The action color being shown."""
        return self._state if self.is_on else None

    @property
    def rgb_color(self) -> tuple[int, int, int]:
        """The color for the current state (the single press color while off)."""
        state = self._state if self.is_on else self.coordinator.actions[0]
        return self.coordinator.color_for(self._led, state)

    @property
    def brightness(self) -> int:
        """Device-wide brightness."""
        return self.coordinator.data.brightness

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Show an action color, optionally changing that color and the brightness."""
        state = kwargs.get(ATTR_EFFECT) or (self._state if self.is_on else self.coordinator.actions[0])
        if state not in self.coordinator.actions:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_effect",
                translation_placeholders={"effect": str(state)},
            )

        fields: dict[str, Any] = {f"led{self._led}State": state}
        if ATTR_RGB_COLOR in kwargs:
            slot = self.coordinator.actions.index(state) + 1
            fields[f"led{self._led}Color{slot}"] = rgb_to_hex(kwargs[ATTR_RGB_COLOR])
        if ATTR_BRIGHTNESS in kwargs:
            fields["brightness"] = kwargs[ATTR_BRIGHTNESS]
        await self.coordinator.async_command(self.coordinator.client.set_controller(fields))

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Show the off color."""
        await self.coordinator.async_command(
            self.coordinator.client.set_controller({f"led{self._led}State": "off"})
        )

    async def async_set_led_colors(self, **colors: tuple[int, int, int]) -> None:
        """Set any of this LED's saved colors without changing what it shows."""
        if not colors:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_colors")
        fields: dict[str, str] = {}
        for slot, action in enumerate(self.coordinator.actions, start=1):
            if (rgb := colors.get(_color_attr(action))) is not None:
                fields[f"led{self._led}Color{slot}"] = rgb_to_hex(rgb)
        if (rgb := colors.get(ATTR_OFF_COLOR)) is not None:
            fields[f"led{self._led}OffColor"] = rgb_to_hex(rgb)
        await self.coordinator.async_command(self.coordinator.client.set_controller(fields))


class LogixStatusLight(LogixEntity, LightEntity):
    """A device's one light (capability "statusLight"): RGB, or brightness only for type "dimmer".

    The Logix Vent's status light, which the vent sets red while opening and green while closing,
    the Logix RGB Plug's night light and the Logix RGB Switch's button light, which their button
    toggles with a double press, the Logix Night Plug's dimmable night light, which its button
    toggles with a triple press, or the Logix GR's button LED, which only Home Assistant controls.
    """

    _attr_color_mode = ColorMode.RGB
    _attr_supported_color_modes = {ColorMode.RGB}
    _attr_supported_features = LightEntityFeature.EFFECT | LightEntityFeature.TRANSITION
    _attr_translation_key = "status_light"

    # The device names effects "None", "Pulse", "Fast Pulse". Home Assistant uses EFFECT_OFF for
    # no effect, and slugs (pulse, fast_pulse) so the effect names can be translated.
    _DEVICE_NO_EFFECT = "None"

    def __init__(self, coordinator: LogixCoordinator) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, "status_light")
        # A "dimmer" light has one channel: brightness only, and it reports no color.
        self._rgb = coordinator.capabilities["statusLight"].get("type") != "dimmer"
        if not self._rgb:
            self._attr_color_mode = ColorMode.BRIGHTNESS
            self._attr_supported_color_modes = {ColorMode.BRIGHTNESS}
        if coordinator.model.light_translation_key:
            self._attr_translation_key = coordinator.model.light_translation_key
        elif coordinator.capabilities.get("momentary"):
            self._attr_translation_key = "button_light"  # the Logix GR's button LED
        elif coordinator.capabilities.get("outlets"):
            self._attr_translation_key = "light"  # a plug's night light, not a status indicator
        effects = coordinator.capabilities["statusLight"].get("effects", ())
        self._to_device = {EFFECT_OFF: self._DEVICE_NO_EFFECT}
        self._to_device.update({slugify(e): e for e in effects if e != self._DEVICE_NO_EFFECT})
        self._from_device = {device: ha for ha, device in self._to_device.items()}
        self._attr_effect_list = list(self._to_device)

    @property
    def _light(self) -> StatusLight:
        data: VentState | OutletState = self.coordinator.data  # type: ignore[assignment]
        return data.light  # type: ignore[return-value]  # only set up with a statusLight capability

    @property
    def is_on(self) -> bool:
        """Light is on."""
        return self._light.on

    @property
    def brightness(self) -> int:
        """Brightness 0-255."""
        return self._light.brightness

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        """Color; None for a brightness-only light."""
        return self._light.color if self._rgb else None

    @property
    def effect(self) -> str:
        """Running effect, or EFFECT_OFF."""
        return self._from_device.get(self._light.effect, EFFECT_OFF)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on, optionally changing color, brightness and effect."""
        fields: dict[str, Any] = {"state": "on"}
        if ATTR_RGB_COLOR in kwargs and self._rgb:
            fields["hex"] = rgb_to_hex(kwargs[ATTR_RGB_COLOR])
        if ATTR_BRIGHTNESS in kwargs:
            fields["brightness"] = kwargs[ATTR_BRIGHTNESS]
        if (effect := kwargs.get(ATTR_EFFECT)) is not None:
            if effect not in self._to_device:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="invalid_effect",
                    translation_placeholders={"effect": str(effect)},
                )
            fields["effect"] = self._to_device[effect]
        if ATTR_TRANSITION in kwargs:
            fields["transition"] = kwargs[ATTR_TRANSITION]
        await self.coordinator.async_command(self.coordinator.client.set_light(fields))

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off."""
        fields: dict[str, Any] = {"state": "off"}
        if ATTR_TRANSITION in kwargs:
            fields["transition"] = kwargs[ATTR_TRANSITION]
        await self.coordinator.async_command(self.coordinator.client.set_light(fields))

    async def async_set_led_colors(self, **colors: tuple[int, int, int]) -> None:
        """The status light has no saved colors."""
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="led_colors_not_supported")


class LogixFixtureLight(LogixEntity, LightEntity):
    """A Logix Fixture's LED strip, named after the device.

    The device fades brightness changes itself (400 ms), so there is no transition support.
    Changing the color, brightness or effect also turns the light on, as Home Assistant expects.
    """

    _attr_color_mode = ColorMode.RGB
    _attr_supported_color_modes = {ColorMode.RGB}
    _attr_supported_features = LightEntityFeature.EFFECT
    _attr_translation_key = "fixture"
    _attr_name = None

    # The device's first effect, a plain color, is Home Assistant's "no effect".
    _DEVICE_NO_EFFECT = "Solid"

    def __init__(self, coordinator: LogixCoordinator, effects: list[str]) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, "light")
        self._to_device = {EFFECT_OFF: self._DEVICE_NO_EFFECT}
        self._to_device.update({slugify(e): e for e in effects if e != self._DEVICE_NO_EFFECT})
        self._from_device = {device: ha for ha, device in self._to_device.items()}
        self._attr_effect_list = list(self._to_device)

    @property
    def _state(self) -> FixtureState:
        return self.coordinator.data  # type: ignore[return-value]  # only set up on a fixture

    @property
    def is_on(self) -> bool:
        """Light is on."""
        return self._state.on

    @property
    def brightness(self) -> int:
        """Master brightness 0-255."""
        return self._state.brightness

    @property
    def rgb_color(self) -> tuple[int, int, int]:
        """The color; effects such as Breathe and Comet use it, rainbows and Christmas don't."""
        return self._state.color

    @property
    def effect(self) -> str:
        """Running effect, or EFFECT_OFF for a solid color."""
        return self._from_device.get(self._state.effect, slugify(self._state.effect))

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on, optionally changing color, brightness and effect."""
        fields: dict[str, Any] = {"on": True}
        if ATTR_RGB_COLOR in kwargs:
            fields["color"] = list(kwargs[ATTR_RGB_COLOR])
        if ATTR_BRIGHTNESS in kwargs:
            fields["bri"] = kwargs[ATTR_BRIGHTNESS]
        if (effect := kwargs.get(ATTR_EFFECT)) is not None:
            if effect not in self._to_device:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="invalid_effect",
                    translation_placeholders={"effect": str(effect)},
                )
            fields["effect"] = self._to_device[effect]
        await self.coordinator.async_command(self.coordinator.client.set_state(fields))

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off; the device fades out and keeps its color and effect."""
        await self.coordinator.async_command(self.coordinator.client.set_state({"on": False}))

    async def async_set_led_colors(self, **colors: tuple[int, int, int]) -> None:
        """The fixture has no saved colors."""
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="led_colors_not_supported")
