/**
 * rs-settings-price – Named energy providers and optional live price sources per home.
 */
import { css, html, nothing } from "lit";
import { customElement, property, state } from "lit/decorators.js";
import type { EnergySourceConfig, EnergySourceKind, HomeAssistant, SiteConfig } from "../../types";
import { errorText } from "../../utils/errors";
import { getSelectValue } from "../../utils/events";
import { localize, type TranslationKey } from "../../utils/localize";
import { describePriceStatus } from "../../utils/price-status";
import { RsSettingsBase } from "./rs-settings-base";
import "../shared/rs-field";

interface SitesResponse {
  sites: SiteConfig[];
}

const PRICE_DOMAINS = ["sensor", "binary_sensor", "input_boolean"];
const SOURCE_KINDS: EnergySourceKind[] = ["electricity", "gas", "district_heat", "other"];
const SOURCE_KIND_KEYS: Record<EnergySourceKind, TranslationKey> = {
  electricity: "energy.kind_electricity",
  gas: "energy.kind_gas",
  district_heat: "energy.kind_district_heat",
  other: "energy.kind_other",
};

@customElement("rs-settings-price")
export class RsSettingsPrice extends RsSettingsBase {
  @property({ attribute: false }) public hass!: HomeAssistant;
  @state() private _sites: SiteConfig[] = [];
  @state() private _savingSiteId = "";
  @state() private _error = "";

  connectedCallback() {
    super.connectedCallback();
    void this._load();
  }

  private async _load() {
    try {
      const response = await this.hass.callWS<SitesResponse>({ type: "roommind/sites/list" });
      this._sites = response.sites;
      this._error = "";
    } catch (err) {
      this._error = errorText(
        err,
        localize("sites.load_error", this.hass.language),
        this.hass.language,
      );
    }
  }

  private _replaceSite(siteId: string, change: (site: SiteConfig) => SiteConfig) {
    this._sites = this._sites.map((site) => (site.site_id === siteId ? change(site) : site));
  }

  private _updateSource(siteId: string, sourceId: string, change: Partial<EnergySourceConfig>) {
    this._replaceSite(siteId, (site) => {
      const energySources = site.energy_sources.map((source) =>
        source.id === sourceId ? { ...source, ...change } : source,
      );
      const defaultSource = energySources.find(
        (source) => source.id === site.default_energy_source_id,
      );
      return {
        ...site,
        energy_sources: energySources,
        price_entity: defaultSource?.price_entity ?? "",
      };
    });
  }

  private _addSource(siteId: string) {
    this._replaceSite(siteId, (site) => {
      const used = new Set(site.energy_sources.map((source) => source.id));
      let index = site.energy_sources.length + 1;
      while (used.has(`source_${index}`)) index += 1;
      const source: EnergySourceConfig = {
        id: `source_${index}`,
        name: localize("energy.default_name", this.hass.language),
        kind: "electricity",
        price_entity: "",
      };
      return {
        ...site,
        energy_sources: [...site.energy_sources, source],
        default_energy_source_id: site.default_energy_source_id || source.id,
      };
    });
  }

  private _removeSource(siteId: string, sourceId: string) {
    this._replaceSite(siteId, (site) => {
      const energySources = site.energy_sources.filter((source) => source.id !== sourceId);
      const defaultId =
        site.default_energy_source_id === sourceId
          ? (energySources[0]?.id ?? "")
          : site.default_energy_source_id;
      return {
        ...site,
        energy_sources: energySources,
        default_energy_source_id: defaultId,
        price_entity: energySources.find((source) => source.id === defaultId)?.price_entity ?? "",
      };
    });
  }

  private _makeDefault(siteId: string, sourceId: string) {
    this._replaceSite(siteId, (site) => ({
      ...site,
      default_energy_source_id: sourceId,
      price_entity:
        site.energy_sources.find((source) => source.id === sourceId)?.price_entity ?? "",
    }));
  }

  private async _saveSite(siteId: string) {
    const stored = this._sites.find((site) => site.site_id === siteId);
    if (!stored || stored.energy_sources.some((source) => !source.name.trim())) return;
    this._savingSiteId = siteId;
    this._error = "";
    try {
      const payload = Object.fromEntries(
        Object.entries(stored).filter(([key]) => key !== "room_count" && key !== "status"),
      );
      await this.hass.callWS({ type: "roommind/sites/save", ...payload });
      await this._load();
    } catch (err) {
      this._error = errorText(
        err,
        localize("sites.save_error", this.hass.language),
        this.hass.language,
      );
      await this._load();
    } finally {
      this._savingSiteId = "";
    }
  }

  render() {
    const l = this.hass.language;
    return html`
      ${this._error ? html`<p class="error" role="alert">${this._error}</p>` : nothing}
      ${this._sites.map(
        (site) => html`
          <section class="settings-section price-site">
            <header>
              <div>
                <h3>${site.name}</h3>
                <p class="note">${localize("energy.home_hint", l)}</p>
              </div>
              <ha-button
                ?disabled=${this._savingSiteId === site.site_id}
                @click=${() => this._saveSite(site.site_id)}
                >${localize("common.save", l)}</ha-button
              >
            </header>
            <div class="sources">
              ${site.energy_sources.map((source) => this._renderSource(site, source))}
              <button
                class="add-source"
                type="button"
                @click=${() => this._addSource(site.site_id)}
              >
                <ha-icon icon="mdi:plus"></ha-icon>${localize("energy.add", l)}
              </button>
            </div>
          </section>
        `,
      )}
      <div class="settings-section">
        <p class="note">${localize("energy.assignment_hint", l)}</p>
      </div>
    `;
  }

