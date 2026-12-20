"""Site schema, migration and isolation tests."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from custom_components.roommind.managers.site_manager import SiteManager
from custom_components.roommind.sites import (
    SiteValidationError,
    resolved_site_id,
    site_settings,
    validate_site,
)


def _site(site_id: str = "ams", **changes: object) -> dict:
    value = {
        "site_id": site_id,
        "name": "Amsterdam",
        "time_zone": "Europe/Amsterdam",
        "latitude": 52.37,
        "longitude": 4.9,
    }
    value.update(changes)
    return value


def test_validate_site_rejects_unsafe_ids_and_coordinates() -> None:
    with pytest.raises(SiteValidationError):
        validate_site("../ams", _site())
    with pytest.raises(SiteValidationError):
        validate_site("ams", _site(latitude=float("nan")))
    with pytest.raises(SiteValidationError):
        validate_site("ams", _site(longitude=181))


def test_validate_site_rejects_unknown_time_zone() -> None:
    with pytest.raises(SiteValidationError):
        validate_site("ams", _site(time_zone="Europe/Nowhere"))


def test_validate_site_rejects_ambiguous_semantic_presence_sources() -> None:
    with pytest.raises(SiteValidationError, match="at most one"):
        validate_site(
            "ams",
            _site(presence_entities=["binary_sensor.home_a", "input_boolean.home_b"]),
        )


def test_site_settings_never_falls_back_to_default_site_input() -> None:
    global_settings = {
        "weather_entity": "weather.default",
        "outdoor_temp_sensor": "sensor.default",
        "control_mode": "mpc",
        "climate_control_active": True,
    }
    site = _site(weather_entity="", outdoor_temp_sensor="", climate_control_active=False)
    resolved = site_settings(global_settings, site)
    assert resolved["weather_entity"] == ""
    assert resolved["outdoor_temp_sensor"] == ""
    assert resolved["control_mode"] == "mpc"
    assert resolved["climate_control_active"] is False


@pytest.mark.asyncio
async def test_legacy_load_migrates_once_without_losing_room_or_thermal_data(store, hass) -> None:
    hass.config.time_zone = "Europe/Vilnius"
    hass.config.latitude = 54.68
    hass.config.longitude = 25.28
    thermal = {"living": {"alpha": 0.1}}
    legacy = {
        "rooms": {"living": {"area_id": "living", "schedules": [], "custom": "kept"}},
        "settings": {"outdoor_temp_sensor": "sensor.outdoor", "vacation_temp": 16.0},
        "thermal_data": thermal,
    }
    store._store.async_load = AsyncMock(return_value=legacy)

    await store.async_load()

    assert store.get_default_site_id() == "default"
    assert store.get_room("living")["site_id"] == "default"
    assert store.get_room("living")["custom"] == "kept"
    assert store.get_thermal_data() == thermal
    default = store.get_site("default")
    assert default["outdoor_temp_sensor"] == "sensor.outdoor"
    assert default["time_zone"] == "Europe/Vilnius"
    assert store._store.async_save.await_count == 1

    saved = store._store.async_save.await_args.args[0]
    store._store.async_load = AsyncMock(return_value=saved)
    store._store.async_save.reset_mock()
    await store.async_load()
    store._store.async_save.assert_not_awaited()


@pytest.mark.asyncio
async def test_site_crud_and_safe_delete(store) -> None:
    await store.async_load()
    await store.async_save_site("ams", _site())
    await store.async_save_room("living", {"site_id": "ams"})

    with pytest.raises(SiteValidationError, match="used by rooms"):
        await store.async_delete_site("ams")

    await store.async_save_room("living", {"site_id": "default"})
    await store.async_delete_site("ams")
    assert store.get_site("ams") is None
    assert store.get_room("living") is not None


@pytest.mark.asyncio
async def test_unknown_room_site_is_rejected_before_save(store) -> None:
    await store.async_load()
    with pytest.raises(SiteValidationError, match="Unknown site"):
        await store.async_save_room("living", {"site_id": "missing"})


def test_resolved_site_id_uses_default_only_for_legacy_room() -> None:
    settings = {"default_site_id": "vno"}
    assert resolved_site_id({}, settings) == "vno"
    assert resolved_site_id({"site_id": "ams"}, settings) == "ams"


@pytest.mark.asyncio
async def test_site_manager_builds_isolated_snapshots_and_fetches_shared_forecast_once(hass) -> None:
    hass.states.get.return_value = None
    sites = {
        "ams": _site(
            "ams",
            weather_entity="weather.shared",
            outdoor_temp_sensor="sensor.ams_outdoor",
        ),
        "vno": {
            **_site(
                "vno",
                name="Vilnius",
                time_zone="Europe/Vilnius",
                latitude=54.68,
                longitude=25.28,
            ),
            "weather_entity": "weather.shared",
            "outdoor_temp_sensor": "sensor.vno_outdoor",
        },
    }
    values = {"sensor.ams_outdoor": 8.0, "sensor.vno_outdoor": -4.0}

    def read_sensor(_hass, entity_id, *_args):
        return values.get(entity_id)

    manager = SiteManager(hass)
    forecast = AsyncMock(return_value=[{"datetime": "2026-01-01T00:00:00+00:00", "temperature": 1}])
    with (
        patch("custom_components.roommind.managers.site_manager.read_sensor_value", side_effect=read_sensor),
        patch("custom_components.roommind.managers.site_manager.ha_temp_to_celsius", side_effect=lambda _, v, **__: v),
        patch(
            "custom_components.roommind.managers.site_manager.WeatherManager.async_read_forecast",
            forecast,
        ),
        patch(
            "custom_components.roommind.managers.site_manager.PriceManager.async_update",
            new=AsyncMock(),
        ),
    ):
        runtimes = await manager.async_build_runtimes({}, sites, AsyncMock(return_value=[]))

    assert runtimes["ams"].environment.outdoor_temp == 8.0
    assert runtimes["vno"].environment.outdoor_temp == -4.0
    assert runtimes["ams"].config.time_zone.key == "Europe/Amsterdam"
    assert runtimes["vno"].config.time_zone.key == "Europe/Vilnius"
    assert forecast.await_count == 1
