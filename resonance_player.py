import math
import re


NOTE_OFFSETS = {
    "C": 0,
    "CS": 1, "DB": 1,
    "D": 2,
    "DS": 3, "EB": 3,
    "E": 4,
    "F": 5,
    "FS": 6, "GB": 6,
    "G": 7,
    "GS": 8, "AB": 8,
    "A": 9,
    "AS": 10, "BB": 10,
    "B": 11,
}

BEAT_DURATIONS = {
    "S": 0.25,
    "1/16": 0.25,
    "1/16TH": 0.25,
    "0.25": 0.25,
    "E": 0.5,
    "3/4": 0.75,
    "3/4B": 0.75,
    "0.75": 0.75,
    "Q": 1.0,
    "DQ": 1.5,
    "H": 2.0,
}

AXIS_INDICES = {
    "x": (0,),
    "y": (1,),
    "xy": (0, 1),
    "yx": (0, 1),
    "both": (0, 1),
}


def _parse_axes(raw_axis):
    axis = (raw_axis or "x").strip().lower()
    if axis not in AXIS_INDICES:
        raise ValueError("AXIS must be X, Y, or XY, got '%s'" % raw_axis)
    return AXIS_INDICES[axis]


def _note_to_freq(token):
    cleaned = token.strip().upper()
    if cleaned in ("R", "REST", "NONE", "-"):
        return None
    match = re.match(r"^([A-G](?:S|B)?)(-?\d+)$", cleaned)
    if not match:
        raise ValueError("Invalid note token '%s'" % token)
    pitch_name, octave_str = match.group(1), match.group(2)
    if pitch_name not in NOTE_OFFSETS:
        raise ValueError("Unknown pitch '%s' in note '%s'" % (pitch_name, token))
    octave = int(octave_str)
    # MIDI note number where C4 = 60 (A4 = 69 -> 440.0 Hz)
    midi_note = (octave + 1) * 12 + NOTE_OFFSETS[pitch_name]
    return 440.0 * (2.0 ** ((midi_note - 69) / 12.0))


def _dur_to_seconds(dur_token, bpm, scale):
    raw = dur_token.strip().upper()
    beat_sec = (60.0 / bpm) * scale

    ms_match = re.match(r"^(\d+(?:\.\d+)?)MS$", raw)
    if ms_match:
        ms_val = float(ms_match.group(1))
        if ms_val < 0:
            raise ValueError("Duration cannot be negative: '%s'" % dur_token)
        return ms_val / 1000.0

    if raw in BEAT_DURATIONS:
        return BEAT_DURATIONS[raw] * beat_sec

    frac_match = re.match(r"^(\d+)\s*/\s*(\d+)$", raw)
    if frac_match:
        num = float(frac_match.group(1))
        den = float(frac_match.group(2))
        if den <= 0 or num <= 0:
            raise ValueError("Invalid fractional duration '%s'" % dur_token)
        return (num / den) * beat_sec

    try:
        beats = float(raw)
        if beats <= 0:
            raise ValueError("Beat duration must be positive: '%s'" % dur_token)
        return beats * beat_sec
    except ValueError:
        raise ValueError("Invalid duration token '%s'" % dur_token)


