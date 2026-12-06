"""Logix Night Plug tests."""

from __future__ import annotations

import copy
import json
from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_MODE,
    ATTR_EFFECT,
    ATTR_EFFECT_LIST,
    ATTR_RGB_COLOR,
    ATTR_SUPPORTED_COLOR_MODES,
    EFFECT_OFF,
    ColorMode,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID, CONF_HOST, STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_mqtt_message,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker
from pytest_homeassistant_custom_component.typing import MqttMockHAClient

from custom_components.logixdiy.const import DOMAIN, EVENT_BUTTON_ACTION

from .conftest import posted, setup_entry

HOST = "192.168.22.69"
BASE = f"http://{HOST}"
DEVICE_ID = "840d8e4b2d12"
TOPIC = f"logixnightplug/{DEVICE_ID}"

OUTLET_1 = "switch.tree_plug_outlet_1"
OUTLET_2 = "switch.tree_plug_outlet_2"
LIGHT = "light.tree_plug_light"
ACTIONS = ["single", "double", "triple", "hold"]

# Copied from the SWN04-US running Logix Night Plug firmware 1.0.0.
INFO: dict[str, Any] = {
    "manufacturer": "Logix",
    "model": "logixnightplug",
    "name": "Tree_Plug",
    "id": DEVICE_ID,
    "mac": "84:0D:8E:4B:2D:12",
    "hostname": "tree-plug",
    "ip": HOST,
    "fw": "1.0.0",
    "api": 1,
    "authRequired": False,
    "capabilities": {
        "outlets": 2,
        "buttons": 1,
        "outletKeys": ["outlet1", "outlet2"],
        "outletNames": ["Tree_Plug_1", "Tree_Plug_2"],
        "actions": ACTIONS,
        "statusLight": {"type": "dimmer", "effects": ["None", "Pulse", "Fast Pulse"]},
        "energy": False,
        "energyMeters": 0,
    },
    "mqtt": {"enabled": False, "connected": False, "topic": TOPIC},
}

STATUS: dict[str, Any] = {
    "title": "Logix Night Plug",
    "name": "Tree_Plug",
    "version": "1.0.0",
    "mode": "station",
    "savedSsid": "ESP",
    "connected": True,
    "ip": HOST,
    "rssi": -65,
    "channel": 1,
    "hostname": "tree-plug",
    "mac": "84:0D:8E:4B:2D:12",
    "uptime": 364,
    "heap": 33176,
    "chip": "ESP8285",
    "authEnabled": False,
    "mqttConnected": True,
    "button": False,
    "light": "on, brightness 60/255, effect None, PWM 42/1023",
}


def make_plug(
    outlets: tuple[str, str] = ("off", "off"),
    count: int = 0,
    action: str = "single",
    light_state: str = "off",
    brightness: int = 255,
    effect: str = "None",
) -> dict[str, Any]:
    """Build a Logix Night Plug GET /api/controller response."""
    return {
        "uptimeMs": 20087,
        "name": "Tree_Plug",
        "outlets": [
            {"outlet": i + 1, "key": f"outlet{i + 1}", "name": f"Tree_Plug_{i + 1}", "state": state}
            for i, state in enumerate(outlets)
        ],
        "buttons": [
            {
                "button": 1,
                "key": "button",
                "pressed": False,
                "pressCount": count,
                "lastAction": action if count else "none",
                "actionCount": count,
                "lastActionMsAgo": 100 if count else None,
            }
        ],
        "light": {"state": light_state, "brightness": brightness, "effect": effect},
    }


OK = {"ok": True, "message": "Light on.", "restart": False}


def mock_plug(
    aioclient_mock: AiohttpClientMocker,
    controller: dict[str, Any] | None = None,
    info: dict[str, Any] | None = None,
) -> None:
    """Register every endpoint of a healthy Logix Night Plug."""
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE}/api/info", json=info or INFO)
    aioclient_mock.get(f"{BASE}/api/controller", json=controller or make_plug())
    aioclient_mock.get(f"{BASE}/api/status", json=STATUS)
    for path in ("/api/outlet", "/api/light", "/api/controller/press", "/api/reboot"):
        aioclient_mock.post(f"{BASE}{path}", json=OK)


