"""Logix MultiIO tests."""

from __future__ import annotations

import copy
from ipaddress import ip_address
from typing import Any

from homeassistant.config_entries import SOURCE_ZEROCONF, ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID, CONF_HOST, STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.logixdiy.const import DOMAIN

from .conftest import setup_entry

HOST = "192.168.22.145"
BASE = f"http://{HOST}"
DEVICE_ID = "b0a732047b00"

FRONT_DOOR = "binary_sensor.logix_multiio_7b00_front_door"
KITCHEN_WINDOW = "binary_sensor.logix_multiio_7b00_kitchen_window"
SUMP_HIGH = "binary_sensor.logix_multiio_7b00_sump_high"
PUMP_RELAY = "switch.logix_multiio_7b00_pump_relay"
SIREN = "switch.logix_multiio_7b00_siren"
SHED_DOOR = "binary_sensor.logix_multiio_7b00_shed_door"

PIN_TYPES = [
    {"key": "inactive", "name": "Inactive", "direction": "unused"},
    {"key": "binary", "name": "Binary", "direction": "input"},
    {"key": "ibinary", "name": "iBinary", "direction": "input"},
    {"key": "door", "name": "Door", "direction": "input"},
    {"key": "window", "name": "Window", "direction": "input"},
    {"key": "switch", "name": "Switch", "direction": "input"},
    {"key": "output", "name": "Output", "direction": "output"},
    {"key": "relay", "name": "Relay", "direction": "output"},
]

# Copied from the WT32-ETH01 running logix-multi-io-2026 firmware 0.9.0.
INFO: dict[str, Any] = {
    "manufacturer": "Logix",
    "model": "logixmultiio",
    "name": "Logix MultiIO",
    "id": DEVICE_ID,
    "mac": "B0:A7:32:04:7B:00",
    "hostname": "logix-multiio-7b00",
    "ip": HOST,
    "fw": "0.9.0",
    "api": 1,
    "authRequired": False,
    "capabilities": {"expanders": True, "stateApi": "/api/v1/expanders", "pinTypes": PIN_TYPES},
}

STATUS: dict[str, Any] = {
    "fwName": "Logix Multi IO",
    "fwVersion": "0.9.0",
    "gitRev": "v0.9.0",
    "hostname": "logix-multiio-7b00",
    "interface": "WiFi",
    "ip": HOST,
    "state": "wifi_up",
    "apActive": False,
    "apSsid": "Logix-MultiIO-7B00",
    "chipModel": "ESP32-D0WD",
    "uptime": "0d 00:00:13",
    "uptimeSeconds": 13,
    "heapFree": 177612,
    "heapSize": 320420,
    "i2cCount": 2,
    "mcp23017": 1,
    "oled": 1,
    "display": True,
    "rssi": -60,
}

DIRECTIONS = {t["key"]: t["direction"] for t in PIN_TYPES}


def make_pin(address: int, pin: int, name: str | None, pin_type: str, state: bool | None) -> dict[str, Any]:
    """One pin as the firmware reports it."""
    port, bit = ("A" if pin < 8 else "B"), pin % 8
    direction = DIRECTIONS[pin_type]
    return {
        "pin": pin,
        "port": port,
        "bit": bit,
        "id": f"x{address:02x}_{port.lower()}{bit}",
        "name": name or f"7B000{address:02X}-{port}{bit}",
        "defaultName": name is None,
        "type": pin_type,
        "direction": direction,
        "state": None if direction == "unused" else state,
    }


# 0x20: door, window, iBinary, inactive, relay and output pins; the rest inactive.
PINS_20: dict[int, tuple[str | None, str, bool | None]] = {
    0: ("Front Door", "door", True),
    1: (None, "inactive", None),
    2: ("Kitchen Window", "window", False),
    8: ("Sump High", "ibinary", False),
    12: ("Pump Relay", "relay", False),
    13: ("Siren", "output", True),
}


