"""Room persistence layer for RoomMind."""

from __future__ import annotations

import copy
import logging

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import (
    DEFAULT_CO2_THRESHOLD,
    DEFAULT_COMFORT_COOL,
    DEFAULT_COMFORT_HEAT,
    DEFAULT_COVERS_OUTDOOR_MIN_TEMP,
    DEFAULT_ECO_COOL,
    DEFAULT_ECO_HEAT,
    DEFAULT_HEAT_SOURCE_AC_MIN_OUTDOOR,
    DEFAULT_HEAT_SOURCE_OUTDOOR_THRESHOLD,
    DEFAULT_HEAT_SOURCE_PRIMARY_DELTA,
    DEFAULT_OCCUPANCY_ECO_DELAY_MINUTES,
    DEFAULT_OVERRIDE_DURATION_MINUTES,
    DEFAULT_ROOM_FAN_MODE,
    DOMAIN,
    OVERRIDE_DURATION_SCHEDULE,
)
from .sites import (
    DEFAULT_SITE_ID,
    SITE_SCOPED_SETTING_KEYS,
    SiteValidationError,
    default_site,
    resolved_site_id,
    validate_site,
    validate_site_id,
)
from .utils.device_utils import (
    devices_to_legacy,
    ensure_room_has_devices,
    get_room_heating_system_type,
    legacy_to_devices,
    migrate_heat_pump_devices,
)

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
STORAGE_KEY = DOMAIN


def _migrate_room_temps(room: dict) -> dict:
    """Migrate legacy single comfort/eco temps to split heat/cool fields.

    In a cool_only room the single value is the cooling target.
    """
    cool_only = room.get("climate_mode") == "cool_only"
    if "comfort_heat" not in room:
        room["comfort_heat"] = room.get("comfort_temp", DEFAULT_COMFORT_HEAT)
    if "comfort_cool" not in room:
        room["comfort_cool"] = room.get("comfort_temp", DEFAULT_COMFORT_COOL) if cool_only else DEFAULT_COMFORT_COOL
    if "eco_heat" not in room:
        room["eco_heat"] = room.get("eco_temp", DEFAULT_ECO_HEAT)
    if "eco_cool" not in room:
        room["eco_cool"] = room.get("eco_temp", DEFAULT_ECO_COOL) if cool_only else DEFAULT_ECO_COOL
    return room


def _single_temps_to_cool_side(target: dict, config: dict, climate_mode: str) -> None:
    """A legacy/API caller that sends only comfort_temp/eco_temp to a cool_only room means the cooling target."""
    if climate_mode != "cool_only":
        return
    if "comfort_temp" in config and "comfort_cool" not in config:
        target["comfort_cool"] = config["comfort_temp"]
    if "eco_temp" in config and "eco_cool" not in config:
        target["eco_cool"] = config["eco_temp"]


def _migrate_override_fields(room: dict) -> dict:
    """Migrate legacy single override_temp to split override_heat/override_cool."""
    if "override_temp" not in room:
        return room
    legacy = room.pop("override_temp")
    if legacy is None or room.get("override_heat") is not None or room.get("override_cool") is not None:
        return room
    climate_mode = room.get("climate_mode", "auto")
    legacy = float(legacy)
    if climate_mode == "cool_only":
        room["override_heat"] = None
        room["override_cool"] = legacy
    elif climate_mode == "heat_only":
        room["override_heat"] = legacy
        room["override_cool"] = None
    else:
        room["override_heat"] = legacy
        room["override_cool"] = max(legacy, room.get("comfort_cool", DEFAULT_COMFORT_COOL))
    return room


def _migrate_room(room: dict) -> dict:
    """Apply all read-time migrations (safety net)."""
    _migrate_room_temps(room)
    _migrate_override_fields(room)
    migrate_heat_pump_devices(room.get("devices", []))
    ensure_room_has_devices(room)
    return room


_ORPHAN_SETTINGS_KEYS = ("heating_threshold", "cooling_threshold")


