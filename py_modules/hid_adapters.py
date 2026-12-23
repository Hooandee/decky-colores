import logging
import os
import sys
from time import monotonic, sleep

from led_device import LedDevice, _clamp8, _clamp_pct, apply_gain
from oxp_hid import (
    OxpHidTransport,
    STATE_CHANGE_DELAY as OXP_STATE_CHANGE_DELAY,
    brightness_cmd as oxp_brightness_cmd,
    solid_cmd as oxp_solid_cmd,
    LEVEL_HIGH as OXP_LEVEL_HIGH,
)
from oxp_hid_v1 import (
    INITIALIZE as OXP_V1_INITIALIZE,
    brightness_cmd as oxp_v1_brightness_cmd,
    solid_cmd as oxp_v1_solid_cmd,
)

logger = logging.getLogger(__name__)

_HUESYNC_DIR = os.path.join(os.path.dirname(__file__), "huesync")
if _HUESYNC_DIR not in sys.path:
    sys.path.insert(0, _HUESYNC_DIR)

HID_AVAILABLE = False
_IMPORT_ERROR = None

try:
    from utils import Color, RGBMode
    from msi_led_device_hid import (
        MSILEDDeviceHID,
        MSIRGBConfig,
        MSIKeyFrame,
        MSIEffect,
        build_solid_color,
        normalize_speed,
        RGB_ZONES_PER_FRAME,
    )
    from legion_go_tablet_hid import (
        LegionGoTabletHID,
        rgb_set_profile as legion_rgb_set_profile,
        rgb_load_profile as legion_rgb_load_profile,
        rgb_enable as legion_rgb_enable,
    )
    from legion_led_device_hid import LegionGoLEDDeviceHID
    from hhd_legino_go_s_hid import rgb_enable, rgb_multi_load_settings
    from asus_ally_hid import (
        AsusAllyTransport,
        brightness_cmd,
        zone_cmd,
        init_cmds,
        set_apply_cmds,
        latch_cmd,
        pct_to_level,
        speed_to_code,
        mode_code,
        sleep_charging_power_cmd,
        xbox_button_power_cmd,
        xbox_button_brightness_cmd,
        xbox_button_breathe_cmd,
        x20_init_cmds,
        x20_brightness_cmd,
        x20_zone_cmd,
        x20_latch_cmd,
        x20_apply_cmd,
        ZONE_ALL,
        ZONE_CODES,
        MODE_SOLID,
    )
    HID_AVAILABLE = True
except Exception as error:  # pragma: no cover - exercised only without libhidapi
    _IMPORT_ERROR = error


MSI_IDS = {
    "vid": [0x0DB0],
    "pid": [0x1901, 0x1902],
    "usage_page": [0xFFA0, 0xFFF0],
    "usage": [0x0001, 0x0040],
}

LEGION_TABLET_IDS = {
    "vid": [0x17EF],
    "pid": [0x6182, 0x6183, 0x6184, 0x6185, 0x61EB, 0x61EC, 0x61ED, 0x61EE],
    "usage_page": [0xFFA0],
    "usage": [0x0001],
}

LEGION_GO_S_IDS = {
    "vid": [0x1A86],
    "pid": [0xE310, 0xE311],
    "usage_page": [0xFFA0],
    "usage": [0x0001],
    "interface": 3,
}

# Match the Aura N-KEY interface by VID + usage only. The original Ally is PID 0x1ABE,
# but the Ally X / Xbox Ally enumerate the same interface under different PIDs; an empty
# pid list means "any PID", so one driver covers the whole ROG Ally line.
ASUS_ALLY_IDS = {
    "vid": [0x0B05],
    "pid": [],
    "usage_page": [0xFF31],
    "usage": [0x0080],
}

OXP_IDS = {
    "vid": [0x1A2C],
    "pid": [],
    "usage_page": [0xFF01],
    "usage": [0x0001],
}

OXP_V1_IDS = {
    "vid": [0x1A86],
    "pid": [0xFE00],
    "usage_page": [0xFF00],
    "usage": [0x0001],
}

OXP_APEX_IDS = {
    "vid": [0x1A2C],
    "pid": [0xB001],
    "usage_page": [0xFF01],
    "usage": [0x0001],
}


