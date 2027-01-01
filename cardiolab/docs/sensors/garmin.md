# Garmin — Export FIT et CSV / FIT and CSV Export

## Required Equipment / Matériel requis

**EN:** Any Garmin watch compatible with HRV recording: Fenix, Forerunner 255+, Venu 2+, Epix, or any model with ANT+/Bluetooth chest strap support.  
**FR:** Toute montre Garmin compatible HRV : Fenix, Forerunner 255+, Venu 2+, Epix, ou tout modèle avec ceinture ANT+/Bluetooth.

**EN:** Recommended chest strap: Garmin HRM-Pro, HRM-Dual, or Polar H10 (paired via ANT+) for accurate RR intervals. Without a chest strap, the optical wrist sensor is used — less accurate for high-frequency HRV analysis.  
**FR:** Ceinture thoracique recommandée : Garmin HRM-Pro, HRM-Dual, ou Polar H10 (appairée via ANT+) pour des intervalles RR précis. Sans ceinture, le capteur optique poignet est utilisé — moins précis pour l'analyse HF.

## Installation du support FIT / FIT Support Installation

**EN:** FIT file parsing requires the optional `fitdecode` library (since 0.14.0; `fitparse` before):  
**FR:** Le parsing des fichiers FIT nécessite la bibliothèque optionnelle `fitdecode` (depuis la 0.14.0 ; `fitparse` avant) :

```bash
pip install cardiolab[garmin]
```

**EN:** CSV parsing (`parse_garmin_csv`) works without any additional dependency.  
**FR:** Le parsing CSV (`parse_garmin_csv`) fonctionne sans dépendance supplémentaire.

---

## Measurement Protocol / Protocole de mesure

### EN

1. **Morning, upon waking**, before any physical activity or caffeine.
2. Remain still for **5 minutes** (minimum 3 minutes).
3. Breathe naturally — do not control your breathing rate.
4. Activate HRV recording on the watch (see below).

### FR

1. **Le matin, au réveil**, avant toute activité physique ou caféine.
2. Rester immobile pendant **5 minutes** (3 minutes minimum).
3. Respiration naturelle — ne pas contrôler le rythme.
4. Activer l'enregistrement HRV sur la montre (voir ci-dessous).

---

## Activating HRV on the Watch / Activer la mesure HRV sur la montre

### EN

- **Fenix 7 / Forerunner 955**: Widgets → HRV Status → Measure Now
- **Via an activity**: create a "Meditation" or "Rest" activity of 5 min — the watch records RR intervals in the FIT file if a chest strap is connected. Checked on 2026-12-21 with a Polar H10 paired over Bluetooth: a 10-minute orthostatic test recorded as "Meditation" gave every beat (747 intervals, no artefact). Avoid "Breathwork": its guided sessions set the breathing rate, which changes HRV.

### FR

- **Fenix 7 / Forerunner 955** : Widgets → Statut VFC → Mesurer maintenant
- **Via une activité** : créer une activité "Méditation" ou "Repos" de 5 min — la montre enregistre les intervalles RR dans le FIT si une ceinture thoracique est connectée. Vérifié le 2026-12-21 avec une Polar H10 appairée en Bluetooth : un test orthostatique de 10 minutes enregistré en "Méditation" a donné tous les battements (747 intervalles, aucun artefact). Éviter "Exercice de respiration" : ses séances guidées imposent le rythme respiratoire, ce qui modifie la VFC.

> **EN:** Without a chest strap, the optical wrist sensor is used. Wrist optical intervals are less accurate for high-frequency (HF, DFA α1) analysis. Use HRM-Pro or HRM-Dual for complete HRV analysis.  
> **FR:** Sans ceinture thoracique, la montre utilise le capteur optique poignet. Les intervalles RR du capteur optique sont moins précis pour les hautes fréquences (HF, DFA α1). Utiliser une ceinture HRM-Pro ou HRM-Dual pour une analyse HRV complète.

---

## Extracting Data from Garmin Connect / Export depuis Garmin Connect

### FIT export (raw RR intervals) / Export FIT (intervalles RR bruts)

