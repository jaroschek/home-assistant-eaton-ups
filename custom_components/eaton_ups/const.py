"""Constants for the Eaton UPS integration."""

from __future__ import annotations

from datetime import timedelta
from enum import Enum, StrEnum

from homeassistant.const import Platform

DOMAIN = "eaton_ups"

MANUFACTURER = "Eaton"

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.SENSOR,
]

ATTR_NAME = "name"
ATTR_HOST = "host"
ATTR_PORT = "port"
ATTR_UPDATE_INTERVAL = "update_interval"
ATTR_SNMP_VALUE = "snmp_value"
ATTR_VERSION = "version"
ATTR_COMMUNITY = "community"
ATTR_USERNAME = "username"
ATTR_AUTH_PROTOCOL = "auth_protocol"
ATTR_AUTH_KEY = "auth_key"
ATTR_PRIV_PROTOCOL = "priv_protocol"
ATTR_PRIV_KEY = "priv_key"


class SnmpVersion(StrEnum):
    """Enum with snmp versions."""

    V1 = "1"
    V3 = "3"


class AuthProtocol(StrEnum):
    """Enum with snmp auth protocol options."""

    NO_AUTH = "no auth"
    MD5 = "md5"
    SHA = "sha"
    SHA_224 = "sha224"
    SHA_256 = "sha256"
    SHA_384 = "sha384"
    SHA_512 = "sha512"


class PrivProtocol(StrEnum):
    """Enum with snmp priv protocol options."""

    NO_PRIV = "no priv"
    AES = "aes"
    AES_192 = "aes192"
    AES_256 = "aes256"
    DES = "des"


SNMP_API_CLIENT = "snmp_api_client"

SNMP_PORT_DEFAULT = 161
UPDATE_INTERVAL_DEFAULT = 60
UPDATE_INTERVAL_MIN = 5
UPDATE_INTERVAL_MAX = timedelta.max // timedelta(seconds=1)

SNMP_OID_IDENT_SYSTEM_NAME = "1.3.6.1.2.1.1.1.0"
SNMP_OID_IDENT_PRODUCT_NAME = "1.3.6.1.4.1.534.1.1.2.0"
SNMP_OID_IDENT_PRODUCT_NAME_XUPS = "1.3.6.1.2.1.33.1.1.2.0"
SNMP_OID_IDENT_FIRMWARE_VERSION = "1.3.6.1.4.1.534.1.1.3.0"
SNMP_OID_IDENT_FIRMWARE_VERSION_XUPS = "1.3.6.1.2.1.33.1.1.3.0"
SNMP_OID_IDENT_PART_NUMBER = "1.3.6.1.4.1.534.1.1.5.0"
SNMP_OID_IDENT_SERIAL_NUMBER = "1.3.6.1.4.1.534.1.1.6.0"
# UPS-MIB upsIdentName is an administrator-defined label.
SNMP_OID_IDENT_UPS_NAME = "1.3.6.1.2.1.33.1.1.5.0"
# Keep the old constant available to code using the legacy identifier.
SNMP_OID_IDENT_SERIAL_NUMBER_XUPS = SNMP_OID_IDENT_UPS_NAME

# Preserve leading zeros in identifiers and significant digits in versions.
SNMP_IDENT_OIDS = (
    SNMP_OID_IDENT_SYSTEM_NAME,
    SNMP_OID_IDENT_PRODUCT_NAME,
    SNMP_OID_IDENT_PRODUCT_NAME_XUPS,
    SNMP_OID_IDENT_PART_NUMBER,
    SNMP_OID_IDENT_SERIAL_NUMBER,
    SNMP_OID_IDENT_UPS_NAME,
    SNMP_OID_IDENT_FIRMWARE_VERSION,
    SNMP_OID_IDENT_FIRMWARE_VERSION_XUPS,
)

SNMP_OID_BATTERY_REMAINING = "1.3.6.1.4.1.534.1.2.1.0"
SNMP_OID_BATTERY_VOLTAGE = "1.3.6.1.4.1.534.1.2.2.0"
SNMP_OID_BATTERY_CURRENT = "1.3.6.1.4.1.534.1.2.3.0"
SNMP_OID_BATTERY_CAPACITY = "1.3.6.1.4.1.534.1.2.4.0"
SNMP_OID_BATTERY_ABM_STATUS = "1.3.6.1.4.1.534.1.2.5.0"
SNMP_OID_BATTERY_LAST_REPLACED = "1.3.6.1.4.1.534.1.2.6.0"
SNMP_OID_BATTERY_FAILURE = "1.3.6.1.4.1.534.1.2.7.0"
SNMP_OID_BATTERY_NOT_PRESENT = "1.3.6.1.4.1.534.1.2.8.0"
SNMP_OID_BATTERY_AGED = "1.3.6.1.4.1.534.1.2.9.0"
SNMP_OID_BATTERY_LOW_CAPACITY = "1.3.6.1.4.1.534.1.2.10.0"
SNMP_OID_BATTERY_TEST_STATUS = "1.3.6.1.4.1.534.1.8.2.0"

