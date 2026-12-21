"""Site configuration, validation and compatibility helpers."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from homeassistant.core import HomeAssistant

from .const import DEFAULT_OUTDOOR_HEATING_MAX

DEFAULT_SITE_ID = "default"
SITE_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
ENERGY_SOURCE_ID_PATTERN = SITE_ID_PATTERN
ENERGY_SOURCE_KINDS = ("electricity", "gas", "district_heat", "other")
PRICE_ENTITY_PATTERN = re.compile(r"^(sensor|binary_sensor|input_boolean)\.[a-z0-9_]+$")
MAX_SITE_NAME_LENGTH = 100

# These settings describe one physical property.  Legacy top-level values are
# retained as default-site compatibility aliases, but runtime code resolves them
# through the room's site.
SITE_SCOPED_SETTING_KEYS = (
    "weather_entity",
    "outdoor_temp_sensor",
    "outdoor_humidity_sensor",
    "flow_temp_sensor",
    "price_entity",
    "energy_sources",
    "default_energy_source_id",
    "outdoor_cooling_min",
    "outdoor_heating_max",
    "vacation_temp",
    "vacation_until",
    "presence_enabled",
    "presence_persons",
    "presence_entities",
    "presence_away_action",
    "presence_clears_override",
    "presence_ends_override",
    "schedule_off_action",
    "outdoor_unavailable_notify",
    "compressor_groups",
    "mold_notifications_enabled",
    "mold_notification_cooldown",
    "mold_notification_targets",
    "mold_prevention_notify_enabled",
    "mold_prevention_notify_targets",
    "battery_notify_enabled",
)


class SiteValidationError(ValueError):
    """A site configuration is unsafe or malformed."""


@dataclass(frozen=True)
class SiteConfig:
    """Validated persistent site configuration."""

    site_id: str
    name: str
    time_zone: ZoneInfo
    latitude: float
    longitude: float
    settings: Mapping[str, Any]

    @classmethod
    def from_dict(cls, site_id: str, raw: Mapping[str, Any]) -> SiteConfig:
        """Build a typed config from a validated storage dictionary."""
        validated = validate_site(site_id, raw)
        return cls(
            site_id=site_id,
            name=validated["name"],
            time_zone=ZoneInfo(validated["time_zone"]),
            latitude=validated["latitude"],
            longitude=validated["longitude"],
            settings=MappingProxyType(validated),
        )


@dataclass(frozen=True)
class SiteEnvironment:
    """Immutable environmental snapshot for one coordinator cycle."""

    outdoor_temp: float | None
    outdoor_temp_source: str
    outdoor_humidity: float | None
    forecast: tuple[Mapping[str, Any], ...]
    cloud_series: tuple[float | None, ...] | None
    solar_irradiance: float
    available: bool


@dataclass(frozen=True)
class SiteRuntime:
    """All site-local inputs shared by rooms during one coordinator cycle."""

    config: SiteConfig
    settings: Mapping[str, Any]
    environment: SiteEnvironment
    presence_state: str


def validate_site_id(site_id: object) -> str:
    """Return a safe immutable site ID or raise."""
    if not isinstance(site_id, str) or not SITE_ID_PATTERN.fullmatch(site_id):
        raise SiteValidationError("Site ID must match ^[a-z][a-z0-9_]{0,63}$")
    return site_id


def _finite_number(value: object, field: str, minimum: float, maximum: float) -> float:
    try:
        number = float(str(value))
    except (TypeError, ValueError) as err:
        raise SiteValidationError(f"{field} must be a number") from err
    if not math.isfinite(number) or not minimum <= number <= maximum:
        raise SiteValidationError(f"{field} must be between {minimum:g} and {maximum:g}")
    return number


def validate_time_zone(value: object) -> str:
    """Return a valid IANA time-zone name."""
    if not isinstance(value, str) or not value or len(value) > 100:
        raise SiteValidationError("time_zone must be a valid IANA time-zone name")
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as err:
        raise SiteValidationError("time_zone must be a valid IANA time-zone name") from err
    return value


def validate_energy_sources(value: object) -> list[dict[str, str]]:
    """Return normalized, uniquely identified energy providers for one site."""
    if not isinstance(value, list):
        raise SiteValidationError("energy_sources must be a list")
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for source in value:
        if not isinstance(source, Mapping):
            raise SiteValidationError("energy source must be an object")
        source_id = source.get("id")
        if not isinstance(source_id, str) or not ENERGY_SOURCE_ID_PATTERN.fullmatch(source_id):
            raise SiteValidationError("energy source ID must match ^[a-z][a-z0-9_]{0,63}$")
        if source_id in seen:
            raise SiteValidationError(f"Duplicate energy source '{source_id}'")
        seen.add(source_id)
        name = source.get("name")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > MAX_SITE_NAME_LENGTH:
            raise SiteValidationError(f"Energy source name must be 1..{MAX_SITE_NAME_LENGTH} characters")
        kind = source.get("kind")
        if kind not in ENERGY_SOURCE_KINDS:
            raise SiteValidationError(f"Energy source kind must be one of: {', '.join(ENERGY_SOURCE_KINDS)}")
        price_entity = source.get("price_entity", "")
        if not isinstance(price_entity, str) or (price_entity and not PRICE_ENTITY_PATTERN.fullmatch(price_entity)):
            raise SiteValidationError("Energy source price_entity must be a supported entity")
        result.append(
            {
                "id": source_id,
                "name": name.strip(),
                "kind": str(kind),
                "price_entity": price_entity,
            }
        )
    return result


def validate_site(site_id: object, raw: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and normalize one site without mutating the input."""
    validated_id = validate_site_id(site_id)
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > MAX_SITE_NAME_LENGTH:
        raise SiteValidationError(f"Site name must be 1..{MAX_SITE_NAME_LENGTH} characters")
    result = dict(raw)
    result["site_id"] = validated_id
    result["name"] = name.strip()
    result["time_zone"] = validate_time_zone(raw.get("time_zone"))
    result["latitude"] = _finite_number(raw.get("latitude"), "latitude", -90, 90)
    result["longitude"] = _finite_number(raw.get("longitude"), "longitude", -180, 180)
    result.setdefault("weather_entity", "")
    result.setdefault("outdoor_temp_sensor", "")
    result.setdefault("outdoor_humidity_sensor", "")
    result.setdefault("flow_temp_sensor", "")
    result.setdefault("price_entity", "")
    raw_energy_sources = result.get("energy_sources")
    if raw_energy_sources is None or (raw_energy_sources == [] and result["price_entity"]):
        raw_energy_sources = (
            [
                {
                    "id": "electricity",
                    "name": "Electricity",
                    "kind": "electricity",
                    "price_entity": result["price_entity"],
                }
            ]
            if result["price_entity"]
            else []
        )
    result["energy_sources"] = validate_energy_sources(raw_energy_sources)
    source_ids = {source["id"] for source in result["energy_sources"]}
    default_source_id = result.get("default_energy_source_id", "")
    if not default_source_id and result["energy_sources"]:
        default_source_id = result["energy_sources"][0]["id"]
    if default_source_id and default_source_id not in source_ids:
        raise SiteValidationError("default_energy_source_id must reference this site's energy source")
    result["default_energy_source_id"] = default_source_id
    if default_source_id:
        default_source = next(source for source in result["energy_sources"] if source["id"] == default_source_id)
        result["price_entity"] = default_source["price_entity"]
    else:
        result["price_entity"] = ""
    result.setdefault("outdoor_cooling_min", 16.0)
    result.setdefault("outdoor_heating_max", DEFAULT_OUTDOOR_HEATING_MAX)
    result["outdoor_cooling_min"] = _finite_number(result["outdoor_cooling_min"], "outdoor_cooling_min", -50, 60)
    result["outdoor_heating_max"] = _finite_number(result["outdoor_heating_max"], "outdoor_heating_max", -50, 60)
    result.setdefault("climate_control_active", True)
    result.setdefault("vacation_temp", 15.0)
    result.setdefault("vacation_until", None)
    result["vacation_temp"] = _finite_number(result["vacation_temp"], "vacation_temp", 5, 35)
    if result["vacation_until"] is not None:
        result["vacation_until"] = _finite_number(result["vacation_until"], "vacation_until", 0, 32503680000)
    result.setdefault("presence_enabled", False)
    result.setdefault("presence_persons", [])
    result.setdefault("presence_entities", [])
    result.setdefault("presence_away_action", "eco")
    result.setdefault("presence_clears_override", False)
    result.setdefault("presence_ends_override", False)
    result.setdefault("schedule_off_action", "eco")
    result.setdefault("outdoor_unavailable_notify", True)
    result.setdefault("compressor_groups", [])
    result.setdefault("mold_notifications_enabled", True)
    result.setdefault("mold_notification_cooldown", 60)
    result.setdefault("mold_notification_targets", [])
    result.setdefault("mold_prevention_notify_enabled", False)
    result.setdefault("mold_prevention_notify_targets", [])
    result.setdefault("battery_notify_enabled", False)
    if not isinstance(result["presence_persons"], list) or not all(
        isinstance(value, str) and value.startswith("person.") for value in result["presence_persons"]
    ):
        raise SiteValidationError("presence_persons must contain person entities")
    if (
        not isinstance(result["presence_entities"], list)
        or len(result["presence_entities"]) > 1
        or not all(
            isinstance(value, str) and value.startswith(("binary_sensor.", "input_boolean."))
            for value in result["presence_entities"]
        )
    ):
        raise SiteValidationError("presence_entities must contain at most one semantic presence entity")
    if result["presence_away_action"] not in ("eco", "off", "away"):
        raise SiteValidationError("presence_away_action must be eco, off or away")
    if result["schedule_off_action"] not in ("eco", "off"):
        raise SiteValidationError("schedule_off_action must be eco or off")
    cooldown = _finite_number(result["mold_notification_cooldown"], "mold_notification_cooldown", 10, 1440)
    if not cooldown.is_integer():
        raise SiteValidationError("mold_notification_cooldown must be a whole number")
    result["mold_notification_cooldown"] = int(cooldown)
    return result


