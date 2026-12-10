"""Base entities for Logix devices."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import MultiIOPin, MultiIOState
from .const import DOMAIN
from .coordinator import LogixConfigEntry, LogixCoordinator


class LogixEntity(CoordinatorEntity[LogixCoordinator]):
    """An entity belonging to one Logix device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: LogixCoordinator, key: str) -> None:
        """Initialize the entity; `key` makes the unique ID unique within the device."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.device_uid}_{key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, coordinator.device_uid)})


class LogixPinEntity(LogixEntity):
    """One expander pin of a Logix MultiIO, named with the friendly name set on the device.

    The pin's type is set on the device too, so a pin can move between platforms: an entity is
    unavailable while its pin isn't of its direction (or its expander is missing or forgotten).
    """

    _direction: str  # "input" or "output"

    def __init__(self, coordinator: LogixCoordinator, pin_id: str) -> None:
        """Initialize the entity; the unique ID uses the pin's stable id, not its name."""
        super().__init__(coordinator, f"pin_{pin_id}")
        self._pin_id = pin_id

    @property
    def _pin(self) -> MultiIOPin | None:
        state: MultiIOState = self.coordinator.data  # type: ignore[assignment]
        return state.pin(self._pin_id)

    @property
    def name(self) -> str:
        """The pin's friendly name; it follows renames made on the device."""
        pin = self._pin
        return pin.name if pin else self._pin_id

    @property
    def available(self) -> bool:
        """Available while the expander answers and the pin is of this entity's direction."""
        pin = self._pin
        return (
            super().available
            and pin is not None
            and pin.direction == self._direction
            and pin.present
            and pin.state is not None
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Where the pin is and what type it has on the device."""
        if not (pin := self._pin):
            return None
        return {"pin_id": pin.id, "expander": pin.expander, "pin": pin.pin, "pin_type": pin.type}


def async_add_pin_entities(
    entry: LogixConfigEntry,
    direction: str,
    factory: Callable[[LogixCoordinator, str], Entity],
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add an entity for every MultiIO pin of `direction`, now and whenever one appears (a pin
    retyped on the device, or a new expander)."""
    coordinator = entry.runtime_data
    added: set[str] = set()

    @callback
    def add_new() -> None:
        state = coordinator.data
        if not isinstance(state, MultiIOState):
            return
        new = [p.id for p in state.pins if p.direction == direction and p.id not in added]
        if new:
            added.update(new)
            async_add_entities(factory(coordinator, pin_id) for pin_id in new)

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))
