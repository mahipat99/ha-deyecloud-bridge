from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorDeviceClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    DOMAIN, CONF_DEVICE_SN, CONF_REFRESH_INTERVAL, DEFAULT_REFRESH_INTERVAL,
)
from .coordinator import DeyeCoordinator


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: DeyeCoordinator = hass.data[DOMAIN][entry.entry_id]
    device_info = DeviceInfo(
        identifiers={(DOMAIN, entry.data[CONF_DEVICE_SN])},
        name="Deye Inverter", manufacturer="Deye",
        model=entry.data.get(CONF_DEVICE_SN, ""),
    )
    # Remove the retired Telemetry Stale entity from older installations.
    from homeassistant.helpers import entity_registry as er
    registry = er.async_get(hass)
    stale_entity_id = registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{entry.data[CONF_DEVICE_SN]}_telemetry_stale"
    )
    if stale_entity_id:
        registry.async_remove(stale_entity_id)

    entities = []
    if "GridStatus" in (coordinator.data or {}).get("raw_data", {}):
        entities.append(DeyeGridConnectedSensor(coordinator, entry))
    async_add_entities(entities)


class DeyeGridConnectedSensor(CoordinatorEntity, BinarySensorEntity):
    """Whether the inverter reports that the grid is connected."""

    _attr_has_entity_name = True
    _attr_name = "Grid Connected"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_icon = "mdi:transmission-tower"

    def __init__(self, coordinator: DeyeCoordinator, entry: ConfigEntry):
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.data[CONF_DEVICE_SN]}_grid_connected"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.data[CONF_DEVICE_SN])},
            name="Deye Inverter", manufacturer="Deye",
            model=entry.data.get(CONF_DEVICE_SN, ""),
        )

    @property
    def is_on(self) -> bool | None:
        raw = (self.coordinator.data or {}).get("raw_data", {})
        status = raw.get("GridStatus")
        if status is None:
            return None
        normalized = str(status).strip().lower()
        if normalized in {"grid connected", "connected", "on", "1", "true"}:
            return True
        if normalized in {"grid disconnected", "disconnected", "off", "0", "false"}:
            return False
        return None


