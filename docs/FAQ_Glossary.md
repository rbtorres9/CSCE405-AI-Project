# Snow Depth Prediction (Anchorage) — FAQ & Glossary

Answers to the questions that come up when working on this project, plus a glossary of the terms used
in the code, the README and the changelogs. Numbers come from the project's own data unless a source
is named. See README.md for how to run things and the Build Guide for why each file exists.

---

## Part A — FAQ

### Data and ground truth

#### 1. What does "ground truth" mean here?

A ground-truth snow depth is the depth on the ground as a station reports it, once a day. In this
pipeline that's `SNWD` from GHCN-Daily, saved as `obs_snwd_mm` in `daily_stations.csv`:

- The **Forecast Office** (USC00500275) is the main series.
- The **airport** (USW00026451) fills the days the Forecast Office is missing. Before 2014 the two are
  the same record, so filling makes no difference there. From 2014 on they're separate readings.
  `obs_filled` marks the filled days.
- **CoCoRaHS AK-AB-52** is a second, independent site. It's kept apart (`cc_*`) and never used for
  training or filling, so it can act as an honest test.
- **Yard measurements** are a third kind of truth. They are used only to evaluate results after the fact,
  never as model input.

**Where it's used**

The station records play four roles, and they need to stay separate:

1. **Station snowfall (`SNOW`, `obs_snow_mm`) is the correction model's target** (`y_snow_mm`). The model
   learns to turn Open-Meteo weather into the snowfall the station's snow board measured. The same column
   marks snowfall events for scoring. Depth isn't the model's target (question 10).
2. **In the Kalman filter, depth is the measurement.** Each day the filter predicts depth from yesterday's
   depth plus new snow, minus settling and melt. It then compares that prediction with the measured
   depth and moves its estimate toward the measurement. How far it moves depends on how much it trusts
   the measurement (measurement noise, R) compared with its own prediction (process noise, Q).
3. **In tuning, depth is the reference.** Parameters such as the settling rate and the noise levels are chosen
   so the filter's estimates track measured depth over the training winters.
4. **In evaluation, both are the scorecard.** On the test winters, predicted snowfall is compared with
   station snowfall; at CoCoRaHS and the yard, predicted depth is compared with measured depth. These are days the model never learned from.

**Why "truth" is a bit generous**

The measured depth isn't exact, in several ways:

- **It's rounded to whole inches.** Values like 203, 762 and 991 mm are 8, 30 and 39 inches, so any
  reading can be off by up to about ±13 mm. That rounding is the minimum for the filter's measurement
  noise. It also means most daily changes are 0 or a multiple of 25.4 mm.
- **It's a single moment each day.** Snow that falls after observation time counts toward the next day,
  and settling during the day isn't seen.
- **It's one spot.** Drifting and wind scour change depth over a few metres. The 28 airport days where
  depth rose with no snowfall reported are probably this.
- **Nearby sites disagree.** CoCoRaHS read 25–99 mm shallower than the Forecast Office, depending on the
  winter. Neither one is wrong; they measure different spots. The same applies to a yard compared with
  any station.

That's why the Kalman filter fits here: it assumes both the measurements and the model are imperfect,
and combines them according to how much each can be trusted.

**Keeping the test honest**

Ground truth only counts as a fair test if the model never saw it while training. Three rules follow:

- Split by whole winters, so one storm never ends up in both training and test.
- Never fill CoCoRaHS gaps from the Forecast Office or airport. Missing test days are left out of scoring.
- Keep yard measurements for evaluation only. Feeding them back into the filter would make yard accuracy
  look better than it really is.

---

#### 2. Why is the Forecast Office the main series, with the airport only filling gaps?

They are effectively the same measurement. Over 2000–2026, snow depth is identical on 83.7% of days
(r = 0.998, mean difference 0 mm, same peak date), and snowfall is about 100% identical. The Forecast
Office has the more complete record, so it leads and the airport fills its gaps.

The important consequence is for the Kalman filter: **never feed both as two independent observations.**
The filter would treat two copies of one reading as two pieces of evidence, trust them twice as much as
it should, and report an error range that is too narrow.

The airport still matters on its own for one thing: it's the only station in GHCN-Hourly (the Forecast
Office returns HTTP 404 there), so storm timing, hourly temperature and the freezing-rain flag come from it.

---

#### 3. Why are CoCoRaHS totals shifted back one day?

CoCoRaHS observers read their gauges at about 07:00, so a report dated Tuesday mostly describes Monday.
`analyze_raw.py` (Step 5) tested shifts of −1, 0 and +1 day against the Forecast Office: −1 day wins
clearly (correlation about 0.84, against 0.47 unshifted).

`merge_daily.py` therefore moves the 24-hour totals (`cc_snow_mm`, `cc_prcp_mm`, `cc_snow_swe_mm`) back
one day (`CC_SHIFT_DAYS = -1`). Snow depth (`cc_snwd_mm`) is an instant reading, so it isn't shifted.

---

#### 4. What is the snow-to-liquid ratio, and what does it mean for the model?

The ratio is how many millimetres of snow one millimetre of water makes. Cold, dry snow is fluffy (high
ratio); wet snow near freezing is dense (low ratio). A general background page:
https://www.daculaweather.com/4_snow_ratios.php

**What the page covers**

