"""Deye Cloud API client — stdlib only, no external dependencies."""
import hashlib
import json
import time
from urllib import request, error

from .const import SERVERS, DEFAULT_SERVER, TOKEN_TTL, DEFAULT_RATED_POWER


class DeyeApiError(Exception):
    pass


class DeyeCloudClient:
    def __init__(self, app_id, app_secret, email, password, device_sn="",
                 rated_power=DEFAULT_RATED_POWER, server=DEFAULT_SERVER):
        self._app_id       = app_id
        self._app_secret   = app_secret
        self._email        = email
        self._password     = password
        self.device_sn     = device_sn
        self._rated_power  = int(rated_power)
        self._base_url     = SERVERS.get(server, SERVERS[DEFAULT_SERVER])
        self._token        = None
        self._token_expires = 0

    # ── HTTP ──────────────────────────────────────────────────────────────────

    def _post(self, path, payload, auth=True):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = f"bearer {self._get_token()}"
        req = request.Request(
            f"{self._base_url}{path}",
            data=json.dumps(payload).encode(),
            headers=headers,
            method="POST",
        )
        try:
            with request.urlopen(req, timeout=20) as response:
                body = response.read().decode("utf-8")
        except error.HTTPError as err:
            # Do not include response bodies: some services echo request details.
            raise DeyeApiError(f"HTTP error {err.code} while contacting Deye Cloud") from err
        except (error.URLError, TimeoutError, OSError, UnicodeDecodeError) as err:
            raise DeyeApiError("Network error or invalid text response from Deye Cloud") from err

        try:
            payload = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError) as err:
            raise DeyeApiError("Deye Cloud returned an invalid JSON response") from err
        if not isinstance(payload, dict):
            raise DeyeApiError("Deye Cloud returned an unexpected response format")
        return payload

    # ── Auth ──────────────────────────────────────────────────────────────────

    def _get_token(self):
        if self._token and time.time() < self._token_expires - 60:
            return self._token
        pwd_hash = hashlib.sha256(self._password.encode()).hexdigest()
        resp = self._post(
            f"/account/token?appId={self._app_id}",
            {"appSecret": self._app_secret, "email": self._email,
             "password": pwd_hash, "companyId": "0"},
            auth=False,
        )
        if not resp.get("success"):
            raise DeyeApiError(f"Auth failed: {resp.get('msg')}")
        self._token = resp["accessToken"]
        self._token_expires = time.time() + TOKEN_TTL
        return self._token

    # ── Discovery ─────────────────────────────────────────────────────────────

    def list_stations(self) -> list[dict]:
        resp = self._post("/station/list", {"page": 1, "size": 100})
        if not resp.get("success"):
            raise DeyeApiError(f"Station list failed: {resp.get('msg')}")
        stations = resp.get("stationList") or resp.get("infos") or []
        return [
            {"id": str(s.get("id") or s.get("stationId", "")),
             "name": s.get("name") or s.get("stationName") or str(s.get("id", ""))}
            for s in stations
        ]

    def list_devices(self, station_id: str) -> list[dict]:
        resp = self._post("/station/device", {"page": 1, "size": 100,
                                               "stationIds": [station_id]})
        if not resp.get("success"):
            raise DeyeApiError(f"Device list failed: {resp.get('msg')}")
        devices = (resp.get("deviceListItems")
                   or resp.get("infos")
                   or resp.get("deviceList")
                   or [])
        return [
            {
                "sn": d.get("deviceSn") or d.get("sn", ""),
                "name": d.get("deviceName") or d.get("name") or d.get("deviceSn", ""),
                # Keep the device type: station/device discovery can include
                # both the data logger (COLLECTOR) and the actual INVERTER.
                "device_type": (d.get("deviceType") or d.get("deviceTypeName") or "").upper(),
                "product_id": d.get("productId"),
                "device_id": d.get("deviceId"),
                "connect_status": d.get("connectStatus"),
            }
            for d in devices
            if (d.get("deviceSn") or d.get("sn"))
        ]

    # ── Read ──────────────────────────────────────────────────────────────────

    def read(self) -> dict:
        """Read the inverter's latest telemetry and preserve the complete API payload."""
        resp = self._post("/device/latest", {"deviceList": [self.device_sn]})
        if not resp.get("success"):
            raise DeyeApiError(f"Read failed: {resp.get('msg')}")

        devices = resp.get("deviceDataList") or []
        # Never fall back to the first returned device: that can silently bind
        # telemetry from a logger or a different inverter to this config entry.
        device = next(
            (item for item in devices if str(item.get("deviceSn", "")) == str(self.device_sn)),
            None,
        )
        if device is None:
            raise DeyeApiError(
                "The API returned no telemetry for the selected inverter. "
                "Confirm that the selected serial number is an INVERTER, not its data logger."
            )

        data_list = device.get("dataList") or []
        if not isinstance(data_list, list) or not data_list:
            raise DeyeApiError("The selected inverter returned no measurement points")
        raw = {item["key"]: item.get("value") for item in data_list if isinstance(item, dict) and item.get("key")}
        if not raw:
            raise DeyeApiError("The selected inverter returned no usable measurement points")
        units = {item["key"]: item.get("unit") for item in data_list if item.get("key")}

        # RatedPower is a telemetry point, so it is the authoritative limit for
        # the Max Sell Power control and TOU slot power. Keep the old fallback
        # only for models whose API does not publish it.
        try:
            if raw.get("RatedPower") not in (None, ""):
                self._rated_power = int(float(raw["RatedPower"]))
        except (TypeError, ValueError):
            pass

        result = {
            "raw_data": raw,
            "raw_units": units,
            "measure_points": list(raw),
            "device_type": device.get("deviceType"),
            "product_id": device.get("productId"),
            "collection_time": device.get("collectionTime"),
            "rated_power": self._rated_power if "RatedPower" in raw else None,
            "api_code": resp.get("code"),
            "api_message": resp.get("msg"),
            "api_request_id": resp.get("requestId"),
        }

        # Backward-compatible normalized fields are added only when the source
        # measurement exists. Missing battery/grid points must never become fake 0s.
        aliases = {
            "house_load": "TotalConsumptionPower",
            "grid_power": "TotalGridPower",
            "daily_solar": "DailyActiveProduction",
            "total_solar": "TotalActiveProduction",
            "total_grid_import": "TotalEnergyPurchased",
            "total_grid_export": "TotalGridFeedIn",
            "inverter_temp": "DCACTemperature",
            "ac_output_power": "TotalActiveACOutputPower",
            "ac_output_frequency": "ACOutputFrequencyR",
            "grid_status": "GridStatus",
        }
        for normalized, source in aliases.items():
            if source in raw:
                value = raw[source]
                try:
                    value = float(value)
                except (TypeError, ValueError):
                    pass
                result[normalized] = value

        return result

    def read_system(self) -> dict:
        """Work mode + max sell power (/config/system) — not in telemetry."""
        resp = self._post("/config/system", {"deviceSn": self.device_sn})
        if not resp.get("success"):
            raise DeyeApiError(f"Read system failed: {resp.get('msg')}")
        return {
            "work_mode":      resp.get("systemWorkMode", "UNKNOWN"),
            "max_sell_power": int(resp.get("maxSellPower", 0)),
        }

    def read_tou(self) -> dict:
        """Read TOU config and return the active charge window."""
        resp = self._post("/config/tou", {"deviceSn": self.device_sn})
        if not resp.get("success"):
            raise DeyeApiError(f"Read TOU failed: {resp.get('msg')}")

        items = resp.get("timeUseSettingItems", [])

        def fmt(hhmm: str) -> str:
            return f"{hhmm[:2]}:{hhmm[2:]}"

        charge_idx = next((i for i, s in enumerate(items) if s.get("enableGridCharge")), None)
        if charge_idx is not None and charge_idx + 1 < len(items):
            charge = items[charge_idx]
            end    = items[charge_idx + 1]
            return {
                "charge_start":  fmt(charge.get("time", "1105")),
                "charge_end":    fmt(end.get("time", "1355")),
                "charge_soc":    int(charge.get("soc", 100)),
                "discharge_soc": int(items[0].get("soc", 6)),
            }

        return {"charge_start": "11:00", "charge_end": "14:00",
                "charge_soc": 100, "discharge_soc": 6}

    # ── Control ───────────────────────────────────────────────────────────────

    def set_work_mode(self, mode: str) -> None:
        resp = self._post("/order/sys/workMode/update",
                          {"deviceSn": self.device_sn, "workMode": mode})
        if not resp.get("success"):
            raise DeyeApiError(f"Set mode failed: {resp.get('msg')}")

    def set_max_sell_power(self, power_w: int) -> None:
        resp = self._post("/order/sys/power/update", {
            "deviceSn":  self.device_sn,
            "powerType": "MAX_SELL_POWER",
            "value":     int(power_w),
        })
        if not (resp.get("success", False) or resp.get("status") == 666):
            raise DeyeApiError(f"Set max sell power failed: {resp.get('msg', resp)}")

    def set_tou(self, charge_start: str, charge_end: str,
                charge_soc: int, discharge_soc: int) -> None:
        """Write 3-window TOU. Times are 'HH:MM', snapped to 5-min boundary."""
        def snap(hhmm: str) -> str:
            h = int(hhmm[:2])
            m = int(hhmm[3:] if ":" in hhmm else hhmm[2:])
            return f"{h:02d}:{(m // 5) * 5:02d}"

        def slot(t, grid_charge, soc):
            return {"time": t, "enableGridCharge": grid_charge,
                    "enableGeneration": False, "power": self._rated_power, "soc": int(soc)}

        slots = [
            slot("00:00",          False, discharge_soc),
            slot(snap(charge_start), True,  charge_soc),
            slot(snap(charge_end),   False, discharge_soc),
            slot("00:00",          False, discharge_soc),
            slot("00:00",          False, discharge_soc),
            slot("00:00",          False, discharge_soc),
        ]
        resp = self._post("/order/sys/tou/update",
                          {"deviceSn": self.device_sn, "timeUseSettingItems": slots})
        if not (resp.get("success", False) or resp.get("status") == 666):
            raise DeyeApiError(f"Set TOU failed: {resp.get('msg', resp)}")
