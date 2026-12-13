"""Logix Wall Switch and Logix Basic tests (same firmware and API, different hardware)."""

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

HOST = "192.168.22.104"
BASE = f"http://{HOST}"
DEVICE_ID = "dc4f222da3ac"
SWITCH = "switch.penguin"

MODELS = [
    pytest.param("logixbasic", "Logix Basic", "Sonoff Basic", id="basic"),
    pytest.param("logixwallswitch", "Logix Wall Switch", "SS118-01K1", id="wallswitch"),
]


def info(model: str) -> dict[str, Any]:
    """GET /api/info, as the Logix Basic 1.0.0 answers it."""
    return {
        "manufacturer": "Logix",
        "model": model,
        "name": "Penguin",
        "id": DEVICE_ID,
        "mac": "DC:4F:22:2D:A3:AC",
        "hostname": "penguin",
        "ip": HOST,
        "fw": "1.0.0",
        "api": 1,
        "authRequired": False,
        "capabilities": {
            "outlets": 1,
            "buttons": 1,
            "outletKeys": ["switch"],
            "outletNames": ["Penguin"],
            "actions": ["single"],
            "energy": False,
            "energyMeters": 0,
            "timer": True,
        },
        "mqtt": {"enabled": False, "connected": False, "topic": f"{model}/{DEVICE_ID}"},
    }


def status(name: str, hardware: str) -> dict[str, Any]:
    """GET /api/status (trimmed)."""
    return {
        "title": name,
        "name": "Penguin",
        "model": name,
        "hardware": hardware,
        "version": "1.0.0",
        "connected": True,
        "ip": HOST,
        "rssi": -52,
        "hostname": "penguin",
        "uptime": 17,
        "heap": 35728,
        "chip": "ESP8266",
        "button": False,
    }


def controller(count: int = 0, state: str = "off") -> dict[str, Any]:
    """GET /api/controller, including the timer block the integration ignores."""
    return {
        "uptimeMs": 31129,
        "name": "Penguin",
        "outlets": [{"outlet": 1, "key": "switch", "name": "Penguin", "state": state}],
        "buttons": [
            {
                "button": 1,
                "key": "switch",
                "pressed": False,
                "pressCount": count,
                "lastAction": "single" if count else "none",
                "actionCount": count,
                "lastActionMsAgo": 100 if count else None,
            }
        ],
        "timer": {"enabled": False, "seconds": 3600, "remaining": None},
    }


def mock_device(
    aioclient_mock: AiohttpClientMocker,
    model: str,
    name: str,
    hardware: str,
    state: dict[str, Any] | None = None,
) -> None:
    """Register a healthy device."""
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/api/info", json=info(model))
    aioclient_mock.get(f"{BASE}/api/controller", json=state or controller())
    aioclient_mock.get(f"{BASE}/api/status", json=status(name, hardware))
    for path in ("/api/outlet", "/api/controller/press", "/api/reboot"):
        aioclient_mock.post(f"{BASE}{path}", json={"ok": True, "message": "Switch on.", "restart": False})


@pytest.fixture
def entry() -> MockConfigEntry:
    """Return a config entry for the device."""
    return MockConfigEntry(domain=DOMAIN, unique_id=DEVICE_ID, title="Penguin", data={CONF_HOST: HOST})


@pytest.mark.parametrize(("model", "name", "hardware"), MODELS)
async def test_setup_and_button(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    entry: MockConfigEntry,
    model: str,
    name: str,
    hardware: str,
) -> None:
    """The relay is a switch and the physical button an event."""
    mock_device(aioclient_mock, model, name, hardware)
    await setup_entry(hass, entry)
    assert entry.state is ConfigEntryState.LOADED

    device = dr.async_get(hass).async_get(entry.runtime_data.device_id)
    assert device.model == name
    assert device.model_id == model
    assert hass.states.get(SWITCH).state == STATE_OFF
    assert hass.states.get(SWITCH).attributes["device_class"] == "switch"
    assert hass.states.get("event.penguin_button_1") is not None

    events = async_capture_events(hass, EVENT_BUTTON_ACTION)
    mock_device(aioclient_mock, model, name, hardware, controller(1, "on"))
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert [(event.data["button"], event.data["action"]) for event in events] == [(1, "single")]
    assert hass.states.get(SWITCH).state == STATE_ON

    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert [entity.entity_id for entity in entities if entity.domain == "switch"] == [SWITCH]
    assert len([entity for entity in entities if entity.domain == "event"]) == 1
    assert not [entity for entity in entities if entity.domain in ("light", "cover", "number")]


@pytest.mark.parametrize(("model", "name", "hardware"), MODELS)
async def test_relay_commands(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    entry: MockConfigEntry,
    model: str,
    name: str,
    hardware: str,
) -> None:
    """Switch commands address the one relay."""
    mock_device(aioclient_mock, model, name, hardware)
    await setup_entry(hass, entry)
    mock_device(aioclient_mock, model, name, hardware, controller(state="on"))

    await hass.services.async_call("switch", "turn_on", {ATTR_ENTITY_ID: SWITCH}, blocking=True)
    assert posted(aioclient_mock, "/api/outlet", BASE) == [{"outlet": 1, "state": "on"}]
