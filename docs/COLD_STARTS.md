# Cold starts, and keeping the backend awake

The backend runs on a Render free instance. Render stops a free instance
after about 15 minutes without traffic, and starting it again takes
roughly 45 seconds, measured. Whoever makes the next request pays that,
so the first person to open the site after a quiet spell waits the best
part of a minute for a sign-in that normally takes under a second.

## What this repository does about it

**Nothing on the server can fix it** — the instance is stopped, so there
is no server to run the fix. Two things soften it from the client:

- `frontend/src/hooks/useBackendWake.ts` sends a health probe as soon as
  the login or register page opens, so the wake overlaps the time spent
  typing rather than landing on the submit button.
- `frontend/src/services/retry.ts` retries transient failures and allows
  90 seconds per attempt, comfortably more than a wake takes.

Together these turn a failed login into a slow one. They do not make it
fast.

## The GitHub Actions workflow that used to be here

`.github/workflows/keep-warm.yml` pinged `/health` on a `*/10` schedule,
intending 114 pings a day. It was removed because it did not work.

GitHub's scheduled workflows are best-effort and high-frequency
schedules on free repositories are heavily deprioritised. Over the
period measured, the workflow ran **about three times a day** — runs
landed at 05:50, 14:12 and 20:57 on one day, gaps of six to nine hours
against a 15-minute sleep timer. Every run succeeded; they simply were
not dispatched. A ping that arrives every eight hours keeps nothing
awake, and the file claiming a ten-minute cadence was actively
misleading about the deployment's behaviour.

## What actually works

**An external uptime monitor.** Free tiers of UptimeRobot, cron-job.org,
Better Stack and similar send a real request on a real schedule.

1. Create a free account.
2. Add an HTTP(S) monitor for
   `https://career-lens-api-21u5.onrender.com/health`.
3. Set the interval to 5 minutes (free tiers generally allow this;
   UptimeRobot's free minimum is 5 minutes, which is well inside the
   15-minute sleep window).
4. Expect HTTP 200 and the body `{"status":"ok","database":"ok"}`.

That is roughly 288 requests a day against a free instance's 750
monthly hours. Keeping it awake 24/7 would exceed the monthly
allowance, so if the allowance matters, restrict the monitor to the
hours people use the site.

**Or pay for an always-on instance.** Render's paid tiers do not sleep.
This removes the problem outright rather than working around it, and
makes both the monitor and the client-side wake probe unnecessary.

## How to tell which state you are in

```
curl -s -o /dev/null -w '%{time_total}s\n' \
  https://career-lens-api-21u5.onrender.com/health
```

Under a second means awake. Around 45 seconds means it had stopped and
that request paid the wake.
