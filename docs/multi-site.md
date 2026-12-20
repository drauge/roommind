# Multiple homes (sites)

RoomMind can manage several independent physical homes in one Home Assistant instance and one RoomMind config entry. The code and stored data call each home a **site**.

Open **RoomMind → Settings → Homes** to add a site. Every site has its own location, IANA time zone, weather and outdoor sensors, energy price, presence policy, vacation state, outdoor limits, climate-control switch and shared compressor groups. Assign each room from its room page. New rooms always start in the default site.

The original `switch.roommind_climate_control` remains the integration-wide emergency master. A room can issue commands only when the integration master, its site master and its room switch are all enabled. The original vacation switch remains a compatibility control for the default site, while every site also receives a stable site-specific vacation switch.

Schedules are evaluated in the room site's civil time. If RoomMind cannot read schedule blocks for a site whose time zone differs from Home Assistant's time zone, it applies the configured safe off/eco policy instead of trusting the Home Assistant-global schedule state.

## Migration

Existing storage is migrated automatically and idempotently to one `default` site. Existing room dictionaries, entity IDs, thermal models and history files remain in place. Legacy top-level settings remain as default-site compatibility aliases during the transition.

Moving a room does not reset its model or rewrite old history. Historical samples already contain their recorded outdoor and solar inputs. A large environmental change may make a manual learning reset advisable, but RoomMind never performs one implicitly.

Site deletion is non-cascading and is blocked while any room still references the site. Remove rooms from shared groups and reassign them before deletion.

## Backup and rollback

Create a Home Assistant backup before installing a development build. Once more than one site is configured, an older RoomMind release cannot safely interpret the configuration. Rolling back requires restoring both the earlier RoomMind version and the pre-migration `.storage/roommind` data from backup. Do not copy multi-site storage into a pre-feature release.

## Privacy and diagnostics

Site coordinates, presence sources, notification targets and names may be sensitive. RoomMind does not geocode, send telemetry or add external services. Diagnostics round site coordinates to whole degrees, alias site names, and omit presence sources and notification targets.
