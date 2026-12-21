// @vitest-environment happy-dom
import { afterEach, expect, test, vi } from "vitest";
import type { HomeAssistant, SiteConfig } from "../../types";
import { RsSettingsPrice } from "./rs-settings-price";

afterEach(() => document.body.replaceChildren());

const baseSite = (): SiteConfig => ({
  site_id: "home_a",
  name: "Home A",
  time_zone: "UTC",
  latitude: 0,
  longitude: 0,
  weather_entity: "",
  outdoor_temp_sensor: "",
  outdoor_humidity_sensor: "",
  flow_temp_sensor: "",
  price_entity: "",
  energy_sources: [
    { id: "boiler", name: "Gas boiler", kind: "gas", price_entity: "" },
    {
      id: "grid",
      name: "Electricity",
      kind: "electricity",
      price_entity: "sensor.grid_price",
    },
  ],
  default_energy_source_id: "boiler",
  outdoor_cooling_min: 16,
  outdoor_heating_max: 22,
  climate_control_active: false,
  vacation_temp: 15,
  vacation_until: null,
  presence_enabled: false,
  presence_persons: [],
  presence_entities: [],
  presence_away_action: "eco",
  presence_clears_override: false,
  presence_ends_override: false,
  schedule_off_action: "eco",
  outdoor_unavailable_notify: true,
  compressor_groups: [],
  mold_notifications_enabled: true,
  mold_notification_cooldown: 60,
  mold_notification_targets: [],
  mold_prevention_notify_enabled: false,
  mold_prevention_notify_targets: [],
  battery_notify_enabled: false,
});

test("one home can edit multiple energy providers and save them together", async () => {
  const callWS = vi.fn(async (message: Record<string, unknown>) => {
    if (message.type === "roommind/sites/list") return { sites: [baseSite()] };
    return {};
  });
  const element = new RsSettingsPrice();
  element.hass = { language: "en", callWS } as unknown as HomeAssistant;
  document.body.append(element);
  await element.updateComplete;
  await new Promise((resolve) => setTimeout(resolve, 0));
  await element.updateComplete;

  expect(element.shadowRoot!.querySelectorAll(".source-card")).toHaveLength(2);
  expect(
    [...element.shadowRoot!.querySelectorAll<HTMLElement & { value: string }>("ha-textfield")].map(
      (field) => field.value,
    ),
  ).toEqual(["Gas boiler", "Electricity"]);

  element.shadowRoot!.querySelector<HTMLElement>("ha-button")!.click();
  await new Promise((resolve) => setTimeout(resolve, 0));
  const save = callWS.mock.calls.find(([message]) => message.type === "roommind/sites/save")?.[0];
  expect(save?.default_energy_source_id).toBe("boiler");
  expect(save?.energy_sources).toEqual(baseSite().energy_sources);
});