- It sorts ratios into bands: high (15:1 to 25:1+), average (10:1 to 15:1), low (5:1 to 10:1) and very low
  (sometimes 3:1 or 2:1).
- It explains what drives the ratio: the temperature profile through the cloud layer (the dendritic growth
  zone), moisture, vertical motion, surface temperature, and wind.
- It's descriptive, not a method you could put into code: no named calculation method, no formulas.
- It's a Georgia site with regional, anecdotal examples. Treat it as background, not a source of numbers.

**How it connects to our data**

Open-Meteo's snowfall is its frozen precipitation × 7, a fixed 7:1 ratio, which falls in the page's
"low" band. CoCoRaHS AK-AB-52 reports both new snow (`SNOW`) and its water (`WESF`), so the real ratio
can be measured. Using days with at least 2.5 mm of water and 25 mm of snow (162 days, 2015–2026):

| Air temp (Forecast Office daily mean, previous day) | Days | Median ratio |
|---|---|---|
| below −10 °C | 32 | 14.9 : 1 |
| −10 to −5 °C | 52 | 13.5 : 1 |
| −5 to −2 °C | 29 | 13.0 : 1 |
| −2 to 0 °C | 27 | 12.9 : 1 |
| 0 to 5 °C | 21 | 10.4 : 1 |

- Overall median 13.2:1 (middle half of days 11:1 to 17:1). Only 2% of days were 7:1 or lower; 18% were
  10:1 or lower.
- The trend matches the page: colder means fluffier, and the ratio drops fastest near and above 0 °C.

**What this means for the model**

- At Anchorage's typical ratios, 7:1 roughly halves the snow you get from a given amount of water. So
  part of "Open-Meteo snowfall is wrong" is the ratio, and part is the precipitation amount. The archive
  being ~3× too high before 2016 is a precipitation problem; a low ratio would push the other way.
- The correction model can learn a temperature-dependent ratio from its features without using
  Open-Meteo's snowfall. The frozen water is now a feature, `om_swe_mm` (= `om_prcp_mm` − `om_rain_mm`),
  alongside the temperature features.
- The model's target is station snowfall, so it learns the water-to-snow ratio (via `om_swe_mm` and
  temperature). Compaction of new snow into depth is left to the Kalman filter's snowfall-to-depth factor.

**Caveats**

- WESF is a small, noisy measurement.
- Ratios come out unrealistically high (up to 46:1) when the water reading is tiny, which is why the
  minimum thresholds are set.
- The ratio really depends on the temperature up in the cloud, not at ground level. Surface temperature
  is a proxy.

---

### Open-Meteo

#### 5. Is Open-Meteo `snow_depth` ground truth, and how should it be handled?

No. Ground truth has to be measured at the place you care about, and Open-Meteo's depth fails that in
three ways:

1. **It's simulated, not measured.** The archive's depth comes from the ERA5-Land snow model on a grid of
   roughly 10 km, built up from modelled snowfall and melt, so its errors pile up over a season.
2. **It's a value for a whole grid cell,** not a reading at one spot.
3. **It contradicts the stations.**

Compared with the Forecast Office (Oct–Apr, days with snow at either, depth at 07:00 local, `forecast_office`
point), the archive reads 7 to 60 cm too deep, typically about 30 cm. Its correlation with station depth
is 0.62 overall but ranges from −0.14 to 0.97 by winter. The historical forecast is close to unbiased for
2022–2024 and reads 10–17 cm too shallow in 2020 and 2021 (correlation 0.72 overall, 0.97–0.99 in 2022–2023).

The most telling number is how well **day-to-day changes** agree: a correlation of only 0.16 for the
archive and 0.18 for the historical forecast. "Open-Meteo depth went up today" says almost nothing about
whether real depth went up, and daily change is exactly what our model predicts. On the simpler question
"is there snow on the ground (≥ 2.5 cm)?", they agree on 89% (archive) and 96% (historical forecast) of days.

Both sources show 0 cm on every day of winter 2025–26, even though the same files record about 150 cm of
snowfall since October 2025. That's a fault in the data, not the weather; the live forecast shows the same.

The historical forecast's near-perfect agreement in 2022–2023 is a warning sign, not good news. Forecast
runs usually start from an analysis that takes in observed snow depth, so this depth is probably partly a
copy of station readings. Using it would leak the answer into training but not into prediction.

**How to handle it**

- Keep it out of the correction model and the Kalman filter, as `merge_daily.py` already does. A feature
  has to behave the same in training and at prediction time, and the live forecast's depth is currently 0.
- Don't use it as the filter's measurement either. The measurement must be an independent reading of the
  real snowpack; this is a model estimate with a large, shifting bias.
- Keep the raw files and treat depth as something to check, not train on. Two checks worth adding to
  `analyze_raw.py`: snow cover yes/no as a cross-check; and an alarm when a winter's depth stays at 0
  while Open-Meteo's own snowfall adds up to more than ~20 cm (it would have caught 2025–26 automatically).
- Depth itself should come from the model: the correction model's snowfall × the snowfall-to-depth factor,
  plus the filter's settling and melt, corrected by station readings and graded against CoCoRaHS and the yard.

---

#### 6. Why does the model use the historical forecast (`om_fc`) and not the archive (`om_arch`)?

