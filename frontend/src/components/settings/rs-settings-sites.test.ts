// @vitest-environment happy-dom
import { afterEach, expect, test } from "vitest";
import type { HomeAssistant, SiteConfig } from "../../types";
import { RsSettingsSites } from "./rs-settings-sites";
import { SETTINGS_GROUPS } from "./settings-categories";

afterEach(() => document.body.replaceChildren());

const site = (siteId: string, name: string): SiteConfig => ({
  site_id: siteId,
  name,
  time_zone: "UTC",
  latitude: 0,
  longitude: 0,
  weather_entity: "",
  outdoor_temp_sensor: "",
  outdoor_humidity_sensor: "",
  flow_temp_sensor: "",
  price_entity: "",
  energy_sources: [],
  default_energy_source_id: "",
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
  room_count: 1,
});

async function renderSites() {
  const element = new RsSettingsSites();
  element.hass = {
    language: "en",
    config: { time_zone: "UTC", latitude: 0, longitude: 0 },
    callWS: async () => ({
      sites: [site("home_a", "Home A"), site("home_b", "Home B")],
      default_site_id: "home_a",
      site_order: ["home_a", "home_b"],
    }),
  } as unknown as HomeAssistant;
  document.body.append(element);
  await element.updateComplete;
  await new Promise((resolve) => setTimeout(resolve, 0));
  await element.updateComplete;
  return element;
}

test("Homes follows General in the settings navigation", () => {
  const operation = SETTINGS_GROUPS.find((group) => group.label === "settings.group.operation")!;
  expect(operation.categories.slice(0, 2).map((category) => category.id)).toEqual([
    "general",
    "sites",
  ]);
});

test("homes render as segmented tabs with an adjacent Add home button", async () => {
  const element = await renderSites();
  const tabs = element.shadowRoot!.querySelector("rs-segmented")!;
  expect(tabs.options.map((option) => option.label)).toEqual(["Home A", "Home B"]);
  expect(tabs.value).toBe("home_a");

  const add = element.shadowRoot!.querySelector<HTMLButtonElement>(".add-home")!;
  expect(add.textContent).toContain("Add home");
  add.click();
  await element.updateComplete;
  expect(tabs.value).toBeNull();
  expect(element.shadowRoot!.querySelector<HTMLInputElement>("input[pattern]")!.disabled).toBe(
    false,
  );
});
