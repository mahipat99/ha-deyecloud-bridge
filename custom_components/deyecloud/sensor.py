import re

from homeassistant.components.sensor import SensorEntity, SensorDeviceClass, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import DeviceInfo, EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    DOMAIN, CONF_DEVICE_SN, CONF_REFRESH_INTERVAL, DEFAULT_REFRESH_INTERVAL,
)
from .coordinator import DeyeCoordinator

LEGACY_IDS = {
    "DailyActiveProduction": "daily_solar",
    "TotalActiveProduction": "total_solar",
    "DCACTemperature": "inverter_temp",
}

FRIENDLY_NAMES = {
    "RatedPower": "Rated Power",
    "TotalActiveACOutputPower": "AC Output Power",
    "ACOutputFrequencyR": "AC Frequency",
    "ACVoltageRUA": "AC Voltage L1 (R-UA)",
    "ACVoltageSVB": "AC Voltage L2 (S-VB)",
    "ACVoltageTWC": "AC Voltage L3 (T-WC)",
    "ACCurrentRUA": "AC Current L1 (R-UA)",
    "ACCurrentSVB": "AC Current L2 (S-VB)",
    "ACCurrentTWC": "AC Current L3 (T-WC)",
    "ABLineVoltage": "Line Voltage L1-L2",
    "BCLineVoltage": "Line Voltage L2-L3",
    "ACLineVoltage": "Line Voltage L1-L3",
    "DailyActiveProduction": "Solar Energy Today",
    "TotalActiveProduction": "Solar Energy Total",
    "GridStatus": "Grid Status",
    "DCACTemperature": "Inverter Temperature",
}

ICON_MAP = {
    "RatedPower": "mdi:flash",
    "TotalActiveACOutputPower": "mdi:solar-power",
    "ACOutputFrequencyR": "mdi:sine-wave",
    "ACVoltageRUA": "mdi:flash",
    "ACVoltageSVB": "mdi:flash",
    "ACVoltageTWC": "mdi:flash",
    "ACCurrentRUA": "mdi:current-ac",
    "ACCurrentSVB": "mdi:current-ac",
    "ACCurrentTWC": "mdi:current-ac",
    "ABLineVoltage": "mdi:transmission-tower",
    "BCLineVoltage": "mdi:transmission-tower",
    "ACLineVoltage": "mdi:transmission-tower",
    "DailyActiveProduction": "mdi:solar-power",
    "TotalActiveProduction": "mdi:solar-power",
    "DCACTemperature": "mdi:thermometer",
}

UNIT_MAP = {
    "V": "V", "A": "A", "W": "W", "kW": "kW", "Wh": "Wh",
    "kWh": "kWh", "Hz": "Hz", "℃": "°C", "°C": "°C", "%": "%",
}


def _slug(key: str) -> str:
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", key.strip())
    return re.sub(r"[^a-zA-Z0-9]+", "_", value).strip("_").lower()


def _friendly_name(key: str) -> str:
    if key in FRIENDLY_NAMES:
        return FRIENDLY_NAMES[key]
    match = re.fullmatch(r"(DCVoltage|DCCurrent|DCPower)PV(\d+)", key)
    if match:
        kind = {"DCVoltage": "Voltage", "DCCurrent": "Current", "DCPower": "Power"}[match.group(1)]
        return f"PV{match.group(2)} {kind}"
    return " ".join(word.capitalize() for word in _slug(key).split("_"))


def _is_supported_measurement(key: str) -> bool:
    # PV string measurements (PV1-PV8), AC electrical measurements and
    # inverter production/status/temperature only. Deliberately exclude
    # meter-side import/export, grid power and house-load values: this
    # inverter is upstream of the DISCOM solar meter and cannot measure them.
    if re.fullmatch(r"(?:DCVoltage|DCCurrent|DCPower)PV[1-8]", key):
        return True
    return key in {
        "RatedPower", "ACVoltageRUA", "ACVoltageSVB", "ACVoltageTWC",
        "ACCurrentRUA", "ACCurrentSVB", "ACCurrentTWC",
        "ACOutputFrequencyR", "TotalActiveACOutputPower",
        "ABLineVoltage", "BCLineVoltage", "ACLineVoltage",
        "DailyActiveProduction", "TotalActiveProduction",
        "DCACTemperature",
    }