def make_expanders(
    pins_20: dict[int, tuple[str | None, str, bool | None]] | None = None, present_21: bool = False
) -> dict[str, Any]:
    """Build a GET /api/v1/expanders response: 0x20 present, 0x21 remembered but unplugged."""
    pins_20 = PINS_20 if pins_20 is None else pins_20

    def expander(address: int, present: bool, pins: dict[int, tuple[str | None, str, bool | None]]):
        return {
            "address": address,
            "hex": f"0x{address:02X}",
            "present": present,
            "configured": present,
            "pins": [
                make_pin(address, p, *(pins.get(p, (None, "inactive", None))))
                if present
                # A missing expander reports no states.
                else {**make_pin(address, p, *(pins.get(p, (None, "inactive", None)))), "state": None}
                for p in range(16)
            ],
        }

    return {
        "pinTypes": PIN_TYPES,
        "expanders": [
            expander(0x20, True, pins_20),
            expander(0x21, present_21, {0: ("Shed Door", "door", False)}),
        ],
    }


def mock_multiio(
    aioclient_mock: AiohttpClientMocker,
    expanders: dict[str, Any] | None = None,
    pin_reply: tuple[int, dict[str, Any]] | None = None,
) -> None:
    """Register every endpoint of a healthy Logix MultiIO."""
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/api/info", json=INFO)
    aioclient_mock.get(f"{BASE}/api/v1/expanders", json=expanders or make_expanders())
    aioclient_mock.get(f"{BASE}/api/v1/status", json=STATUS)
    aioclient_mock.post(f"{BASE}/api/v1/system/restart", json={"message": "Restarting..."})
    status, body = pin_reply or (200, {"id": "x20_a4", "state": True})
    for pin in range(16):
        aioclient_mock.patch(f"{BASE}/api/v1/expanders/0x20/pins/{pin}", status=status, json=body)


def requests(aioclient_mock: AiohttpClientMocker, method: str, path: str) -> list[Any]:
    """Bodies of every `method` request to `path`."""
    return [
        data for m, url, data, _ in aioclient_mock.mock_calls if m == method and str(url) == f"{BASE}{path}"
    ]


@pytest.fixture
def entry() -> MockConfigEntry:
    """A config entry for the test board."""
    return MockConfigEntry(
        domain=DOMAIN, unique_id=DEVICE_ID, title="Logix MultiIO 7B00", data={CONF_HOST: HOST}
    )


async def test_multiio_setup(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, entry: MockConfigEntry
) -> None:
    """Inputs become binary sensors, outputs and relays switches; inactive pins nothing."""
    mock_multiio(aioclient_mock)
    await setup_entry(hass, entry)
    assert entry.state is ConfigEntryState.LOADED

    device = dr.async_get(hass).async_get(entry.runtime_data.device_id)
    assert device.model == "Logix MultiIO"
    assert device.model_id == "logixmultiio"
    assert device.sw_version == "0.9.0"

    door = hass.states.get(FRONT_DOOR)
    assert door.state == STATE_ON
    assert door.attributes["device_class"] == "door"
    assert door.attributes["friendly_name"] == "Logix MultiIO 7B00 Front Door"
    assert door.attributes["pin_id"] == "x20_a0"
    assert door.attributes["expander"] == "0x20"
    assert door.attributes["pin_type"] == "door"

    window = hass.states.get(KITCHEN_WINDOW)
    assert window.state == STATE_OFF
    assert window.attributes["device_class"] == "window"

    sump = hass.states.get(SUMP_HIGH)
    assert sump.state == STATE_OFF
    assert "device_class" not in sump.attributes

    relay = hass.states.get(PUMP_RELAY)
    assert relay.state == STATE_OFF
    assert relay.attributes["device_class"] == "switch"
    assert hass.states.get(SIREN).state == STATE_ON

    # The unplugged expander's pins exist but are unavailable.
    assert hass.states.get(SHED_DOOR).state == STATE_UNAVAILABLE

    registry = er.async_get(hass)
    entities = er.async_entries_for_config_entry(registry, entry.entry_id)
    assert sorted(e.entity_id for e in entities if e.domain == "binary_sensor") == sorted(
        [FRONT_DOOR, KITCHEN_WINDOW, SUMP_HIGH, SHED_DOOR]
    )
    assert sorted(e.entity_id for e in entities if e.domain == "switch") == sorted([PUMP_RELAY, SIREN])
    assert [e.entity_id for e in entities if e.domain == "button"] == ["button.logix_multiio_7b00_restart"]
    assert registry.async_get(FRONT_DOOR).unique_id == f"{DEVICE_ID}_pin_x20_a0"

    rssi = hass.states.get("sensor.logix_multiio_7b00_wi_fi_signal")
    assert rssi.state == "-60"

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_multiio_switch(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, entry: MockConfigEntry
) -> None:
    """Switching an output PATCHes its pin with a JSON state."""
    mock_multiio(aioclient_mock)
    await setup_entry(hass, entry)

    await hass.services.async_call("switch", "turn_on", {ATTR_ENTITY_ID: PUMP_RELAY}, blocking=True)
    await hass.services.async_call("switch", "turn_off", {ATTR_ENTITY_ID: SIREN}, blocking=True)
    assert requests(aioclient_mock, "PATCH", "/api/v1/expanders/0x20/pins/12") == [{"state": True}]
    assert requests(aioclient_mock, "PATCH", "/api/v1/expanders/0x20/pins/13") == [{"state": False}]


