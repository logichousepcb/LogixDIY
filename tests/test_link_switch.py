"""Logix Link Switch tests."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID, CONF_HOST, STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.logixdiy.const import DOMAIN, EVENT_BUTTON_ACTION

from .conftest import posted, setup_entry

HOST = "192.168.22.140"
BASE = f"http://{HOST}"
DEVICE_ID = "7cd1c3aabbcc"
SWITCH = "switch.hall_light"

INFO: dict[str, Any] = {
    "manufacturer": "Logix",
    "model": "logixlinkswitch",
    "name": "Hall Light",
    "id": DEVICE_ID,
    "mac": "7C:D1:C3:AA:BB:CC",
    "hostname": "hall-light",
    "ip": HOST,
    "fw": "1.0.0",
    "api": 1,
    "authRequired": False,
    "capabilities": {
        "outlets": 1,
        "buttons": 2,
        "outletKeys": ["switch"],
        "outletNames": ["Hall Light"],
        "actions": ["single"],
        "energy": False,
        "energyMeters": 0,
    },
    "mqtt": {"enabled": False, "connected": False, "topic": f"logixlinkswitch/{DEVICE_ID}"},
}

STATUS: dict[str, Any] = {
    "title": "Logix Link Switch",
    "name": "Hall Light",
    "version": "1.0.0",
    "connected": True,
    "ip": HOST,
    "rssi": -61,
    "hostname": "hall-light",
    "uptime": 10,
    "heap": 250000,
    "chip": "ESP32-SOLO1",
}


def controller(counts: tuple[int, int] = (0, 0), state: str = "off") -> dict[str, Any]:
    """Build a Link Switch state response."""
    return {
        "uptimeMs": 10000,
        "name": "Hall Light",
        "outlets": [{"outlet": 1, "key": "switch", "name": "Hall Light", "state": state}],
        "buttons": [
            {
                "button": i + 1,
                "key": "switch",
                "pressed": False,
                "pressCount": count,
                "lastAction": "single" if count else "none",
                "actionCount": count,
                "lastActionMsAgo": 100 if count else None,
            }
            for i, count in enumerate(counts)
        ],
    }


def mock_switch(aioclient_mock: AiohttpClientMocker, state: dict[str, Any] | None = None) -> None:
    """Register a healthy Link Switch."""
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/api/info", json=INFO)
    aioclient_mock.get(f"{BASE}/api/controller", json=state or controller())
    aioclient_mock.get(f"{BASE}/api/status", json=STATUS)
    for path in ("/api/outlet", "/api/controller/press", "/api/reboot"):
        aioclient_mock.post(f"{BASE}{path}", json={"ok": True, "message": "Switch on.", "restart": False})


@pytest.fixture
def entry() -> MockConfigEntry:
    """Return a Link Switch config entry."""
    return MockConfigEntry(domain=DOMAIN, unique_id=DEVICE_ID, title="Hall Light", data={CONF_HOST: HOST})


async def test_link_switch_setup_and_buttons(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, entry: MockConfigEntry
) -> None:
    """The relay and both physical buttons are exposed."""
    mock_switch(aioclient_mock)
    await setup_entry(hass, entry)
    assert entry.state is ConfigEntryState.LOADED

    device = dr.async_get(hass).async_get(entry.runtime_data.device_id)
    assert device.model == "Logix Link Switch"
    assert device.model_id == "logixlinkswitch"
    assert hass.states.get(SWITCH).state == STATE_OFF
    assert hass.states.get(SWITCH).attributes["device_class"] == "switch"
    assert hass.states.get("event.hall_light_button_1") is not None
    assert hass.states.get("event.hall_light_button_2") is not None

    events = async_capture_events(hass, EVENT_BUTTON_ACTION)
    mock_switch(aioclient_mock, controller((1, 1), "on"))
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert {(event.data["button"], event.data["action"]) for event in events} == {
        (1, "single"),
        (2, "single"),
    }
    assert hass.states.get(SWITCH).state == STATE_ON

    registry = er.async_get(hass)
    entities = er.async_entries_for_config_entry(registry, entry.entry_id)
    assert [entity.entity_id for entity in entities if entity.domain == "switch"] == [SWITCH]
    assert len([entity for entity in entities if entity.domain == "event"]) == 2
    assert not [entity for entity in entities if entity.domain in ("light", "cover")]


async def test_link_switch_relay(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, entry: MockConfigEntry
) -> None:
    """Switch commands address the one relay."""
    mock_switch(aioclient_mock)
    await setup_entry(hass, entry)
    mock_switch(aioclient_mock, controller(state="on"))

    await hass.services.async_call("switch", "turn_on", {ATTR_ENTITY_ID: SWITCH}, blocking=True)
    assert posted(aioclient_mock, "/api/outlet", BASE) == [{"outlet": 1, "state": "on"}]