def _device_info(entry: ConfigEntry) -> DeviceInfo:
    sn = entry.data[CONF_DEVICE_SN]
    return DeviceInfo(
        identifiers={(DOMAIN, sn)}, name="Deye Inverter",
        manufacturer="Deye", model=sn,
    )


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: DeyeCoordinator = hass.data[DOMAIN][entry.entry_id]
    sn = entry.data[CONF_DEVICE_SN]

    # Remove obsolete entities left in the entity registry by Phase 1.
    # These measurements are not useful/valid for this meter topology.
    entity_registry = er.async_get(hass)
    for obsolete_suffix in (
        "house_load",
        "grid_power",
        "total_grid_import",
        "total_grid_export",
        "api_diagnostics",
        "grid_status",
        "telemetry_age",
    ):
        obsolete_entity_id = entity_registry.async_get_entity_id(
            "sensor", DOMAIN, f"{sn}_{obsolete_suffix}"
        )
        if obsolete_entity_id:
            entity_registry.async_remove(obsolete_entity_id)
    device_info = _device_info(entry)
    async_add_entities([
        DeyeLastSuccessfulUpdateSensor(coordinator, sn, device_info),
    ])
    added: set[str] = set()
    phase_type = entry.options.get("phase_type", entry.data.get("phase_type", "auto"))
    if phase_type == "auto":
        # Prefer explicit model metadata. The India Cloud API often omits the
        # model name, though, and exposes all phase points even on a 1-phase
        # inverter. In that case detect topology from the AC voltage channels:
        # L1 live with L2/L3 both at zero is the characteristic 1-phase shape
        # in the actual telemetry response. If the values are ambiguous (e.g.
        # inverter/grid offline), retain auto rather than guessing.
        model_text = " ".join(
            str(entry.data.get(k, ""))
            for k in ("model", "product_name", "device_name")
        ).upper()
        if any(token in model_text for token in ("1P", "SINGLE PHASE", "SINGLE-PHASE")):
            phase_type = "single_phase"
        elif any(token in model_text for token in ("3P", "THREE PHASE", "THREE-PHASE")):
            phase_type = "three_phase"
        else:
            raw_now = (coordinator.data or {}).get("raw_data", {})
            try:
                l1 = float(raw_now.get("ACVoltageRUA", 0) or 0)
                l2 = float(raw_now.get("ACVoltageSVB", 0) or 0)
                l3 = float(raw_now.get("ACVoltageTWC", 0) or 0)
            except (TypeError, ValueError):
                l1 = l2 = l3 = 0
            if l1 >= 50 and l2 < 5 and l3 < 5:
                phase_type = "single_phase"
            elif l1 >= 50 and l2 >= 50 and l3 >= 50:
                phase_type = "three_phase"

    phase_specific_keys = {
        "ACVoltageSVB", "ACVoltageTWC", "ACCurrentSVB", "ACCurrentTWC",
        "ABLineVoltage", "BCLineVoltage", "ACLineVoltage",
    }
    if phase_type == "single_phase":
        # Remove any previously-created secondary-phase and line-voltage
        # entities. entity_registry_enabled_default does not change the state
        # of entities already registered by an older integration version.
        for key in phase_specific_keys:
            entity_id = entity_registry.async_get_entity_id(
                "sensor", DOMAIN, f"{sn}_{_slug(key)}"
            )
            if entity_id:
                entity_registry.async_remove(entity_id)

    def add_discovered_entities() -> None:
        raw = (coordinator.data or {}).get("raw_data", {})
        new_keys = [
            key for key in raw
            if key not in added
            and _is_supported_measurement(key)
            and not (phase_type == "single_phase" and key in phase_specific_keys)
        ]
        if new_keys:
            added.update(new_keys)
            async_add_entities([
                DeyeMeasurementSensor(coordinator, sn, key, device_info, phase_type)
                for key in new_keys
            ])

    add_discovered_entities()
    remove_listener = coordinator.async_add_listener(add_discovered_entities)
    entry.async_on_unload(remove_listener)


