DECISIONS –

## 1. The visit
**Proposed station: S04 (Foothills Community Garden).**I Spent the hour checking the temperature sensor's radiation shield and siting, followed by the rain-gauge funnel and bucket mechanism. The temperature record differs from nearby stations during sunshine from about 14 March while nighttime readings stay aligned; the rain gauge appears blocked since 29 March and then suddenly dumps 33.4 mm within 30 minutes on 2 April. These influence two data channels and have effects on the spring summary. The next best station due to the pressure offset is S02, but that appears to be a stable and numerically correctable issue; S04's temperature discrepancy depends on sunshine conditions and cannot be reliably corrected without a reference.

**One-hour sequence:** (1) compare shield/sensor position with nearby obstructions and evaluate sun exposure; (2) assess shield's cleaness, ventilation and sensor mounting; (3) assess rain funnel for blockage and bucket movement; (4) document photos, sensor values next to a trustworthy reference, and any repair action; (5) do not retrospectively adjust S04 daytime temperatures without reference calibration.

## 2. My least certain call
The least certain decision is to reject daytime temperature at S04 station starting from 14 March. Arguments for station/sensor issue: the difference between S04 daytime readings and the readings of the neighbour stations depends on irradiance and time, while nighttime readings align. Arguments against certainty: local microclimate or changes in exposure could also lead to a difference specific to this station in daytimetime. Co-located calibrated thermometer in a correct location during sunny periods will settle this question.

## 3. Where the AI was wrong
The AI advised me to run python tools/make_report.py, assuming the report script was inside a tools folder. I checked the files in my GitHub repository and found that I had uploaded make_report.py directly in the repository root. Therefore, the suggested path did not match my actual file structure; the command needed to use the root-level path. I corrected the README command to match the uploaded file.

## 4. Next year
I would decompose ingestion, validation rules, and reporting process; introduce sensor type and station metadata-based configuration for checks; store rule versions, evidence and confidence level along with the time of execution for each rule; perform missing files, malformed lines, timezone and clock shift, duplicates and schema changes checks. I would prioritize high confidence impossibilities and obvious clock or duplicate failures first, and use network comparison as alerts instead of automatic exclusions. I would get rid of hard coded station IDs and thresholds and avoid considering anomaly score of the model as a proof. I would refuse from any automatic modification of raw observations or irreversibly adjusting values; unsure flags and consequential exclusions should stay recheckable by a person.

## 5. By hand
The longitude of S04 is 105.146°W. Earth completes rotation in 15° per hour, so solar noon is roughly 12:00 solar time, or 105.146 / 15 = 7.01 hours behind UTC; thus, 12:00 + 7.01 hours ≈ 19:01 UTC on 20 March. The equation of time changes solar noon by several minutes, so this is a rough approximation (19:00 UTC, but not an ephemeris calculation). This can help to verify whether strongest sunlight and any radiation bias happens at expected solar noon time.
