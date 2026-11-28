"""Safe diagnostic export for Deye Cloud support."""
from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import (
    CONF_APP_ID,
    CONF_APP_SECRET,
    CONF_EMAIL,
    CONF_PASSWORD,
    CONF_DEVICE_SN,
    DOMAIN,
)

TO_REDACT = {
    CONF_APP_ID,
    CONF_APP_SECRET,
    CONF_EMAIL,
    CONF_PASSWORD,
    CONF_DEVICE_SN,
    "deviceSn",
    "stationId",
    "station_id",
    "device_id",
}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    data = coordinator.data or {}
    return async_redact_data(
        {
            "entry": {"data": dict(entry.data), "options": dict(entry.options)},
            "telemetry": {
                "device_type": data.get("device_type"),
                "product_id": data.get("product_id"),
                "collection_time": data.get("collection_time"),
                "rated_power": data.get("rated_power"),
                "measure_points": data.get("measure_points", []),
                "raw_data": data.get("raw_data", {}),
                "raw_units": data.get("raw_units", {}),
            },
            "normalized_data_keys": sorted(
                key for key in data if key not in {"raw_data", "raw_units"}
            ),
            "last_update_success": coordinator.last_update_success,
        },
        TO_REDACT,
    )