class RoomMindStore:
    """Manage room configuration storage for RoomMind."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialise the store."""
        self._hass = hass
        self._store: Store[dict] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self._data: dict[str, dict] = {}
        self._settings: dict = {}
        self._thermal_data: dict = {}

    async def async_load(self) -> None:
        """Load room data from the HA store."""
        stored = await self._store.async_load()
        if stored and "rooms" in stored:
            self._data = stored["rooms"]
        else:
            self._data = {}

        self._settings = stored.get("settings", {}) if stored else {}
        self._thermal_data = stored.get("thermal_data", {}) if stored else {}

        # One-time migrations (combined into single pass + single save)
        sites_migrated = False
        if not isinstance(self._settings.get("sites"), dict) or not self._settings["sites"]:
            site = default_site(self._hass, self._settings)
            self._settings["sites"] = {DEFAULT_SITE_ID: site}
            self._settings["default_site_id"] = DEFAULT_SITE_ID
            self._settings["site_order"] = [DEFAULT_SITE_ID]
            sites_migrated = True

        sites: dict[str, dict] = self._settings["sites"]
        validated_sites: dict[str, dict] = {}
        for site_id, raw in sites.items():
            validated = validate_site(site_id, raw)
            validated_sites[site_id] = validated
            if validated != raw:
                sites_migrated = True
        self._settings["sites"] = validated_sites
        default_id = self._settings.get("default_site_id")
        if default_id not in validated_sites:
            default_id = next(iter(validated_sites))
            self._settings["default_site_id"] = default_id
            sites_migrated = True
        order = [site_id for site_id in self._settings.get("site_order", []) if site_id in validated_sites]
        order.extend(site_id for site_id in validated_sites if site_id not in order)
        if order != self._settings.get("site_order"):
            self._settings["site_order"] = order
            sites_migrated = True

        device_migrated = 0
        hp_migrated = 0
        override_migrated = 0
        for room in self._data.values():
            site_id = resolved_site_id(room, self._settings)
            if site_id not in validated_sites:
                site_id = default_id
            if room.get("site_id") != site_id:
                room["site_id"] = site_id
                sites_migrated = True
            if "devices" not in room:
                ensure_room_has_devices(room)
                device_migrated += 1
            if migrate_heat_pump_devices(room.get("devices", [])):
                t, a = devices_to_legacy(room["devices"])
                room["thermostats"] = t
                room["acs"] = a
                hp_migrated += 1
            if "override_temp" in room:
                _migrate_room_temps(room)
                _migrate_override_fields(room)
                override_migrated += 1
        orphan_settings_removed = [k for k in _ORPHAN_SETTINGS_KEYS if self._settings.pop(k, None) is not None]
        if sites_migrated or device_migrated or hp_migrated or override_migrated or orphan_settings_removed:
            await self._async_save()
        if sites_migrated:
            _LOGGER.info("Migrated RoomMind configuration to site-aware storage")
        if device_migrated:
            _LOGGER.info("Migrated %d room(s) to unified device model", device_migrated)
        if hp_migrated:
            _LOGGER.info("Migrated %d room(s) from heat_pump to ac device type", hp_migrated)
        if override_migrated:
            _LOGGER.info("Migrated %d room(s) to split override heat/cool", override_migrated)
        if orphan_settings_removed:
            _LOGGER.info("Removed orphan setting(s): %s", ", ".join(orphan_settings_removed))

    async def _async_save(self) -> None:
        """Persist current room data to the HA store."""
        await self._store.async_save(
            {"rooms": self._data, "settings": self._settings, "thermal_data": self._thermal_data}
        )

    def get_rooms(self) -> dict[str, dict]:
        """Return a deep copy of all rooms (with migration applied)."""
        rooms = copy.deepcopy(dict(self._data))
        for room in rooms.values():
            _migrate_room(room)
        return rooms

    def get_room(self, area_id: str) -> dict | None:
        """Return a deep copy of a single room by area ID, or None if not found."""
        room = self._data.get(area_id)
        if room is None:
            return None
        result = copy.deepcopy(room)
        _migrate_room(result)
        return result

    def get_settings(self) -> dict:
        """Return a deep copy of global settings."""
        settings = copy.deepcopy(dict(self._settings))
        settings.pop("sites", None)
        settings.pop("site_order", None)
        settings.pop("default_site_id", None)
        return settings

    def get_sites(self) -> dict[str, dict]:
        """Return sites in configured display order."""
        sites = self._settings.get("sites", {})
        ordered = self._settings.get("site_order", [])
        return copy.deepcopy({site_id: sites[site_id] for site_id in ordered if site_id in sites})

    def get_site(self, site_id: str) -> dict | None:
        """Return one site, or None when unknown."""
        site = self._settings.get("sites", {}).get(site_id)
        return copy.deepcopy(site) if site is not None else None

    def get_default_site_id(self) -> str:
        """Return the configured default site ID."""
        return str(self._settings.get("default_site_id", DEFAULT_SITE_ID))

    def get_room_site_id(self, room: dict) -> str:
        """Return the valid site owning a room."""
        site_id = resolved_site_id(room, self._settings)
        return site_id if site_id in self._settings.get("sites", {}) else self.get_default_site_id()

    async def async_save_settings(self, changes: dict) -> dict:
        """Merge changes into global settings and persist."""
        self._settings.update(changes)
        # Existing clients edit the default site's legacy aliases. Keep both
        # representations synchronized during the compatibility period.
        scoped = {key: changes[key] for key in SITE_SCOPED_SETTING_KEYS if key in changes}
        if scoped:
            default_id = self.get_default_site_id()
            sites = self._settings.get("sites", {})
            if default_id in sites:
                sites[default_id].update(scoped)
        await self._async_save()
        return self.get_settings()

    async def async_save_site(self, site_id: str, config: dict, *, make_default: bool = False) -> dict:
        """Create or replace a validated site atomically."""
        validate_site_id(site_id)
        current = self.get_site(site_id) or {}
        candidate = validate_site(site_id, {**current, **config, "site_id": site_id})
        source_ids = {source["id"] for source in candidate.get("energy_sources", [])}
        invalid_refs: list[str] = []
        for area_id, room in self._data.items():
            if self.get_room_site_id(room) != site_id:
                continue
            room_source = room.get("energy_source_id")
            if room_source and room_source not in source_ids:
                invalid_refs.append(f"{area_id} (room: {room_source})")
            invalid_refs.extend(
                f"{area_id} ({device.get('entity_id', 'device')}: {device['energy_source_id']})"
                for device in room.get("devices", [])
                if device.get("energy_source_id") and device["energy_source_id"] not in source_ids
            )
        if invalid_refs:
            raise SiteValidationError(
                "Energy source is still used by rooms or devices: " + ", ".join(sorted(invalid_refs))
            )
        new_settings = copy.deepcopy(self._settings)
        sites = new_settings.setdefault("sites", {})
        sites[site_id] = candidate
        order = new_settings.setdefault("site_order", [])
        if site_id not in order:
            order.append(site_id)
        if make_default:
            new_settings["default_site_id"] = site_id
        if new_settings.get("default_site_id") == site_id:
            for key in SITE_SCOPED_SETTING_KEYS:
                if key in candidate:
                    new_settings[key] = copy.deepcopy(candidate[key])
        await self._store.async_save(
            {"rooms": self._data, "settings": new_settings, "thermal_data": self._thermal_data}
        )
        self._settings = new_settings
        return copy.deepcopy(candidate)

    async def async_delete_site(self, site_id: str) -> None:
        """Delete an unreferenced non-default site without cascading changes."""
        validate_site_id(site_id)
        sites = self._settings.get("sites", {})
        if site_id not in sites:
            raise KeyError(site_id)
        if site_id == self.get_default_site_id():
            raise SiteValidationError("The default site cannot be deleted")
        room_refs = [area_id for area_id, room in self._data.items() if self.get_room_site_id(room) == site_id]
        if room_refs:
            raise SiteValidationError(f"Site is used by rooms: {', '.join(sorted(room_refs))}")
        new_settings = copy.deepcopy(self._settings)
        del new_settings["sites"][site_id]
        new_settings["site_order"] = [value for value in new_settings.get("site_order", []) if value != site_id]
        await self._store.async_save(
            {"rooms": self._data, "settings": new_settings, "thermal_data": self._thermal_data}
        )
        self._settings = new_settings

    async def async_reorder_sites(self, site_order: list[str]) -> None:
        """Persist a complete, duplicate-free site order."""
        sites = set(self._settings.get("sites", {}))
        if len(site_order) != len(set(site_order)) or set(site_order) != sites:
            raise SiteValidationError("site_order must contain every site exactly once")
        new_settings = copy.deepcopy(self._settings)
        new_settings["site_order"] = list(site_order)
        await self._store.async_save(
            {"rooms": self._data, "settings": new_settings, "thermal_data": self._thermal_data}
        )
        self._settings = new_settings

    def get_thermal_data(self) -> dict:
        """Return a deep copy of thermal learning data."""
        return copy.deepcopy(dict(self._thermal_data))

    async def async_save_thermal_data(self, data: dict) -> None:
        """Replace thermal learning data and persist."""
        self._thermal_data = data
        await self._async_save()

    async def async_clear_thermal_data_room(self, area_id: str) -> None:
        """Clear thermal learning data for a single room."""
        self._thermal_data.pop(area_id, None)
        await self._async_save()

    async def async_clear_all_thermal_data(self) -> None:
        """Clear all thermal learning data."""
        self._thermal_data = {}
        await self._async_save()

    @staticmethod
    def _sync_devices(room: dict, config: dict) -> None:
        """Bidirectional sync between devices[] and legacy thermostats/acs fields.

        Used for the UPDATE path only. Presence check (not truthiness) on
        ``"devices" in config`` so that sending ``devices=[]`` still triggers
        the devices→legacy sync.
        """
        if "devices" in config:
            # New frontend: devices is source of truth -> regenerate legacy.
            # Also derive heating_system_type from devices (ignore any sent value).
            t, a = devices_to_legacy(room["devices"])
            room["thermostats"] = t
            room["acs"] = a
            room["heating_system_type"] = get_room_heating_system_type(room["devices"])
        elif "thermostats" in config or "acs" in config:
            # Old frontend: legacy is source of truth -> regenerate devices
            room["devices"] = legacy_to_devices(
                room.get("thermostats", []),
                room.get("acs", []),
                room.get("heating_system_type", ""),
            )

    def _merge_room(self, area_id: str, config: dict) -> dict:
        """Merge config changes into an existing room."""
        existing = self._data[area_id]
        for key, value in config.items():
            if key != "area_id":
                existing[key] = value
        # Sync legacy fields from split fields for backward compat
        if "comfort_heat" in config:
            existing["comfort_temp"] = config["comfort_heat"]
        if "eco_heat" in config:
            existing["eco_temp"] = config["eco_heat"]
        # Reverse-sync: legacy callers sending only comfort_temp/eco_temp
        if "comfort_temp" in config and "comfort_heat" not in config:
            existing["comfort_heat"] = config["comfort_temp"]
        if "eco_temp" in config and "eco_heat" not in config:
            existing["eco_heat"] = config["eco_temp"]
        _single_temps_to_cool_side(existing, config, existing.get("climate_mode", "auto"))
        # Directional device sync
        self._sync_devices(existing, config)
        return existing

    def _create_room(self, area_id: str, config: dict) -> dict:
        """Create a new room with defaults and device sync."""
        # Derive split fields from legacy if needed
        comfort_heat = config.get("comfort_heat", config.get("comfort_temp", DEFAULT_COMFORT_HEAT))
        eco_heat = config.get("eco_heat", config.get("eco_temp", DEFAULT_ECO_HEAT))
        room = {
            "area_id": area_id,
            "site_id": config.get("site_id", self.get_default_site_id()),
            "energy_source_id": config.get("energy_source_id", ""),
            "devices": config.get("devices", []),
            "temperature_sensor": config.get("temperature_sensor", ""),
            "humidity_sensor": config.get("humidity_sensor", ""),
            "occupancy_sensors": config.get("occupancy_sensors", []),
            "occupancy_eco_enabled": config.get("occupancy_eco_enabled", False),
            "occupancy_eco_delay": config.get("occupancy_eco_delay", DEFAULT_OCCUPANCY_ECO_DELAY_MINUTES),
            "preheat_enabled": config.get("preheat_enabled", True),
            "price_shift": config.get("price_shift", 0.0),
            "follow_device_setpoint": config.get("follow_device_setpoint", False),
            "climate_mode": config.get("climate_mode", "auto"),
            "schedules": config.get("schedules", []),
            "schedule_selector_entity": config.get("schedule_selector_entity", ""),
            "window_sensors": config.get("window_sensors", []),
            "window_open_delay": config.get("window_open_delay", 0),
            "window_close_delay": config.get("window_close_delay", 0),
            "comfort_temp": comfort_heat,
            "eco_temp": eco_heat,
            "comfort_heat": comfort_heat,
            "comfort_cool": config.get("comfort_cool", DEFAULT_COMFORT_COOL),
            "eco_heat": eco_heat,
            "eco_cool": config.get("eco_cool", DEFAULT_ECO_COOL),
            # Nobody home with presence_away_action "away"; None = eco
            "away_heat": config.get("away_heat"),
            "away_cool": config.get("away_cool"),
            "presence_persons": config.get("presence_persons", []),
            "display_name": config.get("display_name", ""),
            "heating_system_type": config.get("heating_system_type", ""),
            "covers": config.get("covers", []),
            "covers_auto_enabled": config.get("covers_auto_enabled", False),
            "covers_deploy_threshold": config.get("covers_deploy_threshold", 1.5),
            "covers_min_position": config.get("covers_min_position", 0),
            "covers_outdoor_min_temp": config.get("covers_outdoor_min_temp", DEFAULT_COVERS_OUTDOOR_MIN_TEMP),
            "covers_override_minutes": config.get("covers_override_minutes", 60),
            "cover_schedules": config.get("cover_schedules", []),
            "cover_schedule_selector_entity": config.get("cover_schedule_selector_entity", ""),
            "cover_orientations": config.get("cover_orientations", {}),
            "covers_night_close": config.get("covers_night_close", False),
            "covers_night_close_elevation": config.get("covers_night_close_elevation", 0),
            "covers_night_close_offset_minutes": config.get("covers_night_close_offset_minutes", 0),
            "covers_night_position": config.get("covers_night_position", 0),
            "covers_snap_deploy": config.get("covers_snap_deploy", False),
            "covers_window_hold": config.get("covers_window_hold", False),
            "cover_min_positions": config.get("cover_min_positions", {}),
            "ignore_presence": config.get("ignore_presence", False),
            "is_outdoor": config.get("is_outdoor", False),
            "valve_protection_exclude": config.get("valve_protection_exclude", []),
            "heat_source_orchestration": config.get("heat_source_orchestration", False),
            "heat_source_primary_delta": config.get("heat_source_primary_delta", DEFAULT_HEAT_SOURCE_PRIMARY_DELTA),
            "heat_source_outdoor_threshold": config.get(
                "heat_source_outdoor_threshold", DEFAULT_HEAT_SOURCE_OUTDOOR_THRESHOLD
            ),
            "heat_source_ac_min_outdoor": config.get("heat_source_ac_min_outdoor", DEFAULT_HEAT_SOURCE_AC_MIN_OUTDOOR),
            "heat_source_price_aware": config.get("heat_source_price_aware", False),
            "climate_control_enabled": config.get("climate_control_enabled", True),
            "co2_sensor": config.get("co2_sensor", ""),
            "co2_threshold": config.get("co2_threshold", DEFAULT_CO2_THRESHOLD),
            "voc_sensor": config.get("voc_sensor", ""),
            "voc_threshold": config.get("voc_threshold"),
            "ventilation_entity": config.get("ventilation_entity", ""),
            "humidity_max": config.get("humidity_max"),
            "humidity_min": config.get("humidity_min"),
            "dehumidifier_entity": config.get("dehumidifier_entity", ""),
            "humidifier_entity": config.get("humidifier_entity", ""),
            "solar_sensor": config.get("solar_sensor", ""),
            "room_fan_entity": config.get("room_fan_entity", ""),
            "room_fan_mode": config.get("room_fan_mode", DEFAULT_ROOM_FAN_MODE),
            "ac_dry_enabled": config.get("ac_dry_enabled", True),
            "override_duration_mode": config.get("override_duration_mode", OVERRIDE_DURATION_SCHEDULE),
            "override_duration_minutes": config.get("override_duration_minutes", DEFAULT_OVERRIDE_DURATION_MINUTES),
            "mold_enabled": config.get("mold_enabled", True),
            "mold_prevention_intensity": config.get("mold_prevention_intensity", ""),
        }
        _single_temps_to_cool_side(room, config, room["climate_mode"])
        # Directional device sync for new rooms (truthiness check, not just presence)
        if "devices" in config and config["devices"]:
            t, a = devices_to_legacy(room["devices"])
            room["thermostats"] = t
            room["acs"] = a
            room["heating_system_type"] = get_room_heating_system_type(room["devices"])
        elif "thermostats" in config or "acs" in config:
            room["thermostats"] = config.get("thermostats", [])
            room["acs"] = config.get("acs", [])
            room["devices"] = legacy_to_devices(
                room["thermostats"],
                room["acs"],
                room.get("heating_system_type", ""),
            )
        # Ensure legacy keys always exist (for backward compat)
        room.setdefault("thermostats", [])
        room.setdefault("acs", [])
        return room

    async def async_save_room(self, area_id: str, config: dict) -> dict:
        """Create or update room configuration for an area."""
        existing = self._data.get(area_id, {})
        site_id = config.get("site_id", existing.get("site_id"))
        if site_id is not None and site_id not in self._settings.get("sites", {}):
            raise SiteValidationError(f"Unknown site '{site_id}'")
        effective_site_id = site_id or self.get_default_site_id()
        site = self._settings.get("sites", {}).get(effective_site_id, {})
        source_ids = {source.get("id") for source in site.get("energy_sources", [])}
        room_source_id = config.get("energy_source_id", existing.get("energy_source_id", ""))
        if room_source_id and room_source_id not in source_ids:
            raise SiteValidationError(f"Unknown energy source '{room_source_id}' for site '{effective_site_id}'")
        devices = config.get("devices", existing.get("devices", []))
        invalid_device_sources = sorted(
            {
                str(device.get("energy_source_id"))
                for device in devices
                if device.get("energy_source_id") and device.get("energy_source_id") not in source_ids
            }
        )
        if invalid_device_sources:
            raise SiteValidationError(
                f"Unknown device energy source(s) for site '{effective_site_id}': {', '.join(invalid_device_sources)}"
            )
        if area_id in self._data:
            room = self._merge_room(area_id, config)
        else:
            room = self._create_room(area_id, config)
            self._data[area_id] = room
        await self._async_save()
        return room

    async def async_update_room(self, area_id: str, changes: dict) -> dict:
        """Merge changes into an existing room. Raises KeyError if not found.

        Note: Does NOT perform device sync (devices <-> thermostats/acs).
        Use async_save_room() for changes involving device fields.
        """
        if area_id not in self._data:
            raise KeyError(f"Room '{area_id}' not found")

        # Prevent overriding the area_id
        changes = {k: v for k, v in changes.items() if k != "area_id"}
        if ("override_heat" in changes or "override_cool" in changes) and "override_home_seen" not in changes:
            # A new or cleared override starts unarmed for presence_ends_override
            changes["override_home_seen"] = False

        self._data[area_id].update(changes)
        await self._async_save()
        return self._data[area_id]

    async def async_delete_room(self, area_id: str) -> None:
        """Delete a room. Raises KeyError if not found."""
        if area_id not in self._data:
            raise KeyError(f"Room '{area_id}' not found")

        del self._data[area_id]
        await self._async_save()