At the station points they are the same data. At `forecast_office`, snowfall, precipitation, temperature
and snow hours are identical on 100% of days from 2017 to 2025, and the per-winter totals match from
winter 2017. `build_features.py` currently uses `OM = "om_fc"`.

The historical forecast is the chosen input. The cost is history: it has no data before 2017 (23 hours
in 2016, full from 2017), so with `FIRST_WINTER = 2016` the Oct–Dec 2016 rows have no `om_fc` inputs and
are marked unusable (1,367 of 1,459 train rows are usable). That loss is accepted; from 2017 on the
archive would give identical values anyway.

Neither source is a true day-ahead forecast. Both are short-range model output, so forecasts 1–3 days
ahead will be less accurate than training suggests. The Open-Meteo Previous Runs API (fixed 1–7 day lead
times, from 2024) is the planned way to measure that.

---

### Locations

#### 7. Can the distance from a station to a set location be a model input?

Not as a direct input, but it works well for setting how uncertain the prediction is at that location.

A model can only learn the effect of a feature if the training data contains different values of it,
paired with different outcomes. Distances in `config/`: airport to Forecast Office 2.1 km, airport to
CoCoRaHS 4.1 km, Forecast Office to CoCoRaHS 2.7 km, and about 9.4–9.7 km from the airport and Forecast
Office to the two UAA points (7.3–7.5 km from CoCoRaHS).

The correction model trains on the Forecast Office's snowfall (airport-filled, and the two are
effectively one record), so the station-to-target distance is 0 in every training row. A feature that
never changes teaches the model nothing: gradient boosting won't split on it, and a linear model gives it
no weight. The only independent station, CoCoRaHS, is held out for testing; training on it would remove
the test and still give only one distance (2.7 km).

Straight-line distance also isn't what changes snowfall. Two places 5 km apart can get very different snow
because of terrain: height (in Anchorage, the hillside toward the Chugach generally gets more), distance
from the coast, and wind exposure. Elevation difference and direction would be better, but they have the
same problem: one training site gives them no variation.

Location already enters the model through `--area`: Open-Meteo is fetched at each area's coordinates, so a
yard's prediction uses weather for the yard's grid cell. The limit is grid size. The airport, Forecast
Office and CoCoRaHS points share one grid cell (their historical and live forecast files are
byte-identical), so Open-Meteo can't distinguish places 2–4 km apart. UAA, 7–10 km away, does get
different data.

**Where distance helps is the uncertainty.** In the Kalman filter, the station reading stands in for a
measurement at your spot, and the farther the station, the less exactly it reflects your spot. So the
measurement noise should grow with distance: total variance = the station's own error (inch rounding,
~±13 mm) + a "representativeness" term that grows with distance. That term can be estimated from data
we have: CoCoRaHS and the Forecast Office, 2.7 km apart, differed by 25–99 mm per winter, and yard
measurements give the gap at the yard's distance. Estimating one error term from yard data still counts
as evaluation, not training. The effect: when a spot is ~10 km from the station, the filter trusts the
station less and shows a wider range, which is the right behaviour and easy to explain in a report.

Two other options are weak here. **Inverse-distance weighting** needs several independent stations; we
effectively have two (Forecast Office and CoCoRaHS). **Gaussian Process Regression** is the principled
version of "nearby places are similar", but it needs many stations to learn how fast similarity drops with
distance; with two, the result would mostly reflect the settings chosen.

In short: keep distance and elevation out of the correction model's features, and use distance as an
uncertainty term in the Kalman filter, calibrated with CoCoRaHS and yard measurements.

---

#### 8. Can station depth and Open-Meteo depth be combined to calibrate a set location?

In principle yes; it's a recognised technique called the **delta (or anomaly) method**. In practice, with
our data, no: tested at CoCoRaHS, it made the estimate about three times worse.

The idea: station depth is accurate where the station is but says nothing about your spot; Open-Meteo
depth is biased but exists everywhere. If Open-Meteo's bias were about the same in the station's cell and
in yours, it would cancel in the difference. The estimate at your spot would then be station depth +
(Open-Meteo at your spot − Open-Meteo at the station). A variant multiplies by the ratio instead. Either
way, it only works if Open-Meteo gets the *difference* between places right, even when it gets the depth wrong.

**The test.** CoCoRaHS is the one place with a real independent measurement. It's 2.7 km from the Forecast
Office, in a different archive grid cell (their Open-Meteo depths match on only 41% of days). Three ways of
estimating CoCoRaHS from the Forecast Office were scored against what CoCoRaHS measured (winters 2015–2024,
Oct–Apr, days with snow at either):

| Method | Average error |
|---|---|
| Do nothing (assume CoCoRaHS = Forecast Office) | 53 mm |
| Difference (delta) method | 171 mm |
| Ratio method | 126 mm |

In reality CoCoRaHS read 37 mm shallower on average; Open-Meteo predicted it 134 mm deeper. In the worst
winter (2020) the real difference was −99 mm, Open-Meteo's +136 mm. In the best (2024) the real difference
was 0 and Open-Meteo's +146 mm. Open-Meteo had the sign wrong in every winter, and its day-to-day differences
correlated only 0.18 with the real ones.

**Why it fails**

