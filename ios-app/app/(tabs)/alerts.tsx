import React, { useCallback, useEffect, useState } from 'react';
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  View,
} from 'react-native';
import * as Haptics from 'expo-haptics';
import { NotificationDelivery, SignalType } from '@/types/api';
import { useAppTheme } from '@/theme/useAppTheme';
import { useNewsEdgeStore } from '@/store/useNewsEdgeStore';
import { apiClient } from '@/services/apiClient';
import { requestNativePushPermissions } from '@/services/notifications';
import { LiquidGlassSurface } from '@/components/glass/LiquidGlassSurface';

const ALL_TYPES: SignalType[] = ['BUY', 'BEARISH', 'WATCH', 'AVOID'];
const SCORE_THRESHOLDS = [65, 75, 85];

export default function AlertsScreen() {
  const palette = useAppTheme();
  const apiBaseUrl = useNewsEdgeStore((s) => s.apiBaseUrl);
  const deviceId = useNewsEdgeStore((s) => s.deviceId);

  const [permissionStatus, setPermissionStatus] = useState<string>('Not registered');
  const [selectedTypes, setSelectedTypes] = useState<SignalType[]>(['BUY', 'BEARISH']);
  const [alertTickers, setAlertTickers] = useState<string[]>([]);
  const [tickerDraft, setTickerDraft] = useState('');
  const [minScore, setMinScore] = useState<number>(75);
  const [watchlistOnly, setWatchlistOnly] = useState(false);
  const [quietHours, setQuietHours] = useState(false);
  const [includeSynPush, setIncludeSynPush] = useState(false);
  const [history, setHistory] = useState<NotificationDelivery[]>([]);

  const loadHistory = useCallback(async () => {
    try {
      const items = await apiClient.getNotificationHistory(apiBaseUrl, deviceId);
      setHistory(items);
    } catch {
      // Backend offline
    }
  }, [apiBaseUrl, deviceId]);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  const handleEnablePush = async () => {
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium).catch(() => undefined);
    const result = await requestNativePushPermissions();
    try {
      const prefs = await apiClient.registerDevice(apiBaseUrl, {
        device_id: deviceId,
        expo_push_token: result.expoPushToken,
        ios_version: result.iosVersion,
      });
      if (prefs.alert_tickers) setAlertTickers(prefs.alert_tickers);
      setPermissionStatus(
        result.granted
          ? result.expoPushToken
            ? 'Registered with APNs/Expo Push'
            : `Permission granted (${result.reason || 'Simulator'})`
          : result.reason || 'Permission declined'
      );
    } catch {
      setPermissionStatus('Saved locally (backend unreachable)');
    }
  };

  const syncPrefs = async (next: {
    signal_types?: SignalType[];
    alert_tickers?: string[];
    min_signal_score?: number;
    watchlist_only?: boolean;
    quiet_hours_start?: number | null;
    quiet_hours_end?: number | null;
    include_synthetic?: boolean;
  }) => {
    try {
      await apiClient.updateNotificationPreferences(apiBaseUrl, {
        device_id: deviceId,
        ...next,
      });
    } catch {
      // Ignore if device not yet registered
    }
  };

  const toggleSignalType = (type: SignalType) => {
    const next = selectedTypes.includes(type)
      ? selectedTypes.filter((t) => t !== type)
      : [...selectedTypes, type];
    setSelectedTypes(next);
    syncPrefs({ signal_types: next });
  };

  const addAlertTicker = () => {
    const clean = tickerDraft.trim().toUpperCase().replace(/[^A-Z0-9.-]/g, '');
    if (!clean || alertTickers.includes(clean)) {
      setTickerDraft('');
      return;
    }
    const next = [...alertTickers, clean].sort();
    setAlertTickers(next);
    setTickerDraft('');
    syncPrefs({ alert_tickers: next });
  };

  const removeAlertTicker = (sym: string) => {
    const next = alertTickers.filter((t) => t !== sym);
    setAlertTickers(next);
    syncPrefs({ alert_tickers: next });
  };

  return (
    <ScrollView
      style={[styles.container, { backgroundColor: palette.background }]}
      contentContainerStyle={styles.content}
    >
      <LiquidGlassSurface style={styles.card}>
        <Text style={[styles.cardTitle, { color: palette.textPrimary }]}>
          Native iOS 26 Push Notifications
        </Text>
        <Text style={[styles.cardBody, { color: palette.textSecondary }]}>
          High-conviction BUY and BEARISH alerts use time-sensitive APNs interruption
          levels with a 15-minute per-ticker cooldown to prevent alert fatigue.
        </Text>
        <Pressable
          onPress={handleEnablePush}
          style={[styles.primaryBtn, { backgroundColor: palette.accent }]}
        >
          <Text style={styles.primaryBtnText}>Enable & Register Device Alerts</Text>
        </Pressable>
        <Text style={[styles.statusLine, { color: palette.textTertiary }]}>
          Status: {permissionStatus}
        </Text>
      </LiquidGlassSurface>

      <LiquidGlassSurface style={styles.card}>
        <Text style={[styles.cardTitle, { color: palette.textPrimary }]}>
          Signal Verdicts
        </Text>
        <View style={styles.chipRow}>
          {ALL_TYPES.map((type) => {
            const active = selectedTypes.includes(type);
            return (
              <Pressable
                key={type}
                onPress={() => toggleSignalType(type)}
                style={[
                  styles.chip,
                  {
                    backgroundColor: active ? palette.accent : palette.surfaceElevated,
                    borderColor: active ? palette.accent : palette.surfaceBorder,
                  },
                ]}
              >
                <Text
                  style={[
                    styles.chipText,
                    { color: active ? '#FFFFFF' : palette.textPrimary },
                  ]}
                >
                  {type}
                </Text>
              </Pressable>
            );
          })}
        </View>

        <Text style={[styles.sectionSub, { color: palette.textPrimary }]}>
          Minimum Conviction Score
        </Text>
        <View style={styles.chipRow}>
          {SCORE_THRESHOLDS.map((val) => {
            const active = minScore === val;
            return (
              <Pressable
                key={val}
                onPress={() => {
                  setMinScore(val);
                  syncPrefs({ min_signal_score: val });
                }}
                style={[
                  styles.chip,
                  {
                    backgroundColor: active ? palette.accent : palette.surfaceElevated,
                    borderColor: active ? palette.accent : palette.surfaceBorder,
                  },
                ]}
              >
                <Text
                  style={[
                    styles.chipText,
                    { color: active ? '#FFFFFF' : palette.textPrimary },
                  ]}
                >
                  {val}+
                </Text>
              </Pressable>
            );
          })}
        </View>

        <Text style={[styles.sectionSub, { color: palette.textPrimary }]}>
          Specific Alert Tickers (Optional)
        </Text>
        <View style={{ flexDirection: 'row', gap: 8, marginBottom: 10 }}>
          <TextInput
            value={tickerDraft}
            onChangeText={setTickerDraft}
            onSubmitEditing={addAlertTicker}
            placeholder="Add ticker (e.g. NVDA)"
            placeholderTextColor={palette.textTertiary}
            autoCapitalize="characters"
            style={{
              flex: 1,
              borderRadius: 10,
              borderWidth: StyleSheet.hairlineWidth,
              borderColor: palette.surfaceBorder,
              backgroundColor: palette.surfaceOpaque,
              color: palette.textPrimary,
              paddingHorizontal: 12,
              paddingVertical: 8,
              fontSize: 13,
            }}
          />
          <Pressable
            onPress={addAlertTicker}
            style={[
              styles.chip,
              {
                backgroundColor: palette.accent,
                borderColor: palette.accent,
                justifyContent: 'center',
              },
            ]}
          >
            <Text style={[styles.chipText, { color: '#FFFFFF' }]}>Add</Text>
          </Pressable>
        </View>
        {alertTickers.length > 0 ? (
          <View style={styles.chipRow}>
            {alertTickers.map((sym) => (
              <Pressable
                key={sym}
                onPress={() => removeAlertTicker(sym)}
                style={[
                  styles.chip,
                  {
                    backgroundColor: palette.surfaceElevated,
                    borderColor: palette.accent,
                  },
                ]}
              >
                <Text style={[styles.chipText, { color: palette.accent }]}>
                  ${sym} ×
                </Text>
              </Pressable>
            ))}
          </View>
        ) : (
          <Text style={[styles.cardBody, { color: palette.textTertiary }]}>
            Leave empty to receive alerts for all tickers matching your verdict and score thresholds.
          </Text>
        )}

        <ToggleRow
          label="Watchlist Tickers Only"
          value={watchlistOnly}
          onChange={(v) => {
            setWatchlistOnly(v);
            syncPrefs({ watchlist_only: v });
          }}
          textColor={palette.textPrimary}
        />
        <ToggleRow
          label="Quiet Hours (22:00–07:00 UTC)"
          value={quietHours}
          onChange={(v) => {
            setQuietHours(v);
            syncPrefs({
              quiet_hours_start: v ? 22 : null,
              quiet_hours_end: v ? 7 : null,
            });
          }}
          textColor={palette.textPrimary}
        />
        <ToggleRow
          label="Allow [SYNTHETIC TEST] Alerts"
          value={includeSynPush}
          onChange={(v) => {
            setIncludeSynPush(v);
            syncPrefs({ include_synthetic: v });
          }}
          textColor={palette.textPrimary}
        />
      </LiquidGlassSurface>

      <LiquidGlassSurface style={styles.card}>
        <Text style={[styles.cardTitle, { color: palette.textPrimary }]}>
          Recent Alert Delivery Log
        </Text>
        {history.length === 0 ? (
          <Text style={[styles.cardBody, { color: palette.textTertiary }]}>
            No notifications dispatched for this device yet.
          </Text>
        ) : (
          history.map((item) => (
            <View
              key={item.id}
              style={[styles.histRow, { borderTopColor: palette.divider }]}
            >
              <Text style={[styles.histStatus, { color: palette.textPrimary }]}>
                {item.status.toUpperCase()}
              </Text>
              <Text style={[styles.histTime, { color: palette.textTertiary }]}>
                {new Date(item.sent_at).toLocaleTimeString()}
              </Text>
            </View>
          ))
        )}
      </LiquidGlassSurface>
    </ScrollView>
  );
}

