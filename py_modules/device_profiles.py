ASUS_SYSFS = {
    "driver": "sysfs",
    "led_name": "ally:rgb:joystick_rings",
    "color_order": "rgb",
    "zones": 4,
    "supported_effects": ["breathing", "rainbow", "wave", "cycle", "spiral"],
    "color_correction": [1.0, 0.85, 1.0],
    "experimental": [],
}

ASUS_ALLY_HID = {
    "driver": "hid_asus_ally",
    "color_order": "rgb",
    "zones": 4,
    "allow_sysfs_fallback": False,
    # No "spiral": that renders as the Legion-only firmware effect ("Espiral GO").
    "supported_effects": ["breathing", "rainbow", "wave", "cycle"],
    "color_correction": [1.0, 0.85, 1.0],
    "conflicts_with_system_rgb": True,
    "hhd_rgb_takeover": True,
    "sleep_charging": "hid_asus_ally",
    "experimental": [],
}

ASUS_SYSFS_SLEEP = {
    **ASUS_SYSFS,
    "sleep_charging": "hid_asus_ally",
}

MSI_HID = {
    "driver": "hid_msi",
    "color_order": "bgr",
    "zones": 9,
    "supported_effects": ["breathing", "rainbow", "wave", "cycle", "spiral"],
    "swap_sticks": True,
    "experimental": [],
}

# Power-button ring LED control via the Embedded Controller (see power_led.py).
# Each entry is an EC byte/bit to SET to turn the LED off (cleared = on); polarity is
# uniform across Legion devices. Offsets reverse-engineered from each device's DSDT
# (GZFD.WMAF -> SLT2) and verified on hardware. A list because the original Legion Go
# uses two separate fields (awake + suspend) while Go S / Go 2 use a single shared bit.
POWER_LED_LPBL = [{"offset": 0x10, "mask": 0x40}]  # Go S, Go 2 (LPBL, awake+suspend)
POWER_LED_LEDPM = [  # original Legion Go (LEDP awake + LEDM suspend)
    {"offset": 0x52, "mask": 0x20, "state": "awake"},
    {"offset": 0x58, "mask": 0x01, "state": "suspend"},
]

LEGION_GO_HID = {
    "driver": "hid_legion_go",
    "color_order": "rgb",
    "zones": 2,
    "supported_effects": ["breathing", "rainbow", "spiral"],
    "gradient_crossfade": True,
    "experimental": [],
}

LEGION_GO_S_HID = {
    "driver": "hid_legion_go_s",
    "color_order": "rgb",
    "zones": 2,
    "supported_effects": ["breathing", "rainbow", "spiral"],
    "gradient_crossfade": True,
    "experimental": [],
}

VALVE_LEDS = {
    "driver": "valve_leds",
    "color_order": "rgb",
    "zones": 17,
    "layout_kind": "bar",
    "reverse_zones": True,
    "supported_effects": ["breathing", "rainbow", "wave", "cycle", "comet", "sparkle", "ripple", "aurora"],
    "conflicts_with_system_rgb": True,
    "persistent_startup": True,
    # Steam's LEDManager paints download progress on this bar.
    "yields_to_steam_downloads": True,
    "experimental": [],
}

OXP_HID = {
    "driver": "hid_oxp_v2",
    "color_order": "rgb",
    "zones": 1,
    "max_render_fps": 20,
    "supported_effects": ["breathing", "rainbow", "wave", "cycle"],
    "conflicts_with_system_rgb": True,
    "experimental": [],
}

OXP_APEX_HID = {
    **OXP_HID,
    "driver": "hid_oxp_apex_v2",
    "hhd_rgb_takeover": True,
}

OXP_SYSFS = {
    "driver": "sysfs",
    "color_order": "rgb",
    "latch": [["enabled", "true"], ["effect", "monocolor"]],
    "max_render_fps": 10,
    "supported_effects": ["breathing", "rainbow", "wave", "cycle"],
    "conflicts_with_system_rgb": True,
    "experimental": [],
}

OXP_APEX = {
    **OXP_SYSFS,
    "prefer_hid": True,
    "hhd_rgb_takeover": True,
}

PORTAL_SYSFS = {
    "driver": "multi_sysfs",
    "color_order": "bgr",
    "zones": 1,
    "max_render_fps": 10,
    "supported_effects": ["breathing", "rainbow", "wave", "cycle"],
    "experimental": [],
}