async def test_multiio_switch_refused(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, entry: MockConfigEntry
) -> None:
    """A 409 from the device (e.g. the expander just went missing) is a rejected command."""
    mock_multiio(aioclient_mock)
    await setup_entry(hass, entry)

    mock_multiio(aioclient_mock, pin_reply=(409, {"error": "Expander is not present"}))
    with pytest.raises(HomeAssistantError, match="Expander is not present"):
        await hass.services.async_call("switch", "turn_on", {ATTR_ENTITY_ID: PUMP_RELAY}, blocking=True)


async def test_multiio_changes_on_device(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, entry: MockConfigEntry
) -> None:
    """Renames follow the device; a retyped pin gets an entity on its new platform."""
    mock_multiio(aioclient_mock)
    await setup_entry(hass, entry)

    pins = dict(PINS_20)
    pins[0] = ("Back Door", "door", False)  # renamed and closed
    pins[2] = ("Kitchen Window", "relay", False)  # input -> relay
    pins[3] = ("Garage Light", "output", True)  # inactive -> output
    mock_multiio(aioclient_mock, make_expanders(pins, present_21=True))
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    door = hass.states.get(FRONT_DOOR)  # the entity id stays; the name follows the device
    assert door.state == STATE_OFF
    assert door.attributes["friendly_name"] == "Logix MultiIO 7B00 Back Door"

    assert hass.states.get(KITCHEN_WINDOW).state == STATE_UNAVAILABLE
    assert hass.states.get("switch.logix_multiio_7b00_kitchen_window").state == STATE_OFF
    assert hass.states.get("switch.logix_multiio_7b00_garage_light").state == STATE_ON

    # The expander was plugged back in.
    assert hass.states.get(SHED_DOOR).state == STATE_OFF


async def test_multiio_restart(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, entry: MockConfigEntry
) -> None:
    """Restart uses the MultiIO's own endpoint."""
    mock_multiio(aioclient_mock)
    await setup_entry(hass, entry)

    await hass.services.async_call(
        "button", "press", {ATTR_ENTITY_ID: "button.logix_multiio_7b00_restart"}, blocking=True
    )
    assert len(requests(aioclient_mock, "POST", "/api/v1/system/restart")) == 1


async def test_multiio_zeroconf(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """The board's _logix._tcp advertisement sets it up as "Logix MultiIO 7B00"."""
    mock_multiio(aioclient_mock)
    discovery = ZeroconfServiceInfo(
        ip_address=ip_address(HOST),
        ip_addresses=[ip_address(HOST)],
        hostname="logix-multiio-7b00.local.",
        name="logix-multiio-7b00._logix._tcp.local.",
        port=80,
        type="_logix._tcp.local.",
        properties={"id": DEVICE_ID, "model": "logixmultiio", "api": "1", "fw": "0.9.0"},
    )
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=copy.deepcopy(discovery)
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "discovery_confirm"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Logix MultiIO 7B00"
    assert result["data"] == {CONF_HOST: HOST}
