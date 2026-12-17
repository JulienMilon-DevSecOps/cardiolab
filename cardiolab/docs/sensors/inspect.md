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
Apple Health is not recognised: use `parse_apple_health_export()`.

---

## Suggested types / Types suggérés

| `suggested_type` | Rule / Règle |
|---|---|
| `workout` | FIT activity with a sport (`session` or `sport` message, not `generic` / `training`) |
| `orthostatic` | `detect_phases()` finds a heart-rate rise, with a lying and a standing phase of at least 4 min each (`MIN_ORTHOSTATIC_PHASE_SEC`, the minimum of `orthostatic_hrv()`); 30 min at most |
| `resting` | 1 to 30 min (`MIN_RESTING_SEC`, `MAX_RESTING_SEC`), mean heart rate below 100 bpm (`MAX_RESTING_HR`), no rise |
| `unknown` | Anything else: too short, too long, heart rate too high, no RR intervals |

Rules are checked in this order. A workout is only recognised from a FIT file; an RR
file recorded during exercise is `unknown` (too long or heart rate too high). The other
protocols (coherence, HRR, LSCT, tests…) are chosen by the user, never suggested.  
Les autres protocoles sont choisis par l'utilisateur, jamais suggérés.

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
