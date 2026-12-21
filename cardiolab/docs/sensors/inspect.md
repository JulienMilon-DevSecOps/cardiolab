# Recognise a file / Reconnaître un fichier

**EN:** `inspect_recording(path)` opens a recording without being told what it is: it
recognises the format from the content, lists the recordings it holds and suggests their
type (morning measurement, orthostatic test or workout), with the reason. The suggestion
is for the user to confirm. Added in 0.12.0.  
**FR :** `inspect_recording(path)` ouvre un enregistrement sans qu'on lui dise ce que
c'est : il reconnaît le format au contenu, liste les enregistrements et suggère leur type
(mesure du matin, test orthostatique ou séance), avec la raison. La suggestion est à
confirmer par l'utilisateur.

```python
from cardiolab.sensors_tools import inspect_recording

info = inspect_recording("2026-12-17 07-02-11.txt")
info.format          # "rr_text"
info.suggested_type  # "resting"
info.reason          # "5.5 min at a stable heart rate (54 bpm), without a change of position"

rec = info.recordings[0]
rec.rr, rec.n_beats, rec.duration_sec, rec.quality.grade, rec.date
```

---

## Formats

Recognised from the content: the extension is ignored, so a file renamed with the wrong
extension still opens. / Reconnus au contenu : l'extension est ignorée.

| `format` | Content / Contenu | Recordings / Enregistrements | Date |
|---|---|---|---|
| `rr_text` | One RR interval (ms) per line, one header line allowed (Polar H10, Elite HRV) | 1 | — |
| `rr_csv` | CSV with a column whose name contains « rr »; `,` `;` or tab, decimal comma accepted (Polar and Garmin exports) | 1 | — |
| `hrv4training_csv` | CSV with a `date` column and `rMSSD` or `RR intervals` | 1 per row / 1 par ligne | ✅ |
| `garmin_fit` | FIT file (`.FIT` signature in the header): Garmin, training apps | 1 | ✅ start (UTC) |

FIT needs `pip install "cardiolab[garmin]"`; without it, `ImportError` says so.

Values that are not RR intervals are dropped when reading: zero, negative, or above
10 s (`MAX_RR_MS`, a damaged file). / Les valeurs nulles, négatives ou de plus de 10 s
sont écartées à la lecture.

**Limit / Limite** (0.15.0): `inspect_recording(path, max_beats=10_000)` raises
`RecordingTooLongError` as soon as a recording holds more intervals, once the file is read
and before any analysis — whose cost grows with the number of beats. For an HRV4Training
export, any day over the limit refuses the file. `None` (default): no limit.
/ Au-delà de `max_beats`, refus juste après la lecture, avant toute analyse.
Apple Health is not recognised: use `parse_apple_health_export()`.

---

## Suggested types / Types suggérés

A FIT activity with a sport (`session` or `sport` message, not `generic` / `training`)
is a `workout`. Otherwise the RR intervals decide, with these rules in this order:

| # | Rule / Règle | `suggested_type` |
|---|---|---|
| 1 | Longer than 30 min (`MAX_RESTING_SEC`) | `unknown` |
| 2 | `detect_phases()` finds a heart-rate rise, with a lying and a standing phase of at least 4 min each (`MIN_ORTHOSTATIC_PHASE_SEC`, the minimum of `orthostatic_hrv()`) | `orthostatic` — `unknown` if the standing heart rate is above 110 bpm (`MAX_STANDING_HR`): an effort |
| 3 | Shorter than 1 min (`MIN_RESTING_SEC`) | `unknown` |
| 4 | Mean heart rate above 100 bpm (`MAX_RESTING_HR`, the clinical limit of resting tachycardia) | `unknown`: an effort |
| 5 | Heart rate changing by more than 10 bpm, up or down, between the first and the last third (`MAX_RESTING_DRIFT_BPM`; real morning measurements drift by 3 bpm at most) | `unknown` |
| 6 | Slow paced breathing: coherence score ≥ 40 % (`PACED_BREATHING_SCORE`) with its peak at 4–8 breaths/min (`PACED_BREATHING_HZ`, 0.07–0.13 Hz) — cardiac coherence, deep-breathing test. Real resting recordings score 5–22 % over 5 min | `unknown` |
| 7 | Otherwise | `resting` |

**Only the morning measurement and the orthostatic test are recognised from RR
intervals.** A recording during or after an effort (recovery, cardiac drift, LSCT, DFA
thresholds, HRmax test, coherence…) gives `unknown`, and the reason says when the heart
rate is the one of an effort. `unknown` excludes nothing: the user chooses the protocol
and the file is recorded under it.  
**Seuls la mesure du matin et le test orthostatique sont reconnus à partir des RR.** Un
enregistrement pendant ou après un effort donne `unknown` : l'utilisateur choisit le
protocole, rien n'est exclu.

What each protocol gives / Ce que donne chaque protocole:

| Protocol | Suggestion |
|---|---|
| Recovery, cardiac drift, DFA thresholds, LSCT, HRmax test | `unknown` (heart rate of an effort, drift or > 30 min) |
| Cardiac coherence, deep-breathing test (Ewing) | `unknown` (paced breathing, rule 6) |
| Valsalva (Ewing) | `unknown` (< 1 min, or heart rate rising then falling) |
| 30:15 (Ewing) | `orthostatic` when both phases last ≥ 4 min: the same movement (standing up), the two cannot be told apart |
| VO2max | `resting`: the estimate uses the resting heart rate of a morning measurement |

Limits: a very gentle effort (heart rate low and stable, under 30 min) cannot be told
apart from a rest by the RR intervals alone and may be suggested `resting`; a 1-min
rest with an unusually regular breathing may be taken for paced breathing (`unknown`).
The user corrects both.

`suggest_type(rr)` applies the RR rules to an `RRSeries` already read.

### Files with several recordings / Fichiers à plusieurs enregistrements

An HRV4Training export gives one recording per day. A day without RR intervals
(summary-only export) is kept, with `rr = None`, type `unknown` and the reason « no RR
intervals in this entry ». The file type is the type shared by the days with RR
intervals, `unknown` when they differ.

---

## Result / Résultat

`RecordingInfo`: `source` (file name), `format`, `recordings`, `suggested_type`, `reason`.

`Recording`:

| Field | |
|---|---|
| `rr` | `RRSeries`, or `None` without RR intervals |
| `date`, `start` | Day (HRV4Training, FIT) and start time (FIT), `None` when the file does not say |
| `n_beats`, `duration_sec` | Number of intervals; duration of the intervals, or of the FIT activity without them |
| `quality` | `SignalQuality` (artefacts are detected, not corrected), `None` without RR intervals |
| `suggested_type`, `reason` | See above |
| `sport` | Sport code of a FIT activity (`cardiolab.sports`), `None` otherwise |

---

## Errors / Erreurs

All are `ValueError` subclasses, under `RecordingError`.

| Error | When / Quand |
|---|---|
| `FileNotFoundError` | No file at this path |
| `UnknownFormatError` | Binary file of another kind, free text, CSV without RR column |
| `UnreadableFileError` | Empty file, truncated or corrupted FIT, malformed CSV |
| `NoRRIntervalsError` | Readable but nothing to use: fewer than 2 intervals, HRV4Training export without rows, FIT without beats nor records |
| `RecordingTooLongError` | More intervals than `max_beats` (0.15.0) |