def default_site(hass: HomeAssistant, settings: Mapping[str, Any]) -> dict[str, Any]:
    """Synthesize the compatibility site from a legacy installation."""
    time_zone = getattr(hass.config, "time_zone", "UTC")
    if not isinstance(time_zone, str):
        time_zone = "UTC"
    latitude = getattr(hass.config, "latitude", 0.0)
    longitude = getattr(hass.config, "longitude", 0.0)
    if not isinstance(latitude, (int, float)):
        latitude = 0.0
    if not isinstance(longitude, (int, float)):
        longitude = 0.0
    site: dict[str, Any] = {
        "site_id": DEFAULT_SITE_ID,
        "name": "Home",
        "time_zone": time_zone,
        "latitude": float(latitude),
        "longitude": float(longitude),
        "climate_control_active": True,
    }
    for key in SITE_SCOPED_SETTING_KEYS:
        if key in settings:
            site[key] = settings[key]
    return validate_site(DEFAULT_SITE_ID, site)


def site_settings(global_settings: Mapping[str, Any], site: Mapping[str, Any]) -> dict[str, Any]:
    """Return algorithm defaults plus the selected site's live policy.

    Site-scoped legacy keys are deliberately removed before overlaying the site,
    preventing another site's unavailable input from falling back to the default.
    """
    resolved = {key: value for key, value in global_settings.items() if key not in SITE_SCOPED_SETTING_KEYS}
    resolved.update(site)
    # A migrated installation may still expose legacy site-scoped keys globally
    # for one cycle (and older callers/tests update those keys in place). Treat
    # them as live policy for the compatibility default site only; non-default
    # sites remain strictly isolated from global site data.
    if site.get("site_id") == DEFAULT_SITE_ID:
        for key in SITE_SCOPED_SETTING_KEYS:
            if key in global_settings:
                resolved[key] = global_settings[key]
    resolved["climate_control_active"] = bool(global_settings.get("climate_control_active", True)) and bool(
        site.get("climate_control_active", True)
    )
    return resolved


def resolved_site_id(room: Mapping[str, Any], settings: Mapping[str, Any]) -> str:
    """Resolve a room's site through the backward-compatible default rule."""
    return str(room.get("site_id") or settings.get("default_site_id") or DEFAULT_SITE_ID)


def resolve_presence(hass: HomeAssistant, site: Mapping[str, Any]) -> str:
    """Resolve one site's presence to home, away or unknown."""
    if not site.get("presence_enabled", False):
        return "home"

    sources = list(site.get("presence_entities") or [])
    readable = False
    for entity_id in sources:
        state = hass.states.get(entity_id)
        if state is None or state.state in ("unknown", "unavailable"):
            continue
        readable = True
        if state.state in ("on", "home", "true", "1"):
            return "home"

    persons = list(site.get("presence_persons") or [])
    for entity_id in persons:
        state = hass.states.get(entity_id)
        if state is None or state.state in ("unknown", "unavailable"):
            continue
        readable = True
        if state.state == "home":
            return "home"

    if readable:
        return "away"
    return "unknown"
