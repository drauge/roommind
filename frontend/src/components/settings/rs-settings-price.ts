/**
 * rs-settings-price – One electricity-price source and live status per home.
 */
import { css, html, nothing } from "lit";
import { customElement, property, state } from "lit/decorators.js";
import type { HomeAssistant, SiteConfig } from "../../types";
import { errorText } from "../../utils/errors";
import { localize } from "../../utils/localize";
import { describePriceStatus } from "../../utils/price-status";
import { RsSettingsBase } from "./rs-settings-base";
import "../shared/rs-field";

interface SitesResponse {
  sites: SiteConfig[];
}

const PRICE_DOMAINS = ["sensor", "binary_sensor", "input_boolean"];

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

  private async _savePrice(siteId: string, priceEntity: string) {
    const stored = this._sites.find((site) => site.site_id === siteId);
    if (!stored || stored.price_entity === priceEntity) return;
    const changed = { ...stored, price_entity: priceEntity };
    this._sites = this._sites.map((site) => (site.site_id === siteId ? changed : site));
    this._savingSiteId = siteId;
    this._error = "";
    try {
      const payload = Object.fromEntries(
        Object.entries(changed).filter(([key]) => key !== "room_count" && key !== "status"),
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
            <h3>${site.name}</h3>
            <rs-field .info=${localize("settings.price_entity_hint", l)}>
              <ha-entity-picker
                .hass=${this.hass}
                .value=${site.price_entity}
                .includeDomains=${PRICE_DOMAINS}
                .label=${localize("settings.price_entity", l)}
                ?disabled=${this._savingSiteId === site.site_id}
                allow-custom-entity
                @value-changed=${(e: CustomEvent) => {
                  const value = (e.detail?.value as string) ?? "";
                  void this._savePrice(site.site_id, value);
                }}
              ></ha-entity-picker>
            </rs-field>
            ${site.price_entity ? this._renderStatus(site, l) : nothing}
          </section>
        `,
      )}
      <div class="settings-section">
        <p class="note">${localize("settings.price_room_hint", l)}</p>
      </div>
    `;
  }

  private _renderStatus(site: SiteConfig, l: string) {
    const status = describePriceStatus(site.status?.price_status ?? null, site.price_entity, l);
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

      h3 {
        margin: 0 0 var(--rs-space-3);
        font-size: 16px;
      }

      .price-status {
        margin-top: var(--rs-space-3);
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
    `,
  ];
}

declare global {
  interface HTMLElementTagNameMap {
    "rs-settings-price": RsSettingsPrice;
  }
}
