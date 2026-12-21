/** Administrator CRUD for independent physical sites. */
import { LitElement, css, html, nothing } from "lit";
import { customElement, property, state } from "lit/decorators.js";
import type { HomeAssistant, SiteConfig } from "../../types";
import { localize, type TranslationKey } from "../../utils/localize";
import { errorText } from "../../utils/errors";
import { tokens } from "../../styles/tokens";
import "../shared/rs-segmented";

interface SitesResponse {
  sites: SiteConfig[];
  default_site_id: string;
  site_order: string[];
}

const EMPTY_SITE: SiteConfig = {
  site_id: "",
  name: "",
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
  climate_control_active: true,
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
};

@customElement("rs-settings-sites")
export class RsSettingsSites extends LitElement {
  @property({ attribute: false }) public hass!: HomeAssistant;
  @state() private _sites: SiteConfig[] = [];
  @state() private _defaultSiteId = "";
  @state() private _draft: SiteConfig | null = null;
  @state() private _creating = false;
  @state() private _busy = false;
  @state() private _error = "";

  connectedCallback() {
    super.connectedCallback();
    void this._load();
  }

  private async _load() {
    this._error = "";
    try {
      const response = await this.hass.callWS<SitesResponse>({ type: "roommind/sites/list" });
      this._sites = response.sites;
      this._defaultSiteId = response.default_site_id;
      if (!this._draft || !response.sites.some((site) => site.site_id === this._draft?.site_id)) {
        this._draft = response.sites[0] ? structuredClone(response.sites[0]) : null;
      } else if (!this._creating) {
        this._draft = structuredClone(
          response.sites.find((site) => site.site_id === this._draft?.site_id)!,
        );
      }
    } catch (err) {
      this._error = errorText(
        err,
        localize("sites.load_error", this.hass.language),
        this.hass.language,
      );
    }
  }

  private _edit(site: SiteConfig) {
    this._creating = false;
    this._draft = structuredClone(site);
    this._error = "";
  }

  private _create() {
    this._creating = true;
    this._draft = {
      ...structuredClone(EMPTY_SITE),
      time_zone: this.hass.config.time_zone ?? "UTC",
      latitude: this.hass.config.latitude ?? 0,
      longitude: this.hass.config.longitude ?? 0,
    };
    this._error = "";
  }

  private _set<K extends keyof SiteConfig>(key: K, value: SiteConfig[K]) {
    if (this._draft) this._draft = { ...this._draft, [key]: value };
  }

  private async _save() {
    if (!this._draft) return;
    this._busy = true;
    this._error = "";
    try {
      const site = this._savePayload(this._draft);
      await this.hass.callWS({ type: "roommind/sites/save", ...site });
      this._creating = false;
      await this._load();
    } catch (err) {
      this._error = errorText(
        err,
        localize("sites.save_error", this.hass.language),
        this.hass.language,
      );
    } finally {
      this._busy = false;
    }
  }

  private async _makeDefault() {
    if (!this._draft) return;
    this._busy = true;
    try {
      const site = this._savePayload(this._draft);
      await this.hass.callWS({ type: "roommind/sites/save", ...site, make_default: true });
      await this._load();
    } catch (err) {
      this._error = errorText(
        err,
        localize("sites.save_error", this.hass.language),
        this.hass.language,
      );
    } finally {
      this._busy = false;
    }
  }

  private async _delete() {
    if (!this._draft || this._draft.site_id === this._defaultSiteId || this._draft.room_count)
      return;
    this._busy = true;
    try {
      await this.hass.callWS({ type: "roommind/sites/delete", site_id: this._draft.site_id });
      this._draft = null;
      await this._load();
    } catch (err) {
      this._error = errorText(
        err,
        localize("sites.delete_error", this.hass.language),
        this.hass.language,
      );
    } finally {
      this._busy = false;
    }
  }

  private async _move(offset: -1 | 1) {
    if (!this._draft || this._creating) return;
    const index = this._sites.findIndex((site) => site.site_id === this._draft?.site_id);
    const next = index + offset;
    if (index < 0 || next < 0 || next >= this._sites.length) return;
    const siteOrder = this._sites.map((site) => site.site_id);
    [siteOrder[index], siteOrder[next]] = [siteOrder[next], siteOrder[index]];
    this._busy = true;
    this._error = "";
    try {
      await this.hass.callWS({ type: "roommind/sites/reorder", site_order: siteOrder });
      await this._load();
    } catch (err) {
      this._error = errorText(
        err,
        localize("sites.save_error", this.hass.language),
        this.hass.language,
      );
    } finally {
      this._busy = false;
    }
  }