# The device tree wires rgb:l1/r1 to HTR3212 channels 10-12 and l2-l4/r2-r4 to 1-9;
# zones follow channel order, as on Android.
AYN_THOR_STICK_RINGS = {
    **PORTAL_SYSFS,
    "zones": 8,
    "stick_groups": [[1], [2], [3], [0], [5], [6], [7], [4]],
}


STICK_CHANNELS_SYSFS = {
    "driver": "discrete_sysfs",
    "color_order": "rgb",
    "zones": 1,
    "max_render_fps": 10,
    "supported_effects": ["breathing", "rainbow", "wave", "cycle"],
    "experimental": [],
}

# Zones run clockwise from each stick's top-left LED, which is l4 on the left ring
# and r1 on the right one.
AYN_ODIN3_STICK_CHANNELS = {
    **STICK_CHANNELS_SYSFS,
    "zones": 8,
    "stick_groups": [[3], [0], [1], [2], [4], [5], [6], [7]],
    "stick_positions": 4,
}

DEVICE_TREE_PROFILES = {
    "AYN Thor": AYN_THOR_STICK_RINGS,
}

STICK_CHANNEL_PROFILES = {
    "AYN Odin 3": AYN_ODIN3_STICK_CHANNELS,
}

OMEN_PLATFORM = {
    "driver": "hp_omen_platform",
    "color_order": "rgb",
    "zones": 1,
    "brightness": False,
    "max_render_fps": 2,
    "supported_effects": ["breathing", "rainbow", "wave", "cycle"],
    "experimental": [],
}

GENERIC = {
    "driver": "sysfs",
    "color_order": "rgb",
    "zones": 0,
    "supported_effects": ["breathing", "rainbow", "wave", "cycle"],
    "experimental": ["color", "brightness", "effects", "ambilight"],
}

ASUS_SYSFS["fallback"] = ASUS_ALLY_HID
ASUS_SYSFS_SLEEP["fallback"] = ASUS_ALLY_HID
# Xbox Ally boards: hid-asus-ally repaints the right ring unless the all-zone command goes first.
XBOX_ALLY_HID = {**ASUS_ALLY_HID, "aura_all_zone": True}
# Xbox Ally X20 (RC74XA): verified on hardware — per-zone 0x03/0x04 is ignored by the right ring
# and 0x5A 0xD1 0x08 (stock hid-asus-ally) turns the right ring off. Drive both rings uniformly
# via 0x5A 0xB3 zone 0x00 + 0x5A 0xB5/0xB4 feature reports and manage the green Xbox button LED.
XBOX_ALLY_X20_HID = {
    **ASUS_ALLY_HID,
    "zones": 1,
    "layout_kind": "uniform",
    "max_render_fps": 15,
    "aura_feature_all_zone": True,
    "xbox_button_led": True,
}
XBOX_ALLY_SYSFS = {**ASUS_SYSFS, "fallback": XBOX_ALLY_HID}
XBOX_ALLY_SYSFS_SLEEP = {**ASUS_SYSFS_SLEEP, "fallback": XBOX_ALLY_HID}
OXP_SYSFS["fallback"] = OXP_HID
OXP_APEX["fallback"] = OXP_APEX_HID


def _copy_bits(bits):
    return [dict(bit) for bit in bits]


def _copy_profile(base):
    merged = dict(base)
    merged["experimental"] = list(base.get("experimental", []))
    if base.get("power_led"):
        merged["power_led"] = _copy_bits(base["power_led"])
    if base.get("fallback"):
        merged["fallback"] = _copy_profile(base["fallback"])
    return merged


def _profile(base, name, power_led=None):
    merged = _copy_profile(base)
    merged["name"] = name
    if power_led is not None:
        merged["power_led"] = _copy_bits(power_led)
    return merged


