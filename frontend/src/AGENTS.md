# FRONTEND MODULE

Vue 3 SPA for FateLoom / 织命录 prediction and novel simulation engine. Step-based workflow UI (Step1–Step5).

## STRUCTURE

```
src/
├── main.js            # App entry: createApp + router + i18n
├── App.vue            # Root component (just <router-view />)
├── api/               # Axios wrapper per backend blueprint
│   ├── index.js       # Shared Axios instance + interceptors
│   ├── graph.js       # /api/graph endpoints
│   ├── simulation.js  # /api/simulation endpoints
│   └── report.js      # /api/report endpoints
├── components/        # Step components
│   ├── Step1GraphBuild.vue
│   ├── Step2EnvSetup.vue
│   ├── Step3Simulation.vue
│   ├── Step4Report.vue
│   ├── Step5Interaction.vue
│   ├── GraphPanel.vue
│   ├── HistoryDatabase.vue
│   └── LanguageSwitcher.vue
├── views/             # Page-level route components
│   ├── Home.vue
│   ├── MainView.vue
│   ├── SimulationView.vue
│   ├── SimulationRunView.vue
│   ├── ReportView.vue
│   ├── InteractionView.vue
│   └── Process.vue
├── router/
│   └── index.js       # Vue Router config
├── store/
│   └── pendingUpload.js  # Reactive state for file uploads
├── i18n/
│   └── index.js       # vue-i18n setup (reads /locales/*.json)
└── assets/
    └── logo/          # Static assets
```

## WHERE TO LOOK

| Task | Location |
|------|----------|
| Add new API call | `api/index.js` (base URL) + new file in `api/` |
| Add workflow step | `components/Step*.vue` + integrate into `MainView.vue` |
| Change route | `router/index.js` |
| Add global state | `store/` (create new reactive module) |
| Change i18n key | `locales/en.json` + `locales/zh.json` (shared with backend) |
| Style changes | Inline in `.vue` files — no global CSS framework |

## CONVENTIONS

- Vue 3 Composition API (`<script setup>`) — no Options API
- No Pinia/Vuex — state is minimal reactive objects in `store/`
- i18n uses shared `locales/` JSON files (backend reads same files)
- Default locale is Chinese (`zh`), English secondary
- Axios base URL points to backend `:5003`
- No linter/formatter config — follow existing file patterns

## ANTI-PATTERNS (THIS MODULE)

- No state management library — don't add Pinia/Vuex without reason
- No CSS framework — styles are inline in Vue SFCs
- No unit tests — follow existing pattern if adding
