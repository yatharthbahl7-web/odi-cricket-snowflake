# ODI Cricket Data Engineering on Snowflake

This project turns ball-by-ball data from [Cricsheet](https://cricsheet.org/downloads/) into a Snowflake analytics model for One Day International cricket. It follows each match from the original JSON file through ingestion, cleaning, validation, and dimensional modeling. A Streamlit dashboard shows how the resulting tables can answer questions about scoring, wickets, and team performance.

## Dashboard preview

![Streamlit dashboard showing match, run, and wicket totals, player leaderboards, team wins, and yearly runs](docs/dashboard.jpg)

*Local capture of the Streamlit app using verified Snowflake query results.*

## Architecture

```mermaid
flowchart LR
    Files["Cricsheet ODI JSON"] --> Land["LAND · MY_STG"]
    Land --> Raw["RAW · MATCH_RAW_TBL"]
    Raw --> Latest["RAW · MATCH_LATEST_V"]
    Latest --> Clean["CLEAN · match, roster, official and delivery tables"]
    Clean --> Wickets["CLEAN · WICKET_EVENT_V"]
    Clean --> Quality["CLEAN · SP_DATA_QUALITY"]
    Wickets --> Quality
    Quality --> Dimensions["CONSUMPTION · six dimensions"]
    Dimensions --> Facts["CONSUMPTION · MATCH_FACT and DELIVERY_FACT"]
    Wickets --> Facts
```

## Execution order

| File | Purpose |
| --- | --- |
| `01_setup.sql` | Database, schemas, internal stage and JSON format |
| `02_raw.sql` | Raw storage and latest revision per match |
| `03_clean.sql` | Typed match, roster, official, delivery and wicket data |
| `04_data_quality.sql` | Five checks that gate dimension and fact loading |
| `05_dimensions.sql` | Persistent dimensions and key-preserving merges |
| `06_facts.sql` | Match and delivery facts |
| `07_tasks.sql` | Five-task graph on `COMPUTE_WH` |
| `08_validate.sql` | Five checks against the loaded facts |

Install Snowflake CLI and configure a named connection outside this repository. Use the role that owns the graph and has access to the pipeline objects, `USAGE` on `COMPUTE_WH` and the global `EXECUTE TASK` privilege. On an existing deployment, suspend `CRICKET_DB.RAW.TASK_LOAD_RAW` and wait for any current graph run to finish before applying SQL. Run files 01 through 07 in order. In the examples, replace `my_connection` and `pipeline_owner` with your configured connection and role.

```bash
snow sql -c my_connection --role pipeline_owner --warehouse COMPUTE_WH -f 01_setup.sql
# Repeat for files 02 through 07 in numeric order.
snow sql -c my_connection --role pipeline_owner --warehouse COMPUTE_WH -q "PUT 'file:///absolute/path/to/odi/*.json' @CRICKET_DB.LAND.MY_STG AUTO_COMPRESS=TRUE OVERWRITE=FALSE"
snow sql -c my_connection --role pipeline_owner --warehouse COMPUTE_WH -q "EXECUTE TASK CRICKET_DB.RAW.TASK_LOAD_RAW AWAIT"
snow sql -c my_connection --role pipeline_owner --warehouse COMPUTE_WH -f 08_validate.sql
```

Use the [Cricsheet ODI JSON archive](https://cricsheet.org/downloads/) and retain each match's numeric filename. For Windows, use a file URI such as `file://C:/data/odi/*.json`. For both the initial and incremental loads, stage the batch then manually execute the suspended root. Confirm all five tasks succeeded in task history and all five fact checks return zero. The root stays suspended during manual runs. Its optional 60-minute schedule activates only if an operator resumes it.

```sql
USE WAREHOUSE COMPUTE_WH;
USE DATABASE CRICKET_DB;
SELECT NAME, STATE, ERROR_MESSAGE, GRAPH_RUN_GROUP_ID
FROM TABLE(INFORMATION_SCHEMA.TASK_HISTORY(
    SCHEDULED_TIME_RANGE_START => DATEADD('hour', -2, CURRENT_TIMESTAMP()),
    RESULT_LIMIT => 100
))
WHERE DATABASE_NAME = 'CRICKET_DB' AND SCHEMA_NAME = 'RAW'
ORDER BY SCHEDULED_TIME DESC;

SHOW TASKS LIKE 'TASK_LOAD_RAW' IN SCHEMA CRICKET_DB.RAW;
```

## Loading strategy and grains

- `COPY INTO` adds new files with stage metadata and uses Snowflake load history to skip already loaded files. Publish source revisions under a new stage path with the same numeric basename. `MATCH_LATEST_V` selects the highest source revision with metadata tie-breakers, so repeat source files across paths do not multiply matches downstream.
- The clean and fact stages each refresh their existing tables in a transaction. Rebuilding from the latest raw revision handles corrections that remove deliveries. Raw ingestion is incremental and the dimension merges preserve existing IDs.
- `LATERAL FLATTEN` expands innings, overs and deliveries. `DELIVERY_FACT` uses match, innings, over and delivery position as its grain, including illegal deliveries. Wicket arrays expand separately and aggregate back to delivery grain before joining. Bowler-credited wickets exclude dismissals such as run-outs.
- `MATCH_FACT` has one row per match. Its date, venue, match-type and team lookups reuse the same dimensions as the delivery model. The dimensions are `DATE_DIM`, `TEAM_DIM`, `VENUE_DIM`, `MATCH_TYPE_DIM`, `PLAYER_DIM` and `OFFICIAL_DIM`. Dates use `YYYYMMDD` keys. Players and officials use Cricsheet registry IDs as natural keys and Type 1 name updates.
- Filter `IS_SUPER_OVER = FALSE` for regular player statistics. Delivery runs exclude innings-level penalty runs recorded outside the delivery array. Missing optional source values, such as a winner in a no-result match, can produce null dimension keys.

## Snowflake verification

Tested against the existing `CRICKET_DB` on December 7, 2026. Four Cricsheet files absent from the original stage and raw table were uploaded and processed. All five tasks succeeded on both the initial run and the replay.

| Measure | Baseline | After ingest | After replay |
| --- | ---: | ---: | ---: |
| Raw rows | 10 | 14 | 14 |
| Latest matches | 10 | 14 | 14 |
| Match fact rows | 10 | 14 | 14 |
| Delivery fact rows | 5,448 | 7,602 | 7,602 |

| Cricsheet match ID | Deliveries | Total runs | Batter runs | Extras | Dismissal events | Bowler-credited wickets |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 995463 | 500 | 429 | 403 | 26 | 14 | 14 |
| 995465 | 512 | 394 | 374 | 20 | 15 | 15 |
| 997993 | 570 | 556 | 536 | 20 | 15 | 14 |
| 997995 | 572 | 457 | 443 | 14 | 13 | 13 |
| **Total** | **2,154** | **1,836** | **1,756** | **80** | **57** | **56** |

The measures matched the source JSON for each match, and all five fact checks returned zero violations on both runs. The replay skipped all four staged files. A transaction-scoped duplicate-path check produced two raw versions and one latest match, then rolled back to 14 raw rows. All 30,156 pre-existing natural-to-surrogate key mappings were preserved. The 56 new mappings were stable on replay.

The root task was confirmed suspended after testing. These results cover the existing Snowflake deployment.

## ODI Cricket Analytics dashboard

The read-only Snowflake Streamlit app is `CRICKET_DB.CONSUMPTION.ODI_CRICKET_ANALYTICS`. It includes match, run and bowler-credited wicket KPIs, top-10 player leaderboards, team wins and yearly total runs. All delivery-based metrics exclude super overs. The dashboard counts recorded winners and includes teams with zero wins.

To deploy from the project root, upload `streamlit_app.py`, `queries.py` and `environment.yml` from the `dashboard` directory into the existing internal stage under `dashboard/odi_cricket_analytics`. Use an absolute path. The raw task's JSON filter excludes these app files.

```sql
PUT 'file:///absolute/path/dashboard/*.py' @CRICKET_DB.LAND.MY_STG/dashboard/odi_cricket_analytics AUTO_COMPRESS=FALSE OVERWRITE=TRUE;
PUT 'file:///absolute/path/dashboard/environment.yml' @CRICKET_DB.LAND.MY_STG/dashboard/odi_cricket_analytics AUTO_COMPRESS=FALSE OVERWRITE=TRUE;
```

```bash
snow sql -c my_connection --role pipeline_owner --warehouse COMPUTE_WH -f dashboard/deploy.sql
snow streamlit get-url CRICKET_DB.CONSUMPTION.ODI_CRICKET_ANALYTICS -c my_connection --role pipeline_owner
```

The initial dashboard results were 14 matches, 6,716 regular-delivery runs and 206 bowler-credited wickets. All five queries ran on `COMPUTE_WH`. Cortex Code simplified the Streamlit layout. The preview above shows those results in the Streamlit app.