KNOWN_HID_SIGNATURES = (
    ("hid_msi", MSI_IDS),
    ("hid_oxp_v1", OXP_V1_IDS),
    ("hid_oxp_apex_v2", OXP_APEX_IDS),
    ("hid_oxp_v2", OXP_IDS),
)


def _matches_hid_signature(device, signature):
    for field, key in (
        ("vendor_id", "vid"),
        ("product_id", "pid"),
        ("usage_page", "usage_page"),
        ("usage", "usage"),
    ):
        accepted = signature.get(key, [])
        if accepted and device.get(field) not in accepted:
            return False
    interface = signature.get("interface")
    return interface is None or device.get("interface_number") == interface


def discover_hid_drivers():
    if not HID_AVAILABLE:
        return set()
    try:
        import lib_hid as hid

        devices = hid.enumerate()
    except Exception:
        return set()
    return {
        driver
        for driver, signature in KNOWN_HID_SIGNATURES
        if any(_matches_hid_signature(device, signature) for device in devices)
    }


def _effect_mode(effect_id):
    if not HID_AVAILABLE:
        return None
    mapping = {
        "breathing": RGBMode.Pulse,
        "rainbow": RGBMode.Rainbow,
        "wave": RGBMode.Spiral,
        "spiral": RGBMode.Spiral,
        "cycle": RGBMode.Rainbow,
    }
    return mapping.get(effect_id, RGBMode.Solid)


def _msi_speed(speed):
    return max(0, min(20, round((max(0, min(100, int(speed))) / 100) * 20)))


def _legion_speed(speed):
    pct = max(0, min(100, int(speed)))
    if pct < 34:
        return "low"
    if pct < 67:
        return "medium"
    return "high"


class _BaseHidDevice(LedDevice):
    _color_correction = (1.0, 1.0, 1.0)

    def __init__(self, transport):
        self._transport = transport
        self.last_error = None

    def set_color_correction(self, gains):
        self._color_correction = tuple(gains)

    def invalidate(self):
        if hasattr(self._transport, "prev_mode"):
            self._transport.prev_mode = None
        if hasattr(self._transport, "initialized"):
            self._transport.initialized = False

    def _correct(self, color):
        return apply_gain(color, self._color_correction)

    def _write(self, reps):
        device = self._transport.hid_device
        if device is None:
            if not self._transport.is_ready():
                self.last_error = getattr(
                    self._transport, "last_error", "HID interface unavailable"
                )
                return False
            device = self._transport.hid_device
        delay = getattr(self._transport, "write_delay", 0)
        for rep in reps:
            last_write = getattr(self._transport, "_last_write_at", None)
            if delay and last_write is not None:
                remaining = delay - (monotonic() - last_write)
                if remaining > 0:
                    sleep(remaining)
            try:
                written = device.write(rep)
            except Exception as exc:
                self.last_error = f"write failed: {type(exc).__name__}"
                self._after_write(rep, None)
                raise
            finally:
                if delay:
                    self._transport._last_write_at = monotonic()
            self._after_write(rep, written)
            if written != len(rep):
                self.last_error = f"short write: {written}/{len(rep)}"
                return False
            self.last_error = None
        return True

    def _after_write(self, _report, _written):
        return None

    @property
    def available(self):
        try:
            return bool(self._transport.is_ready())
        except Exception:
            return False

    def reconnect(self):
        device = getattr(self._transport, "hid_device", None)
        if device is not None:
            try:
                device.close()
            except Exception:
                pass
        self._transport.hid_device = None
        self.invalidate()
        return self.available

    def _heal(self, action):
        try:
            if action():
                return True
        except Exception:
            pass
        if not self.reconnect():
            return False
        try:
            return bool(action())
        except Exception:
            return False


