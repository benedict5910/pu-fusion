# MCC5-THU v2 — full-dataset verification (18 Dec 2026)

Source: Chen, Liu, He, Zou, Zhou (2024), *Multi-mode Fault Diagnosis Datasets of Gearbox Under Variable Working Conditions*, Mendeley Data v2, DOI 10.17632/p92gj2732w.2, CC BY 4.0.
Archive: `MCC5-THU gearbox fault diagnosis datasets.zip`, 6,912,316,031 bytes, publisher SHA-256 `dcf7ba4b2d375c951ea57baf9bf90db4b3196982b324a13d85b187f286116b86`.

## Method (no local copy of the dataset)

Disk on the laptop is too small for the archive plus 17.6 GB of CSVs, so nothing was stored. The zip's central directory was read with an HTTP range request. Each of the 240 members was then streamed one at a time from Mendeley's storage, inflated in memory, and checked:

- ZIP CRC-32 and uncompressed size against the central directory
- header, column count, rows, malformed rows, non-numeric/non-finite values
- per-channel min / max / mean / std

The raw data was discarded after each file. Per-file results are in `mcc5_v2_manifest.csv`. Because the ZIP CRC-32 was checked for every member, the content is verified. The whole-archive SHA-256 was **not** recomputed, since that would need the full 6.9 GB written somewhere.

No model was trained. No pilot experiment was rerun. No existing code was changed.

## Integrity result

- 240 / 240 CSVs: CRC-32 and size match
- 240 / 240: header `speed, torque, motor_vibration_{x,y,z}, gearbox_vibration_{x,y,z}`, 767,999 data rows (≈60 s at 12.8 kHz, so 59 complete 1 s windows, the same as the pilot), 0 malformed rows, 0 non-finite values in the 8 data columns
- `teeth_break_and_bearing_inner_H_torque_circulation_3000rpm_20Nm.csv` has 5 extra empty trailing columns. The 8 data columns are intact, and `pd.read_csv(usecols=...)` handles it.

## Inventory

12 operating conditions:
- **Torque circulation:** `{1000,2000,3000}rpm_{10,20}Nm`
- **Speed circulation:** `{10,20}Nm-{1000,2000,3000}rpm`

| Condition group | Severities | Files |
|---|---|---|
| health | – | 12 |
| gear_pitting | L, M, H | 36 |
| gear_wear | L, M, H | 36 |
| teeth_crack | L, M, H | 36 |
| teeth_break | L, M, H | 36 |
| miss_teeth | – | 12 |
| teeth_break_and_bearing_inner (compound) | L, M, H | 36 |
| teeth_break_and_bearing_outer (compound) | L, M, H | 36 |

That's 20 fault/severity groups × 12 conditions = 240, with every combination present and no duplicates.

The pilot used 12 of these: health, gear_pitting_M and gear_wear_M at 4 torque-circulation profiles.

## Recordings that need a decision before any extended evaluation

Each is compared with the median of the other recordings at the same operating condition.

1. **`gear_pitting_M_torque_circulation_2000rpm_10Nm.csv` — PILOT FILE.** Windows 0–11 look normal. From second 12 to the end (48 of 59 windows), motor_vibration_y is pinned at about 39.7 g, torque collapses to 0.005 Nm and the key-phase speed channel goes flat and negative. This is an acquisition fault, not gear behaviour.
   - In the pilot, the sensor check marked 47 of these motor windows *degraded*, not *failed*. So they kept partial weight in gated fusion.
   - They were also part of the clean training data for the other three folds.
   - This is the profile with the weakest pilot scores (clean window macro-F1 0.30–0.39). This check does not show the corruption caused those scores, but the pilot write-up should mention it.
2. **`gear_pitting_M_speed_circulation_20Nm-1000rpm.csv`** shows the same signature: motor_vibration_y peaks at about 39.9 g with std 47× the condition median, and torque std is 2.9× the median. This file is part of the 36-recording extension set.
3. **`teeth_crack_H_torque_circulation_2000rpm_20Nm.csv`:** every vibration channel has about 0.1× the usual std, and mean torque is 0.53 against a condition median of 2.42. This looks like a scaling or acquisition problem.
4. **`teeth_crack_L_torque_circulation_1000rpm_10Nm.csv`:** torque is nearly constant (std 0.04, 0.12× the median), at a low mean (0.39 against 0.96), and gearbox-x std is 0.38×. The load profile looks like it wasn't applied.
5. Nine bearing-compound files at 2000 rpm have gearbox_vibration_x std of about 0.3–0.4× the condition median. They're consistent with each other, so this is probably the physical response, not a defect. It's listed for completeness only.

## Can the pilot be extended?

- **Same classes, all 12 conditions: yes.** health / gear_pitting_M / gear_wear_M exist at all 12 conditions, which gives 36 recordings and 12 leave-one-condition-out folds. `PILOT_NAME` in `src/pufusion/gearbox.py` already matches the speed-circulation names.
- **Memory and disk.** `scripts/evaluate_gearbox.py` holds clean features for all recordings, then re-reads each test recording's raw CSV once for each of its 15 corruption scenarios. A per-recording pass (read once, cache clean and corrupted feature arrays, drop raw) has to be a new script on `exp/mcc5-full-v2`. The existing code stays as it is.
- **Comparability.** Corruption seeds are `42 + index in the discovered list`. Adding files changes the index of the 12 pilot recordings, so their corrupted-scenario scores won't reproduce the pilot's exactly. Clean scores should. Keep `results/test_runs/mcc5_interim.json` frozen as the pilot result.
- **Severity or more fault types** need new label parsing (`PILOT_NAME` accepts only the three pilot groups) and new class definitions. That's a separate design decision.
- **Decide first:** whether to exclude or truncate items 1–4 above, and whether to state the item-1 finding in the pilot write-up.

## Branch

`exp/mcc5-full-v2` was created from `origin/master` at `0d7391f`, with no upstream set. Your working tree is still on `feat/ivhm-3d-integration` with its untracked files.
