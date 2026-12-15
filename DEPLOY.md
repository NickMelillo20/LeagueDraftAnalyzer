# Putting it online

The site runs as **one free Render service** (the website and the engine in one container)
with its data in a **free Neon Postgres database**. You get a URL like
`https://league-draft-analyzer.onrender.com`. Riot only sees your crawl on your own
computer: the server never needs your Riot key.

Neon gives two connection strings (direct and "pooled", with `-pooler` in the host). Either works: the project switches to the direct one by itself.

Free-tier facts: Render puts the site to sleep after 15 idle minutes (the first visit then
takes about a minute to wake it), and Neon's free database holds 0.5 GB.

## One time

1. **GitHub.** On github.com create an empty repository (no README). Then, in the project folder:
   `git remote add origin https://github.com/YOU/leaguedraftanalyzer.git`
2. **Train a model** locally (double-click `update-data.cmd`) so there is a `engine/models/win_model.json` to publish.
3. **Neon.** Sign up at neon.tech, create a project, and copy its connection string (Connection details > copy).
4. **Upload your data:** double-click `deploy-data.cmd` and paste the connection string when asked.
5. **Publish the code:** double-click `publish.cmd` (sign in to GitHub if asked).
6. **Render.** Sign up at render.com with GitHub, then New > Blueprint > pick the repository.
   When it asks for `DATABASE_URL`, paste the same Neon connection string. Deploy.
7. Open the URL Render shows. Put it in the Riot product application.

## After that

Each time you have crawled more: `update-data.cmd` (recalculate), `deploy-data.cmd`
(upload data), `publish.cmd` (publish the new model). The site refreshes by itself.