**EN**
1. Open **Garmin Connect** (web or app) → Activities.
2. Select the activity or rest session.
3. Click **⚙️ → Export Original** (web) or **Share → Export File** (app).
4. The web site gives a `.zip` holding the `.fit` file: unzip it first.

**FR**
1. Ouvrir **Garmin Connect** (web ou app) → Activités.
2. Sélectionner l'activité ou la session de repos.
3. Cliquer sur **⚙️ → Exporter le fichier d'origine** (web) ou **Partager → Exporter le fichier** (app).
4. Le site donne un `.zip` qui contient le fichier `.fit` : le décompresser d'abord.

### CSV export (activity summary) / Export CSV (résumé d'activité)

**EN**
1. Garmin Connect (web) → Activities → select a time period.
2. Click **Export CSV**.
3. The CSV contains one row per activity with summary metrics (average HR, max HR).

> **EN:** For beat-to-beat RR intervals in CSV format, use a third-party tool (Kubios HRV, HRVanalysis) to export from the FIT file.  
> **FR:** Pour les intervalles RR en CSV beat-to-beat, utiliser un outil tiers (Kubios, HRVanalysis) pour exporter depuis le fichier FIT.

**FR**
1. Garmin Connect (web) → Activités → sélectionner une période.
2. Cliquer sur **Exporter CSV**.
3. Le CSV contient une ligne par activité avec les métriques résumées (FC moy, FC max).

---

## File Formats / Format des fichiers

### FIT — RR intervals / intervalles RR

**EN:** The `.fit` file is binary. RR intervals are stored in `hrv` messages:  
**FR:** Le fichier `.fit` est binaire. Les intervalles RR sont stockés dans les messages `hrv` :

| Field / Champ | Type | Description |
|---|---|---|
| `time` | `tuple[float]` | **EN:** RR intervals in **seconds** (multiply × 1000 for ms) / **FR:** Intervalles RR en **secondes** (× 1000 pour ms) |

### CSV — beat-to-beat RR (third-party / tiers)

**EN:** Third-party CSV format with a column containing "RR" in the name (auto-detected):  
**FR:** Format CSV tiers avec une colonne contenant "RR" dans le nom (détection automatique) :

```
Timestamp,RR Interval (ms),HR (bpm)
2026-01-10T07:30:00,800,75
2026-01-10T07:30:01,810,74
```

---

## Import into cardiolab / Import dans cardiolab

### Read RR intervals from FIT / Lire les intervalles RR depuis un FIT

```python
from cardiolab.features import rmssd, sdnn
from cardiolab.sensors_tools.garmin import parse_garmin_fit

rr, report = parse_garmin_fit("datasets/raw/garmin/activity.fit").correct_artifacts()
print(f"RMSSD : {rmssd(rr):.1f} ms | SDNN : {sdnn(rr):.1f} ms")
```

### Read RR intervals from CSV / Lire les intervalles RR depuis un CSV

```python
from cardiolab.sensors_tools.garmin import parse_garmin_csv

rr, report = parse_garmin_csv("datasets/raw/garmin/rr_export.csv").correct_artifacts()
print(f"{len(rr)} intervalles | HR moyen : {rr.mean_hr:.0f} bpm")
```

### Extract training session summary / Extraire le résumé d'une session d'entraînement

```python
from cardiolab.sensors_tools.garmin import extract_training_session_garmin

session = extract_training_session_garmin("datasets/raw/garmin/activity.fit")
print(f"Durée : {session['duration_min']:.1f} min (pauses comprises : {session['elapsed_min']:.1f})")
print(f"FC moy : {session['hr_mean']} bpm | FC max : {session['hr_max']} bpm")
print(f"Puissance moy : {session['power_mean']} W | max : {session['power_max']} W")
print(f"Sport : {session['sport']} (valeur FIT : {session['sport_raw']})")
```