- Open-Meteo's differences between cells come from its own terrain, not the neighbourhood. Each cell has one
  model elevation and land type, and a small coordinate shift can move you into a cell reaching toward the
  Chugach. That's the likely reason Open-Meteo puts UAA about 25 cm deeper than the Forecast Office in
  midwinter. Every ingest run prints "Model grid elevation: … m", so this can be checked.
- The method needs the bias to be the same in both cells; here it depends on the cell, so the difference
  moves the bias to your spot instead of removing it.
- It couldn't run at prediction time anyway: Open-Meteo depth has been 0 everywhere since spring 2025.

**What does work:** calibrate against measurements at that spot. Yard measurements give the real offset or
ratio between yard and station; even a handful of storms shows whether the yard reads deeper or shallower.
Since yard data is for evaluation, fit the factor on earlier storms and score it on later ones. Use distance
only for uncertainty (question 7). Keep Open-Meteo for what it does reasonably well: weather inputs
(precipitation, temperature, rain fraction) and snow cover yes/no, but not depth and not depth differences.

Only the archive was tested, at three points. The station points share one historical-forecast cell, so there
was no difference to test there.

---

#### 9. How do we get accurate snow depth for a set point over a chosen date range, without Open-Meteo depth?

Strictly speaking, you can't get measurements at a point no one measures. What you can get is an
**estimate** at that point, built from GHCN depth, with an honest error range. The station depth is the
anchor, a simple snowpack model carries it from day to day, and the offset to your point is calibrated with
the few measurements you have there.

**The pieces**

| Piece | Past dates | Future dates |
|---|---|---|
| Depth (anchor) | Station `SNWD` (Forecast Office, airport-filled) | — (no reading yet) |
| New snow → depth | Station `SNOW` × 0.91 (fit by `kf_params.py`) | Correction model `pred_mm` (snowfall) × the same factor |
| Temperature (melt, settling) | Station `TMAX` / `TMIN` | Open-Meteo temperature (fine to use; only its depth is unusable) |
| Local offset | Yard measurements | Same offset |
| Independent test | CoCoRaHS AK-AB-52 | — |

The correction model predicts station snowfall, so past and future dates go through the same conversion:
snowfall × the fitted snowfall-to-depth factor. Swapping station snowfall for the model's snowfall at step 5
changes the input, not the filter.

**How the estimate is built**

1. **Snowpack model (the filter's prediction step).** The state is depth at your point. Day to day:
   depth today = depth yesterday + new snow − settling − melt. Settling: fresh snow compacts quickly then
   more slowly; a simple version removes a fitted fraction of the pack each day (~6 mm/day on cold days as a
   starting value). Melt follows a degree-day rule: when temperature is above 0 °C, melt = fitted factor ×
   degrees above zero (~4 mm per °C of TMAX as a starting value). Both can be fitted on the training winters
   with GHCN alone, because the Forecast Office has depth, snowfall and temperature every day since 2000.
2. **Station depth as the measurement (the update step).** Each day the filter compares its prediction with
   station depth and moves partway toward it. Measurement noise R = inch-rounding floor (~±13 mm) + a
   distance-based representativeness term. Process noise Q = how wrong the snowpack model tends to be from
   one day to the next (drift, timing, a missed melt day).
3. **A local offset from your measurements.** Your point can sit consistently deeper or shallower because of
   shade, drifting or elevation. Estimate it as yard − station (or yard ÷ station), fitted on earlier storms and
   scored on later ones. With very few measurements, treat the offset as uncertain and add its error to R.
4. **Past vs future dates.** For past dates, run the **Rauch-Tung-Striebel (RTS) smoother** on top of the
   filter: the filter only uses readings up to each day, the smoother also uses later days, so 5 January
   benefits from the readings on 6 and 7 January. For future dates there's no station reading, so only the
   prediction step runs; the error range widens each day until a new reading pulls it back in. That widening
   range is the honest answer to "how deep will it be on Thursday?".

**How accurate it can get**

The rounding floor is ~±13 mm. Going from station to a point 2.7 km away, using Forecast Office depth directly
at CoCoRaHS gave an average error of 53 mm (26–100 mm by winter). That's the baseline any calibration must beat.
A realistic target is roughly 3–6 cm on typical days, with a range around it and larger errors around big melt
or drift events. That's precise enough for a shovelling decision at the 5 cm threshold, as long as the range is
shown rather than a single number.

**Check it before trusting it at a yard:** run the whole method on CoCoRaHS as if it were your point, using
only Forecast Office and airport data as input and keeping CoCoRaHS readings out of everything except the
score. If filter + offset beats the 53 mm baseline per winter, the method carries over. Then apply it to the
yard and score it with yard measurements.

**Build order**

1. Fit settling and melt on the Forecast Office's training winters, predicting depth from its own snowfall and
   temperature (`kf_params.py`).
2. Run the filter with Forecast Office depth as the measurement (`kalman_daily.py`); Q and R come from
   `kf_params.py`.
3. Run it at CoCoRaHS and compare with the 53 mm baseline.
4. Add the yard offset and the RTS smoother for past date ranges.
5. For future dates, swap station snowfall for the correction model's snowfall predictions
   (`data/processed/predictions/correction_gbm.csv`, `pred_mm`).

Steps 1–3 need only GHCN data we already have. Open-Meteo comes in only at step 5, and only through the
correction model (weather inputs), never its depth.

---

### The modeling table

#### 10. Why is the target daily snowfall and not depth change?

Because the shovel question is about new snow on a cleared surface, and that's what snowfall measures.
(The target was daily depth change for a while; it was switched back on 2026-12-03.)

"Depth" means two different things in this project:

| Quantity | What it is | Who needs it |
|---|---|---|
| Total pack depth | All snow on undisturbed ground, settling over the winter | Kalman state, "how deep is it out there" |
| New snow since last cleared | What lands on a surface that started at 0 | The shovel decision |

A snow board is cleared after each reading, so station snowfall is in effect a small shoveled driveway.
Depth change is something else: today's pack − yesterday's pack, i.e. new snow **minus the old pack settling
underneath**. A cleared driveway has no old pack, so depth gain understates what you'd shovel.

The data shows the gap. In the usable train winters, 268 days had station snowfall but only 132 showed a depth
rise. The other 136 were mostly light snow (median 8 mm, 86% ≤ 25 mm) that inch rounding and settling hid.
Every depth-rise day was a snow day.

The switch also helps elsewhere:

- **Cleaner label, more examples.** Snowfall is measured on its own each day; the classifier gets 268
  positive train days instead of 132.
- **No double counting in the filter.** Depth gain on a snow day is already net of settling. A filter that
  adds the model's gain and then subtracts settling would subtract it twice. With snowfall, the filter applies
  the 0.91 snowfall-to-depth factor and settling once.
- **The target is never negative,** so it matches the model's never-negative prediction.

What it costs: the model no longer learns the snow-to-depth conversion. The filter's factor does that
(fitted in `kf_params.py`), and it can be made temperature-dependent later using the ratio data in question 4.

Shoveling or piling doesn't affect the target: stations measure on undisturbed ground (0 depth rises without
snowfall in the usable train days). Yard spot checks need an undisturbed spot for the same reason.

