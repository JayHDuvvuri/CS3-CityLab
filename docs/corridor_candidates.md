# Corridor candidates for the ACE rediscovery test

Status: M2/M4 is the working choice. It has not been confirmed by the team.

## Recommended: M2 and M4 (Manhattan, 5 Av / Madison Av)

Why:

- M2 and M4 share the 5 Av (southbound) and Madison Av (northbound)
  corridor in Midtown, so one modeled segment covers both routes.
- Long pre period. The data.ny.gov enforced-routes dataset (ki2b-sg5y)
  lists no ACE or ABLE route running along 5 Av or Madison Av between
  41 St and 72 St before 2025-05-19. Route-level and segment-level speeds
  are available from 2019 and 2023 respectively.
- About 16 months of post-fine data by December 2026 (2025-08 to
  2026-11 in the speed datasets checked on 2026-12-21).

### Dates

| field             | value      | status |
|-------------------|------------|--------|
| camera_start      | 2025-05-19 | Verified in data (see below). The press release announced 2025-04-28. |
| enforcement_start | 2025-07-18 | Verified: MTA press release, updated 2025-07-17. |

Sources (both read through the Internet Archive on 2026-12-21, since
mta.info returns 403 to scripted requests):

- https://www.mta.info/press-release/mta-announces-automated-camera-enforcement-expanding-two-manhattan-bus-routes
  (snapshot 2026-05-18, page updated 2025-03-24): "The 60-day warning period
  on the M2 and M4 bus routes in Manhattan will begin on April 28."
- https://www.mta.info/press-release/automated-camera-enforcement-fines-begin-july-18-two-manhattan-bus-routes
  (snapshot 2026-05-18, page updated 2025-07-17): "Beginning Friday, July 18
  on the M2 and M4 bus routes in Manhattan, vehicles ... will receive
  summonses".

**Why camera_start is 2025-05-19, not the announced 2025-04-28.** The data
shows the warning period started three weeks after the announced date:

- ki2b-sg5y (MTA Bus Automated Camera Enforced Routes) lists M2 and M4 with
  program ACE and implementation_date 2025-05-19.
- kh8p-hcbm (ACE violations) has no M2 or M4 records between 2025-03-31
  and 2025-05-18, then 597 records on 2025-05-19 and over 400 per day
  after. M4's first record is 2025-05-19 00:01.
- 2025-05-19 plus 60 days is 2025-07-18, the confirmed fine date;
  2025-04-28 plus 60 days would be 2025-06-27.

The effect on the method is that April 2025 counts as pre-period instead of
transition.

M2 also has 431 violation records from 2025-01-06 to 2025-03-31, all with
exempt, technical-issue, or missing-information statuses and no issued
notices. They look like camera testing and are not used.

## Alternatives for a later test

Both have short pre/post windows compared with M2/M4.

| routes        | warning start | fines start | notes |
|---------------|---------------|-------------|-------|
| B68, B60, M57 | 2025-12-08    | 2026-02-06  | Warning start matches ki2b-sg5y. Fine date not verified. |
| Q60           | 2026-03-16    | 2026-05-15  | Warning start matches ki2b-sg5y. Fine date not verified. |

## Datasets

Checked on data.ny.gov on 2026-12-21. Details in
[data_sources.md](data_sources.md).

| ID        | title                                                   | status |
|-----------|---------------------------------------------------------|--------|
| 6ksi-7cxr | (given as "MTA Bus Speeds, Beginning 2020")             | Does not exist: HTTP 404. Not used. |
| cudb-vcni | MTA Bus Speeds: Beginning 2015                          | Verified. Route level, monthly, 2019-01 to 2026-11 for M2/M4. |
| 58t6-89vi | MTA Bus Route Segment Speeds: 2023 - 2024               | Verified. |
| kufs-yh3x | MTA Bus Route Segment Speeds: Beginning 2025            | Verified. |
| kh8p-hcbm | MTA Bus Automated Camera Enforcement Violations: Beginning October 2019 | Verified. |
| ki2b-sg5y | MTA Bus Automated Camera Enforced Routes: Beginning October 2019 | Verified. |
