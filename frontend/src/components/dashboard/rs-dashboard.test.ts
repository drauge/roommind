// @vitest-environment happy-dom
import { afterEach, expect, test } from "vitest";
import type { HassArea, HomeAssistant, PriceStatus, RoomConfig } from "../../types";
import type { AreaInfo } from "../../utils/dashboard";
import { RsDashboard, type HouseSummary } from "./rs-dashboard";

afterEach(() => document.body.replaceChildren());

const priceStatus = (entityId: string, level: "cheap" | "expensive"): PriceStatus => ({
  entity_id: entityId,
  readable: true,
  kind: "forecast",
  price: level === "cheap" ? 0.1 : 0.4,
  level,
  forecast_hours: 24,
  history_hours: 0,
  history_needed: 0,
});

const summary = (
  outdoorTemp: number,
  entityId: string,
  level: "cheap" | "expensive",
): HouseSummary => ({
  vacationActive: false,
  vacationUntil: null,
  presenceEnabled: false,
  anyoneHome: true,
  outdoorTemp,
  priceEntity: entityId,
  priceStatus: priceStatus(entityId, level),
});

function room(areaId: string, siteId: string): AreaInfo {
  return {
    area: { area_id: areaId, name: areaId, floor_id: null } as HassArea,
    config: {
      area_id: areaId,
      site_id: siteId,
      thermostats: [],
      acs: [],
      temperature_sensor: "",
      humidity_sensor: "",
      window_sensors: [],
      window_open_delay: 0,
      window_close_delay: 0,
      climate_mode: "auto",
      schedules: [],
      schedule_selector_entity: "",
      comfort_heat: 21,
      comfort_cool: 24,
      eco_heat: 18,
      eco_cool: 27,
    } as RoomConfig,
    climateEntityCount: 0,
    tempSensorCount: 0,
  };
}

test("renders outdoor temperature and price level inside their own home section", async () => {
  const dashboard = new RsDashboard();
  dashboard.hass = {
    language: "en",
    config: { unit_system: { temperature: "°C" } },
    floors: {},
    states: {},
  } as unknown as HomeAssistant;
  dashboard.infos = [room("living", "default"), room("studio", "ams")];
  dashboard.siteNames = { default: "VNO", ams: "AMS" };
  dashboard.siteSummaries = {
    default: summary(-2, "sensor.vno_price", "cheap"),
    ams: summary(7, "sensor.ams_price", "expensive"),
  };
  dashboard.summary = summary(99, "sensor.legacy", "expensive");
  document.body.append(dashboard);
  await dashboard.updateComplete;

  const headings = [...dashboard.shadowRoot!.querySelectorAll("h2")];
  expect(headings.map((heading) => heading.textContent!.trim())).toEqual(["VNO", "AMS"]);
  const vnoPills = headings[0].nextElementSibling!.textContent!.replace(/\s+/g, " ");
  const amsPills = headings[1].nextElementSibling!.textContent!.replace(/\s+/g, " ");
  expect(vnoPills).toContain("-2");
  expect(vnoPills).toContain("cheap");
  expect(vnoPills).not.toContain("expensive");
  expect(amsPills).toContain("7");
  expect(amsPills).toContain("expensive");
  expect(amsPills).not.toContain("cheap");
  expect(dashboard.shadowRoot!.textContent).not.toContain("99");
});