---

#### 11. Why split by whole winters instead of random days?

Snow days aren't independent. A storm spans several days, and today's depth depends on yesterday's. With a
random split, one day of a storm could land in training and the next in test, and the model would be graded
on a storm it had already seen, so the test score would look better than real performance.

Whole winters keep every storm in one set:

| Split | Winters | Rows | Usable | Events | Snow days | Total snowfall |
|---|---|---|---|---|---|---|
| `train` | 2016–2021 | 1,459 | 1,367 | 117 | 283 | 1,155 cm |
| `val` | 2022–2023 | 487 | 487 | 42 | 118 | 607 cm |
| `test` | 2024–2025 | 486 | 486 | 32 | 72 | 349 cm |
| `other` | current winter | — | — | — | — | — |

Train fits the model, val chooses settings, and test is the final check. Winters also differ a lot
(2023 had 336 cm of snowfall, 2024 had 157 cm), so a split by winter tests whether the model holds up in a
winter type it hasn't seen.

---

#### 12. What is an "event", and why score per event?

An event is a run of consecutive days with station snowfall, where up to one dry day inside keeps it going
(`MAX_GAP_DAYS = 1`; snow, dry, snow = one storm). `build_features.py` numbers them in `event_id`.

People shovel per storm, not per day. A model can split a storm's snow across the wrong days and still get
the storm total right, and the total is what matters for the 5 cm alert. So `evaluate.py` reports both:

- **daily MAE**: error of each day's snowfall, on event days
- **event MAE**: error of each event's total snowfall
- **5 cm alert**: per event, did the actual total reach 50 mm, and did the prediction say so (POD, FAR)
- **dry days**: days outside every event (station saw no snow), where any predicted snow is an error;
  `dry_false_days` counts days predicted ≥ 1 cm

An event is scored only if every day in it is usable.

---

#### 13. Why was `snwd_start_mm` (station depth) removed from the features?

It was there while the target was depth change: how much new snow shows up as depth depends on the pack it
lands on. With a snowfall target that reason is gone. Snow falling from the sky doesn't depend on how much
is already on the ground.

Keeping it would also have cost something. At prediction time there's no station reading, so the feature
would have to come from the Kalman filter's estimate. The model would train on measured depth but predict
from an estimated one, and errors in the filter would feed back into the snowfall prediction. Without it,
every feature comes from Open-Meteo and behaves the same in training and at prediction time.

---

#### 14. Why are Open-Meteo's first and last day dropped?

Each Open-Meteo daily file starts and ends wherever the hourly data does, which is often partway through a
local day (e.g. 2016-12-30 in the historical forecast). Daily sums over a partial day are too low, so
`build_features.py` drops the first and last day of each Open-Meteo file (`om.iloc[1:-1]`).

---

### The models

#### 15. What are the baselines, and why do they matter?

A baseline is the simplest prediction a real model has to beat. If it doesn't, the extra complexity isn't
worth it.

| Baseline | Prediction | Test daily / event MAE (mm) | Test dry false days |
|---|---|---|---|
| `zero` | no snowfall, every day | 44.2 / 109.2 | 0 |
| `om_raw` | Open-Meteo snowfall taken as station snowfall | 27.5 / 58.5 | 20 |
| `om_scaled` | k × Open-Meteo snowfall, k = 1.108 fit on train | 26.2 / 54.7 | 25 |

