# Canyon Check

Which way to drive up Big or Little Cottonwood, and how full the lots are likely to be.

## Put it online (about 10 minutes, free)

1. On GitHub, create a new **public** repository, for example `canyon-check`.
2. Upload everything in this folder, including the hidden `.github` folder.
   If the web uploader skips it, choose **Add file > Create new file**, name it
   `.github/workflows/collect.yml`, and paste in the contents.
3. **Settings > Actions > General > Workflow permissions**: choose **Read and write permissions**.
4. **Settings > Pages**: deploy from a branch, `main`, folder `/ (root)`.
5. **Actions** tab: open **Collect canyon data** and press **Run workflow** once.
6. Open `https://YOUR-NAME.github.io/canyon-check/` on your phone and add it to your Home Screen.

The page is public to anyone with the link. It holds nothing personal: your drive
minutes stay on your own phone.

## How it works

- **Live numbers** come straight from UDOT to your phone each time you open the page.
- **History** is saved by `collect.py`, which GitHub runs every 15 minutes or so on
  mornings and less often otherwise. UDOT keeps 48 hours of counts, so missed runs are backfilled.
- **Lot fullness** is the number of cars in the canyon divided by that lot's "full" mark. The mark
  starts as the top of UDOT's own gauge (3,700 Little, 3,000 Big). After a lot is reported
  full, it becomes the median car count at those moments.
- **Fastest way** is your minutes to the starting point plus UDOT's live drive time from there.
  Each person types their own minutes on their own phone; none are built into the page.
- **Alta's own parking status** (available, limited, full or closed) beats the estimate when Alta set it
  that day and it was checked in the last two hours.
- **Tomorrow** is the average of saved days like it (weekends and holidays, or weekdays), leaving out
  mornings when the road was closed. `collect.py` saves the prediction, stops changing it once the day
  starts, then records what happened. After 5 finished days the page shows how accurate it has been.
- **Plan a trip** works back from the time you want to be at a resort to when to leave home, for each
  approach (`planner.js`). "Leave home by" allows for a slow morning; the later time shown has no cushion.
  It starts from UDOT's empty-road time plus guessed traffic and snow delays. Saved mornings of the same kind
  replace the guess as they build up: half the weight after 3 days, and no longer labelled a guess after 8.
  Every guessed number, and where it came from, is in `START` at the top of `planner.js`.
  Within 90 minutes of setting off, UDOT's live times pull the estimate too.
- **Weather** comes from the National Weather Service: overnight snow, and snow, temperature, gusts and
  visibility in the 3 hours before you arrive. It changes the drive time but not when lots fill, because
  nobody knows yet how much earlier they fill when it snows. The log will help answer that.

## Known limits

- Drive times aren't kept by UDOT, so a collector run GitHub skips or delays is a reading lost for good.
- Closures for avalanche work or crashes can't be predicted. Your own minutes to the starting points are used
  as typed, so add a few when valley roads are snowy.
- Counts cover a whole canyon. They can't tell Alta cars from Snowbird cars.
- Reservation rules are for 2026-27 and are written into `index.html`. Update them each season, along with
  the holiday list, which is in both `index.html` (HOL) and `collect.py` (HOLIDAYS).
- Saved posts, Alta's status and camera IDs are read from web pages, so a redesign can
  break them. The Actions log says which one failed; everything else keeps working.

Try the collector on your computer with `python3 collect.py` (Python 3.9 or newer; on Windows use `python` and also run `pip install tzdata`).

Run the tests with `python3 -m unittest discover tests` and, for the page, `node --test tests/test_page.mjs tests/test_planner.mjs`. They use saved copies of real responses, so they never touch the live sites.