  private _savePayload(site: SiteConfig): Record<string, unknown> {
    return Object.fromEntries(
      Object.entries(site).filter(([key]) => key !== "room_count" && key !== "status"),
    );
  }

  private _siteStatus(site: SiteConfig): string {
    if (!site.status || typeof site.status.environment_available !== "boolean") return "";
    const l = this.hass.language;
    const environment = localize(
      site.status.environment_available
        ? "sites.status_outdoor_ready"
        : "sites.status_outdoor_unavailable",
      l,
    );
    const presenceKey: TranslationKey =
      site.status.presence_state === "home"
        ? "sites.status_presence_home"
        : site.status.presence_state === "away"
          ? "sites.status_presence_away"
          : "sites.status_presence_unknown";
    return ` · ${environment} · ${localize(presenceKey, l)}`;
  }

  render() {
    const l = this.hass.language;
    const draft = this._draft;
    const draftIndex = draft ? this._sites.findIndex((site) => site.site_id === draft.site_id) : -1;
    return html`
      <div class="home-tabs">
        <rs-segmented
          wrap
          .label=${localize("sites.title", l)}
          .options=${this._sites.map((site) => ({
            value: site.site_id,
            label: site.name,
          }))}
          .value=${this._creating ? null : (draft?.site_id ?? null)}
          @value-changed=${(event: CustomEvent<{ value: string }>) => {
            const site = this._sites.find((candidate) => candidate.site_id === event.detail.value);
            if (site) this._edit(site);
          }}
        ></rs-segmented>
        <button class="add-home" type="button" @click=${this._create}>
          <ha-icon icon="mdi:plus"></ha-icon>
          <span>${localize("sites.create", l)}</span>
        </button>
      </div>
      ${
        draft && !this._creating
          ? html`<p class="site-meta">
              ${[
                draft.site_id === this._defaultSiteId ? localize("sites.default", l) : "",
                localize("sites.rooms", l, { count: draft.room_count ?? 0 }),
                this._siteStatus(draft).replace(/^ · /, ""),
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>`
          : nothing
      }
      ${
        draft
          ? html`<div class="form">
              ${this._error ? html`<p class="error" role="alert">${this._error}</p>` : nothing}
              <label
                >${localize("sites.name", l)}<input
                  .value=${draft.name}
                  @input=${(e: InputEvent) => this._set("name", (e.target as HTMLInputElement).value)}
              /></label>
              <label
                >${localize("sites.id", l)}<input
                  .value=${draft.site_id}
                  ?disabled=${!this._creating}
                  @input=${(e: InputEvent) => this._set("site_id", (e.target as HTMLInputElement).value)}
                  pattern="[a-z][a-z0-9_]{0,63}"
              /></label>
              <label
                >${localize("sites.time_zone", l)}<input
                  .value=${draft.time_zone}
                  @input=${(e: InputEvent) => this._set("time_zone", (e.target as HTMLInputElement).value)}
              /></label>
              <div class="coords">
                <label
                  >${localize("sites.latitude", l)}<input
                    type="number"
                    min="-90"
                    max="90"
                    step="0.000001"
                    .value=${String(draft.latitude)}
                    @input=${(e: InputEvent) => this._set("latitude", Number((e.target as HTMLInputElement).value))}
                /></label>
                <label
                  >${localize("sites.longitude", l)}<input
                    type="number"
                    min="-180"
                    max="180"
                    step="0.000001"
                    .value=${String(draft.longitude)}
                    @input=${(e: InputEvent) => this._set("longitude", Number((e.target as HTMLInputElement).value))}
                /></label>
              </div>
              ${this._entityPicker("sites.weather", "weather_entity", ["weather"])}
              ${this._entityPicker("sites.outdoor_temp", "outdoor_temp_sensor", ["sensor", "input_number"])}
              ${this._entityPicker("sites.outdoor_humidity", "outdoor_humidity_sensor", ["sensor", "input_number"])}
              ${this._entityPicker("sites.flow_temp", "flow_temp_sensor", ["sensor", "input_number"])}
              <label class="toggle"
                ><input
                  type="checkbox"
                  .checked=${draft.presence_enabled}
                  @change=${(e: Event) => this._set("presence_enabled", (e.target as HTMLInputElement).checked)}
                />${localize("sites.presence", l)}</label
              >
              ${this._presencePicker()} ${this._presencePolicy()} ${this._notificationSettings()}
              <div class="coords">
                <label
                  >${localize("sites.cooling_min", l)}<input
                    type="number"
                    step="0.5"
                    .value=${String(draft.outdoor_cooling_min)}
                    @input=${(e: InputEvent) => this._set("outdoor_cooling_min", Number((e.target as HTMLInputElement).value))}
                /></label>
                <label
                  >${localize("sites.heating_max", l)}<input
                    type="number"
                    step="0.5"
                    .value=${String(draft.outdoor_heating_max)}
                    @input=${(e: InputEvent) => this._set("outdoor_heating_max", Number((e.target as HTMLInputElement).value))}
                /></label>
              </div>
              <label class="toggle"
                ><input
                  type="checkbox"
                  .checked=${draft.vacation_until !== null && draft.vacation_until > Date.now() / 1000}
                  @change=${(e: Event) => this._set("vacation_until", (e.target as HTMLInputElement).checked ? 32503680000 : null)}
                />${localize("vacation.switch", l)}</label
              >
              <label
                >${localize("sites.vacation_temp", l)}<input
                  type="number"
                  min="5"
                  max="35"
                  step="0.5"
                  .value=${String(draft.vacation_temp)}
                  @input=${(e: InputEvent) => this._set("vacation_temp", Number((e.target as HTMLInputElement).value))}
              /></label>
              <label
                >${localize("sites.schedule_off", l)}
                <select
                  .value=${draft.schedule_off_action}
                  @change=${(e: Event) => this._set("schedule_off_action", (e.target as HTMLSelectElement).value as "eco" | "off")}
                >
                  <option value="eco">${localize("sites.schedule_eco", l)}</option>
                  <option value="off">${localize("sites.schedule_off_devices", l)}</option>
                </select>
              </label>
              <label class="toggle"
                ><input
                  type="checkbox"
                  .checked=${draft.climate_control_active}
                  @change=${(e: Event) => this._set("climate_control_active", (e.target as HTMLInputElement).checked)}
                />${localize("sites.control", l)}</label
              >
              <label class="toggle"
                ><input
                  type="checkbox"
                  .checked=${draft.outdoor_unavailable_notify}
                  @change=${(e: Event) => this._set("outdoor_unavailable_notify", (e.target as HTMLInputElement).checked)}
                />${localize("settings.outdoor_unavailable_notify", l)}</label
              >
              <p class="hint">${localize("sites.move_warning", l)}</p>
              <div class="actions">
                <ha-button ?disabled=${this._busy} @click=${this._save}
                  >${localize("common.save", l)}</ha-button
                >
                ${
                  !this._creating
                    ? html`<button
                          class="icon-action"
                          type="button"
                          ?disabled=${this._busy || draftIndex <= 0}
                          aria-label=${localize("common.move_up_named", l, { name: draft.name })}
                          @click=${() => this._move(-1)}
                        >
                          <ha-icon icon="mdi:arrow-up"></ha-icon>
                        </button>
                        <button
                          class="icon-action"
                          type="button"
                          ?disabled=${this._busy || draftIndex === this._sites.length - 1}
                          aria-label=${localize("common.move_down_named", l, { name: draft.name })}
                          @click=${() => this._move(1)}
                        >
                          <ha-icon icon="mdi:arrow-down"></ha-icon>
                        </button>`
                    : nothing
                }
                ${draft.site_id !== this._defaultSiteId ? html`<ha-button ?disabled=${this._busy} @click=${this._makeDefault}>${localize("sites.make_default", l)}</ha-button>` : nothing}
                ${!this._creating && draft.site_id !== this._defaultSiteId ? html`<ha-button ?disabled=${this._busy || !!draft.room_count} @click=${this._delete}>${localize("sites.delete", l)}</ha-button>` : nothing}
              </div>
            </div>`
          : nothing
      }
    `;
  }

  private _entityPicker(label: TranslationKey, key: keyof SiteConfig, domains: string[]) {
    const draft = this._draft!;
    return html`<label
      >${localize(label, this.hass.language)}
      <ha-entity-picker
        .hass=${this.hass}
        .value=${draft[key] as string}
        .includeDomains=${domains}
        allow-custom-entity
        @value-changed=${(e: CustomEvent<{ value: string }>) => this._set(key, e.detail.value as never)}
      ></ha-entity-picker>
    </label>`;
  }

  private _presencePicker() {
    const draft = this._draft!;
    if (!draft.presence_enabled) return nothing;
    return html`<label
      >${localize("sites.presence_source", this.hass.language)}
      <ha-entity-picker
        .hass=${this.hass}
        .value=${draft.presence_entities[0] ?? ""}
        .includeDomains=${["binary_sensor", "input_boolean"]}
        allow-custom-entity
        @value-changed=${(e: CustomEvent<{ value: string }>) =>
          this._set("presence_entities", e.detail.value ? [e.detail.value] : [])}
      ></ha-entity-picker>
    </label>`;
  }

  private _presencePolicy() {
    const draft = this._draft!;
    if (!draft.presence_enabled) return nothing;
    const l = this.hass.language;
    const overrideMode = draft.presence_ends_override
      ? "end"
      : draft.presence_clears_override
        ? "pause"
        : "keep";
    return html`
      <label
        >${localize("presence.away_action_label", l)}
        <select
          .value=${draft.presence_away_action}
          @change=${(e: Event) =>
            this._set(
              "presence_away_action",
              (e.target as HTMLSelectElement).value as SiteConfig["presence_away_action"],
            )}
        >
          <option value="eco">${localize("presence.away_action_eco", l)}</option>
          <option value="away">${localize("presence.away_action_away", l)}</option>
          <option value="off">${localize("presence.away_action_off", l)}</option>
        </select>
      </label>
      <label
        >${localize("presence.override_label", l)}
        <select
          .value=${overrideMode}
          @change=${(e: Event) => {
            const mode = (e.target as HTMLSelectElement).value;
            this._set("presence_clears_override", mode === "pause");
            this._set("presence_ends_override", mode === "end");
          }}
        >
          <option value="keep">${localize("presence.override_keep", l)}</option>
          <option value="pause">${localize("presence.override_pause", l)}</option>
          <option value="end">${localize("presence.override_end", l)}</option>
        </select>
      </label>
    `;
  }

  private _notificationSettings() {
    const draft = this._draft!;
    const l = this.hass.language;
    return html`<section class="notifications">
      <label class="toggle"
        ><input
          type="checkbox"
          .checked=${draft.mold_notifications_enabled}
          @change=${(e: Event) =>
            this._set("mold_notifications_enabled", (e.target as HTMLInputElement).checked)}
        />${localize("notifications.enabled", l)}</label
      >
      ${
        draft.mold_notifications_enabled
          ? html`
              <label
                >${localize("notifications.cooldown", l)}<input
                  type="number"
                  min="10"
                  max="1440"
                  .value=${String(draft.mold_notification_cooldown)}
                  @input=${(e: InputEvent) =>
                    this._set(
                      "mold_notification_cooldown",
                      Number((e.target as HTMLInputElement).value),
                    )}
                />
              </label>
              <label>${localize("notifications.recipients", l)}</label>
              ${draft.mold_notification_targets.map(
                (target) =>
                  html`<div class="recipient">
                    <span>${target.entity_id}</span>
                    <button
                      type="button"
                      aria-label=${localize("common.remove_named", l, { name: target.entity_id })}
                      @click=${() =>
                        this._setNotificationTargets(
                          draft.mold_notification_targets.filter(
                            (candidate) => candidate.entity_id !== target.entity_id,
                          ),
                        )}
                    >
                      <ha-icon icon="mdi:close"></ha-icon>
                    </button>
                  </div>`,
              )}
              <ha-entity-picker
                .hass=${this.hass}
                .value=${""}
                .includeDomains=${["notify"]}
                allow-custom-entity
                @value-changed=${(e: CustomEvent<{ value: string }>) => {
                  const entityId = e.detail.value;
                  if (
                    entityId &&
                    !draft.mold_notification_targets.some((target) => target.entity_id === entityId)
                  ) {
                    this._setNotificationTargets([
                      ...draft.mold_notification_targets,
                      { entity_id: entityId, person_entity: "", notify_when: "always" },
                    ]);
                  }
                }}
              ></ha-entity-picker>
              <label class="toggle"
                ><input
                  type="checkbox"
                  .checked=${draft.mold_prevention_notify_enabled}
                  @change=${(e: Event) => {
                    const enabled = (e.target as HTMLInputElement).checked;
                    this._set("mold_prevention_notify_enabled", enabled);
                    this._set(
                      "mold_prevention_notify_targets",
                      enabled ? draft.mold_notification_targets : [],
                    );
                  }}
                />${localize("notifications.mold_prevention_notify", l)}</label
              >
              <label class="toggle"
                ><input
                  type="checkbox"
                  .checked=${draft.battery_notify_enabled}
                  @change=${(e: Event) =>
                    this._set("battery_notify_enabled", (e.target as HTMLInputElement).checked)}
                />${localize("notifications.battery", l)}</label
              >
            `
          : nothing
      }
    </section>`;
  }

  private _setNotificationTargets(targets: SiteConfig["mold_notification_targets"]) {
    this._set("mold_notification_targets", targets);
    if (this._draft?.mold_prevention_notify_enabled) {
      this._set("mold_prevention_notify_targets", targets);
    }
  }

  static styles = [
    tokens,
    css`
      :host {
        display: grid;
        gap: var(--rs-space-4);
      }
      .home-tabs {
        display: grid;
        grid-template-columns: minmax(0, 1fr) auto;
        align-items: stretch;
        gap: var(--rs-space-2);
      }
      .add-home {
        min-height: 40px;
        padding: 0 var(--rs-space-3);
        border: 1px solid color-mix(in srgb, var(--primary-color) 55%, transparent);
        border-radius: 10px;
        background: color-mix(in srgb, var(--primary-color) 12%, var(--rs-surface));
        color: var(--primary-text-color);
        font: inherit;
        font-size: 13px;
        font-weight: 500;
        cursor: pointer;
        display: flex;
        align-items: center;
        justify-content: center;
        gap: var(--rs-space-1);
      }
      .add-home:hover {
        background: color-mix(in srgb, var(--primary-color) 18%, var(--rs-surface));
      }
      .add-home:focus-visible {
        outline: 2px solid var(--primary-color);
        outline-offset: 1px;
      }
      .add-home ha-icon {
        --mdc-icon-size: 18px;
      }
      .site-meta {
        margin: calc(-1 * var(--rs-space-2)) 0 0;
        color: var(--secondary-text-color);
        font-size: 12px;
      }
      small,
      .hint {
        color: var(--secondary-text-color);
      }
      .form {
        display: grid;
        gap: 14px;
      }
      label {
        display: grid;
        gap: 6px;
        color: var(--secondary-text-color);
        font-size: 13px;
      }
      input,
      select {
        box-sizing: border-box;
        width: 100%;
        padding: 10px;
        border: 1px solid var(--divider-color);
        border-radius: 6px;
        background: var(--card-background-color);
        color: var(--primary-text-color);
      }
      .coords {
        display: grid;
        grid-template-columns: 1fr 1fr;
        gap: 10px;
      }
      .toggle {
        display: flex;
        align-items: center;
        gap: 8px;
        color: var(--primary-text-color);
      }
      .toggle input {
        width: auto;
      }
      .notifications {
        display: grid;
        gap: 10px;
        border-top: 1px solid var(--divider-color);
        padding-top: 14px;
      }
      .recipient {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
      }
      .recipient button {
        border: 0;
        background: transparent;
        color: var(--secondary-text-color);
        cursor: pointer;
      }
      .actions {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
      }
      .icon-action {
        border: 1px solid var(--divider-color);
        border-radius: 6px;
        background: transparent;
        color: var(--primary-text-color);
        cursor: pointer;
      }
      .icon-action:disabled {
        opacity: 0.45;
        cursor: default;
      }
      .error {
        color: var(--error-color);
      }
      @media (max-width: 520px) {
        .home-tabs {
          grid-template-columns: 1fr;
        }
        .coords {
          grid-template-columns: 1fr;
        }
      }
    `,
  ];
}

declare global {
  interface HTMLElementTagNameMap {
    "rs-settings-sites": RsSettingsSites;
  }
}