`om_scaled` is the bar. k = 1.108 means Open-Meteo under-counts station snowfall by about 10%. Scaling helps
a little, but it can't fix *which days* get snow (Open-Meteo shows snowfall on 18–22% of days with none), and
it scales those false alarms up too: 25 dry test days predicted ≥ 1 cm. That's the reason the correction
model has a separate "does it snow?" part.

---

#### 16. Why does the correction model have two parts?

Most days have no snow (about 80% of usable train days), and the days that do have widely varying amounts.
One regressor trained on all days would be pulled toward zero and under-predict real storms. Splitting the
question fixes that:

1. **Classifier:** does it snow today? → `p_snow`
2. **Regressor:** how much, trained on snow days only → `amount_mm`

Prediction `pred_mm = p_snow × amount_mm` is the expected snowfall. Each part can also be checked separately,
e.g. the classifier against Open-Meteo's false alarms.

Two families are compared: `simple` (logistic regression + ridge regression) and `gbm`
(HistGradientBoosting). Settings are picked on val by daily MAE + event MAE.

| Model | Val daily / event MAE | Test daily / event MAE | Test POD / FAR | Test dry false days |
|---|---|---|---|---|
| `om_raw` | 27.5 / 66.6 | 27.5 / 58.5 | 0.83 / 0.17 | 20 |
| `simple` | 26.4 / 58.9 | 23.9 / 52.6 | 0.92 / 0.15 | 8 |
| **`gbm`** | **25.6 / 55.6** | **22.6 / 45.6** | 0.92 / 0.08 | 11 |

`gbm` is chosen on val and carried forward. On test it cuts error vs `om_raw` by about 18% daily and 22% per
event, and both models roughly halve the dry days with false snow. Alert differences are one event (12 test
events reach 5 cm), so don't read much into POD/FAR.

---

#### 17. Why is the train score so much better than the test score?

`gbm` reaches a daily MAE of 2.8 mm on train but 22.6 mm on test (POD 1.00 on train). Three reasons:

- **The model has seen the train days.** Any flexible model fits some of the noise in its training data,
  and `gbm` with 200 rounds at learning rate 0.2 largely memorizes them. That's why settings are chosen on
  val, not train.
- **Settings were chosen on val,** so val is slightly optimistic too. Test is the only score from days that
  influenced nothing, which is why it's the one to report.
- **Winters differ.** Test has fewer events (32, against 117 in train) and fewer snow days (72 vs 283), so
  a few large misses move its average a lot.

---

### Data handling

#### 18. What does "hour-ending" mean, and why do hourly timestamps step back one hour?

Airport and Open-Meteo hourly values are labelled with the hour they **end**: the 03:00 row holds what
happened from 02:00 to 03:00. Grouping by calendar day without adjusting would put the hour ending at local
midnight (23:00–24:00) into the next day. `merge_daily.py` steps every hourly timestamp back one hour before
grouping, so each hour counts toward the day it happened in. All days are **Anchorage local** days, because
that's how the station records are dated.

---

#### 19. What is update mode, and why are the data CSVs committed to git?

A full fetch from 2000 takes a long time (a full archive download is about 2–3 minutes per area, and GHCNh
is downloaded year by year). And one run with `--start-year 2026` once overwrote 26 years of history.
`ingest_update.py` fixes both: with a saved file, a run fetches only from (last date − 30 days) and merges.
Saved rows are never dropped, and `--full` is the only way to replace a file.

The raw and processed CSVs are committed so teammates can skip the fetch entirely. Every file stays under
GitHub's 100 MB limit (the largest are ~24 MB). Private areas are the exception: `config/locations_private.json`
is ignored, and the data files of private areas need their own ignore patterns.

---

#### 20. Why is the airport's hourly snow depth cleaned, if the model uses daily depth?

GHCNh hourly depth has whole bad periods: 13–37% of the daily depth in 2000–02, ~65% in early 2010, ~1.5× in
winter 2011–12. `hourly_clean_depth.py` flags readings (`early`, `impossible`, `spike`, `off_daily`,
`bad_month`) instead of deleting them; from 2013 on, 99.8% are kept and end-of-day depth matches the daily
record within 6.7 mm on average.

Nothing downstream reads the hourly depth (`ap_snwd_*`) yet. It's kept for possible later use: an hourly
Kalman filter, storm timing, or checking that depth rose during the hours flagged as snowing.

---

#### 21. Why does Open-Meteo show freezing rain zero times?

The models behind Open-Meteo never produced freezing-rain weather codes (56, 57, 66, 67) at any of our
points: 0 hours in every pull. The airport recorded 175 such hours. So the freezing-precipitation flag can
only come from GHCNh airport observations (`ap_freezing_hours`), which means it exists for past days but not
for forecasts.

---

### Reading the results

#### 22. Why is every model's bias so negative on event days?

On test, `gbm` shows −11.6 mm daily bias on event days, and `om_raw` −19.2 mm. Over **all** usable test days
it's only −1.2 and −1.8 mm (`all_bias_mm`).

Event days are chosen *because* the station saw snow. That picks out days where snowfall came out higher than
the inputs suggested, and an expected-value prediction (`p_snow × amount`) is always low on that subset. It
works the other way on dry days, where any predicted snow is too high. Neither subset alone shows the real
under-count; `all_bias_mm` does. The remaining all-day bias, about 1–2 mm/day, is the actual under-count.