class MsiHidDevice(_BaseHidDevice):
    @classmethod
    def create(cls):
        if not HID_AVAILABLE:
            return None
        return cls(
            MSILEDDeviceHID(
                MSI_IDS["vid"],
                MSI_IDS["pid"],
                MSI_IDS["usage_page"],
                MSI_IDS["usage"],
            )
        )

    def supports_per_zone(self):
        return True

    def _solid_config(self, color, brightness):
        return build_solid_color(
            Color(*[_clamp8(c) for c in color]), brightness=_clamp_pct(brightness), speed=17
        )

    def _zone_config(self, zone_colors, brightness):
        colors = [tuple(_clamp8(c) for c in zc) for zc in zone_colors] or [(0, 0, 0)]
        if len(colors) < RGB_ZONES_PER_FRAME:
            colors = colors + [colors[-1]] * (RGB_ZONES_PER_FRAME - len(colors))
        zones = [Color(r, g, b) for (r, g, b) in colors[:RGB_ZONES_PER_FRAME]]
        return MSIRGBConfig(
            speed=normalize_speed(17),
            brightness=_clamp_pct(brightness),
            effect=MSIEffect.UNKNOWN_09,
            keyframes=[MSIKeyFrame(rgb_zones=zones)],
        )

    def apply_zones(self, zone_colors, brightness, power):
        if not power:
            return self.apply_solid((0, 0, 0), 0, False)
        return self._heal(
            lambda: bool(self._transport.send_rgb_config(self._zone_config(zone_colors, brightness)))
        )

    def apply_solid(self, color, brightness, power):
        if not power:
            return self._heal(lambda: bool(self._transport.set_led_color(Color(0, 0, 0), RGBMode.Disabled)))
        return self._heal(
            lambda: bool(self._transport.send_rgb_config(self._solid_config(color, brightness)))
        )

    def apply_hardware_effect(self, effect_id, color, speed, brightness, power):
        if not power:
            return self._heal(lambda: bool(self._transport.set_led_color(Color(0, 0, 0), RGBMode.Disabled)))
        return self._heal(
            lambda: bool(
                self._transport.set_led_color(
                    Color(*[_clamp8(c) for c in color]),
                    _effect_mode(effect_id),
                    brightness=_clamp_pct(brightness),
                    speed=_msi_speed(speed),
                )
            )
        )


class _LegionHidDevice(_BaseHidDevice):
    def supports_per_zone(self):
        return False

    def supports_hardware_effects(self):
        return True

    def apply_zones(self, zone_colors, brightness, power):
        colors = list(zone_colors) or [(0, 0, 0)]
        return self.apply_solid(colors[0], brightness, power)


class LegionTabletHidDevice(_LegionHidDevice):
    @classmethod
    def create(cls):
        if not HID_AVAILABLE:
            return None
        return cls(
            LegionGoTabletHID(
                LEGION_TABLET_IDS["vid"],
                LEGION_TABLET_IDS["pid"],
                LEGION_TABLET_IDS["usage_page"],
                LEGION_TABLET_IDS["usage"],
            )
        )

    def apply_zones(self, zone_colors, brightness, power):
        colors = list(zone_colors) or [(0, 0, 0)]
        left = colors[0]
        right = colors[1] if len(colors) > 1 else colors[0]
        if not power:
            return self._heal(
                lambda: self._write(
                    [legion_rgb_enable("left", False), legion_rgb_enable("right", False)]
                )
            )
        level = self._brightness(brightness) / 100.0
        lr, lg, lb = (_clamp8(c) for c in left)
        rr, rg, rb = (_clamp8(c) for c in right)
        reps = [
            legion_rgb_set_profile("left", 3, "solid", lr, lg, lb, brightness=level),
            legion_rgb_set_profile("right", 3, "solid", rr, rg, rb, brightness=level),
            legion_rgb_load_profile("left", 3),
            legion_rgb_load_profile("right", 3),
            legion_rgb_enable("left", True),
            legion_rgb_enable("right", True),
        ]
        return self._heal(lambda: self._write(reps))

    def apply_solid(self, color, brightness, power):
        if not power:
            return self._heal(lambda: bool(self._transport.set_led_color(RGBMode.Disabled, Color(0, 0, 0))))
        return self._heal(
            lambda: bool(
                self._transport.set_led_color(
                    RGBMode.Solid,
                    Color(*[_clamp8(c) for c in color]),
                    brightness=self._brightness(brightness),
                )
            )
        )

    def apply_hardware_effect(self, effect_id, color, speed, brightness, power):
        if not power:
            return self._heal(lambda: bool(self._transport.set_led_color(RGBMode.Disabled, Color(0, 0, 0))))
        return self._heal(
            lambda: bool(
                self._transport.set_led_color(
                    _effect_mode(effect_id),
                    Color(*[_clamp8(c) for c in color]),
                    brightness=self._brightness(brightness),
                    speed=_legion_speed(speed),
                )
            )
        )

    def _brightness(self, brightness):
        return _clamp_pct(brightness)


