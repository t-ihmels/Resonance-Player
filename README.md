# Resonance Player and Sequencer

Browser-based step sequencer, synthesizer previewer, and `PLAY_RESONANCE_SEQ` command generator for Klipper's `resonance_player` module. Includes built-in presets (**Passacaglia**, **Laundry's Done**, **Precious Treasure**, and **Gm Arpeggio**), live Web Audio playback, step editing, JSON save/load, and Standard MIDI (`.mid`) import with range folding and quantization.

## Features

* **Live Audio Preview:** Plays sequences in the browser using `square`, `triangle`, or `sine` waveforms with toggleable `Legato` mode, `BPM`, `Scale`, and `-1` / `+1` semitone capo transposition.
* **Step & Timeline Editor:** Click any step on the horizontal timeline to audition its pitch and edit pitch, duration (`1/16th`, `e`, `3/4`, `q`, `dq`, `h`, or custom `ms`), or add/remove steps.
* **Presets & JSON Persistence:** Switch between **Passacaglia**, **Laundry's Done**, **Precious Treasure**, and **Gm Arpeggio**, or export/import full patterns and settings as JSON (`resonance_sequence.json`).
* **MIDI Import:** Load `.mid` files, choose **Auto Melody (Smart Lead)**, **Auto Melody (Highest Note)**, or a specific track, fold notes into a target pitch range, quantize to `1/16th`, `e`, or `q`, and convert directly into sequencer steps.
* **Klipper Export:** Generates both `SEQ=...` and full `PLAY_RESONANCE_SEQ AXIS=... BPM=... SCALE=... SEQ=...` commands with one-click clipboard copy.

## Installation

### 1. Install `resonance_player.py` in Klipper Extras

Copy `resonance_player.py` into Klipper's `klippy/extras/` directory on your Klipper host, then restart the Klipper service:

```bash
cp resonance_player.py ~/klipper/klippy/extras/
sudo systemctl restart klipper
```

*(Adjust `~/klipper` if your Klipper source directory is located elsewhere.)*

### 2. Configure `printer.cfg`

Add `[resonance_player]` to your `printer.cfg`:

```ini
[resonance_player]
accel_per_hz: 35.0
high_accel_per_hz: 35.0
y_accel_per_hz: 34.0
y_high_accel_per_hz: 34.0
y_step_freq: 278.0
y_step_accel_per_hz: 40.0
accel_low_freq: 250.0
accel_high_freq: 560.0
freq_scale: 1.059463
freq_scale_xy: 1.259921
legato: True
legato_gap_ms: 5.0
repeat_gap_ms: 20.0
staccato_gap_ms: 12.0
```

#### Tunable Parameters and Why They Matter

* **`accel_per_hz` (`35.0`):** Controls how much acceleration is applied per hertz of commanded frequency (`M204` acceleration = `eff_aph * eff_freq`). Higher values increase excitation/volume and torque margin at higher frequencies, while lower values keep motion gentler and quieter at the risk of missed steps or weak output on heavy axes.
* **`high_accel_per_hz` (`35.0`):** Target acceleration-per-Hz at or above `accel_high_freq` when using the frequency ramp (or explicit `HIGH_ACCEL_PER_HZ` overrides).
* **`y_accel_per_hz` (`34.0`):** Base acceleration-per-Hz used on `AXIS=Y` for notes below `y_step_freq` when no explicit `ACCEL_PER_HZ` or `HIGH_ACCEL_PER_HZ` override is passed. Helps mid-range notes like `C4` (~261.63 Hz at `1.0x` scale) speak on heavier `Y` beds without pushing lower notes into mechanical buzz.
* **`y_high_accel_per_hz` (`34.0`):** Default high-frequency acceleration-per-Hz pair value for `AXIS=Y` when ramping or overriding high acceleration.
* **`y_step_freq` (`278.0`):** Frequency threshold (`Hz`) on `AXIS=Y` where acceleration steps up from `y_accel_per_hz` to `y_step_accel_per_hz` when no explicit `ACCEL_PER_HZ` or `HIGH_ACCEL_PER_HZ` override is passed.
* **`y_step_accel_per_hz` (`40.0`):** Acceleration-per-Hz used on `AXIS=Y` when `eff_freq >= y_step_freq` (such as `D4` at ~293.66 Hz at `1.0x` scale), giving upper mid-range notes extra drive while keeping lower notes below the threshold on `y_accel_per_hz`.
* **`accel_low_freq` (`250.0`) & `accel_high_freq` (`560.0`):** Frequency bounds (`Hz`) for the quadratic acceleration ramp (`eff_freq = freq * freq_scale`) when `AXIS=Y` is not using its step branch or when an explicit override is supplied.
* **`legato` (`True`):** Enables connected note transitions when `Legato` is active. Disabling it treats notes as detached/non-legato transitions.
* **`legato_gap_ms` (`5.0`):** Sets the brief micro-gap (in milliseconds) between distinct connected notes in legato mode so pitch changes remain articulate rather than smearing together into an unintelligible glide.
* **`repeat_gap_ms` (`20.0`):** Sets the gap (in milliseconds) inserted when the same pitch repeats consecutively, giving the axis a distinct re-articulation instead of sounding like a single sustained note.
* **`staccato_gap_ms` (`12.0`):** Sets the separation gap (in milliseconds) used when notes are played staccato / non-legato so adjacent notes don't blur together.
* **`freq_scale` (`1.059463`):** Applies a frequency multiplier ($2^{1/12} \approx 1.059463$ is one equal-tempered semitone) for single-axis (`X` or `Y`) playback. Tune this if your axis resonance or pitch calibration runs slightly sharp or flat.
* **`freq_scale_xy` (`1.259921`):** Applies a separate frequency multiplier ($2^{1/3} \approx 1.259921$) when playing across `XY` together, compensating for the different mechanical mass, stiffness, or resonance behavior of dual-axis motion compared to a single axis.

