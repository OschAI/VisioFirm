# Tutorial recordings

The webm screencasts in `docs/videos/` are produced here, not edited by hand.
Re-record them when the interface changes.

```bash
# 1. A throwaway instance with one project per annotation type
python tools/tutorial/serve_demo.py /tmp/vf-demo 8950 &
python tools/tutorial/seed.py http://127.0.0.1:8950 "$API_KEY" tools/tutorial/samples

# 2. Record. One .webm per chapter; omit the names to record all of them.
node tools/tutorial/record.mjs /tmp/vf-raw tour annotate create threeD

# 3. Compress and write posters into docs/videos/
tools/tutorial/encode.sh /tmp/vf-raw docs/videos
```

`cinema.mjs` is what makes the result watchable rather than a raw capture: a
visible cursor, click ripples, a caption track, chapter cards, and the
push-in on whatever control is being used. It drives CSS on the page itself,
so everything lands in the recording and no video editor is involved.

The sample images are frames lifted from the product's own setup-card clips,
so the demo shows real scenes without shipping a separate dataset.