class ResonancePlayer:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.name = config.get_name()
        self.accel_per_hz = config.getfloat(
            "accel_per_hz", 35.0, above=0.0
        )
        self.high_accel_per_hz = config.getfloat(
            "high_accel_per_hz", self.accel_per_hz, above=0.0
        )
        self.y_accel_per_hz = config.getfloat(
            "y_accel_per_hz", self.accel_per_hz, above=0.0
        )
        self.y_high_accel_per_hz = config.getfloat(
            "y_high_accel_per_hz", self.y_accel_per_hz, above=0.0
        )
        self.y_step_freq = config.getfloat(
            "y_step_freq", 260.0, above=0.0
        )
        self.y_step_accel_per_hz = config.getfloat(
            "y_step_accel_per_hz", max(self.y_accel_per_hz, 40.0), above=0.0
        )
        self.accel_low_freq = config.getfloat(
            "accel_low_freq", 250.0, above=0.0
        )
        self.accel_high_freq = config.getfloat(
            "accel_high_freq", 560.0, above=self.accel_low_freq
        )
        self.freq_scale = config.getfloat(
            "freq_scale", 1.0, above=0.0
        )
        self.freq_scale_xy = config.getfloat(
            "freq_scale_xy", self.freq_scale, above=0.0
        )
        self.default_legato = config.getboolean("legato", True)
        self.repeat_gap_sec = config.getfloat(
            "repeat_gap_ms", 20.0, minval=0.0
        ) / 1000.0
        self.staccato_gap_sec = config.getfloat(
            "staccato_gap_ms", 12.0, minval=0.0
        ) / 1000.0
        default_legato_gap_ms = config.getfloat(
            "staccato_gap_ms", 12.0, minval=0.0
        )
        self.legato_gap_sec = config.getfloat(
            "legato_gap_ms", default_legato_gap_ms, minval=0.0
        ) / 1000.0

        self.gcode = self.printer.lookup_object("gcode")
        self.gcode.register_command(
            "PLAY_RESONANCE_SEQ",
            self.cmd_PLAY_RESONANCE_SEQ,
            desc="Play a musical sequence on X, Y, or XY using resonance_player",
        )
        self.gcode.register_command(
            "PLAY_RESONANCE_TONE",
            self.cmd_PLAY_RESONANCE_TONE,
            desc="Play a single note or frequency on X, Y, or XY using resonance_player",
        )

    def _default_scale_for_axes(self, axes):
        return self.freq_scale_xy if len(axes) > 1 else self.freq_scale

    def _default_accel_pair_for_axes(self, axes):
        if axes == (1,):
            return self.y_accel_per_hz, self.y_high_accel_per_hz
        return self.accel_per_hz, self.high_accel_per_hz

    def _resolve_command_accel_params(self, gcmd, axes):
        base_override = None
        high_override = None

        if gcmd.get("ACCEL_PER_HZ", None) is not None:
            base_override = gcmd.get_float("ACCEL_PER_HZ", above=0.0)
        if gcmd.get("HIGH_ACCEL_PER_HZ", None) is not None:
            high_override = gcmd.get_float("HIGH_ACCEL_PER_HZ", above=0.0)

        y_low = self.y_accel_per_hz
        y_high = self.y_high_accel_per_hz
        y_step_freq = self.y_step_freq
        y_step_aph = self.y_step_accel_per_hz
        if axes == (1,):
            if gcmd.get("Y_ACCEL_PER_HZ", None) is not None:
                y_low = gcmd.get_float("Y_ACCEL_PER_HZ", above=0.0)
            if gcmd.get("Y_HIGH_ACCEL_PER_HZ", None) is not None:
                y_high = gcmd.get_float("Y_HIGH_ACCEL_PER_HZ", above=0.0)
            if gcmd.get("Y_STEP_FREQ", None) is not None:
                y_step_freq = gcmd.get_float("Y_STEP_FREQ", above=0.0)
            if gcmd.get("Y_STEP_ACCEL_PER_HZ", None) is not None:
                y_step_aph = gcmd.get_float("Y_STEP_ACCEL_PER_HZ", above=0.0)

        return (
            base_override,
            high_override,
            y_low,
            y_high,
            y_step_freq,
            y_step_aph,
        )

    def _effective_accel_per_hz(
        self,
        eff_freq,
        axes=(0,),
        base_override=None,
        high_override=None,
        y_low=None,
        y_high=None,
        y_step_freq=None,
        y_step_accel_per_hz=None,
    ):
        default_low, default_high = self._default_accel_pair_for_axes(axes)
        if axes == (1,) and base_override is None and high_override is None:
            low_val = self.y_accel_per_hz if y_low is None else float(y_low)
            step_f = (
                self.y_step_freq if y_step_freq is None else float(y_step_freq)
            )
            step_aph = (
                self.y_step_accel_per_hz
                if y_step_accel_per_hz is None
                else float(y_step_accel_per_hz)
            )
            return step_aph if eff_freq >= step_f else low_val

        if axes == (1,):
            default_low = self.y_accel_per_hz if y_low is None else float(y_low)
            default_high = (
                self.y_high_accel_per_hz if y_high is None else float(y_high)
            )

        low_aph = default_low if base_override is None else float(base_override)
        high_aph = (
            default_high if high_override is None else float(high_override)
        )

        if eff_freq <= self.accel_low_freq or high_aph == low_aph:
            return low_aph
        if eff_freq >= self.accel_high_freq:
            return high_aph
        ratio = (eff_freq - self.accel_low_freq) / (
            self.accel_high_freq - self.accel_low_freq
        )
        return low_aph + (high_aph - low_aph) * (ratio * ratio)

    def _set_accel(self, toolhead, accel):
        accel_val = max(1.0, float(accel))
        self.gcode.run_script_from_command("M204 S%.1f" % accel_val)

    def _parse_sequence(self, gcmd, seq_str, bpm, scale):
        if not seq_str or not seq_str.strip():
            raise gcmd.error("resonance_player: SEQ cannot be empty")
        events = []
        for raw_item in seq_str.split(","):
            item = raw_item.strip()
            if not item:
                continue
            if ":" not in item:
                raise gcmd.error(
                    "resonance_player: Expected NOTE:DUR in '%s'" % item
                )
            note_part, dur_part = item.split(":", 1)
            try:
                freq = _note_to_freq(note_part)
                dur_sec = _dur_to_seconds(dur_part, bpm, scale)
            except ValueError as exc:
                raise gcmd.error("resonance_player: %s" % str(exc))
            events.append((freq, dur_sec))
        if not events:
            raise gcmd.error("resonance_player: No valid steps found in SEQ")
        return events

    def _emit_tone_segment(
        self,
        toolhead,
        axes,
        pos,
        seconds,
        freq,
        sign,
        set_accel=True,
        freq_scale=None,
        accel_per_hz=None,
        high_accel_per_hz=None,
        y_low=None,
        y_high=None,
        y_step_freq=None,
        y_step_accel_per_hz=None,
    ):
        scale_val = (
            self._default_scale_for_axes(axes)
            if freq_scale is None
            else float(freq_scale)
        )
        if scale_val <= 0.0:
            raise ValueError("freq_scale must be greater than 0")

        eff_freq = freq * scale_val if freq is not None else 0.0
        if seconds <= 0.0 or eff_freq <= 0.0:
            return sign

        t_seg = 0.25 / eff_freq
        eff_aph = self._effective_accel_per_hz(
            eff_freq,
            axes=axes,
            base_override=accel_per_hz,
            high_override=high_accel_per_hz,
            y_low=y_low,
            y_high=y_high,
            y_step_freq=y_step_freq,
            y_step_accel_per_hz=y_step_accel_per_hz,
        )
        accel = eff_aph * eff_freq
        if set_accel:
            self._set_accel(toolhead, accel)

        half_cycle = 2.0 * t_seg
        steps = max(1, int(math.ceil(seconds / half_cycle)))

        # Per-axis displacement and path-length-scaled feedrate so diagonal XY
        # completes each half-cycle in the exact same time as single-axis moves.
        axis_disp = 0.5 * accel * (t_seg ** 2)
        axis_max_v = max(1.0, accel * t_seg)
        path_scale = math.sqrt(float(len(axes)))
        path_max_v = axis_max_v * path_scale

        cur_sign = sign

        for _ in range(steps):
            target = list(pos)
            for idx in axes:
                target[idx] = pos[idx] + (cur_sign * axis_disp)
            toolhead.move(target, path_max_v)
            cur_sign = -cur_sign

        # Return cleanly to anchor coordinates on active axes
        end_pos = list(pos)
        for idx in axes:
            end_pos[idx] = pos[idx]
        toolhead.move(end_pos, path_max_v)
        return cur_sign

    def cmd_PLAY_RESONANCE_TONE(self, gcmd):
        try:
            axes = _parse_axes(gcmd.get("AXIS", "X"))
        except ValueError as exc:
            raise gcmd.error("resonance_player: %s" % str(exc))

        dur_sec = gcmd.get_float("DURATION", 0.25, above=0.0)
        freq_scale = gcmd.get_float(
            "FREQ_SCALE", self._default_scale_for_axes(axes), above=0.0
        )
        (
            accel_override,
            high_override,
            y_low,
            y_high,
            y_step_freq,
            y_step_accel_per_hz,
        ) = self._resolve_command_accel_params(gcmd, axes)
        legato = bool(gcmd.get_int("LEGATO", 1 if self.default_legato else 0))

        raw_note = gcmd.get("NOTE", None)
        if raw_note is not None:
            try:
                freq = _note_to_freq(raw_note)
            except ValueError as exc:
                raise gcmd.error("resonance_player: %s" % str(exc))
        else:
            freq = gcmd.get_float("FREQ", 110.0, minval=0.0)

        toolhead = self.printer.lookup_object("toolhead")
        pos = list(toolhead.get_position())
        input_shaper = self.printer.lookup_object("input_shaper", None)
        disabled_shaper = False

        if input_shaper is not None and not gcmd.get_int("INPUT_SHAPING", 0):
            input_shaper.disable_shaping()
            disabled_shaper = True

        try:
            if freq is None or freq <= 0.0:
                toolhead.dwell(dur_sec)
            else:
                self._emit_tone_segment(
                    toolhead,
                    axes,
                    pos,
                    dur_sec,
                    freq,
                    1.0,
                    set_accel=True,
                    freq_scale=freq_scale,
                    accel_per_hz=accel_override,
                    high_accel_per_hz=high_override,
                    y_low=y_low,
                    y_high=y_high,
                    y_step_freq=y_step_freq,
                    y_step_accel_per_hz=y_step_accel_per_hz,
                )
            if not legato and self.staccato_gap_sec > 0.0:
                toolhead.dwell(self.staccato_gap_sec)
        finally:
            if disabled_shaper:
                input_shaper.enable_shaping()

    def cmd_PLAY_RESONANCE_SEQ(self, gcmd):
        try:
            axes = _parse_axes(gcmd.get("AXIS", "X"))
        except ValueError as exc:
            raise gcmd.error("resonance_player: %s" % str(exc))

        seq_str = gcmd.get("SEQ", "")
        bpm = gcmd.get_float("BPM", 120.0, above=0.)
        scale = gcmd.get_float("SCALE", 1.0, above=0.)
        freq_scale = gcmd.get_float(
            "FREQ_SCALE", self._default_scale_for_axes(axes), above=0.0
        )
        (
            accel_override,
            high_override,
            y_low,
            y_high,
            y_step_freq,
            y_step_accel_per_hz,
        ) = self._resolve_command_accel_params(gcmd, axes)
        legato = bool(gcmd.get_int("LEGATO", 1 if self.default_legato else 0))
        legato_gap_sec = (
            gcmd.get_float(
                "LEGATO_GAP_MS", self.legato_gap_sec * 1000.0, minval=0.0
            )
            / 1000.0
        )

        events = self._parse_sequence(gcmd, seq_str, bpm, scale)
        toolhead = self.printer.lookup_object("toolhead")
        pos = list(toolhead.get_position())
        input_shaper = self.printer.lookup_object("input_shaper", None)
        disabled_shaper = False

        if input_shaper is not None and not gcmd.get_int("INPUT_SHAPING", 0):
            input_shaper.disable_shaping()
            disabled_shaper = True

        sign = 1.0
        prev_freq = None

        try:
            for freq, dur_sec in events:
                if freq is None or freq <= 0.0:
                    toolhead.dwell(dur_sec)
                    prev_freq = None
                    continue

                if legato:
                    if prev_freq is not None and math.isclose(
                        prev_freq, freq, rel_tol=1e-4, abs_tol=1e-3
                    ):
                        extra_repeat = max(0.0, self.repeat_gap_sec - legato_gap_sec)
                        if extra_repeat > 0.0:
                            toolhead.dwell(extra_repeat)
                    sign = self._emit_tone_segment(
                        toolhead,
                        axes,
                        pos,
                        dur_sec,
                        freq,
                        sign,
                        set_accel=True,
                        freq_scale=freq_scale,
                        accel_per_hz=accel_override,
                        high_accel_per_hz=high_override,
                        y_low=y_low,
                        y_high=y_high,
                        y_step_freq=y_step_freq,
                        y_step_accel_per_hz=y_step_accel_per_hz,
                    )
                    if legato_gap_sec > 0.0:
                        toolhead.dwell(legato_gap_sec)
                else:
                    sign = self._emit_tone_segment(
                        toolhead,
                        axes,
                        pos,
                        dur_sec,
                        freq,
                        sign,
                        set_accel=True,
                        freq_scale=freq_scale,
                        accel_per_hz=accel_override,
                        high_accel_per_hz=high_override,
                        y_low=y_low,
                        y_high=y_high,
                        y_step_freq=y_step_freq,
                        y_step_accel_per_hz=y_step_accel_per_hz,
                    )
                    if self.staccato_gap_sec > 0.0:
                        toolhead.dwell(self.staccato_gap_sec)

                prev_freq = freq
        finally:
            if disabled_shaper:
                input_shaper.enable_shaping()


def load_config(config):
    return ResonancePlayer(config)
    