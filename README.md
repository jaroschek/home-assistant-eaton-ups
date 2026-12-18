# Eaton UPS integration for Home Assistant

[![Version](https://img.shields.io/github/v/release/jaroschek/home-assistant-eaton-ups?label=version)](https://github.com/jaroschek/home-assistant-eaton-ups/releases/latest)
[![Validate for HACS](https://github.com/jaroschek/home-assistant-eaton-ups/workflows/Validate%20for%20HACS/badge.svg)](https://github.com/jaroschek/home-assistant-eaton-ups/actions/workflows/hacs.yaml)
[![Validate% with hassfest](https://github.com/jaroschek/home-assistant-eaton-ups/workflows/Validate%20with%20hassfest/badge.svg)](https://github.com/jaroschek/home-assistant-eaton-ups/actions/workflows/hassfest.yaml)

Custom Home Assistant integration for Eaton UPS devices and sensors through SNMP.

## Install
### HACS
The easiest way to install this component is by clicking the badge below, which adds this repo as a custom repo in your HASS instance.

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?category=Integration&owner=jaroschek&repository=home-assistant-eaton-ups)

You can also add the integration manually by copying `custom_components/eaton_ups` into `<HASS config directory>/custom_components`

## Polling interval

Set **Update interval** when adding a UPS or editing its options. Enter whole seconds
(minimum 5, default 60). For example, use 15 to follow a changing load more closely.
Each poll refreshes all readings for that UPS, so shorter intervals increase SNMP traffic.