# Utility frequency in tenths of a hertz, with UPS-MIB input line 1 as fallback.
SNMP_OID_INPUT_FREQUENCY = "1.3.6.1.4.1.534.1.3.1.0"
SNMP_OID_INPUT_FREQUENCY_RFC1628 = "1.3.6.1.2.1.33.1.3.3.1.2.1"
SNMP_OID_INPUT_NUM_PHASES = "1.3.6.1.4.1.534.1.3.3.0"
SNMP_OID_INPUT_PHASE = "1.3.6.1.4.1.534.1.3.4.1.1.index"
SNMP_OID_INPUT_VOLTAGE = "1.3.6.1.4.1.534.1.3.4.1.2.index"
SNMP_OID_INPUT_CURRENT = "1.3.6.1.4.1.534.1.3.4.1.3.index"
SNMP_OID_INPUT_WATTS = "1.3.6.1.4.1.534.1.3.4.1.4.index"
SNMP_OID_INPUT_NAME = "1.3.6.1.4.1.534.1.3.4.1.6.index"
SNMP_OID_INPUT_SOURCE = "1.3.6.1.4.1.534.1.3.5.0"
SNMP_OID_INPUT_STATUS = "1.3.6.1.4.1.534.1.3.9.0"

SNMP_OID_OUTPUT_LOAD_TOTAL = "1.3.6.1.4.1.534.1.4.1.0"
SNMP_OID_OUTPUT_NUM_PHASES = "1.3.6.1.4.1.534.1.4.3.0"
SNMP_OID_OUTPUT_PHASE = "1.3.6.1.4.1.534.1.4.4.1.1.index"
SNMP_OID_OUTPUT_VOLTAGE = "1.3.6.1.4.1.534.1.4.4.1.2.index"
SNMP_OID_OUTPUT_CURRENT = "1.3.6.1.4.1.534.1.4.4.1.3.index"
SNMP_OID_OUTPUT_WATTS = "1.3.6.1.4.1.534.1.4.4.1.4.index"
SNMP_OID_OUTPUT_NAME = "1.3.6.1.4.1.534.1.4.4.1.6.index"
SNMP_OID_OUTPUT_LOAD = "1.3.6.1.4.1.534.1.4.4.1.8.index"
SNMP_OID_OUTPUT_SOURCE = "1.3.6.1.4.1.534.1.4.5.0"
SNMP_OID_OUTPUT_CUMULATIVE_ENERGY = "1.3.6.1.4.1.534.1.4.7.0"
SNMP_OID_OUTPUT_STATUS = "1.3.6.1.4.1.534.1.4.10.0"

SNMP_OID_AMBIENT_TEMPERATURE = "1.3.6.1.4.1.534.1.6.1.0"
SNMP_OID_AMBIENT_HUMIDITY = "1.3.6.1.4.1.534.1.6.4.0"

# EATON-EMP-MIB (legacy external probe).
SNMP_OID_REMOTE_TEMPERATURE = "1.3.6.1.4.1.534.1.6.5.0"
SNMP_OID_REMOTE_HUMIDITY = "1.3.6.1.4.1.534.1.6.6.0"
SNMP_OID_CONTACT_COUNT = "1.3.6.1.4.1.534.1.6.7.0"
SNMP_OID_CONTACT_STATE = "1.3.6.1.4.1.534.1.6.8.1.3"

# EATON-SENSOR-MIB. Each reading is indexed by sensor and probe number.
SNMP_SENSOR_ROOT = "1.3.6.1.4.1.534.6.8.1"
SNMP_OID_SENSOR_COUNT = f"{SNMP_SENSOR_ROOT}.1.1.0"
SNMP_OID_SENSOR_STATUS = f"{SNMP_SENSOR_ROOT}.1.4.1.1"
SNMP_OID_TEMPERATURE_UNIT = f"{SNMP_SENSOR_ROOT}.2.5.0"