@pytest.fixture
def entry() -> MockConfigEntry:
    """A config entry for the test plug."""
    return MockConfigEntry(domain=DOMAIN, unique_id=DEVICE_ID, title="Tree_Plug", data={CONF_HOST: HOST})


async def test_night_plug_setup(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, entry: MockConfigEntry
) -> None:
    """Two outlet switches, a brightness-only light, one button with four actions; no energy."""
    mock_plug(aioclient_mock)
    await setup_entry(hass, entry)
    assert entry.state is ConfigEntryState.LOADED

    device = dr.async_get(hass).async_get(entry.runtime_data.device_id)
    assert device.model == "Logix Night Plug"
    assert device.model_id == "logixnightplug"

    for entity_id, name in ((OUTLET_1, "Tree_Plug Outlet 1"), (OUTLET_2, "Tree_Plug Outlet 2")):
        switch = hass.states.get(entity_id)
        assert switch.state == STATE_OFF
        assert switch.attributes["device_class"] == "outlet"
        assert switch.attributes["friendly_name"] == name

    light = hass.states.get(LIGHT)
    assert light.state == STATE_OFF
    assert light.attributes["friendly_name"] == "Tree_Plug Light"
    assert light.attributes[ATTR_SUPPORTED_COLOR_MODES] == [ColorMode.BRIGHTNESS]
    assert light.attributes[ATTR_EFFECT_LIST] == [EFFECT_OFF, "pulse", "fast_pulse"]

    assert hass.states.get("event.tree_plug_button_1").attributes["event_types"] == ACTIONS
    assert hass.states.get("event.tree_plug_button_2") is None

    registry = er.async_get(hass)
    entities = er.async_entries_for_config_entry(registry, entry.entry_id)
    assert sorted(e.entity_id for e in entities if e.domain == "switch") == [OUTLET_1, OUTLET_2]
    assert [e.entity_id for e in entities if e.domain == "light"] == [LIGHT]
    assert not [e for e in entities if e.domain in ("select", "number", "cover")]
    assert not [e for e in entities if "energy" in e.unique_id or "power" in e.unique_id]
    assert sorted(e.entity_id for e in entities if e.domain == "button") == [
        "button.tree_plug_button_1_double_press",
        "button.tree_plug_button_1_hold",
        "button.tree_plug_button_1_single_press",
        "button.tree_plug_button_1_triple_press",
        "button.tree_plug_restart",
    ]

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_night_plug_light(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, entry: MockConfigEntry
) -> None:
    """The light posts brightness, effect and transition, never a color."""
    mock_plug(aioclient_mock)
    await setup_entry(hass, entry)

    mock_plug(aioclient_mock, make_plug(light_state="on", brightness=60))
    await hass.services.async_call(
        "light",
        "turn_on",
        {ATTR_ENTITY_ID: LIGHT, ATTR_BRIGHTNESS: 60, ATTR_EFFECT: "pulse"},
        blocking=True,
    )
    assert posted(aioclient_mock, "/api/light", BASE) == [
        {"state": "on", "brightness": 60, "effect": "Pulse"}
    ]
    light = hass.states.get(LIGHT)
    assert light.state == STATE_ON
    assert light.attributes[ATTR_BRIGHTNESS] == 60
    assert light.attributes[ATTR_COLOR_MODE] == ColorMode.BRIGHTNESS
    assert light.attributes.get(ATTR_RGB_COLOR) is None

    await hass.services.async_call(
        "light", "turn_off", {ATTR_ENTITY_ID: LIGHT, "transition": 2}, blocking=True
    )
    assert posted(aioclient_mock, "/api/light", BASE)[-1] == {"state": "off", "transition": 2}


