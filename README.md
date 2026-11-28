# ha-deyecloud-bridge

Home Assistant custom integration for monitoring Deye solar inverters through the **Deye Cloud OpenAPI**.

This integration is useful when local inverter communication is unavailable, for example when the datalogger firmware blocks the inverter's local TCP port.
If you have a Bluetooth adapter or an ESPHome Bluetooth Proxy with **active connections enabled** within range of the inverter's logger, you can also monitor your inverter locally over BLE, without relying on the cloud.

Check out [Deye-BLE](https://github.com/mahipat99/Deye-BLE/) for the local Bluetooth integration.

- **Integration:** Deye Cloud Inverter
- **Current documented release:** `1.5.4`
- **Polling interval:** Configurable; default is 5 minutes
- **API:** Deye Cloud OpenAPI
- **Data access:** Read-only telemetry

## Features

- Connects to Deye Cloud using developer API credentials.
- Supports regional API endpoints, including the India API.
- Discovers station devices and filters out logger/collector devices so they cannot be selected as inverters.
- Automatically selects the inverter when only one eligible inverter is available.
- Creates sensors dynamically from supported inverter telemetry.
- Supports single-phase and three-phase inverter configurations.
- Automatically detects phase configuration when the API provides enough information, with a manual configuration option.
- Provides downloadable integration diagnostics for troubleshooting.

## Installation (HACS)

[![Open your Home Assistant instance and show the HACS repository dialog](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=mahipat99&repository=ha-deyecloud-bridge&category=integration)


1. In HACS, open **Integrations**.
2. Open the three-dot menu and select **Custom repositories**.
3. Add `https://github.com/mahipat99/ha-deyecloud-bridge` and select **Integration**.
4. Install **Deye Cloud Inverter**.
5. Restart Home Assistant.
6. Go to **Settings → Devices & Services → Add Integration**.
7. Search for **Deye Cloud Inverter** and complete the configuration.

If updating manually, replace the existing `custom_components/deyecloud` directory with the version from the release, then restart Home Assistant.

## Configuration

The integration asks for the Deye Cloud API credentials and the station/inverter details required by the account.

### API region

Select the region associated with the Deye Cloud account. The region determines the API base URL.

| Region | API base URL |
|---|---|
| India | `https://india-developer.deyecloud.com/v1.0` |
| Europe | `https://eu1-developer.deyecloud.com/v1.0` |
| Americas | `https://us1-developer.deyecloud.com/v1.0` |

**India is the default region in the current integration.** If the account was created in another region, select the matching region.

### Getting API credentials

You need a **Deye Cloud Developer** account. This is separate from the regular Deye app login, although it uses the same Deye Cloud account.

1. Make sure the inverter is already claimed and visible in a station in the Deye Cloud app.
2. Sign in to the developer portal for the account's region.
   - India: `https://india-developer.deyecloud.com/app`
   - Other regions: use the corresponding regional developer portal.
3. Create an application.
4. Copy the generated **App ID** and **App Secret** into the integration.
5. Select the correct station and inverter when prompted.

Use the inverter's device serial number, not the logger/datalogger serial number printed on the logger label.

Keep the App Secret, account password, and device serial numbers private. Do not include credentials or unredacted serial numbers in public issue reports.

## Sensors

The integration exposes supported telemetry reported by the selected inverter. The exact entities depend on the inverter model, available telemetry, and phase configuration.

| Sensor | Description |
|---|---|
| PV voltage | DC voltage for each available PV input |
| PV current | DC current for each available PV input |
| PV power | DC power for each available PV input |
| AC voltage | AC output voltage for the applicable phase |
| AC current | AC output current for the applicable phase |
| AC frequency | AC output frequency |
| AC output power | Total active AC output power |
| Daily solar generation | Energy generated today |
| Lifetime solar generation | Cumulative solar energy generation |
| Inverter temperature | Valid inverter temperature telemetry |
| Grid Connected | Binary indication derived from the inverter's grid status |
| Last Successful Update | Time of the last successful telemetry update |

Sensors are created only when the integration supports the corresponding telemetry. Missing values are not intentionally represented as fabricated zero readings.

### Sensors intentionally not provided

Some values returned by Deye Cloud are not reliable indicators of household energy flow for every installation. In particular, the integration does not present the following as household measurements:

- House/load consumption
- Main-meter grid import
- Main-meter grid export
- Derived grid power or energy totals based on ambiguous inverter telemetry

These values require suitable meter/CT measurements and cannot safely be inferred from the inverter's aggregate telemetry alone.

Unsupported battery and inverter configuration controls are not exposed. The integration is intended for monitoring, not remote inverter configuration.

## Phase configuration

Open the integration's **Configure** screen to select the phase mode:

- **Automatic:** Uses inverter model metadata when available. If the API does not provide usable model information, it can infer the phase type from AC voltage telemetry.
- **Single-phase:** Keeps the L1 voltage/current sensors and removes secondary-phase and line-to-line voltage entities.
- **Three-phase:** Keeps the available phase and line-to-line voltage sensors.

For automatic detection from telemetry, the integration uses these patterns:

- L1 voltage at or above approximately 50 V, with L2 and L3 below approximately 5 V: single-phase.
- L1, L2, and L3 all at or above approximately 50 V: three-phase.
- Offline or ambiguous readings: remain undetermined rather than guessing.

If the inverter is offline during initial setup or the readings are inconclusive, choose the phase mode manually. Home Assistant may retain previous entity-registry choices, so the integration also cleans up obsolete phase-specific entities when applying single-phase configuration.

## India API notes and limitations

The India API has been tested against a live inverter account. API capabilities can differ by region, inverter model, and device type.

Verified behavior for the tested India account:

- Station and station-device discovery work.
- `POST /device/latest` returns inverter telemetry.
- The inverter is identified as an `INVERTER`.
- The logger/collector is a separate device and must not be selected as the inverter.
- The collector's telemetry list can be empty; requesting its measure points can return `2104005` (device not supported).
- Some configuration endpoints, including `/config/system`, `/config/battery`, and `/config/tou`, returned `2106001` (config point not supported) for the tested inverter/account.

The integration therefore focuses on supported inverter telemetry and does not expose configuration controls that the tested India API does not support.

### Telemetry interpretation

Some model/API combinations report values that should not be treated as meaningful measurements:

- `InverterOutputPowerL1/L2/L3` may report zero while `TotalActiveACOutputPower` reports the actual AC output. The integration uses the aggregate active AC output power.
- `TotalConsumptionPower` and `TotalConsumption` may be zero and do not necessarily represent household consumption.
- `EnvironmentTemperature` and `HeatSinkTemperature` may return `-100`, which is an invalid/sentinel value rather than a real temperature.
- For a single-phase inverter, secondary-phase and line-to-line readings may be zero or duplicate the L1 voltage.

Do not use these unsupported or ambiguous values for energy accounting.

## diagnostics and troubleshooting

the integration provides downloadable diagnostics from the home assistant integration page. diagnostics can help identify api responses, available telemetry keys, configuration, and setup problems.

before sharing diagnostics publicly:

- redact app id, app secret, email, password, station identifiers, and inverter/logger serial numbers.
- do not edit raw capture or diagnostic data unless asked; edited data can remove information needed for debugging.
- keep the home assistant and integration version information when reporting an issue.

### common checks

1. confirm the selected api region matches the deye cloud account.
2. confirm the inverter is online and visible in the deye cloud app.
3. confirm the selected device is the inverter, not the logger/collector.
4. check that the latest telemetry update succeeds.
5. if phase detection is inconclusive, use the manual phase option.
6. check **settings → system → logs** for the complete traceback if the integration configuration screen fails to load.

when reporting an issue, include the integration version, home assistant version, a description of the problem, and redacted diagnostics.

## API reference

The integration uses the Deye Cloud OpenAPI. The regional Swagger document is available from the relevant developer API host. For India:

- API base: `https://india-developer.deyecloud.com/v1.0`
- Swagger: `https://india-developer.deyecloud.com/v2/api-docs`

### Relevant API endpoints

| Purpose | Endpoint | Notes |
|---|---|---|
| Station summary | `POST /station/latest` | Used for station information |
| Station devices | `POST /station/device` | Used to discover station devices |
| Latest inverter telemetry | `POST /device/latest` | Main source of current inverter measurements |
| Device history | `POST /device/history` | API capability; availability and behavior may vary by region/device |

Other endpoints may appear in the Swagger specification but are not necessarily supported for every region or inverter. Their presence in Swagger does not guarantee that they work for a particular device/account.

---