# Alarm counts and tables. UPS-MIB (RFC 1628) and the Eaton XUPS-MIB each define
# an active alarm table; a device may populate either or both.
SNMP_OID_ALARMS_PRESENT = "1.3.6.1.2.1.33.1.6.1.0"
SNMP_OID_ALARM_DESCR = "1.3.6.1.2.1.33.1.6.2.1.2.index"
SNMP_OID_ALARMS_PRESENT_XUPS = "1.3.6.1.4.1.534.1.7.1.0"
SNMP_OID_ALARM_DESCR_XUPS = "1.3.6.1.4.1.534.1.7.2.1.2.index"
SNMP_OID_CONFIG_LOW_BATTERY_TIME = "1.3.6.1.2.1.33.1.9.7.0"

ALARM_TABLES = (
    (SNMP_OID_ALARMS_PRESENT, SNMP_OID_ALARM_DESCR.removesuffix("index")),
    (SNMP_OID_ALARMS_PRESENT_XUPS, SNMP_OID_ALARM_DESCR_XUPS.removesuffix("index")),
)

# The description column contains an OID, not a row number. Use the same key
# for a condition reported by both MIBs, regardless of the display language.
ALARM_NAMES = {
    # UPS-MIB (RFC 1628)
    "1.3.6.1.2.1.33.1.6.3.1": "battery_bad",
    "1.3.6.1.2.1.33.1.6.3.2": "on_battery",
    "1.3.6.1.2.1.33.1.6.3.3": "low_battery",
    "1.3.6.1.2.1.33.1.6.3.4": "depleted_battery",
    "1.3.6.1.2.1.33.1.6.3.5": "temperature_bad",
    "1.3.6.1.2.1.33.1.6.3.6": "input_bad",
    "1.3.6.1.2.1.33.1.6.3.7": "output_bad",
    "1.3.6.1.2.1.33.1.6.3.8": "output_overload",
    "1.3.6.1.2.1.33.1.6.3.9": "on_bypass",
    "1.3.6.1.2.1.33.1.6.3.10": "bypass_bad",
    "1.3.6.1.2.1.33.1.6.3.11": "output_off_as_requested",
    "1.3.6.1.2.1.33.1.6.3.12": "ups_off_as_requested",
    "1.3.6.1.2.1.33.1.6.3.13": "charger_failed",
    "1.3.6.1.2.1.33.1.6.3.14": "output_off",
    "1.3.6.1.2.1.33.1.6.3.15": "ups_system_off",
    "1.3.6.1.2.1.33.1.6.3.16": "fan_failure",
    "1.3.6.1.2.1.33.1.6.3.17": "fuse_failure",
    "1.3.6.1.2.1.33.1.6.3.18": "general_fault",
    "1.3.6.1.2.1.33.1.6.3.19": "diagnostic_test_failed",
    "1.3.6.1.2.1.33.1.6.3.20": "communications_lost",
    "1.3.6.1.2.1.33.1.6.3.21": "awaiting_power",
    "1.3.6.1.2.1.33.1.6.3.22": "shutdown_pending",
    "1.3.6.1.2.1.33.1.6.3.23": "shutdown_imminent",
    "1.3.6.1.2.1.33.1.6.3.24": "test_in_progress",
    # Eaton XUPS-MIB
    "1.3.6.1.4.1.534.1.7.3": "on_battery",
    "1.3.6.1.4.1.534.1.7.4": "low_battery",
    "1.3.6.1.4.1.534.1.7.5": "utility_power_restored",
    "1.3.6.1.4.1.534.1.7.6": "return_from_low_battery",
    "1.3.6.1.4.1.534.1.7.7": "output_overload",
    "1.3.6.1.4.1.534.1.7.8": "internal_failure",
    "1.3.6.1.4.1.534.1.7.9": "depleted_battery",
    "1.3.6.1.4.1.534.1.7.10": "inverter_failure",
    "1.3.6.1.4.1.534.1.7.11": "on_bypass",
    "1.3.6.1.4.1.534.1.7.12": "bypass_bad",
    "1.3.6.1.4.1.534.1.7.13": "output_off",
    "1.3.6.1.4.1.534.1.7.14": "input_bad",
    "1.3.6.1.4.1.534.1.7.15": "building_alarm",
    "1.3.6.1.4.1.534.1.7.16": "shutdown_imminent",
    "1.3.6.1.4.1.534.1.7.17": "on_inverter",
    "1.3.6.1.4.1.534.1.7.20": "breaker_open",
    "1.3.6.1.4.1.534.1.7.21": "alarm_entry_added",
    "1.3.6.1.4.1.534.1.7.22": "alarm_entry_removed",
    "1.3.6.1.4.1.534.1.7.23": "battery_bad",
    "1.3.6.1.4.1.534.1.7.24": "output_off_as_requested",
    "1.3.6.1.4.1.534.1.7.25": "diagnostic_test_failed",
    "1.3.6.1.4.1.534.1.7.26": "communications_lost",
    "1.3.6.1.4.1.534.1.7.27": "shutdown_pending",
    "1.3.6.1.4.1.534.1.7.28": "test_in_progress",
    "1.3.6.1.4.1.534.1.7.29": "ambient_temperature_bad",
    "1.3.6.1.4.1.534.1.7.30": "loss_of_redundancy",
    "1.3.6.1.4.1.534.1.7.31": "temperature_bad",
    "1.3.6.1.4.1.534.1.7.32": "charger_failed",
    "1.3.6.1.4.1.534.1.7.33": "fan_failure",
    "1.3.6.1.4.1.534.1.7.34": "fuse_failure",
    "1.3.6.1.4.1.534.1.7.35": "power_switch_bad",
    "1.3.6.1.4.1.534.1.7.36": "module_failure",
    "1.3.6.1.4.1.534.1.7.37": "on_alternate_power_source",
    "1.3.6.1.4.1.534.1.7.38": "alternate_power_not_available",
    "1.3.6.1.4.1.534.1.7.39": "notice_condition",
    "1.3.6.1.4.1.534.1.7.40": "remote_temperature_bad",
    "1.3.6.1.4.1.534.1.7.41": "remote_humidity_bad",
    "1.3.6.1.4.1.534.1.7.42": "output_bad",
    "1.3.6.1.4.1.534.1.7.43": "awaiting_power",
    "1.3.6.1.4.1.534.1.7.44": "on_maintenance_bypass",
    "1.3.6.1.4.1.534.1.7.51": "output_not_protected",
    "1.3.6.1.4.1.534.1.7.52": "charger_voltage",
    "1.3.6.1.4.1.534.1.7.53": "short_circuit",
    "1.3.6.1.4.1.534.1.7.54": "emergency_switch_off",
    "1.3.6.1.4.1.534.1.7.55": "battery_not_present",
    "1.3.6.1.4.1.534.1.7.56": "thermal_overload",
    "1.3.6.1.4.1.534.1.7.57": "input_wiring_fault",
    "1.3.6.1.4.1.534.1.7.58": "battery_communication_lost",
    "1.3.6.1.4.1.534.1.7.59": "on_buck",
    "1.3.6.1.4.1.534.1.7.60": "on_boost",
    "1.3.6.1.4.1.534.1.7.61": "on_high_efficiency",
    "1.3.6.1.4.1.534.1.7.62": "degraded_mode",
}