async def test_night_plug_outlets(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, entry: MockConfigEntry
) -> None:
    """Each switch posts its own outlet number; the light is left alone."""
    mock_plug(aioclient_mock)
    await setup_entry(hass, entry)

    mock_plug(aioclient_mock, make_plug(outlets=("off", "on")))
    await hass.services.async_call("switch", "turn_on", {ATTR_ENTITY_ID: OUTLET_2}, blocking=True)
    assert posted(aioclient_mock, "/api/outlet", BASE) == [{"outlet": 2, "state": "on"}]
    mock_plug(aioclient_mock, make_plug(outlets=("on", "on")))
    await hass.services.async_call("switch", "toggle", {ATTR_ENTITY_ID: OUTLET_1}, blocking=True)
    assert posted(aioclient_mock, "/api/outlet", BASE) == [{"outlet": 1, "state": "toggle"}]
    assert posted(aioclient_mock, "/api/light", BASE) == []
    assert hass.states.get(OUTLET_1).state == STATE_ON
    assert hass.states.get(OUTLET_2).state == STATE_ON
    assert hass.states.get(LIGHT).state == STATE_OFF


async def test_night_plug_button_events(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, entry: MockConfigEntry
) -> None:
    """Single, double and triple presses fire their events and switch outlet 1, outlet 2, the light."""
    mock_plug(aioclient_mock)
    await setup_entry(hass, entry)
    events = async_capture_events(hass, EVENT_BUTTON_ACTION)

    steps = (
        make_plug(outlets=("on", "off"), count=1),
        make_plug(outlets=("on", "on"), count=2, action="double"),
        make_plug(outlets=("on", "on"), count=3, action="triple", light_state="on"),
    )
    for controller in steps:
        mock_plug(aioclient_mock, controller)
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()

    assert [(e.data["button"], e.data["action"]) for e in events] == [
        (1, "single"),
        (1, "double"),
        (1, "triple"),
    ]
    assert hass.states.get(OUTLET_1).state == STATE_ON
    assert hass.states.get(OUTLET_2).state == STATE_ON
    assert hass.states.get(LIGHT).state == STATE_ON


async def test_night_plug_press(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    entity_registry: er.EntityRegistry,
    entry: MockConfigEntry,
) -> None:
    """The press buttons (disabled by default) post each action for button 1."""
    mock_plug(aioclient_mock)
    await setup_entry(hass, entry)
    buttons = {
        "single": "button.tree_plug_button_1_single_press",
        "double": "button.tree_plug_button_1_double_press",
        "triple": "button.tree_plug_button_1_triple_press",
        "hold": "button.tree_plug_button_1_hold",
    }
    for entity_id in buttons.values():
        entity_registry.async_update_entity(entity_id, disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    for entity_id in buttons.values():
        await hass.services.async_call("button", "press", {ATTR_ENTITY_ID: entity_id}, blocking=True)
    assert posted(aioclient_mock, "/api/controller/press", BASE) == [
        {"button": 1, "presses": action} for action in buttons
    ]


async def test_night_plug_mqtt(
    hass: HomeAssistant,
    mqtt_mock: MqttMockHAClient,
    aioclient_mock: AiohttpClientMocker,
    entry: MockConfigEntry,
) -> None:
    """The MQTT state topic updates both outlets and the light; button actions fire events."""
    info = copy.deepcopy(INFO)
    info["mqtt"] = {"enabled": True, "connected": True, "topic": TOPIC}
    mock_plug(aioclient_mock, info=info)
    await setup_entry(hass, entry)
    assert entry.runtime_data.mqtt_topic == TOPIC

    state = make_plug(outlets=("off", "on"), light_state="on", brightness=30, effect="Fast Pulse")
    del state["uptimeMs"]
    del state["buttons"][0]["lastActionMsAgo"]
    async_fire_mqtt_message(hass, f"{TOPIC}/state", json.dumps(state))
    await hass.async_block_till_done()
    assert hass.states.get(OUTLET_1).state == STATE_OFF
    assert hass.states.get(OUTLET_2).state == STATE_ON
    light = hass.states.get(LIGHT)
    assert light.state == STATE_ON
    assert light.attributes[ATTR_BRIGHTNESS] == 30
    assert light.attributes[ATTR_EFFECT] == "fast_pulse"

    events = async_capture_events(hass, EVENT_BUTTON_ACTION)
    async_fire_mqtt_message(hass, f"{TOPIC}/button/1/action", "hold")
    await hass.async_block_till_done()
    assert [(e.data["button"], e.data["action"]) for e in events] == [(1, "hold")]
