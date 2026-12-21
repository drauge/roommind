# Multiple homes (sites)

RoomMind can manage several independent physical homes in one Home Assistant instance and one RoomMind config entry. The code and stored data call each home a **site**.

Open **RoomMind → Settings → Homes** to add a site. Every site has its own location, IANA time zone, weather and outdoor sensors, presence policy, vacation state, outdoor limits, climate-control switch and shared compressor groups. Assign each room from its room page. New rooms always start in the default site.

Open **Settings → Energy Sources** to define any number of named providers for each home, such as electricity, gas or district heat. A provider can optionally have its own live price entity. Each home has a default provider, each room can override that default, and an individual climate device can override its room. Device overrides cover mixed rooms such as a district-heated radiator plus an electric AC.

The original `switch.roommind_climate_control` remains the integration-wide emergency master. A room can issue commands only when the integration master, its site master and its room switch are all enabled. The original vacation switch remains a compatibility control for the default site, while every site also receives a stable site-specific vacation switch.

Schedules are evaluated in the room site's civil time. If RoomMind cannot read schedule blocks for a site whose time zone differs from Home Assistant's time zone, it applies the configured safe off/eco policy instead of trusting the Home Assistant-global schedule state.

## Migration

Existing storage is migrated automatically and idempotently to one `default` site. Existing room dictionaries, entity IDs, thermal models and history files remain in place. Legacy top-level settings remain as default-site compatibility aliases during the transition.

Moving a room does not reset its model or rewrite old history. Historical samples already contain their recorded outdoor and solar inputs. A large environmental change may make a manual learning reset advisable, but RoomMind never performs one implicitly.

Thermal models remain keyed by Home Assistant area ID, which is unique within one Home Assistant instance. The coordinator activates the room's site snapshot before model training and prediction, so outdoor temperature, weather and solar inputs do not cross homes. No model-storage migration is required for multiple homes.

Legacy single-price configurations migrate to one electricity source automatically. Existing untagged price history belongs only to the home's default source; new history records its source ID so tariffs from different providers cannot train each other's price bands.

## Private deployment overlays

The generic integration does not import deployment-specific site names, coordinates or entity IDs. A private fork can keep those values in one standalone manifest and remove that file before contributing the generic implementation. Such a manifest is documentation/deployment input only; it is not loaded by RoomMind at runtime.

Site deletion is non-cascading and is blocked while any room still references the site. Remove rooms from shared groups and reassign them before deletion.

## Backup and rollback

Create a Home Assistant backup before installing a development build. Once more than one site is configured, an older RoomMind release cannot safely interpret the configuration. Rolling back requires restoring both the earlier RoomMind version and the pre-migration `.storage/roommind` data from backup. Do not copy multi-site storage into a pre-feature release.

## Privacy and diagnostics

Site coordinates, presence sources, notification targets and names may be sensitive. RoomMind does not geocode, send telemetry or add external services. Diagnostics round site coordinates to whole degrees, alias site names, and omit presence sources and notification targets.
