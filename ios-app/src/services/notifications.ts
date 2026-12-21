import * as Device from 'expo-device';
import * as Notifications from 'expo-notifications';
import Constants from 'expo-constants';
import { Platform } from 'react-native';

Notifications.setNotificationHandler({
  handleNotification: async () => ({
    shouldShowBanner: true,
    shouldShowList: true,
    shouldPlaySound: true,
    shouldSetBadge: true,
  }),
});

export interface PushRegistrationResult {
  granted: boolean;
  expoPushToken: string | null;
  iosVersion: string | null;
  reason?: string;
}

export async function requestNativePushPermissions(): Promise<PushRegistrationResult> {
  const iosVersion = Platform.OS === 'ios' ? String(Platform.Version) : null;

  if (!Device.isDevice) {
    const existing = await Notifications.getPermissionsAsync();
    const status =
      existing.status === 'granted'
        ? existing.status
        : (await Notifications.requestPermissionsAsync()).status;
    return {
      granted: status === 'granted',
      expoPushToken: null,
      iosVersion,
      reason: 'APNs push tokens require a physical iOS 26+ device.',
    };
  }

  const { status: existingStatus } = await Notifications.getPermissionsAsync();
  let finalStatus = existingStatus;
  if (existingStatus !== 'granted') {
    const { status } = await Notifications.requestPermissionsAsync({
      ios: {
        allowAlert: true,
        allowBadge: true,
        allowSound: true,
        allowCriticalAlerts: false,
      },
    });
    finalStatus = status;
  }

  if (finalStatus !== 'granted') {
    return {
      granted: false,
      expoPushToken: null,
      iosVersion,
      reason: 'Notification permission was declined in iOS Settings.',
    };
  }

  try {
    const projectId =
      Constants?.expoConfig?.extra?.eas?.projectId ?? Constants?.easConfig?.projectId;
    const tokenObj = await Notifications.getExpoPushTokenAsync(
      projectId ? { projectId } : undefined
    );
    return {
      granted: true,
      expoPushToken: tokenObj.data,
      iosVersion,
    };
  } catch (err) {
    return {
      granted: true,
      expoPushToken: null,
      iosVersion,
      reason: err instanceof Error ? err.message : 'Unable to obtain Expo push token.',
    };
  }
}