# Include operating modes and recovery events in the count, but never notify
# for them. Unknown alarm OIDs are treated as faults.
ALARMS_INFORMATIONAL = frozenset(
    {
        "alarm_entry_added",
        "alarm_entry_removed",
        "on_boost",
        "on_buck",
        "on_high_efficiency",
        "on_inverter",
        "output_off_as_requested",
        "return_from_low_battery",
        "test_in_progress",
        "ups_off_as_requested",
        "utility_power_restored",
    }
)


class YesNo(Enum):
    """Mapping for yes/no."""

    yes = 1
    no = 2


# The member names are public Home Assistant states. Values are Eaton SNMP codes.
class AbmStatus(Enum):
    """Advanced Battery Management status."""

    charging = 1
    discharging = 2
    floating = 3
    resting = 4
    device_unknown = 5
    disconnected = 6
    under_test = 7
    check_battery = 8


class BatteryTestStatus(Enum):
    """Values for Battery Test Status."""

    device_unknown = 1
    passed = 2
    failed = 3
    in_progress = 4
    not_supported = 5
    inhibited = 6
    scheduled = 7


class InputSource(Enum):
    """Values for Input Source."""

    other = 1
    no_source = 2
    primary_utility = 3
    bypass_feed = 4
    secondary_utility = 5
    generator = 6
    flywheel = 7
    fuel_cell = 8


class InputStatus(Enum):
    """Values for Input Status."""

    device_unknown = 0
    bad = 1
    good = 2


class OutputSource(Enum):
    """Values for Output Source."""

    other = 1
    no_source = 2
    normal = 3
    bypass = 4
    battery = 5
    booster = 6
    reducer = 7
    parallel_capacity = 8
    parallel_redundant = 9
    high_efficiency_mode = 10
    maintenance_bypass = 11
    ess_mode = 12


class OutputStatus(Enum):
    """Values for Output Status."""

    device_unknown = 0
    not_powered = 1
    not_protected = 2
    protected = 3
    powered_no_continuity = 4