  private _renderSource(site: SiteConfig, source: EnergySourceConfig) {
    const l = this.hass.language;
    const isDefault = source.id === site.default_energy_source_id;
    return html`<article class="source-card">
      <div class="source-grid">
        <ha-textfield
          .label=${localize("energy.name", l)}
          .value=${source.name}
          @input=${(event: InputEvent) =>
            this._updateSource(site.site_id, source.id, {
              name: (event.target as HTMLInputElement).value,
            })}
        ></ha-textfield>
        <ha-select
          .label=${localize("energy.kind", l)}
          .value=${source.kind}
          @selected=${(event: Event) =>
            this._updateSource(site.site_id, source.id, {
              kind: getSelectValue(event) as EnergySourceKind,
            })}
        >
          ${SOURCE_KINDS.map(
            (kind) =>
              html`<ha-list-item value=${kind}
                >${localize(SOURCE_KIND_KEYS[kind], l)}</ha-list-item
              >`,
          )}
        </ha-select>
      </div>
      <rs-field .info=${localize("energy.price_hint", l)}>
        <ha-entity-picker
          .hass=${this.hass}
          .value=${source.price_entity}
          .includeDomains=${PRICE_DOMAINS}
          .label=${localize("settings.price_entity", l)}
          allow-custom-entity
          @value-changed=${(event: CustomEvent<{ value: string }>) =>
            this._updateSource(site.site_id, source.id, {
              price_entity: event.detail.value ?? "",
            })}
        ></ha-entity-picker>
      </rs-field>
      ${source.price_entity ? this._renderStatus(site, source) : nothing}
      <div class="source-actions">
        <label>
          <input
            type="radio"
            name=${`default-source-${site.site_id}`}
            .checked=${isDefault}
            @change=${() => this._makeDefault(site.site_id, source.id)}
          />
          ${localize("energy.default", l)}
        </label>
        <button
          class="remove-source"
          type="button"
          aria-label=${localize("common.remove_named", l, { name: source.name })}
          @click=${() => this._removeSource(site.site_id, source.id)}
        >
          <ha-icon icon="mdi:delete-outline"></ha-icon>
        </button>
      </div>
    </article>`;
  }

  private _renderStatus(site: SiteConfig, source: EnergySourceConfig) {
    const l = this.hass.language;
    const status = describePriceStatus(
      site.status?.price_statuses?.[source.id] ?? null,
      source.price_entity,
      l,
    );
    if (status.state === "waiting") {
      return html`<div class="price-status muted">${localize("settings.price_waiting", l)}</div>`;
    }
    if (status.state === "unreadable") {
      return html`<div class="price-status warning" role="status">
        ${localize("settings.price_unreadable", l)}
      </div>`;
    }
    return html`<div class="price-status" role="status">
      <strong>${localize("settings.price_now", l, { level: status.level })}</strong> ·
      ${status.detail}
    </div>`;
  }

  static styles = [
    RsSettingsBase.settingsBaseStyles,
    css`
      .price-site + .price-site {
        border-top: 1px solid var(--divider-color);
        padding-top: var(--rs-space-5);
      }
      header,
      .source-actions {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: var(--rs-space-3);
      }
      h3 {
        margin: 0 0 var(--rs-space-1);
        font-size: 16px;
      }
      .sources {
        display: grid;
        gap: var(--rs-space-3);
        margin-top: var(--rs-space-3);
      }
      .source-card {
        display: grid;
        gap: var(--rs-space-3);
        padding: var(--rs-space-3);
        border: 1px solid var(--divider-color);
        border-radius: 10px;
        background: var(--rs-fill);
      }
      .source-grid {
        display: grid;
        grid-template-columns: minmax(0, 1fr) minmax(140px, 0.6fr);
        gap: var(--rs-space-3);
      }
      .source-actions label {
        display: flex;
        align-items: center;
        gap: var(--rs-space-1);
        font-size: 13px;
      }
      .add-source,
      .remove-source {
        border: 0;
        background: transparent;
        color: var(--primary-color);
        font: inherit;
        cursor: pointer;
      }
      .add-source {
        min-height: 40px;
        border: 1px dashed var(--divider-color);
        border-radius: 10px;
      }
      .remove-source {
        color: var(--secondary-text-color);
      }
      .price-status {
        font-size: 13px;
        color: var(--primary-text-color);
      }
      .price-status.muted {
        color: var(--secondary-text-color);
      }
      .price-status.warning,
      .error {
        color: var(--rs-err-text);
      }
      @container (max-width: 520px) {
        .source-grid {
          grid-template-columns: 1fr;
        }
      }
    `,
  ];
}

declare global {
  interface HTMLElementTagNameMap {
    "rs-settings-price": RsSettingsPrice;
  }
}
