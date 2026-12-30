# Eaton UPS integration for Home Assistant

[![Version](https://img.shields.io/github/v/release/jaroschek/home-assistant-eaton-ups?label=version)](https://github.com/jaroschek/home-assistant-eaton-ups/releases/latest)
[![Validate for HACS](https://github.com/jaroschek/home-assistant-eaton-ups/workflows/Validate%20for%20HACS/badge.svg)](https://github.com/jaroschek/home-assistant-eaton-ups/actions/workflows/hacs.yaml)
[![Validate% with hassfest](https://github.com/jaroschek/home-assistant-eaton-ups/workflows/Validate%20with%20hassfest/badge.svg)](https://github.com/jaroschek/home-assistant-eaton-ups/actions/workflows/hassfest.yaml)

Custom Home Assistant integration for Eaton UPS devices and sensors through SNMP.

## Upgrading to 1.7.0

**Breaking change for automations and templates.** Six sensors now use named
states. Existing comparisons against numeric codes will stop matching. Entity
IDs and unique IDs stay the same. You can keep your existing UPS configuration.

Review state triggers (`from`, `to`, `not_from`, `not_to`), conditions, templates
and dashboard cards that reference these sensors. In the visual editor, select
the state again. In YAML, use the keys below regardless of your display language.
For example, change `to: "3"` to `to: failed` for **Battery Test Status**.
The same code means `protected` for **Output Status**.

| Old code | Battery ABM Status | Battery Test Status |
|---|---|---|
| 1 | `charging` | `device_unknown` |
| 2 | `discharging` | `passed` |
| 3 | `floating` | `failed` |
| 4 | `resting` | `in_progress` |
| 5 | `device_unknown` | `not_supported` |
| 6 | `disconnected` | `inhibited` |
| 7 | `under_test` | `scheduled` |
| 8 | `check_battery` | — |

| Old code | Input Source | Output Source |
|---|---|---|
| 1 | `other` | `other` |
| 2 | `no_source` | `no_source` |
| 3 | `primary_utility` | `normal` |
| 4 | `bypass_feed` | `bypass` |
| 5 | `secondary_utility` | `battery` |
| 6 | `generator` | `booster` |
| 7 | `flywheel` | `reducer` |
| 8 | `fuel_cell` | `parallel_capacity` |
| 9 | — | `parallel_redundant` |
| 10 | — | `high_efficiency_mode` |
| 11 | — | `maintenance_bypass` |
| 12 | — | `ess_mode` |

| Old code | Input Status | Output Status |
|---|---|---|
| 0 | `device_unknown` | `device_unknown` |
| 1 | `bad` | `not_powered` |
| 2 | `good` | `not_protected` |
| 3 | — | `protected` |
| 4 | — | `powered_no_continuity` |

The `snmp_value` attribute holds the original integer code. For example,
`{{ state_attr('sensor.ups_battery_test_status', 'snmp_value') }}` returns
`3` when the test failed. Substitute your own entity ID.

`device_unknown` means the UPS explicitly reported an unknown status.
Home Assistant shows `unknown` when a reading is missing or the code is
unrecognized. An unrecognized integer remains available in `snmp_value`.

## Battery warnings

The **Battery Failure**, **Battery Not Present**, **Battery Aged** and
**Battery Low Capacity** sensors follow the individual Eaton battery flags.
A value of `1` raises a warning and `2` clears it. Missing or invalid readings,
including `0`, show as `unknown` and leave any existing notification in place.
A successful battery test alone does not clear a battery flag.

## UPS alarms

The integration reads the active alarm tables in both the standard UPS-MIB
and Eaton's XUPS-MIB. These tables show current conditions. An event that
appears only in the UPS history may never appear here.

| Diagnostic entity | What it reports |
|---|---|
| **Active alarms** | Number of distinct conditions, including informational entries. The same condition reported by both tables counts once. |
| **Alarm active** | A problem when at least one fault is confirmed. Use this binary sensor for general alert automations. |
| **Low battery time** | The configured threshold in minutes at which the UPS declares a low battery. **Battery Remaining** shows the current runtime estimate. |

For example, a 9PX may report both `on_inverter` and `return_from_low_battery`
in normal operation. **Active alarms** then reads `2` and **Alarm active** is
`off`. A new fault creates a persistent notification listing the problems.
The notification updates when the problems change and clears after a complete
read confirms that no faults remain.

Some network cards keep counting an alarm after its row disappears. If the
integration reads at least one valid row and reaches the end of the alarm
column without an error, it uses the entries it found. For example, if the
card reports two alarms but only lists `return_from_low_battery`, **Active
alarms** reads `1` and **Alarm active** is `off`.

Use the `alarms` attribute of **Active alarms** to match a specific condition.
The keys are independent of your display language. The `alarm_oids` attribute
contains the original SNMP identifiers, including both OIDs for a shared
condition. Unknown OIDs remain visible and count as faults.

This template checks for a fan failure. Replace the example entity ID with
the one from your installation.

```jinja
{{ 'fan_failure' in (state_attr('sensor.ups_active_alarms', 'alarms') or []) }}
```

If a previously available table disappears, a positive count has no visible
rows, or a read fails before the table ends, the count becomes `unknown`.
The attributes can still show confirmed rows.
**Alarm active** stays `on` for a confirmed fault and otherwise becomes
`unknown` until a complete reading is available. If neither table is supported,
both alarm entities remain `unknown`. A missing low-battery threshold affects
only the threshold sensor.

## Ambient temperature

Home Assistant adds **Ambient temperature** when the UPS first reports a valid
`xupsEnvAmbientTemp` reading (`1.3.6.1.4.1.534.1.6.1.0`). This sensor measures
the temperature near the UPS or its network card in whole degrees Celsius.
If the reading disappears or falls outside the XUPS-MIB range of −100 to
200 °C, the sensor shows `unknown` until a valid reading returns.

## Environmental monitoring probes

The integration automatically discovers ambient humidity and external
Environmental Monitoring Probes (EMP) on the UPS network card. Each reading
appears on the UPS device once the card reports a valid value. The existing
**Ambient temperature** entity keeps its name and ID.

| Source | Available readings |
|---|---|
| XUPS-MIB | Ambient temperature and relative humidity near the UPS or network card |
| EATON-EMP-MIB | External temperature, relative humidity and up to two dry contacts (open or closed) |
| EATON-SENSOR-MIB | Temperature, relative humidity and digital inputs (active or inactive) for up to three sensor devices, each with up to two channels of each kind |

For example, **EMP 2.1 temperature** is the first temperature channel on
sensor device 2. The integration uses the card's sensor and channel indices
to identify readings. When the card reports indexed probes, these take
precedence over the legacy EMP readings. Digital inputs follow the polarity
configured on the card.

The integration checks for new probes every five minutes and after a reload.
Known channels update at the UPS polling interval. Disabled or disconnected
channels show `unknown`. Indexed temperatures require a valid unit from the
card. Home Assistant displays the readings in your preferred temperature unit.
The integration only reads the probes and never changes their settings.

## Install
### HACS
The easiest way to install this component is by clicking the badge below, which adds this repo as a custom repo in your HASS instance.

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?category=Integration&owner=jaroschek&repository=home-assistant-eaton-ups)

You can also add the integration manually by copying `custom_components/eaton_ups` into `<HASS config directory>/custom_components`

## SNMPv3 on older network cards

Use AES when your card supports it. For older cards that require DES, select
`des` under **Privacy protocol** during setup or in the integration options.
Select the **Authentication protocol** configured on the card (for example,
`md5`) and enter both the authentication key and the privacy key. The integration
keeps your selected protocols and never switches to DES automatically.

## Polling interval

Set **Update interval** when adding a UPS or editing its options. Enter whole seconds
(minimum 5, default 60). For example, use 15 to follow a changing load more closely.
Each poll refreshes all readings for that UPS, so shorter intervals increase SNMP traffic.