class LegionGoHidDevice(LegionTabletHidDevice):
    def _brightness(self, brightness):
        brightness = super()._brightness(brightness)
        return 2 if brightness == 1 else brightness

    def apply_zones(self, zone_colors, brightness, power):
        colors = list(zone_colors) or [(0, 0, 0)]
        color = tuple(
            round(sum(zone[channel] for zone in colors) / len(colors))
            for channel in range(3)
        )
        return self.apply_solid(color, brightness, power)


class LegionGoSHidDevice(_LegionHidDevice):
    @classmethod
    def create(cls):
        if not HID_AVAILABLE:
            return None
        return cls(
            LegionGoLEDDeviceHID(
                LEGION_GO_S_IDS["vid"],
                LEGION_GO_S_IDS["pid"],
                LEGION_GO_S_IDS["usage_page"],
                LEGION_GO_S_IDS["usage"],
                interface=LEGION_GO_S_IDS["interface"],
            )
        )

    def apply_solid(self, color, brightness, power):
        r, g, b = (_clamp8(c) for c in color)
        if not power or (r == 0 and g == 0 and b == 0):
            self._transport.prev_mode = None
            return self._heal(lambda: self._write([rgb_enable(False)]))

        def _do():
            init = self._transport.prev_mode != "solid"
            reps = rgb_multi_load_settings(
                "solid", 0x03, r, g, b, brightness=_clamp_pct(brightness) / 100.0,
                speed=1, init=init,
            )
            ok = self._write(reps)
            if ok:
                self._transport.prev_mode = "solid"
            return ok

        return self._heal(_do)

    def apply_hardware_effect(self, effect_id, color, speed, brightness, power):
        if not power:
            return self._heal(lambda: bool(self._transport.set_led_color(Color(0, 0, 0), RGBMode.Disabled)))
        return self._heal(
            lambda: bool(
                self._transport.set_led_color(
                    Color(*[_clamp8(c) for c in color]),
                    _effect_mode(effect_id),
                    brightness=_clamp_pct(brightness),
                )
            )
        )


