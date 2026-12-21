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


def _site(site_id: str = "site_a", **changes: object) -> dict:
    value = {
        "site_id": site_id,
        "name": "Home A",
        "time_zone": "Europe/Amsterdam",
        "latitude": 52.37,
        "longitude": 4.9,
    }
    value.update(changes)
    return value


def test_validate_site_rejects_unsafe_ids_and_coordinates() -> None:
    with pytest.raises(SiteValidationError):
        validate_site("../site_a", _site())
    with pytest.raises(SiteValidationError):
        validate_site("site_a", _site(latitude=float("nan")))
    with pytest.raises(SiteValidationError):
        validate_site("site_a", _site(longitude=181))


def test_validate_site_rejects_unknown_time_zone() -> None:
    with pytest.raises(SiteValidationError):
        validate_site("site_a", _site(time_zone="Europe/Nowhere"))


def test_validate_site_rejects_ambiguous_semantic_presence_sources() -> None:
    with pytest.raises(SiteValidationError, match="at most one"):
        validate_site(
            "site_a",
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
    await store.async_save_site("site_a", _site())
    await store.async_save_room("living", {"site_id": "site_a"})

    with pytest.raises(SiteValidationError, match="used by rooms"):
        await store.async_delete_site("site_a")

    await store.async_save_room("living", {"site_id": "default"})
    await store.async_delete_site("site_a")
    assert store.get_site("site_a") is None
    assert store.get_room("living") is not None


@pytest.mark.asyncio
async def test_unknown_room_site_is_rejected_before_save(store) -> None:
    await store.async_load()
    with pytest.raises(SiteValidationError, match="Unknown site"):
        await store.async_save_room("living", {"site_id": "missing"})


def test_resolved_site_id_uses_default_only_for_legacy_room() -> None:
    settings = {"default_site_id": "site_a"}
    assert resolved_site_id({}, settings) == "site_a"
    assert resolved_site_id({"site_id": "site_b"}, settings) == "site_b"


def test_legacy_price_entity_migrates_to_one_named_energy_source() -> None:
    validated = validate_site("site_a", _site(price_entity="sensor.dynamic_tariff"))

    assert validated["energy_sources"] == [
        {
            "id": "electricity",
            "name": "Electricity",
            "kind": "electricity",
            "price_entity": "sensor.dynamic_tariff",
        }
    ]
    assert validated["default_energy_source_id"] == "electricity"


def test_energy_source_validation_rejects_duplicates_and_foreign_default() -> None:
    source = {"id": "grid", "name": "Grid", "kind": "electricity", "price_entity": ""}
    with pytest.raises(SiteValidationError, match="Duplicate energy source"):
        validate_site("site_a", _site(energy_sources=[source, source]))
    with pytest.raises(SiteValidationError, match="must reference"):
        validate_site(
            "site_a",
            _site(energy_sources=[source], default_energy_source_id="gas"),
        )


@pytest.mark.asyncio
async def test_room_and_device_energy_sources_are_scoped_to_their_site(store) -> None:
    await store.async_load()
    await store.async_save_site(
        "site_a",
        _site(
            energy_sources=[
                {"id": "grid", "name": "Grid", "kind": "electricity", "price_entity": "sensor.grid"},
                {"id": "boiler", "name": "Boiler", "kind": "gas", "price_entity": ""},
            ],
            default_energy_source_id="boiler",
        ),
    )
    saved = await store.async_save_room(
        "living",
        {
            "site_id": "site_a",
            "energy_source_id": "boiler",
            "devices": [
                {"entity_id": "climate.radiator", "type": "trv", "energy_source_id": "boiler"},
                {"entity_id": "climate.ac", "type": "ac", "energy_source_id": "grid"},
            ],
        },
    )
    assert saved["energy_source_id"] == "boiler"
    assert saved["devices"][1]["energy_source_id"] == "grid"

    partial = await store.async_save_site("site_a", {"name": "Renamed home"})
    assert partial["default_energy_source_id"] == "boiler"
    assert [source["id"] for source in partial["energy_sources"]] == ["grid", "boiler"]

    with pytest.raises(SiteValidationError, match="Unknown device energy source"):
        await store.async_save_room(
            "living",
            {"devices": [{"entity_id": "climate.ac", "type": "ac", "energy_source_id": "foreign"}]},
        )

    with pytest.raises(SiteValidationError, match="still used"):
        await store.async_save_site(
            "site_a",
            _site(
                energy_sources=[{"id": "grid", "name": "Grid", "kind": "electricity", "price_entity": "sensor.grid"}],
                default_energy_source_id="grid",
            ),
        )


@pytest.mark.asyncio
async def test_site_manager_builds_isolated_snapshots_and_fetches_shared_forecast_once(hass) -> None:
    hass.states.get.return_value = None
    sites = {
        "site_a": _site(
            "site_a",
            weather_entity="weather.shared",
            outdoor_temp_sensor="sensor.site_a_outdoor",
        ),
        "site_b": {
            **_site(
                "site_b",
                name="Home B",
                time_zone="Europe/Vilnius",
                latitude=54.68,
                longitude=25.28,
            ),
            "weather_entity": "weather.shared",
            "outdoor_temp_sensor": "sensor.site_b_outdoor",
        },
    }
    values = {"sensor.site_a_outdoor": 8.0, "sensor.site_b_outdoor": -4.0}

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

    assert runtimes["site_a"].environment.outdoor_temp == 8.0
    assert runtimes["site_b"].environment.outdoor_temp == -4.0
    assert runtimes["site_a"].config.time_zone.key == "Europe/Amsterdam"
    assert runtimes["site_b"].config.time_zone.key == "Europe/Vilnius"
    assert forecast.await_count == 1


@pytest.mark.asyncio
async def test_site_manager_keeps_each_energy_price_source_independent(hass) -> None:
    hass.states.get.return_value = None
    site = _site(
        energy_sources=[
            {"id": "grid", "name": "Grid", "kind": "electricity", "price_entity": "sensor.grid"},
            {"id": "boiler", "name": "Boiler", "kind": "gas", "price_entity": "sensor.gas"},
        ],
        default_energy_source_id="boiler",
    )
    manager = SiteManager(hass)
    with (
        patch(
            "custom_components.roommind.managers.site_manager.WeatherManager.async_read_forecast",
            new=AsyncMock(return_value=[]),
        ),
        patch(
            "custom_components.roommind.managers.site_manager.PriceManager.async_update",
            new=AsyncMock(),
        ) as update,
    ):
        await manager.async_build_runtimes({}, {"site_a": site}, AsyncMock(return_value=[]))

    assert set(manager.price_managers("site_a")) == {"grid", "boiler"}
    assert manager.price_manager("site_a") is manager.price_manager("site_a", "boiler")
    assert update.await_count == 2
