# frontend/

The browser app: plain HTML, CSS and JavaScript with no build step and no dependencies. FastAPI
serves `index.html` at `/` and this folder at `/static`.

```
frontend/
├── index.html                  the single-page app
├── phone-preview.html          dev only: the app inside an Android-sized frame (launch/android.sh)
├── css/styles.css              design tokens, light/dark themes, responsive layout
├── js/
│   ├── app.js                  UI state, API calls, push-to-talk / auto voice, audio playback, results
│   └── audio-capture-processor.js   AudioWorklet that records the student's turn (with pre-roll)
└── assets/
    ├── avatars/                patient photos by sex and age band
    └── pattern.svg             background pattern
```

The UI renders only from API data (`/api/game/*`, `/api/voice-turn`, `/api/text-turn`). Case logic
and scoring stay on the server, so the presentation can be replaced without touching them. A random
device ID in `localStorage` identifies the browser for the daily game and streak.