class AsusAllyHidDevice(_BaseHidDevice):
    # Aura mode 0x03 leaves the RC71L rings dark. Mode 0x02 cycles a single hue.
    software_effects = ("rainbow", "cycle")

    # Green is toned down to match the Ally calibration; the gain comes from the
    # profile's color_correction via set_color_correction (see _build_hid_context).

    def __init__(self, transport):
        super().__init__(transport)
        self._sleep_charging_indicator = False
        self._all_zone_first = False
        self._xbox_button_led = False
        self._xbox_button_enabled = True
        self._feature_all_zone = False
        self._prev_hw_level = None
        self._prev_xbox_enabled = None
        self._prev_xbox_level = None
        self._prev_xbox_breathe = None

    def invalidate(self):
        super().invalidate()
        self._prev_hw_level = None
        self._prev_xbox_enabled = None
        self._prev_xbox_level = None
        self._prev_xbox_breathe = None

    def set_all_zone_first(self, enabled):
        # Xbox Ally boards: a uniform color also goes to zone 0x00 (both rings), because one
        # ring ignores its own zone code after hid-asus-ally repaints it.
        self._all_zone_first = bool(enabled)

    def set_xbox_button_led(self, enabled):
        # ROG Xbox Ally X20 (RC74XA): green Xbox button LED controlled via bit 0x10 of the
        # 0x5A 0xD1 0x09 feature report and 0x5D 0xD1 0x20 brightness output report.
        self._xbox_button_led = bool(enabled)

    def set_feature_all_zone(self, enabled):
        # ROG Xbox Ally X20 (RC74XA): the right ring ignores per-zone 0x03/0x04 and turns off on
        # 0x5A 0xD1 0x08; both rings respond together to 0x5A 0xB3 zone 0x00 + 0x5A 0xB5 feature
        # reports (with 0x5A 0xB4 on mode change and 0x5D 0xBA 0xC5 0xC4 brightness feature).
        self._feature_all_zone = bool(enabled)

    def _send_feature(self, reps):
        device = self._transport.hid_device
        if device is None:
            if not self._transport.is_ready():
                self.last_error = getattr(
                    self._transport, "last_error", "HID interface unavailable"
                )
                return False
            device = self._transport.hid_device
        sender = getattr(device, "send_feature_report", device.write)
        for rep in reps:
            try:
                written = sender(rep)
            except Exception as exc:
                self.last_error = f"feature report failed: {type(exc).__name__}"
                self._after_write(rep, None)
                raise
            self._after_write(rep, written)
            if written != len(rep):
                self.last_error = f"short feature report: {written}/{len(rep)}"
                return False
            self.last_error = None
        return True

    def _sync_xbox_button(self, level, breathe=False, force=False):
        if not self._xbox_button_led:
            return True
        level = max(0, min(3, int(level)))
        enabled = level > 0
        breathe = bool(breathe) if enabled else False
        feature_reps = []
        if force or self._prev_xbox_enabled != enabled:
            feature_reps.append(
                xbox_button_power_cmd(
                    sleep_charging=self._sleep_charging_indicator,
                    xbox_button=enabled,
                )
            )
        if enabled and (force or self._prev_xbox_breathe != breathe):
            feature_reps.append(xbox_button_breathe_cmd(breathe))
        if feature_reps and not self._send_feature(feature_reps):
            return False
        if force or self._prev_xbox_level != level:
            if not self._write([xbox_button_brightness_cmd(level)]):
                return False
        self._prev_xbox_enabled = enabled
        self._prev_xbox_level = level
        self._prev_xbox_breathe = breathe
        return True

    def _zone_cmds(self, colors, mode, speed=0x00, force_all_zone=False):
        reps = []
        if self._all_zone_first and (force_all_zone or len(set(colors)) == 1):
            reps.append(zone_cmd(ZONE_ALL, mode, *colors[0], speed=speed))
        reps.extend(
            zone_cmd(code, mode, *color, speed=speed)
            for code, color in zip(ZONE_CODES, colors)
        )
        return reps

    @classmethod
    def create(cls):
        if not HID_AVAILABLE:
            return None
        return cls(
            AsusAllyTransport(
                ASUS_ALLY_IDS["vid"],
                ASUS_ALLY_IDS["pid"],
                ASUS_ALLY_IDS["usage_page"],
                ASUS_ALLY_IDS["usage"],
            )
        )

    def supports_per_zone(self):
        return not self._feature_all_zone

    def supports_hardware_effects(self):
        return True

    def supports_sleep_charging_indicator(self):
        return True

    def supports_xbox_button_led(self):
        return bool(self._xbox_button_led)

    def set_xbox_button_led_enabled(self, enabled):
        self._xbox_button_enabled = bool(enabled)
        if not self._xbox_button_led:
            return False
        level = 3 if self._xbox_button_enabled else 0
        breathe = bool(self._prev_xbox_breathe) if self._xbox_button_enabled else False
        return self._heal(
            lambda: self._sync_xbox_button(level, breathe=breathe, force=True)
        )

    def set_sleep_charging_indicator(self, enabled):
        self._sleep_charging_indicator = bool(enabled)
        if self._xbox_button_led:
            return self._heal(
                lambda: self._send_feature(
                    [
                        xbox_button_power_cmd(
                            sleep_charging=self._sleep_charging_indicator,
                            xbox_button=self._xbox_button_enabled,
                        )
                    ]
                )
            )
        return self._heal(
            lambda: self._write(
                [sleep_charging_power_cmd(self._sleep_charging_indicator)]
            )
        )

    def _fit(self, zone_colors, brightness):
        colors = [tuple(c) for c in zone_colors] or [(0, 0, 0)]
        if len(colors) < 4:
            colors += [colors[-1]] * (4 - len(colors))
        scale = _clamp_pct(brightness) / 100.0
        return [
            tuple(_clamp8(round(channel * scale)) for channel in self._correct(color))
            for color in colors[:4]
        ]

    def _off(self):
        def _do():
            if not self._sync_xbox_button(
                3 if self._xbox_button_enabled else 0,
                breathe=False,
                force=(self._prev_xbox_enabled is None),
            ):
                return False
            if self._feature_all_zone:
                reps = [
                    x20_brightness_cmd(0),
                    x20_zone_cmd(MODE_SOLID, 0, 0, 0),
                    x20_latch_cmd(),
                    x20_apply_cmd(),
                ]
                ok = self._send_feature(reps)
                if ok:
                    self._prev_hw_level = 0
                    self._transport.prev_mode = None
                return ok
            reps = [brightness_cmd(0), zone_cmd(0x00, MODE_SOLID, 0, 0, 0), *set_apply_cmds()]
            ok = self._write(reps)
            if ok:
                self._transport.prev_mode = None
            return ok

        return self._heal(_do)

    def apply_zones(self, zone_colors, brightness, power):
        return self._apply_static(zone_colors, brightness, power, latch=False)

    def _apply_static(self, zone_colors, brightness, power, latch):
        if not power or _clamp_pct(brightness) == 0:
            return self._off()

        def _do():
            new_mode = self._transport.prev_mode != "solid"
            if self._xbox_button_led:
                if not self._sync_xbox_button(
                    3 if self._xbox_button_enabled else 0,
                    breathe=False,
                    force=new_mode,
                ):
                    return False
            if self._feature_all_zone:
                color = self._fit(zone_colors, brightness)[0]
                reps = [*x20_init_cmds()] if new_mode else []
                if new_mode or self._prev_hw_level != 3:
                    reps.append(x20_brightness_cmd(3))
                reps.append(x20_zone_cmd(MODE_SOLID, *color))
                reps.append(x20_latch_cmd())
                if new_mode:
                    reps.append(x20_apply_cmd())
                ok = self._send_feature(reps)
                if ok:
                    self._prev_hw_level = 3
                    self._transport.prev_mode = "solid"
                return ok
            if self._xbox_button_led:
                reps = [*init_cmds()] if new_mode else []
            else:
                reps = (
                    [
                        *self._transport.awake_restore_cmds(
                            self._sleep_charging_indicator
                        ),
                        *init_cmds(),
                    ]
                    if new_mode
                    else []
                )
            reps.append(brightness_cmd(3))
            reps.extend(
                self._zone_cmds(
                    self._fit(zone_colors, brightness),
                    MODE_SOLID,
                    force_all_zone=new_mode,
                )
            )
            # The MCU ignores Aura colors after hid-asus-ally repaints until they are latched again.
            # Not per frame: latching every frame makes the RC71L right ring flicker.
            if new_mode:
                reps.extend(set_apply_cmds())
            elif latch:
                reps.append(latch_cmd())
            ok = self._write(reps)
            if ok:
                self._transport.prev_mode = "solid"
            return ok

        return self._heal(_do)

    def apply_solid(self, color, brightness, power):
        return self._apply_static([tuple(color)] * 4, brightness, power, latch=True)

    def apply_hardware_effect(self, effect_id, color, speed, brightness, power):
        if not power or _clamp_pct(brightness) == 0:
            return self._off()
        code = mode_code(effect_id)
        speed_byte = speed_to_code(speed)
        r, g, b = self._correct(color)

        def _do():
            first = self._transport.prev_mode is None
            level = pct_to_level(brightness)
            if self._xbox_button_led:
                if not self._sync_xbox_button(
                    3 if self._xbox_button_enabled else 0,
                    breathe=(effect_id == "breathing" and self._xbox_button_enabled),
                    force=first,
                ):
                    return False
            if self._feature_all_zone:
                mode_changed = self._transport.prev_mode != effect_id
                reps = [*x20_init_cmds()] if first else []
                if first or self._prev_hw_level != level:
                    reps.append(x20_brightness_cmd(level))
                reps.append(x20_zone_cmd(code, r, g, b, speed=speed_byte))
                reps.append(x20_latch_cmd())
                if mode_changed:
                    reps.append(x20_apply_cmd())
                ok = self._send_feature(reps)
                if ok:
                    self._prev_hw_level = level
                    self._transport.prev_mode = effect_id
                return ok
            if self._xbox_button_led:
                reps = []
            else:
                reps = []
                if first:
                    reps.extend(
                        self._transport.awake_restore_cmds(
                            self._sleep_charging_indicator
                        )
                    )
            reps.extend(init_cmds())
            reps.append(brightness_cmd(level))
            reps.extend(self._zone_cmds([(r, g, b)] * len(ZONE_CODES), code, speed_byte))
            reps.extend(set_apply_cmds())
            ok = self._write(reps)
            if ok:
                self._transport.prev_mode = effect_id
            return ok

        return self._heal(_do)