PROFILES = [
    ("board", "RC71L", _profile(ASUS_ALLY_HID, "ROG Ally")),
    ("board", "RC72LA", _profile(ASUS_SYSFS_SLEEP, "ROG Ally X")),
    ("board", "RC73YA", _profile(XBOX_ALLY_SYSFS, "ROG Xbox Ally")),
    ("board", "RC73XA", _profile(XBOX_ALLY_SYSFS_SLEEP, "ROG Xbox Ally X")),
    ("board", "RC74XA", _profile(XBOX_ALLY_X20_HID, "ROG Xbox Ally X20")),
    ("product", "83E1", _profile(LEGION_GO_HID, "Legion Go", POWER_LED_LEDPM)),
    ("product", "83N0", _profile(LEGION_GO_HID, "Legion Go 2", POWER_LED_LPBL)),
    ("product", "83N1", _profile(LEGION_GO_HID, "Legion Go 2", POWER_LED_LPBL)),
    ("product", "83L3", _profile(LEGION_GO_S_HID, "Legion Go S", POWER_LED_LPBL)),
    ("product", "83Q2", _profile(LEGION_GO_S_HID, "Legion Go S", POWER_LED_LPBL)),
    ("product", "83N6", _profile(LEGION_GO_S_HID, "Legion Go S", POWER_LED_LPBL)),
    ("product", "83Q3", _profile(LEGION_GO_S_HID, "Legion Go S", POWER_LED_LPBL)),
    ("product_contains", "Claw 8 AI+", _profile(MSI_HID, "MSI Claw 8 AI+")),
    ("product_contains", "Claw A1M", _profile(MSI_HID, "MSI Claw")),
    ("product", "Claw A8 BZ2EM", _profile({**MSI_HID, "allow_sysfs_fallback": False}, "MSI Claw A8 BZ2EM")),
    ("board", "Fremont", _profile(VALVE_LEDS, "Steam Machine")),
    ("product", "F7F", _profile(VALVE_LEDS, "Steam Machine")),
    ("product", "ONEXPLAYER APEX", _profile(OXP_APEX, "OneXPlayer OneXFly Apex")),
    ("product", "ONEXPLAYER F1Pro", _profile(OXP_SYSFS, "OneXPlayer OneXFly F1 Pro")),
    ("product_contains", "ONEXPLAYER", _profile(OXP_SYSFS, "")),
    # Unlisted Ally boards try the same sysfs then Aura probe and claim nothing without one.
    ("board_prefix", "RC7", _profile(
        {**XBOX_ALLY_SYSFS_SLEEP, "experimental": ["color", "brightness", "effects", "ambilight"]}, ""
    )),
]


def resolve_profile_match(board, product):
    for field, value, profile in PROFILES:
        if field == "board" and value == board:
            return _copy_profile(profile), True
        if field == "product" and value == product:
            return _copy_profile(profile), True
        if (
            (field == "product_contains" and value in (product or ""))
            or (field == "board_prefix" and (board or "").startswith(value))
        ):
            resolved = _copy_profile(profile)
            if not resolved.get("name"):
                resolved["name"] = product or board or "Unknown device"
            return resolved, True
    fallback = _copy_profile(GENERIC)
    fallback["name"] = product or board or "Unknown device"
    return fallback, False


def resolve_profile(board, product):
    profile, _ = resolve_profile_match(board, product)
    return profile


def profile_for_hid_signatures(info, drivers):
    identity = " ".join(
        str(info.get(field) or "") for field in ("vendor", "product", "board", "model")
    ).lower()
    name = info.get("product") or info.get("model") or info.get("board") or "Unknown device"
    if "hid_msi" in drivers and any(token in identity for token in ("micro-star", "msi", "claw")):
        return _profile({**MSI_HID, "allow_sysfs_fallback": False}, name)
    if "onexplayer" not in identity:
        return None
    if "hid_oxp_v1" in drivers:
        return _profile({**OXP_HID, "driver": "hid_oxp_v1"}, name)
    if "hid_oxp_v2" in drivers:
        return _profile(OXP_HID, name)
    return None


def profile_for_discovered_adapter(adapter, name):
    if adapter == "portal_sysfs":
        return _profile(DEVICE_TREE_PROFILES.get(name, PORTAL_SYSFS), name)
    if adapter == "generic_multi_sysfs":
        return _profile(PORTAL_SYSFS, name)
    if adapter == "stick_channels":
        return _profile(STICK_CHANNEL_PROFILES.get(name, STICK_CHANNELS_SYSFS), name)
    if adapter == "hp_omen_platform":
        return _profile(OMEN_PLATFORM, name)
    return None
