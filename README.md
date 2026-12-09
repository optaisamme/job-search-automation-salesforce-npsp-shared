# Job Search Automation

> **WHERE TO SEE YOUR JOB SEARCH RESULTS: open [RESULTS.md](RESULTS.md).**
> It is updated after every search (the "Run job search" button; the weekly Friday run is off for now) and lists
> the jobs that currently match, the near misses, and what was new in the last search.
> After a "Run job search" button run, the same summary appears on that run's page in the **Actions** tab.


Search for fully remote Salesforce roles that pass fixed rules (New Mexico
eligibility, salary minimums, Salesforce Cloud and certification rules), checked against
the employer's own posting, with notes on how well each job fits the experience profile.

## Project context

This is Thrive Scholars work, not a personal project. It is a project test for Thrive
Scholars' scholar coaching and, more broadly, for scholars: it evaluates whether an automated,
job search (clear rules, checked application links, and notes on fit drawn from a person's
own documented experience) can support career coaching.

1. The current search profile (`config/search_profile.toml`) and experience profile
   (`config/experience_profile.toml`) are the test case used to build and validate the tool.
2. The rules, job titles and experience profile are settings; adapting the tool for
   another scholar means replacing those files with that person's approved rules and profile.
3. The experience profile contains no contact details. Any profile used with this tool should be
   reviewed and approved by the person it describes before use.

## What it does

1. Finds postings on: company careers pages on Greenhouse, Lever, Ashby and SmartRecruiters
   (their official public data feeds), web-search leads, Tavily web search (when `TAVILY_API_KEY` is set),
   Remote OK, Himalayas, The Muse, Jobicy, We Work Remotely and Hacker News
   "Who is hiring?".
   Company careers pages added automatically (`data/boards.json`) are removed after more
   than 5 searches in a row with no job matching the job titles or skills; they are added again if a
   matching job appears later. Recruiting agencies (`sources.intermediary_boards` in
   `config/search_profile.toml`) are never added.
2. Keeps only the approved job titles (`config/search_profile.toml`), plus skills-based matches:
   jobs with other titles whose listing has every required keyword (now "Salesforce" and "NPSP") and
   at least 3 skills from `config/experience_profile.toml`. Edit them in the `[skills_matching]` section
   of `config/search_profile.toml`. These jobs are marked "(skills match)" and listed in their own table.
3. For a job found on a job site, finds the employer's own posting, using only the links the job site gives.
4. Applies the rules (`jobsearch/rules/`): salary, remote + New Mexico, named Salesforce Cloud,
   certifications. NPSP is labeled. When a posting is unclear, the job is marked Needs Verification
   instead of passed.
5. Checks the application link: where it redirects, whether the job is closed or expired, whether it
   lands on a general careers page, whether the title and employer match, and whether there is an
   apply button or form. A page that simply loads is not enough.
6. Saves everything in `data/jobs.sqlite`, removes duplicates across job sites, notices reposted
   jobs, never shows a job as new twice, and treats jobs found in the first successful search as
   already known rather than new.
7. Writes `reports/latest.md` and `reports/latest.html`. Re-checks each new matching job's link,
   then shows it as new in `RESULTS.md` once.

## Commands

```bash
python3 -m pytest -q
```

```bash
python3 -m jobsearch run --dry-run
```

```bash
python3 -m jobsearch run
```

```bash
python3 -m jobsearch outbox prepare
```

```bash
python3 -m jobsearch status
```

## Configuration

1. `config/search_profile.toml`: salary minimums, job titles, search words, employers to skip (`[employer_rules]`), how many jobs to read from each site, request speed limits.
2. `config/experience_profile.toml`: the approved experience profile (no contact details).
3. `config/discovery_queries.txt`: web-search discovery queries used by the scheduled session.
4. Optional secrets (environment variables in the cloud environment settings, never committed):
   `TAVILY_API_KEY` (also add it as a GitHub Actions secret for the "Run job search" button).

## Runtime

Weekly Claude Code cloud scheduled task (Fridays, 06:47 America/Denver), off for now. Each run starts in a
fresh container, follows `RUNBOOK.md`, and commits state back to this repository. It does not
depend on any personal computer being awake.

## Troubleshooting

1. A site shows "No: the site blocked the request" in "Where this search looked": the site, or the
   cloud environment's network policy, refused the request. For the network policy, set network
   access to Full (or allow the host) in the environment settings.
2. The web search shows "Off: no key": set the `TAVILY_API_KEY` environment variable or GitHub secret.
3. A job is stuck in Needs Verification: the report lists the unresolved fact and its evidence.

## Safety

Never applies for jobs or contacts employers. Treats all fetched content as untrusted data.
Respects robots.txt for HTML pages, rate-limits per host, retries with backoff, and never
bypasses CAPTCHAs, logins or access controls. LinkedIn, Indeed, Glassdoor, ZipRecruiter,
Built In, and sites whose terms forbid automated access (Idealist, DiversityJobs, Tech Jobs for
Good, Green Jobs Board, Remote100k, Conservation Job Board, HigherEdJobs, Handshake) are not
fetched; their URLs are kept only as unverified discovery leads. The headless browser runs
without secrets in its environment, and the GitHub workflow keeps no saved login while job
pages are opened.

## Run a search on demand from GitHub

In addition to the weekly Claude run (Fridays, off for now), a search can be started from GitHub:

1. Open this repository on github.com and click the **Actions** tab.
2. First time only: if GitHub shows **"I understand my workflows, go ahead and enable them"**, click it.
3. Click **Run job search** on the left, then **Run workflow** on the right, then the green **Run workflow** button.
4. It takes about 10 to 20 minutes. Green check = worked; red X = click it, then the red step, to read the error.
5. When it finishes, click the run: the results summary is shown on that page.
6. The same results are in **[RESULTS.md](RESULTS.md)** (updated after every run), including near misses.
   Nothing is posted in the chat.
7. The full report for the last search is in `reports/latest.md`.

Notes: a GitHub run uses the job sites, company careers pages and the Tavily web search (when the `TAVILY_API_KEY`
secret is set). Only the Friday run collects Claude's web-search leads. It installs a headless browser first (about 1 to 2
minutes) so it can read job pages that need JavaScript. A job shown as new by either run is not shown as new again.