class OxpHidDevice(_BaseHidDevice):
    route = "hid"
    _brightness_command = staticmethod(oxp_brightness_cmd)
    _solid_command = staticmethod(oxp_solid_cmd)
    _initialization_commands = ()
    _payload_offset = 2
    _enabled_offset = 3

    @classmethod
    def create(cls):
        if not HID_AVAILABLE:
            return None
        return cls(
            OxpHidTransport(
                OXP_IDS["vid"],
                OXP_IDS["pid"],
                OXP_IDS["usage_page"],
                OXP_IDS["usage"],
            )
        )

    def apply_solid(self, color, brightness, power):
        if not power:
            def _off():
                if not self._initialize():
                    return False
                ok = self._write([self._brightness_command(False, OXP_LEVEL_HIGH)])
                if ok:
                    self._transport.prev_mode = None
                return ok

            return self._heal(_off)

        r, g, b = self._correct(color)
        scale = _clamp_pct(brightness) / 100.0
        scaled = (_clamp8(r * scale), _clamp8(g * scale), _clamp8(b * scale))

        def _do():
            if not self._initialize():
                return False
            if self._transport.prev_mode != "solid":
                if not self._write([self._brightness_command(True, OXP_LEVEL_HIGH)]):
                    return False
                sleep(OXP_STATE_CHANGE_DELAY)
            ok = self._write([self._solid_command(*scaled)])
            if ok:
                self._transport.prev_mode = "solid"
            return ok

        return self._heal(_do)

    def _initialize(self):
        if getattr(self._transport, "initialized", False):
            return True
        if self._initialization_commands and not self._write(self._initialization_commands):
            return False
        self._transport.initialized = True
        return True

    def apply_zones(self, zone_colors, brightness, power):
        colors = list(zone_colors) or [(0, 0, 0)]
        return self.apply_solid(colors[0], brightness, power)

    def reconnect(self):
        ok = super().reconnect()
        if ok:
            logger.info("OneXPlayer HID reconnect succeeded")
        else:
            logger.warning("OneXPlayer HID reconnect failed: %s", self.last_error)
        return ok

    def _after_write(self, report, written):
        command = report[self._payload_offset] if len(report) > self._payload_offset else None
        if command == 0xFD:
            kind = (
                "enable"
                if len(report) > self._enabled_offset and report[self._enabled_offset]
                else "disable"
            )
        elif command == 0xFE:
            kind = "color"
        else:
            kind = "unknown"
        message = "OneXPlayer HID packet kind=%s length=%s result=%s"
        if written != len(report):
            logger.warning(message + " short write", kind, len(report), written)
        elif kind != "color" or self._transport.prev_mode != "solid":
            logger.info(message, kind, len(report), written)
        else:
            logger.debug(message, kind, len(report), written)


