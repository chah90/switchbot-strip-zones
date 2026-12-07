# SwitchBot Strip Zones

Control groups of segments on a SwitchBot RGBICWW Strip Light from Home Assistant. Each group is one independently addressable RGB light with on/off, brightness and colour. Anchor colours blend across unassigned segments; beyond the outermost anchors, the nearest colour continues to the end.

## Installation and setup

1. In **Settings → Marketplace**, add `chah90/switchbot-strip-zones` as a custom integration repository and download **SwitchBot Strip Zones**. Restart Home Assistant if prompted.
2. Open **Settings → Devices & services → Add integration → SwitchBot Strip Zones**. Select a configured RGBICWW strip from the core SwitchBot Bluetooth integration, or enter the strip's Bluetooth address and encryption credentials manually. Manual setup verifies the model using Bluetooth advertisements. A connectable local adapter or proxy and a valid key are required.
3. Enter the actual number of segments and the layout. Segment numbering starts at zero. Commas separate lights; `+` joins multiple ranges under one light. Names are optional. For example, on a six-segment strip, `Ends: 0+5, Middle: 2-3` creates two lights and blends the remaining two segments. Change the count and ranges together under **Configure**.

Entity identity follows the order of the comma-separated zones. Renaming a zone or changing its ranges in place preserves its unique ID; removing a zone also removes the corresponding entity. Existing integrations are independent: setup does not discover, replace, migrate or operate any of their entries. If another integration controls the same physical strip, its writes can override these colours.

## Protocol and limitations

Power and full RGB segment frames are sent on demand via PySwitchbot. The encoder uses seven bits for the starting segment and one commit bit; enter the physical segment count, not the protocol maximum. Packets carry up to four RGB triplets. State is optimistic: the strip does not report individual segment colours. This integration does not expose white channels or app effects.

Tests verify the encrypted bytes sent by the software, including high segment indices. Physical firmware behaviour is not verified by the test suite.

## Development

In a Python 3.14 virtual environment, install `requirements-test.txt` and run `python -m pytest -q`. Tests use a local Home Assistant fixture and do not communicate with devices.

## License

Derived from [SwitchBot Zones by koshisan, version 0.1.4](https://github.com/koshisan/switchbot-zones/tree/v0.1.4). Distributed under the [MIT License](LICENSE).
