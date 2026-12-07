"""Strip-only setup, isolated entity ownership, layouts and BLE encoding."""

from unittest.mock import AsyncMock, Mock, patch

from bleak.backends.device import BLEDevice
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from homeassistant import config_entries
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant.common import MockConfigEntry, mock_component
from switchbot import SwitchbotModel

from custom_components import switchbot_strip_zones as integration
from custom_components.switchbot_strip_zones.config_flow import SwitchbotZonesConfigFlow
from custom_components.switchbot_strip_zones.const import DOMAIN
from custom_components.switchbot_strip_zones.gradient import parse_zones, render
from custom_components.switchbot_strip_zones.lamp import StripLight


def credentials():
    return {
        "address": bytes(range(6)).hex(":"),
        "key_id": "01",
        "encryption_key": bytes(range(16)).hex(),
    }


def test_interleaved_gaps_follow_physical_order():
    a, b = (100, 50, 0), (0, 50, 100)
    zones = parse_zones("Inside: 3, Edge: 1+5", 7)
    assert [z.name for z in zones] == ["Inside", "Edge"]
    mixed = (50, 50, 50)
    assert render([(zones[0].segments, b), (zones[1].segments, a)], 7, "rgb") == [
        a,
        a,
        mixed,
        b,
        mixed,
        a,
        a,
    ]


@pytest.mark.parametrize(
    "ranges", ["", "2-1", "2-3+3", "0-3,3", "1+6", "-1", "4+", ":4"]
)
def test_invalid_layout(ranges):
    with pytest.raises(ValueError):
        parse_zones(ranges, 6)


async def test_setup_and_edit_layout(hass):
    creds = credentials()
    strip = MockConfigEntry(
        domain="switchbot", data={**creds, "sensor_type": "rgbicww_strip_light"}
    )
    other = MockConfigEntry(
        domain="switchbot", data={**creds, "sensor_type": "rgbicww_floor_lamp"}
    )
    legacy = MockConfigEntry(
        domain="switchbot_zones", data=creds, options={"zones": "0-1"}
    )
    for entry in (strip, other, legacy):
        entry.add_to_hass(hass)
    flow = SwitchbotZonesConfigFlow()
    flow.hass = hass
    assert flow._switchbot_sources() == {strip.entry_id: strip}
    mock_component(hass, "bluetooth_adapters")
    device = BLEDevice(creds["address"], "Fixture", {})
    with (
        patch.object(
            integration.bluetooth, "async_ble_device_from_address", return_value=device
        ),
        patch.object(integration.bluetooth, "async_register_callback"),
        patch.object(integration.bluetooth, "async_track_unavailable"),
        patch.object(StripLight, "verify_encryption_key", return_value=True),
        patch.object(StripLight, "_send_command", new_callable=AsyncMock) as send,
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"source_entry": strip.entry_id}
        )
        assert result["step_id"] == "layout"
        layout = {
            "segment_count": 6,
            "zones": "Ends: 0+5, Middle: 2-3",
            "blend_mode": "rgb",
            "colors_per_packet": 3,
        }
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {**layout, "segment_count": 4}
        )
        assert result["errors"] == {"zones": "invalid_zones"}
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], layout
        )
        await hass.async_block_till_done()
        entry = result["result"]
        registry = er.async_get(hass)
        entries = er.async_entries_for_config_entry(registry, entry.entry_id)
        assert {e.original_name for e in entries} == {"Ends", "Middle"}
        ends = next(e for e in entries if e.original_name == "Ends")
        assert hass.states.get(ends.entity_id).attributes["segments"] == [0, 5]
        send.assert_not_called()
        with patch.object(entry.runtime_data._debouncer, "async_call", new=AsyncMock()):
            await hass.services.async_call(
                "light",
                "turn_on",
                {"entity_id": ends.entity_id, "hs_color": [0, 100]},
                blocking=True,
            )
        frame = entry.runtime_data.frame()
        assert frame[0] == frame[5] == (255, 0, 0)
        assert frame[2:4] == [(0, 0, 0)] * 2
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {**layout, "segment_count": 9, "zones": "Ends: 1+8"}
        )
        await hass.async_block_till_done()
        assert hass.states.get(ends.entity_id).attributes["segments"] == [1, 8]
        assert len(entry.runtime_data.frame()) == 9
        assert hass.config_entries.async_entries("switchbot_zones") == [legacy]
        assert dict(legacy.options) == {"zones": "0-1"}
        assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(
    "advertised,accepted",
    [
        (None, False),
        (SwitchbotModel.RGBICWW_FLOOR_LAMP, False),
        (SwitchbotModel.RGBICWW_STRIP_LIGHT, True),
    ],
)
async def test_manual_requires_strip_advertisement(hass, advertised, accepted):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["step_id"] == "manual"
    with (
        patch.object(
            integration.bluetooth, "async_last_service_info", return_value=Mock()
        ),
        patch(
            "custom_components.switchbot_strip_zones.config_flow.parse_advertisement_data",
            return_value=Mock(data={"modelName": advertised}),
        ),
        patch.object(
            integration.bluetooth, "async_ble_device_from_address", return_value=Mock()
        ),
        patch.object(StripLight, "verify_encryption_key", return_value=True) as verify,
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], credentials()
        )
    assert verify.await_count == int(accepted)
    if accepted:
        assert result["step_id"] == "layout"
    else:
        assert result["errors"] == {"base": "strip_not_seen"}


@pytest.mark.parametrize("per_packet", [1, 2, 3, 4])
async def test_wire_encoding_at_address_boundary(per_packet):
    """Decode a synthetic full address-space frame at PySwitchbot's BLE boundary."""
    creds = credentials()
    strip = StripLight(
        device=BLEDevice(creds["address"], "Fixture", {}),
        key_id=creds["key_id"],
        encryption_key=creds["encryption_key"],
    )
    iv = bytes(reversed(range(16)))
    key = bytes.fromhex(creds["encryption_key"])
    frame = [(n, 127 - n, n * 2) for n in range(128)]
    packets = []

    async def transport(_key, command, _retry, _attempts):
        if not packets:
            packets.append(None)
            return bytes([1, 0, 0, 0]) + iv
        assert command[:4] == bytes([0x57, 1, *iv[:2]])
        assert len(command) <= 20
        decoder = Cipher(algorithms.AES(key), modes.CTR(iv)).decryptor()
        packets.append(decoder.update(command[4:]) + decoder.finalize())
        return bytes([1, 0, 0, 0])

    with patch.object(strip, "_send_command_locked_with_retry", side_effect=transport):
        await strip.write_frame(frame, per_packet)
    assert packets[1] == bytes.fromhex("0F490C01")
    expected = []
    for n in range(0, len(frame), per_packet):
        colors = b"".join(map(bytes, frame[n : n + per_packet]))
        expected.append(bytes([0x0F, 0x49, 0x0B, 0x80 + n]) + colors)
    assert packets[2:] == expected
