"""Binary sensors: the input pins of a Logix MultiIO's expanders (types binary, ibinary, door,
window and switch). Door and window pins get their device class."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LogixConfigEntry
from .entity import LogixPinEntity, async_add_pin_entities

PARALLEL_UPDATES = 0

DEVICE_CLASSES = {
    "door": BinarySensorDeviceClass.DOOR,
    "window": BinarySensorDeviceClass.WINDOW,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LogixConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up one binary sensor per input pin."""
    async_add_pin_entities(entry, "input", LogixPinBinarySensor, async_add_entities)


class LogixPinBinarySensor(LogixPinEntity, BinarySensorEntity):
    """An input pin. On means the pin reads high (contact open, internal pull-up); the device
    inverts that for pins of type ibinary."""

    _direction = "input"

    @property
    def device_class(self) -> BinarySensorDeviceClass | None:
        """Door or window, from the pin type set on the device."""
        pin = self._pin
        return DEVICE_CLASSES.get(pin.type) if pin else None

    @property
    def is_on(self) -> bool | None:
        """The pin's logical state."""
        pin = self._pin
        return pin.state if pin else None