---

### The big picture

#### 23. How do the correction model and the Kalman filter fit together?

They answer two different questions in sequence. The correction model answers "how much snow will fall at the
station each day?" The Kalman filter turns that into "how deep is the snow on the ground?" and keeps the
answer anchored to real measurements.

#### 24. Why did the model miss the 19 Nov 2026 snow?

The station measured 94 mm of snow; Open-Meteo had 72 mm; the correction model predicted 0. Open-Meteo's max
temperature that day was +3.9 °C, and in the training winters (mostly −5 to −8 °C on average) days that
warm almost always brought rain, so the model learned "warm → no snow". This winter is about 4 °C warmer so
far, and near 0 °C daily temperature can't tell snow from rain. The usual fix is humidity-aware
temperature (dew point or wet-bulb), which Open-Meteo already provides (`dew_point_2m`) but the features
don't use yet. On cold storms the model does well (15 Nov: 112 vs 140 mm, with Open-Meteo at 32).


**1. Snowfall-correction model (`correction_model.py`)**

Open-Meteo weather is the only input that exists for future days and for any coordinate, but its own snowfall
is a poor predictor:

- it shows snow on 18–22% of days with none,
- it under-counts station snowfall by about 10% (k = 1.108 on the train winters),
- it converts water to snow at a fixed 7:1 ratio, while Anchorage is closer to 13:1 (question 4).

The correction model learns from the Forecast Office's snow-board records to turn Open-Meteo's weather
(precipitation, rain, frozen water, temperature, snow hours and its own snowfall, for the day and its
neighbours) into **expected station snowfall**: `pred_mm = p_snow × amount_mm`, the chance of snow times the
amount if it snows (question 16).

**2. Kalman filter on snow depth (`kf_params.py`, `kalman_daily.py`)**

The filter's state is depth on undisturbed ground, with an error range. Each day it runs two steps:

- **Prediction:** depth = yesterday's depth + snowfall × the snowfall-to-depth factor (0.91) − settling − melt.
  Past days use station snowfall; future days use the correction model's snowfall.
- **Update:** when a station depth reading exists, the estimate moves partway toward it. How far depends on
  how much the filter trusts the reading (R: inch rounding plus distance to the point) compared with its own
  prediction (Q).

The output is depth with an error range. For forecast days there's no reading, so the range widens each day
until a new reading comes in (question 9).

**Why split it this way**

| Question | Quantity | Comes from | Used for |
|---|---|---|---|
| How much will I shovel? | New snow on a cleared surface | Correction model (snowfall) | Shovel advisory, 5 cm alert |
| How deep is it out there? | Total pack depth | Kalman filter (depth) | Yard depth, road hazard |

Each model handles one job. The correction model fixes the weather input; the filter handles the physics of
the snowpack (compaction, settling, melt) and corrects itself against station depth. Keeping them apart also
avoids double-counting settling (question 10), and every model input comes from Open-Meteo, so it behaves the
same in training and at prediction time (question 13).

---

## Part B — Glossary