### G-Code Commands & Overrides

* **`PLAY_RESONANCE_TONE`**: Plays a single note (`NOTE=D4`) or frequency (`FREQ=293.66`) on `AXIS=X|Y|XY` for `DURATION` seconds. Supports `Y_ACCEL_PER_HZ`, `Y_HIGH_ACCEL_PER_HZ`, `Y_STEP_FREQ`, `Y_STEP_ACCEL_PER_HZ`, `ACCEL_PER_HZ`, `HIGH_ACCEL_PER_HZ`, `FREQ_SCALE`, and `LEGATO`.
* **`PLAY_RESONANCE_SEQ`**: Plays a comma-separated sequence (`SEQ=...`) at `BPM` and `SCALE`, supporting the same axis and acceleration parameters. Passing `Y_ACCEL_PER_HZ`, `Y_STEP_FREQ`, or `Y_STEP_ACCEL_PER_HZ` on `AXIS=Y` keeps the `Y` step active unless an explicit `ACCEL_PER_HZ` or `HIGH_ACCEL_PER_HZ` override is passed.

### 3. Add a Wrapper Macro and Call It from `PRINT_END`

You can wrap a generated `PLAY_RESONANCE_SEQ` command in a `printer.cfg` macro and trigger it at the end of a print (ideally while steppers are still enabled and the toolhead is clear of the part):

```ini
[gcode_macro PLAY_PASSACAGLIA_OUTRO]
gcode:
  PLAY_RESONANCE_SEQ AXIS=X BPM=100 SCALE=1 SEQ=As3:e,G3:e,D3:e,G3:e,As3:e,D4:e,C4:e,G3:e,Ds3:e,G3:e,C4:e,Ds4:e,A3:e,F3:e,C3:e,F3:e,A3:e,C4:e,As3:e,F3:e,D3:e,F3:e,As3:e,D4:e,G3:e,Ds3:e,As2:e,Ds3:e,G3:e,As3:e,G3:e,Ds3:e,C3:e,Ds3:e,G3:e,C4:e,Fs3:e,D3:e,A2:e,D3:e,Fs3:e,A3:e,G3:e,D3:e,As2:e,D3:e,G3:q

[gcode_macro PRINT_END]
rename_existing: BASE_PRINT_END
gcode:
  {% set svv = printer.save_variables.variables %}
  M400
  G91
  G1 Z5 F600
  G90
  G1 X10 Y200 F3000
  TURN_OFF_HEATERS
  PLAY_PASSACAGLIA_OUTRO
  M84
  BASE_PRINT_END
```

Replace the `SEQ=...` string in `PLAY_PASSACAGLIA_OUTRO` with whatever you copy from the **Copy PLAY_RESONANCE_SEQ** button in **Resonance Player Sequencer**.

### 4. Open the Sequencer

Open `resonance_player_sequencer.html` directly in any modern desktop browser (Chrome, Edge, Firefox, or Safari). No web server or build step is required.

## Safety & Hardware Notes

* **Mechanical Resonance:** Driving stepper motors at resonant frequencies vibrates the printer frame and gantry. Start with modest acceleration values and watch the toolhead, bed, and cables during tests—especially on heavier `Y` beds where low notes can buzz and higher notes may need a step up.
* **Clearance & Homing:** Ensure the axis has enough travel margin so oscillating motion does not hit endstops or snag wiring, and avoid running `M84` (stepper disable) before `PLAY_RESONANCE_SEQ` finishes.