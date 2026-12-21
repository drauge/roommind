"""Build immutable, isolated site snapshots for coordinator cycles."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Mapping
from functools import partial
from types import MappingProxyType
from typing import Any

from homeassistant.core import HomeAssistant

from ..control.solar import compute_q_solar_norm
from ..sites import SiteConfig, SiteEnvironment, SiteRuntime, resolve_presence, site_settings
from ..utils.sensor_utils import read_sensor_value
from ..utils.temp_utils import ha_temp_to_celsius
from .price_manager import PriceManager
from .weather_manager import WeatherManager


class SiteManager:
    """Resolve one snapshot per site without becoming another coordinator."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self.solar_calculator = compute_q_solar_norm
        self._price_managers: dict[tuple[str, str], PriceManager] = {}
        self._default_price_source_ids: dict[str, str] = {}
        self._weather_managers: dict[str, WeatherManager] = {}
        self._runtimes: dict[str, SiteRuntime] = {}

    @property
    def runtimes(self) -> Mapping[str, SiteRuntime]:
        """Snapshots built for the latest cycle."""
        return MappingProxyType(self._runtimes)

    def price_manager(self, site_id: str, source_id: str | None = None) -> PriceManager:
        """Return one persistent site/source price manager; None means the site default."""
        resolved_source_id = self._default_price_source_ids.get(site_id, "") if source_id is None else source_id
        return self._price_managers.setdefault((site_id, resolved_source_id), PriceManager(self._hass))

    def price_managers(self, site_id: str) -> Mapping[str, PriceManager]:
        """Return configured price managers for a site's named energy sources."""
        return MappingProxyType(
            {
                source_id: manager
                for (candidate, source_id), manager in self._price_managers.items()
                if candidate == site_id
            }
        )

    def weather_manager(self, site_id: str) -> WeatherManager:
        """Return the persistent weather manager for one site."""
        return self._weather_managers.setdefault(site_id, WeatherManager(self._hass))

    async def async_build_runtimes(
        self,
        global_settings: Mapping[str, Any],
        sites: Mapping[str, Mapping[str, Any]],
        load_price_history: Callable[[str, str], Awaitable[list[tuple[float, float]]]],
    ) -> Mapping[str, SiteRuntime]:
        """Build all site snapshots, caching forecasts by entity for this cycle."""
        forecasts: dict[str, list[dict]] = {}
        runtimes: dict[str, SiteRuntime] = {}
        configured_price_keys: set[tuple[str, str]] = set()
        default_source_ids: dict[str, str] = {}
        for site_id, raw in sites.items():
            config = SiteConfig.from_dict(site_id, raw)
            settings = site_settings(global_settings, raw)
            weather_entity = str(settings.get("weather_entity") or "")
            weather_manager = self.weather_manager(site_id)
            if weather_entity not in forecasts:
                forecasts[weather_entity] = await weather_manager.async_read_forecast(settings) or []
            forecast = forecasts[weather_entity]
            weather_manager._outdoor_forecast = list(forecast)

            sensor_id = str(settings.get("outdoor_temp_sensor") or "")
            raw_temp = read_sensor_value(self._hass, sensor_id, f"site {site_id}", "outdoor temperature")
            outdoor_temp = (
                ha_temp_to_celsius(self._hass, raw_temp, entity_id=sensor_id) if raw_temp is not None else None
            )
            source = "sensor" if outdoor_temp is not None else "none"
            if outdoor_temp is None and weather_entity:
                state = self._hass.states.get(weather_entity)
                weather_temp = (
                    state.attributes.get("temperature")
                    if state is not None and state.state not in ("unavailable", "unknown")
                    else None
                )
                if weather_temp is not None:
                    try:
                        outdoor_temp = ha_temp_to_celsius(self._hass, float(weather_temp), entity_id=weather_entity)
                        source = "weather"
                    except (TypeError, ValueError):
                        outdoor_temp = None

            humidity = read_sensor_value(
                self._hass,
                str(settings.get("outdoor_humidity_sensor") or ""),
                f"site {site_id}",
                "outdoor humidity",
            )
            cloud_coverage = None
            if weather_entity:
                state = self._hass.states.get(weather_entity)
                if state is not None:
                    cloud_coverage = state.attributes.get("cloud_coverage")
            solar = self.solar_calculator(
                config.latitude,
                config.longitude,
                time.time(),
                cloud_coverage,
            )
            cloud_series_list = WeatherManager.extract_cloud_series(forecast)
            environment = SiteEnvironment(
                outdoor_temp=outdoor_temp,
                outdoor_temp_source=source,
                outdoor_humidity=humidity,
                forecast=tuple(MappingProxyType(dict(item)) for item in forecast),
                cloud_series=tuple(cloud_series_list) if cloud_series_list is not None else None,
                solar_irradiance=solar,
                available=outdoor_temp is not None,
            )
            energy_sources = settings.get("energy_sources", [])
            if energy_sources:
                default_source_ids[site_id] = str(settings.get("default_energy_source_id") or energy_sources[0]["id"])
                for source in energy_sources:
                    source_id = str(source["id"])
                    configured_price_keys.add((site_id, source_id))
                    price_manager = self.price_manager(site_id, source_id)
                    await price_manager.async_update(
                        {"price_entity": source.get("price_entity", "")},
                        partial(load_price_history, site_id, source_id),
                    )
            else:
                default_source_ids[site_id] = ""
                configured_price_keys.add((site_id, ""))
                price_manager = self.price_manager(site_id, "")
                await price_manager.async_update(
                    settings,
                    partial(load_price_history, site_id, ""),
                )
            runtimes[site_id] = SiteRuntime(
                config=config,
                settings=MappingProxyType(settings),
                environment=environment,
                presence_state=resolve_presence(self._hass, settings),
            )

        self._price_managers = {
            key: manager for key, manager in self._price_managers.items() if key in configured_price_keys
        }
        self._default_price_source_ids = default_source_ids
        self._weather_managers = {
            site_id: manager for site_id, manager in self._weather_managers.items() if site_id in runtimes
        }
        self._runtimes = runtimes
        return self.runtimes
