"""Coordinator for reliable Deye Cloud inverter telemetry."""
from datetime import datetime, timezone
import logging

from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import DeyeCloudClient, DeyeApiError
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


class DeyeCoordinator(DataUpdateCoordinator):
    """Poll inverter telemetry and retain the last successful update time."""

    def __init__(self, hass, client: DeyeCloudClient):
        super().__init__(hass, _LOGGER, name=DOMAIN, update_interval=None)
        self.client = client
        self.last_successful_update: datetime | None = None
        self.last_telemetry_time: datetime | None = None
        self.last_error: str | None = None
        self.consecutive_failures = 0

    async def _async_update_data(self) -> dict:
        try:
            data = await self.hass.async_add_executor_job(self.client.read)
            if not isinstance(data, dict) or not data.get("raw_data"):
                raise DeyeApiError("The API returned an empty or invalid telemetry payload")
        except DeyeApiError as err:
            self.consecutive_failures += 1
            self.last_error = str(err)
            raise UpdateFailed(str(err)) from err
        except Exception as err:  # Keep transient transport/parser errors inside HA's retry lifecycle.
            self.consecutive_failures += 1
            self.last_error = type(err).__name__
            _LOGGER.exception("Unexpected error while updating Deye Cloud telemetry")
            raise UpdateFailed("Unexpected error while retrieving inverter telemetry") from err

        self.last_successful_update = datetime.now(timezone.utc)
        self.last_telemetry_time = self._parse_collection_time(
            data.get("collection_time")
        ) or self.last_successful_update
        self.last_error = None
        self.consecutive_failures = 0
        return data

    @staticmethod
    def _parse_collection_time(value) -> datetime | None:
        """Parse Deye collectionTime (Unix seconds/milliseconds or ISO text)."""
        if value in (None, ""):
            return None
        try:
            numeric = float(value)
            if numeric > 100_000_000_000:
                numeric /= 1000
            return datetime.fromtimestamp(numeric, timezone.utc)
        except (TypeError, ValueError, OverflowError, OSError):
            pass
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc)
        except (TypeError, ValueError):
            return None
