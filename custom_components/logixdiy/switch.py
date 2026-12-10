"""Switch entities: the Logix Outlet's outlets, named after their position (Top, Bottom), the
Logix Plug 3's three outlets and the Logix Night Plug's two (Outlet N), and the single outlet of
the Logix Energy Plug, Logix S31 Plug, Logix Plug, Logix RGB Plug, Logix RGB Switch (its relay)
and Logix 3-Way Switch (the light, as sensed on the light circuit), which takes the device's own
name. Also the output and relay pins of a Logix MultiIO's expanders, named on the device."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchDeviceClass, SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import MultiIOState, OutletState
from .coordinator import LogixConfigEntry, LogixCoordinator
from .entity import LogixEntity, LogixPinEntity, async_add_pin_entities

PARALLEL_UPDATES = 1

# Outlet keys from /api/info that have their own translated name; others are "Outlet N".
NAMED_OUTLETS = ("top", "bottom")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LogixConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up one switch per outlet (per output pin on a Logix MultiIO)."""
    coordinator = entry.runtime_data
    if isinstance(coordinator.data, MultiIOState):
        async_add_pin_entities(entry, "output", LogixPinSwitch, async_add_entities)
        return
    keys = coordinator.capabilities.get("outletKeys", [])
    async_add_entities(
        LogixOutlet(coordinator, outlet, keys[outlet - 1] if outlet <= len(keys) else None)
        for outlet in range(1, coordinator.capabilities.get("outlets", 0) + 1)
    )


class LogixOutlet(LogixEntity, SwitchEntity):
    """One outlet. The physical button for it toggles it too, with or without Home Assistant."""

    def __init__(self, coordinator: LogixCoordinator, outlet: int, key: str | None) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, f"outlet_{outlet}")
        self._attr_device_class: SwitchDeviceClass = coordinator.model.outlet_device_class
        self._outlet = outlet
        if coordinator.capabilities.get("outlets") == 1:
            self._attr_name = None  # the device's only outlet: "Entry Table Lamp", not "... Outlet 1"
        elif key in NAMED_OUTLETS:
            self._attr_translation_key = f"outlet_{key}"
        else:
            self._attr_translation_key = "outlet"
            self._attr_translation_placeholders = {"outlet": str(outlet)}

    @property
    def _state(self) -> OutletState:
        return self.coordinator.data  # type: ignore[return-value]

    @property
    def is_on(self) -> bool:
        """The outlet is switched on."""
        return self._state.outlets[self._outlet - 1]

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Switch the outlet on."""
        await self.coordinator.async_command(self.coordinator.client.set_outlet(self._outlet, "on"))

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Switch the outlet off."""
        await self.coordinator.async_command(self.coordinator.client.set_outlet(self._outlet, "off"))

    async def async_toggle(self, **kwargs: Any) -> None:
        """Toggle on the device, so it can't race a button press."""
        await self.coordinator.async_command(self.coordinator.client.set_outlet(self._outlet, "toggle"))


class LogixPinSwitch(LogixPinEntity, SwitchEntity):
    """An output or relay pin of a Logix MultiIO expander."""

    _attr_device_class = SwitchDeviceClass.SWITCH
    _direction = "output"

    @property
    def is_on(self) -> bool | None:
        """The output is switched on."""
        pin = self._pin
        return pin.state if pin else None

    async def _async_set(self, on: bool) -> None:
        pin = self._pin
        if pin is None:
            return
        await self.coordinator.async_command(self.coordinator.client.set_pin(pin.expander, pin.pin, on))

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Switch the output on."""
        await self._async_set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Switch the output off."""
        await self._async_set(False)