function ToggleRow({
  label,
  value,
  onChange,
  textColor,
}: {
  label: string;
  value: boolean;
  onChange: (val: boolean) => void;
  textColor: string;
}) {
  return (
    <View style={styles.toggleRow}>
      <Text style={[styles.toggleLabel, { color: textColor }]}>{label}</Text>
      <Switch value={value} onValueChange={onChange} />
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  content: { padding: 16, paddingBottom: 36 },
  card: { padding: 16, marginBottom: 14 },
  cardTitle: { fontSize: 16, fontWeight: '700', marginBottom: 6 },
  cardBody: { fontSize: 13, lineHeight: 18, marginBottom: 12 },
  primaryBtn: {
    borderRadius: 12,
    paddingVertical: 12,
    alignItems: 'center',
    marginBottom: 8,
  },
  primaryBtnText: { color: '#FFFFFF', fontSize: 14, fontWeight: '700' },
  statusLine: { fontSize: 12, fontWeight: '500' },
  chipRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginBottom: 14 },
  chip: {
    paddingHorizontal: 13,
    paddingVertical: 7,
    borderRadius: 999,
    borderWidth: StyleSheet.hairlineWidth,
  },
  chipText: { fontSize: 12, fontWeight: '700' },
  sectionSub: { fontSize: 14, fontWeight: '700', marginBottom: 8 },
  toggleRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingVertical: 8,
  },
  toggleLabel: { fontSize: 14, fontWeight: '500', flex: 1, marginRight: 12 },
  histRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    paddingVertical: 8,
    borderTopWidth: StyleSheet.hairlineWidth,
  },
  histStatus: { fontSize: 12, fontWeight: '700' },
  histTime: { fontSize: 12, fontVariant: ['tabular-nums'] },
});
