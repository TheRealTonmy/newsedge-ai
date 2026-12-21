import { ExpoConfig, ConfigContext } from 'expo/config';

export default ({ config }: ConfigContext): ExpoConfig => ({
  ...config,
  name: 'NEWSEDGE AI',
  slug: 'newsedge-ai',
  version: '1.0.0',
  orientation: 'portrait',
  scheme: 'newsedge',
  userInterfaceStyle: 'automatic',
  platforms: ['ios'],
  ios: {
    bundleIdentifier: 'ai.newsedge.ios',
    deploymentTarget: '26.0',
    supportsTablet: false,
    infoPlist: {
      UIBackgroundModes: ['remote-notification'],
      NSUserNotificationsUsageDescription:
        'Receive time-sensitive alerts when verified breaking financial catalysts trigger high-conviction BUY or BEARISH signals.',
      ITSAppUsesNonExemptEncryption: false,
    },
  },
  plugins: [
    'expo-router',
    [
      'expo-notifications',
      {
        color: '#0A84FF',
      },
    ],
    'expo-secure-store',
    'expo-status-bar',
  ],
  experiments: {
    typedRoutes: true,
  },
  extra: {
    advisoryOnly: true,
    minIosVersion: '26.0',
    defaultApiUrl: 'http://127.0.0.1:8000',
  },
});
