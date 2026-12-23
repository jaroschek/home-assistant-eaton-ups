# Eaton UPS integration for Home Assistant

[![Version](https://img.shields.io/github/v/release/jaroschek/home-assistant-eaton-ups?label=version)](https://github.com/jaroschek/home-assistant-eaton-ups/releases/latest)
[![Validate for HACS](https://github.com/jaroschek/home-assistant-eaton-ups/workflows/Validate%20for%20HACS/badge.svg)](https://github.com/jaroschek/home-assistant-eaton-ups/actions/workflows/hacs.yaml)
[![Validate% with hassfest](https://github.com/jaroschek/home-assistant-eaton-ups/workflows/Validate%20with%20hassfest/badge.svg)](https://github.com/jaroschek/home-assistant-eaton-ups/actions/workflows/hassfest.yaml)

Custom Home Assistant integration for Eaton UPS devices and sensors through SNMP.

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

Use the `alarms` attribute of **Active alarms** to match a specific condition.
The keys are independent of your display language. The `alarm_oids` attribute
contains the original SNMP identifiers, including both OIDs for a shared
condition. Unknown OIDs remain visible and count as faults.

This template checks for a fan failure. Replace the example entity ID with
the one from your installation.

```jinja
{{ 'fan_failure' in (state_attr('sensor.ups_active_alarms', 'alarms') or []) }}
```

If a previously available table disappears or returns incomplete data, the
count becomes `unknown`. The attributes can still show confirmed rows.
**Alarm active** stays `on` for a confirmed fault and otherwise becomes
`unknown` until a complete reading is available. If neither table is supported,
both alarm entities remain `unknown`. A missing low-battery threshold affects
only the threshold sensor.

## Install
### HACS
The easiest way to install this component is by clicking the badge below, which adds this repo as a custom repo in your HASS instance.

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?category=Integration&owner=jaroschek&repository=home-assistant-eaton-ups)

You can also add the integration manually by copying `custom_components/eaton_ups` into `<HASS config directory>/custom_components`

## Polling interval

Set **Update interval** when adding a UPS or editing its options. Enter whole seconds
(minimum 5, default 60). For example, use 15 to follow a changing load more closely.
Each poll refreshes all readings for that UPS, so shorter intervals increase SNMP traffic.
