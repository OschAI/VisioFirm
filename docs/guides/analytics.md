# Analytics and time tracking

Every project has an **Analytics** page (`/projects/{name}/analytics`) reachable
from the project card's menu, the editor toolbar and the project settings. It
answers two questions for a chosen period: how each person works, and how the
project progresses day by day.

## Per person

| Column | What it counts |
|---|---|
| *Images* | Images the person annotated (human annotations they saved, or submitted passes of their own) in the period |
| *Objects* | Human annotations and submitted-pass objects they made |
| *Active time* | Seconds the editor reported while they worked on images (idle gaps above a minute are not counted) |
| *Per image* | Active time divided by the images they worked on |
| *Accepted predictions* | Model or agent predictions they accepted / accepted + discarded |
| *Accept rate* | Accepted over accepted + rejected predictions; blank without decisions |
| *Reviews* | Images they approved as reviewer / issues or rejections they filed |
| *Agreement* | Mean image agreement where they annotated (see [Several annotators](multiple-annotators.md)) |
| *Accuracy* | Mean agreement of their submitted passes against the other passes on the same images (box F1, keypoint OKS, OCR CER); blank until someone else submitted a pass on one |

## Per day

*Images annotated*, *objects*, *active time*, *reviewed*, *predictions
accepted* and *predictions rejected* for every day of the period. The period
is in your browser's time zone, named beside the dates: a day runs from your
midnight to the next, over clock changes too. The API, SDK, CLI and agents count
in UTC unless they name a zone (`tz`).

**Export CSV** downloads the totals, people and days as one file
(`section,name,username,day,images,objects,time_seconds,...`).

## Active time in the editor

The editor reports the active seconds of each image visit to
`annotation_time`. A visit starts when an image opens, counts while the pointer,
keyboard, wheel or a field is in use, and pauses once the page has been idle for
more than a minute. The visit is flushed when the next image opens, when you
return to the grid, and when the page is hidden or closed.

## Admin console

The **Usage** page of the admin console
([Settings](settings.md#the-admin-console)) shows the same active time and
accuracy per day (in your time zone) and per organisation, beside the people and accepted
predictions it already counted.

## Through the API, SDK, CLI and agents

```bash
VF=http://localhost:8000/api/v1
KEY=vfp_...

# Project analytics for the last 30 days, or an explicit range
curl -s "$VF/projects/Harbour/analytics?days=30" -H "Authorization: Bearer $KEY"
curl -s "$VF/projects/Harbour/analytics?from=2026-12-01&to=2026-12-16&tz=Europe/Paris" -H "Authorization: Bearer $KEY"
# CSV download
curl -s "$VF/projects/Harbour/analytics?format=csv" -H "Authorization: Bearer $KEY" -o analytics.csv
# Report active seconds on one image visit
curl -s -X POST "$VF/projects/Harbour/images/img0001.jpg/time" \
  -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" -d '{"seconds": 42.5}'
```

| Endpoint | |
|---|---|
| `GET /projects/{name}/analytics` | `from`, `to` (`YYYY-MM-DD`), `days` (default 30), `tz` (an IANA time zone such as `Europe/Paris`; UTC by default), `format=json\|csv` |
| `POST /projects/{name}/images/{filename}/time` | `{"seconds": 42.5}` → `{"image", "recorded", "total"}` |

**SDK:** `project.analytics(from_date=..., to_date=..., days=..., tz=..., format="json"|"csv")`,
`project.log_time(filename, seconds)` and `image.track_time(seconds)`.

**CLI:** `visiofirm analytics` prints the tables for the last 30 days;
`--from`/`--to`/`--days` pick the period, `--tz` the time zone of its days, `--csv` prints the CSV and `--json`
the API answer.

**MCP and the assistant:** `project_analytics` (also `tz` and `format=csv`) and
`log_time`; see [MCP and your own agents](mcp.md).