| Term | Meaning | Where in the project |
|---|---|---|
| **`ap_*`** | Columns from the airport's hourly observations, rolled up to days | `daily_stations.csv` |
| **Archive (`om_arch`)** | Open-Meteo Historical Weather API: reanalysis-based hourly weather for past dates | `ingest_om_archive.py`, `daily_om_archive_<area>.csv` |
| **Area** | A named coordinate Open-Meteo is fetched for (station point, campus, yard) | `config/*.json`, `--area`, `--areas` |
| **Baseline** | The simplest prediction a model must beat | `baselines.py` |
| **Bias** | Average signed error (prediction − actual); positive = predicts too much | `evaluate.py` (`*_bias_mm`) |
| **`cc_*`** | CoCoRaHS AK-AB-52 columns; held out, never features | `daily_stations.csv`, `features.csv` |
| **CoCoRaHS** | Volunteer observer network; station AK-AB-52 (US1AKAB0052, Anchorage 4.7 SSW) is our independent test site | Module 1 |
| **Correction model** | Model turning Open-Meteo inputs into expected daily station snowfall | `correction_model.py` |
| **Degree-day melt** | Melt = factor × degrees above 0 °C | planned Kalman prediction step |
| **Delta (anomaly) method** | Calibrating a point by adding a model's difference between two places to a station value | FAQ 8 (rejected) |
| **Depth gain (`y_gain_mm`)** | Former target (until 2026-12-03): today's station depth − yesterday's | FAQ 10 |
| **Dry day** | Usable day outside every event; the station saw no snow | `evaluate.py` (`dry_*`) |
| **`dry_false_days`** | Dry days with a prediction ≥ 1 cm (`DRY_SNOW_MM`) | `evaluate.py` |
| **ERA5-Land** | The reanalysis snow model behind Open-Meteo's archive depth | FAQ 5 |
| **Event (`event_id`)** | Run of station snowfall days, up to 1 dry day inside | `build_features.py`, `evaluate.py` |
| **Event MAE** | Average error of each event's total snowfall | `evaluate.py` |
| **FAR (false alarm ratio)** | Share of 5 cm alerts that were wrong: false ÷ (hits + false) | `evaluate.py` (`alert_far`) |
| **Feature** | A model input; listed in `FEATURES` | `build_features.py` |
| **Forecast Office** | NWS Anchorage Forecast Office, USC00500275; primary ground truth | Module 1 |
| **GHCN-Daily (GHCNd)** | NOAA daily station summaries (SNWD, SNOW, PRCP, …) | `ingest_ghcnd.py` |
| **GHCNh** | NOAA GHCN-Hourly; airport hourly observations (successor to ISD) | `ingest_ghcnh.py` |
| **Gradient boosting (`gbm`)** | Many small decision trees added one after another, each fixing the last one's errors | `correction_model.py` |
| **Grid cell** | The ~10 km square a weather model gives one value for; the three station points share one | FAQ 7 |
| **Ground truth** | Measured station records: snowfall (`obs_snow_mm`, the model target) and depth (`obs_snwd_mm`, the filter's measurement) | FAQ 1 |
| **Historical forecast (`om_fc`)** | Open-Meteo Historical Forecast API: stitched first hours of past model runs; current model input | `ingest_om_hist_forecast.py` |
| **Hour-ending** | An hourly value labelled with the hour it ends | FAQ 18 |
| **Kalman filter** | Combines a model's prediction with a noisy measurement each step, weighted by Q and R | `kalman_daily.py` |
| **Leakage** | Information in training that won't exist at prediction time, making scores look too good | FAQ 5, 11 |
| **Live forecast** | Open-Meteo Forecast API, 7 days ahead; read at prediction time | `ingest_om_forecast.py` |
| **Logistic regression** | Linear model giving a probability (here P(it snows), `p_snow`) | `correction_model.py` (`simple`) |
| **MAE (mean absolute error)** | Average size of the error, ignoring sign | `evaluate.py` |
| **Measurement noise (R)** | How much the filter distrusts the station reading (rounding + representativeness) | FAQ 9 |
| **`obs_*`** | Ground-truth columns: Forecast Office, airport-filled | `daily_stations.csv` |
| **`obs_filled`** | True on days depth came from the airport | `daily_stations.csv` |
| **`om_*`** | Open-Meteo feature columns after renaming `om_fc_*` in the modeling table | `features.csv` |
| **`om_swe_mm`** | Open-Meteo frozen water: precipitation − rain | `build_features.py` |
| **Lead day** | How many days ahead a forecast is (1 = tomorrow from today's run) | `forecast.py --run-date` |
| **Run date** | The morning a replayed forecast is shown as of; only forecasts and station data from before it are used | `forecast.py --run-date` |
| **POD (probability of detection)** | Share of real 5 cm events the alert caught: hits ÷ (hits + misses) | `evaluate.py` (`alert_pod`) |
| **Private area** | Area stored in the gitignored `locations_private.json`; fetched only with `--private` | `manual_location_input.py` |
| **Process noise (Q)** | How wrong the filter's snowpack model tends to be from day to day | FAQ 9 |
| **QC flag** | NOAA quality code; failed values are set to NaN at ingest | Modules 1, 1b |
| **Representativeness error** | Difference between a station reading and the true depth at another spot; grows with distance | FAQ 7 |
| **Ridge regression** | Linear regression with a penalty that keeps coefficients small | `correction_model.py` (`simple`) |
| **RTS smoother** | Rauch-Tung-Striebel: reruns the filter backwards so past estimates also use later readings | FAQ 9 |
| **Selection effect** | Scoring only days picked by the outcome (e.g. snow days) biases the error on that subset | FAQ 22 |
| **Settling** | Snowpack compacting over time without melt | planned Kalman prediction step |
| **Snow-to-liquid ratio** | mm of snow per mm of water; ~13:1 at CoCoRaHS, fixed 7:1 in Open-Meteo | FAQ 4 |
| **Snow board** | Board that snowfall is measured on and cleared after each reading; like a shoveled surface | FAQ 10 |
| **Snowfall-to-depth factor** | How much depth one mm of new snowfall adds (0.91, fit in `kf_params.py`; 0.84 from raw data) | FAQ 9, 23 |
| **`snwd_start_mm`** | Former feature (removed 2026-12-03): yesterday's station depth | FAQ 13 |
| **SNWD / SNOW / PRCP** | GHCN elements: snow depth / new snowfall / liquid-equivalent precipitation (mm) | `data/raw/ghcnd/` |
| **Split** | `train` / `val` / `test` / `other`, by whole winters | `build_features.py` (`SPLITS`) |
| **Test set** | Winters 2024–2025; scored once to report final performance | FAQ 11 |
| **UKF** | Unscented Kalman filter; handles nonlinear models (planned: depth + settling rate) | roadmap |
| **Update mode** | Ingest default: fetch from last date − 30 days and merge; `--full` replaces | `ingest_update.py` |
| **`usable`** | True when the target and every feature are present; only usable rows are scored | `features.csv` |
| **Validation set (val)** | Winters 2022–2023; used to choose model settings | FAQ 11 |
| **WESF / WESD** | Water equivalent of new snowfall / of snow on the ground (mm) | `ingest_ghcnd.py` |
| **`winter`** | Year the winter started (Jan 2025 → 2024) | `daily_stations.csv` |
| **`y_snow_mm`** | Target: station snowfall that day (copy of `obs_snow_mm`) | `build_features.py` |