class DeyeMeasurementSensor(CoordinatorEntity, SensorEntity):
    """A sensor for a supported measurement actually returned by the API."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, device_sn: str, key: str, device_info: DeviceInfo, phase_type: str = "auto"):
        super().__init__(coordinator)
        self._key = key
        self._phase_type = phase_type
        self._attr_name = _friendly_name(key)
        self._attr_unique_id = f"{device_sn}_{LEGACY_IDS.get(key, _slug(key))}"
        self._attr_device_info = device_info
        raw_unit = (coordinator.data or {}).get("raw_units", {}).get(key)
        unit = UNIT_MAP.get(raw_unit, raw_unit)
        if unit:
            self._attr_native_unit_of_measurement = unit
        device_class, state_class = self._classes(key, unit)
        if device_class:
            self._attr_device_class = device_class
        if state_class:
            self._attr_state_class = state_class
        self._attr_icon = ICON_MAP.get(key)
        if "PV" in key and key not in ICON_MAP:
            self._attr_icon = "mdi:solar-power"
        if unit in ("kWh", "Wh"):
            self._attr_suggested_display_precision = 2
        elif unit in ("V", "A", "°C"):
            self._attr_suggested_display_precision = 2
        elif unit == "W":
            self._attr_suggested_display_precision = 0
        # PV2-PV8 and unused AC phases are present in the API but zero on
        # this single-phase installation; keep them available but disabled.
        self._attr_entity_registry_enabled_default = not self._is_inactive_channel(key, phase_type)

    @staticmethod
    def _is_inactive_channel(key: str, phase_type: str = "auto") -> bool:
        match = re.search(r"PV(\d+)$", key)
        if match and int(match.group(1)) > 1:
            return True
        if phase_type == "single_phase":
            return key in {
                "ACVoltageSVB", "ACVoltageTWC", "ACCurrentSVB", "ACCurrentTWC",
                "ABLineVoltage", "BCLineVoltage", "ACLineVoltage",
            }
        if phase_type == "three_phase":
            return False
        # Unknown model: keep all phase measurements available, but leave
        # secondary channels disabled until the user confirms the topology.
        return key in {
            "ACVoltageSVB", "ACVoltageTWC", "ACCurrentSVB", "ACCurrentTWC",
            "ABLineVoltage", "BCLineVoltage", "ACLineVoltage",
        }

    @staticmethod
    def _classes(key: str, unit: str | None):
        lower = key.lower()
        # Classify by the physical unit first. A power measurement in W
        # must never be assigned the ENERGY device class.
        if unit in ("kWh", "Wh"):
            return SensorDeviceClass.ENERGY, SensorStateClass.TOTAL_INCREASING
        if unit in ("W", "kW"):
            return SensorDeviceClass.POWER, SensorStateClass.MEASUREMENT
        if "production" in lower:
            return SensorDeviceClass.ENERGY, SensorStateClass.TOTAL_INCREASING
        if "power" in lower:
            return SensorDeviceClass.POWER, SensorStateClass.MEASUREMENT
        if unit == "V" or "voltage" in lower:
            return SensorDeviceClass.VOLTAGE, SensorStateClass.MEASUREMENT
        if unit == "A" or "current" in lower:
            return SensorDeviceClass.CURRENT, SensorStateClass.MEASUREMENT
        if unit == "Hz" or "frequency" in lower:
            return SensorDeviceClass.FREQUENCY, SensorStateClass.MEASUREMENT
        if unit == "°C" or "temperature" in lower:
            return SensorDeviceClass.TEMPERATURE, SensorStateClass.MEASUREMENT
        return None, None

    @property
    def available(self) -> bool:
        return super().available and self._key in (self.coordinator.data or {}).get("raw_data", {})

    @property
    def native_value(self):
        raw = (self.coordinator.data or {}).get("raw_data", {})
        value = raw.get(self._key)
        if value is None:
            return None
        unit = (self.coordinator.data or {}).get("raw_units", {}).get(self._key)
        try:
            numeric = float(value)
            if unit in ("℃", "°C") and numeric <= -99:
                return None
            return numeric
        except (TypeError, ValueError):
            return str(value)


class DeyeLastSuccessfulUpdateSensor(CoordinatorEntity, SensorEntity):
    """Timestamp of the most recent successful cloud telemetry poll."""

    _attr_has_entity_name = True
    _attr_name = "Last Successful Update"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:clock-check-outline"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, device_sn: str, device_info: DeviceInfo):
        super().__init__(coordinator)
        self._attr_unique_id = f"{device_sn}_last_successful_update"
        self._attr_device_info = device_info

    @property
    def available(self) -> bool:
        return self.coordinator.last_successful_update is not None

    @property
    def native_value(self):
        return self.coordinator.last_successful_update


