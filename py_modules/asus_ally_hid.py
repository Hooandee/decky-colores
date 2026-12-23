# Aura RGB protocol for the ASUS ROG Ally line "N-KEY Device" (VID 0x0B05, Aura usage
# page 0xFF31 / usage 0x0080; PID varies: 0x1ABE original Ally, others on Ally X/Xbox Ally).
# The byte layout is an interface fact of the device, documented by asusctl/HHD; this
# is an original implementation (no third-party code copied). Report ids: 0x5D for RGB
# commands, 0x5A for brightness. All output reports are 64 bytes.

RGB_ID = 0x5D
DRIVER_ID = 0x5A

MODE_SOLID = 0x00
MODE_BREATHING = 0x01
MODE_COLORCYCLE = 0x02
MODE_RAINBOW = 0x03

# Our flat zone indices 0..3 map to the four Aura zone codes (2 per stick ring).
ZONE_CODES = (0x01, 0x02, 0x03, 0x04)
ZONE_ALL = 0x00

_MODE_BY_EFFECT = {
    "solid": MODE_SOLID,
    "breathing": MODE_BREATHING,
    "rainbow": MODE_COLORCYCLE,
    "cycle": MODE_COLORCYCLE,
    "wave": MODE_RAINBOW,
    "spiral": MODE_RAINBOW,
}


def buf(values):
    data = bytes(values)
    return data + bytes(64 - len(data))


def _clamp8(v):
    return max(0, min(255, int(v)))


def pct_to_level(pct):
    pct = max(0, min(100, int(pct)))
    if pct <= 0:
        return 0
    if pct <= 33:
        return 1
    if pct <= 66:
        return 2
    return 3


def speed_to_code(pct):
    pct = max(0, min(100, int(pct)))
    if pct < 34:
        return 0xE1
    if pct < 67:
        return 0xEB
    return 0xF5


def mode_code(effect_id):
    return _MODE_BY_EFFECT.get(effect_id, MODE_SOLID)


def brightness_cmd(level):
    return buf([DRIVER_ID, 0xBA, 0xC5, 0xC4, max(0, min(3, int(level)))])


def sleep_charging_power_cmd(enabled):
    mask = 0x02 | (0x04 if enabled else 0x00)
    return buf([DRIVER_ID, 0xD1, 0x09, 0x01, mask])


# ROG Xbox Ally X20 (RC74XA) Xbox button LED controls (captured from Armoury Crate):
# - bit 0x10 of the 0x5A 0xD1 0x09 0x01 <mask> feature report (low bits: boot|awake|shutdown = 0x0B, sleep = 0x04)
# - brightness 0..3 via 0x5D 0xD1 0x20 0x01 <level> output report
# - steady/breathe via 0x5A 0xD1 0x21 0x02 <0x00|0x01> 0x08 feature report
XBOX_LED_BASE_MASK = 0x0B
XBOX_LED_SLEEP_BIT = 0x04
XBOX_LED_BUTTON_BIT = 0x10


def xbox_button_power_cmd(sleep_charging=False, xbox_button=True):
    mask = (
        XBOX_LED_BASE_MASK
        | (XBOX_LED_SLEEP_BIT if sleep_charging else 0x00)
        | (XBOX_LED_BUTTON_BIT if xbox_button else 0x00)
    )
    return buf([DRIVER_ID, 0xD1, 0x09, 0x01, mask])


def xbox_button_brightness_cmd(level):
    return buf([RGB_ID, 0xD1, 0x20, 0x01, max(0, min(3, int(level)))])


def xbox_button_breathe_cmd(enabled):
    return buf([DRIVER_ID, 0xD1, 0x21, 0x02, 0x01 if enabled else 0x00, 0x08])


# ROG Xbox Ally X20 (RC74XA) Aura ring reports (verified on hardware):
# All ring reports go over HID feature reports (SET_REPORT) on 0B05:1B4C interface 2:
# - init:       5a "ASUS Tech.Inc."
# - brightness: 5d ba c5 c4 <0..3>
# - color/mode: 5a b3 00 <mode> <r> <g> <b> <speed> <dir> ... (zone 0x00 drives both rings)
# - latch/set:  5a b5
# - apply:      5a b4
def x20_init_cmds():
    return [bytes([DRIVER_ID]) + b"ASUS Tech.Inc." + bytes(49)]


def x20_brightness_cmd(level):
    return buf([RGB_ID, 0xBA, 0xC5, 0xC4, max(0, min(3, int(level)))])


def x20_zone_cmd(mode, r, g, b, speed=0x00, direction=0x00, r2=0, g2=0, b2=0):
    return buf(
        [
            DRIVER_ID,
            0xB3,
            ZONE_ALL,
            mode,
            _clamp8(r),
            _clamp8(g),
            _clamp8(b),
            speed if mode != MODE_SOLID else 0x00,
            direction,
            0x00,
            _clamp8(r2),
            _clamp8(g2),
            _clamp8(b2),
        ]
    )


def x20_latch_cmd():
    return buf([DRIVER_ID, 0xB5])


def x20_apply_cmd():
    return buf([DRIVER_ID, 0xB4])


def zone_cmd(zone, mode, r, g, b, speed=0x00, direction=0x00, r2=0, g2=0, b2=0):
    return buf(
        [
            RGB_ID,
            0xB3,
            zone,
            mode,
            _clamp8(r),
            _clamp8(g),
            _clamp8(b),
            speed if mode != MODE_SOLID else 0x00,
            direction,
            0x00,
            _clamp8(r2),
            _clamp8(g2),
            _clamp8(b2),
        ]
    )


def init_cmds():
    # ASUS "keyboard" handshake required before the firmware accepts RGB writes.
    # 1 (report id) + 14 ("ASUS Tech.Inc.") + 49 padding = 64 bytes.
    return [bytes([RGB_ID]) + b"ASUS Tech.Inc." + bytes(49)]


def latch_cmd():
    return buf([RGB_ID, 0xB5])


def set_apply_cmds():
    return [latch_cmd(), buf([RGB_ID, 0xB4])]


class AsusAllyTransport:
    def __init__(self, vid, pid, usage_page, usage):
        self._vid = vid
        self._pid = pid
        self._usage_page = usage_page
        self._usage = usage
        self.hid_device = None
        self.prev_mode = None

    def is_ready(self):
        if self.hid_device:
            return True
        import lib_hid as hid

        for device in hid.enumerate():
            if device["vendor_id"] not in self._vid:
                continue
            if self._pid and device["product_id"] not in self._pid:
                continue
            if device["usage_page"] in self._usage_page and device["usage"] in self._usage:
                self.hid_device = hid.Device(path=device["path"])
                return True
        return False

    def awake_restore_cmds(self, sleep_charging=False):
        if not self.is_ready():
            return []
        return [sleep_charging_power_cmd(sleep_charging)]