class ApexOxpHidDevice(OxpHidDevice):
    @classmethod
    def create(cls):
        if not HID_AVAILABLE:
            return None
        return cls(
            OxpHidTransport(
                OXP_APEX_IDS["vid"],
                OXP_APEX_IDS["pid"],
                OXP_APEX_IDS["usage_page"],
                OXP_APEX_IDS["usage"],
            )
        )


class OxpV1HidDevice(OxpHidDevice):
    _brightness_command = staticmethod(oxp_v1_brightness_cmd)
    _solid_command = staticmethod(oxp_v1_solid_cmd)
    _initialization_commands = OXP_V1_INITIALIZE
    _payload_offset = 3
    _enabled_offset = 6

    @classmethod
    def create(cls):
        if not HID_AVAILABLE:
            return None
        return cls(
            OxpHidTransport(
                OXP_V1_IDS["vid"],
                OXP_V1_IDS["pid"],
                OXP_V1_IDS["usage_page"],
                OXP_V1_IDS["usage"],
            )
        )


HID_DRIVERS = {
    "hid_msi": MsiHidDevice,
    "hid_legion_go": LegionGoHidDevice,
    "hid_legion_go_s": LegionGoSHidDevice,
    "hid_asus_ally": AsusAllyHidDevice,
    "hid_oxp_v2": OxpHidDevice,
    "hid_oxp_apex_v2": ApexOxpHidDevice,
    "hid_oxp_v1": OxpV1HidDevice,
}


def build_hid_device(driver):
    factory = HID_DRIVERS.get(driver)
    if factory is None or not HID_AVAILABLE:
        return None
    try:
        return factory.create()
    except Exception:
        return None