**EN:** Since v0.17.2 `duration_min` is the time of the watch's timer, **pauses excluded**;
`elapsed_min` is the time between the first and the last record, pauses included. The timers
of a multisport file are summed. When the timer is missing, zero, or more than one minute
longer than the records, `duration_min` is the time between the records, as before.  
**FR :** Depuis la v0.17.2, `duration_min` est le chrono de la montre, **hors pauses** ;
`elapsed_min` est la durée entre le premier et le dernier point, pauses comprises. Les
chronos d'un fichier multisport s'additionnent. Si le chrono est absent, nul, ou dépasse les
points de plus d'une minute, `duration_min` est la durée entre les points, comme avant.

**EN:** Since v0.17.3 `hr_mean` and `power_mean` are weighted by time: each record counts until
the next one. A watch in smart recording writes more records while the values change; the plain
mean gave these moments too much weight. Pauses (more than 30 s without a record) do not count.  
**FR :** Depuis la v0.17.3, `hr_mean` et `power_mean` sont pondérées par le temps : chaque point
compte jusqu'au suivant. Une montre en enregistrement intelligent écrit plus de points quand les
valeurs changent ; la moyenne simple donnait trop de poids à ces moments. Les pauses (plus de
30 s sans point) ne comptent pas.

**EN:** Since v0.6.0 the heart rate is optional (`hr_mean` / `hr_max` are `None` for a file
recorded without it, e.g. by an indoor app), heart rate values of 0 (drop-outs) are ignored,
and `power_mean` / `power_max` are added. The per-second samples (power, heart rate,
cadence, speed) are read by `parse_fit_records()` — see
[`indoor_cycling.md`](indoor_cycling.md).  
**FR :** Depuis la v0.6.0 la FC est facultative (`hr_mean` / `hr_max` valent `None` pour un
fichier enregistré sans FC, par exemple par une application de home-trainer), les FC à 0
(coupures) sont ignorées, et `power_mean` / `power_max` sont ajoutées. Les mesures seconde par
seconde (puissance, FC, cadence, vitesse) se lisent avec `parse_fit_records()` — voir
[`indoor_cycling.md`](indoor_cycling.md).

**EN:** Since v0.3.4, `sport` is the activity sport read from the FIT `session` /
`sport` messages and normalised with the sports reference list
(see `docs/training_load/sports.md`); `"other"` when the file has no sport.  
**FR :** Depuis la v0.3.4, `sport` est le sport de l'activité lu dans les messages
FIT `session` / `sport` et normalisé avec la liste de référence des sports
(voir `docs/training_load/sports.md`) ; `"other"` si le fichier n'indique pas de sport.

---

## File Location / Emplacement des fichiers

```
cardiolab/datasets/
└── raw/
    └── garmin/
        ├── activity.fit          ← session FIT (HRV ou entraînement)
        └── rr_export.csv         ← CSV beat-to-beat (export tiers)
```

---

## Known Limitations / Limites connues

**EN**
- **Optical sensor**: wrist optical RR intervals are noisy above 0.15 Hz. Always call `correct_artifacts()` and check `report.corrected_pct` (above 5 %, measure again).
- **FIT without HRV**: if the watch has no paired chest strap, the FIT may contain no `hrv` messages — `parse_garmin_fit()` raises `ValueError`.
- **Summary CSV**: CSVs exported from Garmin Connect contain only summary metrics (average HR, max HR), not beat-to-beat RR intervals. Only beat-to-beat CSVs (exported via Kubios or third-party tools) are compatible with `parse_garmin_csv()`.

**FR**
- **Capteur optique** : les intervalles RR du capteur optique poignet sont bruités pour les fréquences > 0.15 Hz. `correct_artifacts()` est indispensable ; au-delà de 5 % de battements corrigés (`report.corrected_pct`), refaire la mesure.
- **FIT sans HRV** : si la montre n'a pas de ceinture thoracique associée, le FIT peut ne pas contenir de messages `hrv` — `parse_garmin_fit()` lèvera alors une `ValueError`.
- **CSV résumé** : les CSV exportés depuis Garmin Connect ne contiennent que des métriques résumées (FC moy, FC max), pas les intervalles RR. Seuls les CSV beat-to-beat (exportés via Kubios ou outils tiers) sont compatibles avec `parse_garmin_csv()`.
