"""Logix device models supported by this integration.

To add a device, register it in MODELS with the platforms it needs and the class that parses
its /api/controller state. Entities are built from the "capabilities" block of the device's
/api/info, so a model with buttons and RGB LEDs like the Logix 3 needs nothing else. A device
that works differently gets its own state class and platform code, like the Logix Vent.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchDeviceClass
from homeassistant.const import Platform

from .api import (
    ControllerState,
    FixtureState,
    LogixState,
    MultiIOState,
    OutletState,
    TempState,
    VentState,
    fixture_status,
    multiio_status,
)
from .const import DEFAULT_SCAN_INTERVAL, SUPPORTED_API_VERSION


@dataclass(frozen=True, slots=True)
class LogixModel:
    """A supported model."""

    model: str
    name: str
    platforms: tuple[Platform, ...]
    parse_state: Callable[[dict[str, Any]], LogixState]
    # The relay of a wall switch is a switch, not an outlet.
    outlet_device_class: SwitchDeviceClass = SwitchDeviceClass.OUTLET
    # Name of the statusLight entity, if the capabilities alone don't tell (see light.py).
    light_translation_key: str | None = None
    # Poll interval without MQTT, unless the user sets one. Devices with buttons poll every
    # second to catch presses; a sensor that reads every 10 s needs far less.
    default_scan_interval: float = DEFAULT_SCAN_INTERVAL
    # Where the live state and the diagnostics come from. A device without /api/status reads
    # them from another endpoint and maps them to its keys (version, ip, rssi).
    state_path: str = "/api/controller"
    status_path: str = "/api/status"
    parse_status: Callable[[dict[str, Any]], dict[str, Any]] = dict
    reboot_path: str = "/api/reboot"


MODELS: dict[str, LogixModel] = {
    model.model: model
    for model in (
        LogixModel(
            model="logix3",
            name="Logix 3",
            platforms=(
                Platform.BUTTON,
                Platform.EVENT,
                Platform.LIGHT,
                Platform.NUMBER,
                Platform.SELECT,
                Platform.SENSOR,
            ),
            parse_state=ControllerState.from_json,
        ),
        LogixModel(
            model="logixvent",
            name="Logix Vent",
            platforms=(
                Platform.BUTTON,
                Platform.COVER,
                Platform.EVENT,
                Platform.LIGHT,
                Platform.SENSOR,
            ),
            parse_state=VentState.from_json,
        ),
        LogixModel(
            model="logixoutlet",
            name="Logix Outlet",
            platforms=(
                Platform.BUTTON,
                Platform.EVENT,
                Platform.SENSOR,
                Platform.SWITCH,
            ),
            parse_state=OutletState.from_json,
        ),
        LogixModel(
            model="logixplug3",
            name="Logix Plug 3",
            platforms=(
                Platform.BUTTON,
                Platform.EVENT,
                Platform.SENSOR,
                Platform.SWITCH,
            ),
            parse_state=OutletState.from_json,
        ),
        LogixModel(
            model="logixenergyplug",
            name="Logix Energy Plug",
            platforms=(
                Platform.BUTTON,
                Platform.EVENT,
                Platform.SENSOR,
                Platform.SWITCH,
            ),
            parse_state=OutletState.from_json,
        ),
        LogixModel(
            # Sonoff S31: the Logix Energy Plug's API on a CSE7766 meter.
            model="logixs31",
            name="Logix S31 Plug",
            platforms=(
                Platform.BUTTON,
                Platform.EVENT,
                Platform.SENSOR,
                Platform.SWITCH,
            ),
            parse_state=OutletState.from_json,
        ),
        LogixModel(
            model="logixplug",
            name="Logix Plug",
            platforms=(
                Platform.BUTTON,
                Platform.EVENT,
                Platform.SENSOR,
                Platform.SWITCH,
            ),
            parse_state=OutletState.from_json,
        ),
        LogixModel(
            model="logixrgbplug",
            name="Logix RGB Plug",
            platforms=(
                Platform.BUTTON,
                Platform.EVENT,
                Platform.LIGHT,
                Platform.SENSOR,
                Platform.SWITCH,
            ),
            parse_state=OutletState.from_json,
        ),
        LogixModel(
            # SWN04-US: two outlets, one button (single = outlet 1, double = outlet 2, triple =
            # the night light, hold only reported) and a dimmable night light with no color.
            model="logixnightplug",
            name="Logix Night Plug",
            platforms=(
                Platform.BUTTON,
                Platform.EVENT,
                Platform.LIGHT,
                Platform.SENSOR,
                Platform.SWITCH,
            ),
            parse_state=OutletState.from_json,
        ),
        LogixModel(
            model="logixrgbswitch",
            name="Logix RGB Switch",
            platforms=(
                Platform.BUTTON,
                Platform.EVENT,
                Platform.LIGHT,
                Platform.SENSOR,
                Platform.SWITCH,
            ),
            parse_state=OutletState.from_json,
            outlet_device_class=SwitchDeviceClass.SWITCH,
            light_translation_key="button_light",  # the RGB light behind the button face
        ),
        LogixModel(
            # Moes 3-way wall switch. Its one outlet is the light: the state is what the device
            # senses on the light circuit, so it follows the other 3-way switch too, and the
            # device moves its traveler relay only when the light has to change.
            model="logix3way",
            name="Logix 3-Way Switch",
            platforms=(
                Platform.BUTTON,
                Platform.EVENT,
                Platform.SENSOR,
                Platform.SWITCH,
            ),
            parse_state=OutletState.from_json,
            outlet_device_class=SwitchDeviceClass.SWITCH,
        ),
        LogixModel(
            # Linkind WS240010008: one relay with two physical buttons controlling the same load.
            model="logixlinkswitch",
            name="Logix Link Switch",
            platforms=(
                Platform.BUTTON,
                Platform.EVENT,
                Platform.SENSOR,
                Platform.SWITCH,
            ),
            parse_state=OutletState.from_json,
            outlet_device_class=SwitchDeviceClass.SWITCH,
        ),
        LogixModel(
            # SS118-01K1 wall switch: one relay, one button, one LED. The Logix Plug's API with
            # key "switch", plus an auto-off timer the integration doesn't expose yet.
            model="logixwallswitch",
            name="Logix Wall Switch",
            platforms=(
                Platform.BUTTON,
                Platform.EVENT,
                Platform.SENSOR,
                Platform.SWITCH,
            ),
            parse_state=OutletState.from_json,
            outlet_device_class=SwitchDeviceClass.SWITCH,
        ),
        LogixModel(
            # Sonoff Basic (R1) inline relay: the Logix Wall Switch's firmware and API on the
            # Basic's pins. Its relay usually feeds a light or other fixed load, not an outlet.
            model="logixbasic",
            name="Logix Basic",
            platforms=(
                Platform.BUTTON,
                Platform.EVENT,
                Platform.SENSOR,
                Platform.SWITCH,
            ),
            parse_state=OutletState.from_json,
            outlet_device_class=SwitchDeviceClass.SWITCH,
        ),
        LogixModel(
            model="logixgr",
            name="Logix GR",
            platforms=(
                Platform.BUTTON,
                Platform.EVENT,
                Platform.LIGHT,
                Platform.SENSOR,
            ),
            parse_state=OutletState.from_json,
        ),
        LogixModel(
            model="logixtemp",
            name="Logix Temp",
            platforms=(
                Platform.BUTTON,
                Platform.SENSOR,
            ),
            parse_state=TempState.from_json,
            default_scan_interval=10.0,
        ),
        LogixModel(
            # ESP-12F driving an addressable LED strip or string (logix-fixture-firmware). It has
            # its own API: one light with effects, /api/state instead of /api/controller and an
            # optional API token instead of an admin password. No buttons, but its IR remote can
            # change the light, so it polls every 5 s.
            model="logixfixture",
            name="Logix Fixture",
            platforms=(
                Platform.BUTTON,
                Platform.LIGHT,
                Platform.NUMBER,
                Platform.SENSOR,
            ),
            parse_state=FixtureState.from_json,
            default_scan_interval=5.0,
            state_path="/api/state",
            status_path="/api/info",
            parse_status=fixture_status,
        ),
        LogixModel(
            # WT32-ETH01 (ESP32, Ethernet + WiFi) with up to eight MCP23017 I2C expanders
            # (logix-multi-io-2026 firmware). Its own REST API (/api/v1): every expander pin has
            # a type and a friendly name set on the device; inputs become binary sensors, outputs
            # and relays switches. Door sensors want to be quick, so it polls every second.
            model="logixmultiio",
            name="Logix MultiIO",
            platforms=(
                Platform.BINARY_SENSOR,
                Platform.BUTTON,
                Platform.SENSOR,
                Platform.SWITCH,
            ),
            parse_state=MultiIOState.from_json,
            state_path="/api/v1/expanders",
            status_path="/api/v1/status",
            parse_status=multiio_status,
            reboot_path="/api/v1/system/restart",
        ),
    )
}


def unsupported_reason(info: dict[str, Any]) -> str | None:
    """Return a config flow abort reason if this device can't be set up, else None."""
    if info.get("model") not in MODELS:
        return "not_supported"
    if int(info.get("api", 0)) > SUPPORTED_API_VERSION:
        return "api_too_new"
    return None


def device_title(info: dict[str, Any]) -> str:
    """Default name for a device: "Logix 3 E527", or the name the user gave it ("Family Room Outlet")."""
    model_name = MODELS[info["model"]].name
    name = info.get("name") or model_name
    if name != model_name:
        return name
    return f"{name} {str(info['id'])[-4:].upper()}"
