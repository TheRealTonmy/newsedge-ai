# NEWSEDGE AI — Expo EAS Production iOS 26.0+ Build & Submission Checklist

> **Honest Build Status:** This repository is fully configured for Expo EAS cloud builds (`ios-app/app.config.ts` and `ios-app/eas.json`, `deploymentTarget: "26.0"`, bundle ID `ai.newsedge.ios`). An actual signed `.ipa` artifact requires Apple Developer Program credentials and has **not** been compiled or signed inside this Linux container.

---

## 1. Prerequisites

1. **Apple Developer Program Membership** (active Team ID, e.g. `ABCDE12345`).
2. **Expo Account & EAS CLI (`>= 16.0.0`)**:
   ```bash
   npm install -g eas-cli
   eas login
   ```
   For CI/CD runs, generate an `EXPO_TOKEN` at `https://expo.dev/settings/access-tokens` and export `EXPO_TOKEN` in your CI secrets (never commit tokens to git).
3. **Production Backend Endpoint** (HTTPS + WSS):
   - Deploy `backend/` behind TLS (`https://api.yourdomain.com`, supporting `wss://api.yourdomain.com/ws/v1/stream`).
   - Set `ENVIRONMENT=production`, `ALLOW_SYNTHETIC_REPLAY=false`, explicit `CORS_ORIGINS`, a valid 39-character `GEMINI_API_KEY` (`AIza...`), and an optional `API_AUTH_TOKEN`.

---

## 2. Apple Developer & APNs Push Setup

1. **Register Bundle Identifier**:
   - In Apple Developer Portal → *Certificates, Identifiers & Profiles* → *Identifiers*, register App ID **`ai.newsedge.ios`**.
   - Enable the **Push Notifications** capability (matches `ios.entitlements["aps-environment"]` in `app.config.ts`).
2. **Create an APNs Key (`.p8`)**:
   - Under *Keys*, create a key with **Apple Push Notifications service (APNs)** enabled.
   - Download the `.p8` file once and note the **Key ID** and **Team ID**.
   - Upload/bind it to Expo via `eas credentials --platform ios` so Expo Push Service can deliver time-sensitive BUY/BEARISH alerts to iOS 26 devices.
3. **Create App Store Connect Record**:
   - Create an iOS app in App Store Connect using bundle ID `ai.newsedge.ios`.
   - Record the numeric **App Store Connect App ID (`ascAppId`)** and replace the placeholders in `ios-app/eas.json` under `submit.production.ios`:
     - `appleId`
     - `ascAppId`
     - `appleTeamId`

---

## 3. Configure EAS Environment Variables

Never embed backend API keys (`GEMINI_API_KEY`, `MASSIVE_API_KEY`, `FINNHUB_API_KEY`) in the iOS binary. Only pass the public backend URL:

```bash
cd ios-app
eas env:create --environment production --name EXPO_PUBLIC_API_URL --value https://api.yourdomain.com --visibility plaintext
```

(If your production backend enforces `API_AUTH_TOKEN`, users enter their Bearer token in the iOS **Settings** tab, where it is stored on-device via `expo-secure-store`.)

---

## 4. Build Profiles (`ios-app/eas.json`)

| Profile | Purpose | Command |
|---|---|---|
| `development-simulator` | Local iOS 26 Simulator dev client | `eas build --platform ios --profile development-simulator` |
| `preview` | Internal Ad Hoc device `.ipa` (Test devices via registered UDIDs) | `eas build --platform ios --profile preview` |
| `production` | Signed App Store / TestFlight `.ipa` (`autoIncrement: true`, `m-medium`) | `eas build --platform ios --profile production` |

---

## 5. Pre-Flight Local Verification (Before Running `eas build`)

```bash
cd ios-app
npm run typecheck
npm test -- --watchAll=false
npx expo config --type public > /dev/null
CI=1 npx expo export --platform ios --output-dir /tmp/newsedge-ios-export && rm -rf /tmp/newsedge-ios-export
```

---

## 6. Submit to TestFlight / App Store Connect

Once `eas build --platform ios --profile production` completes and produces a signed `.ipa`:

```bash
cd ios-app
eas submit --platform ios --profile production --latest
```

Verify in App Store Connect:
- `ITSAppUsesNonExemptEncryption: false` is set in `Info.plist`.
- App metadata clearly states **NEWSEDGE AI is advisory-only and never executes trades**.
