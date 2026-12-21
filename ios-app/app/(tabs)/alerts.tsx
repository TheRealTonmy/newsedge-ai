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
import { DiscordAlertConfig, NotificationDelivery, SignalType } from '@/types/api';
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
  const [testPushMsg, setTestPushMsg] = useState<string | null>(null);
  const [selectedTypes, setSelectedTypes] = useState<SignalType[]>(['BUY', 'BEARISH']);
  const [alertTickers, setAlertTickers] = useState<string[]>([]);
  const [tickerDraft, setTickerDraft] = useState('');
  const [minScore, setMinScore] = useState<number>(75);
  const [watchlistOnly, setWatchlistOnly] = useState(false);
  const [quietHours, setQuietHours] = useState(false);
  const [includeSynPush, setIncludeSynPush] = useState(false);
  const [history, setHistory] = useState<NotificationDelivery[]>([]);

  // Phase 2 Discord state
  const [discordCfg, setDiscordCfg] = useState<DiscordAlertConfig | null>(null);
  const [discordUrlDraft, setDiscordUrlDraft] = useState('');
  const [discordEnabled, setDiscordEnabled] = useState(true);
  const [discordTypes, setDiscordTypes] = useState<SignalType[]>(['BUY', 'BEARISH']);
  const [discordMinScore, setDiscordMinScore] = useState<number>(75);
  const [discordTickersDraft, setDiscordTickersDraft] = useState('');
  const [discordStatusMsg, setDiscordStatusMsg] = useState<string | null>(null);
  const [discordBusy, setDiscordBusy] = useState(false);

  const loadData = useCallback(async () => {
    try {
      const [items, prefsRes, discRes] = await Promise.allSettled([
        apiClient.getNotificationHistory(apiBaseUrl, deviceId),
        apiClient.getNotificationPreferences(apiBaseUrl, deviceId),
        apiClient.getDiscordConfig(apiBaseUrl),
      ]);
      if (items.status === 'fulfilled') setHistory(items.value);
      if (prefsRes.status === 'fulfilled') {
        const p = prefsRes.value;
        setSelectedTypes(p.signal_types);
        setAlertTickers(p.alert_tickers || []);
        setMinScore(p.min_signal_score);
        setWatchlistOnly(p.watchlist_only);
        setQuietHours(p.quiet_hours_start !== null && p.quiet_hours_end !== null);
        setIncludeSynPush(p.include_synthetic);
        setPermissionStatus(
          p.expo_push_token ? 'Registered with APNs/Expo Push' : 'Registered (no APNs token yet)'
        );
      }
      if (discRes.status === 'fulfilled') {
        const d = discRes.value;
        setDiscordCfg(d);
        setDiscordEnabled(d.enabled);
        setDiscordTypes(d.signal_types);
        setDiscordMinScore(d.min_signal_score);
        setDiscordTickersDraft((d.alert_tickers || []).join(', '));
      }
    } catch {
      // Backend offline
    }
  }, [apiBaseUrl, deviceId]);

  useEffect(() => {
    loadData();
  }, [loadData]);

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

  const handleTestPush = async () => {
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light).catch(() => undefined);
    setTestPushMsg('Sending test alert...');
    try {
      const res = await apiClient.sendTestPush(apiBaseUrl, deviceId);
      setTestPushMsg(res.detail ? `${res.status}: ${res.detail}` : `Test push status: ${res.status}`);
    } catch (err) {
      setTestPushMsg(err instanceof Error ? err.message : 'Test push failed.');
    }
  };

  const handleSaveDiscord = async () => {
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium).catch(() => undefined);
    setDiscordBusy(true);
    setDiscordStatusMsg(null);
    try {
      const tickers = discordTickersDraft
        .split(',')
        .map((t) => t.trim().toUpperCase())
        .filter(Boolean);
      const updated = await apiClient.updateDiscordConfig(apiBaseUrl, {
        webhook_url: discordUrlDraft.trim() || undefined,
        enabled: discordEnabled,
        signal_types: discordTypes,
        alert_tickers: tickers,
        min_signal_score: discordMinScore,
      });
      setDiscordCfg(updated);
      setDiscordUrlDraft('');
      setDiscordStatusMsg(
        updated.configured ? 'Discord alert settings saved securely.' : 'Filters saved (no webhook URL yet).'
      );
    } catch (err) {
      setDiscordStatusMsg(err instanceof Error ? err.message : 'Failed to save Discord settings.');
    } finally {
      setDiscordBusy(false);
    }
  };

  const handleTestDiscord = async () => {
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light).catch(() => undefined);
    setDiscordBusy(true);
    setDiscordStatusMsg(null);
    try {
      const res = await apiClient.sendTestDiscord(apiBaseUrl);
      setDiscordStatusMsg(
        res.detail || res.error ? `${res.status}: ${res.detail || res.error}` : `Webhook test: ${res.status}`
      );
      const refreshed = await apiClient.getDiscordConfig(apiBaseUrl);
      setDiscordCfg(refreshed);
    } catch (err) {
      setDiscordStatusMsg(err instanceof Error ? err.message : 'Discord test failed.');
    } finally {
      setDiscordBusy(false);
    }
  };

  const toggleDiscordType = (type: SignalType) => {
    setDiscordTypes((prev) =>
      prev.includes(type) ? prev.filter((t) => t !== type) : [...prev, type]
    );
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
        <Pressable
          onPress={handleTestPush}
          style={[
            styles.primaryBtn,
            {
              backgroundColor: palette.surfaceElevated,
              borderColor: palette.surfaceBorder,
              borderWidth: StyleSheet.hairlineWidth,
            },
          ]}
        >
          <Text style={[styles.primaryBtnText, { color: palette.textPrimary }]}>
            Send Test Push Alert
          </Text>
        </Pressable>
        <Text style={[styles.statusLine, { color: palette.textTertiary }]}>
          Status: {permissionStatus}
        </Text>
        {testPushMsg ? (
          <Text style={[styles.statusLine, { color: palette.textSecondary, marginTop: 4 }]}>
            {testPushMsg}
          </Text>
        ) : null}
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
          Discord Signal Alerts (Phase 2)
        </Text>
        <Text style={[styles.cardBody, { color: palette.textSecondary }]}>
          {discordCfg?.configured
            ? `Webhook active: ${discordCfg.webhook_masked} • Retry Queue: ${discordCfg.retry_queue_depth}`
            : 'Paste a Discord channel webhook URL to receive real-time advisory embeds with cooldown & 429 retry protection.'}
        </Text>
        <TextInput
          value={discordUrlDraft}
          onChangeText={setDiscordUrlDraft}
          placeholder="https://discord.com/api/webhooks/..."
          placeholderTextColor={palette.textTertiary}
          autoCapitalize="none"
          autoCorrect={false}
          secureTextEntry
          style={{
            borderRadius: 10,
            borderWidth: StyleSheet.hairlineWidth,
            borderColor: palette.surfaceBorder,
            backgroundColor: palette.surfaceOpaque,
            color: palette.textPrimary,
            paddingHorizontal: 12,
            paddingVertical: 9,
            fontSize: 13,
            marginBottom: 10,
          }}
        />
        <ToggleRow
          label="Enable Discord Signal Alerts"
          value={discordEnabled}
          onChange={setDiscordEnabled}
          textColor={palette.textPrimary}
        />
        <Text style={[styles.sectionSub, { color: palette.textPrimary, marginTop: 6 }]}>
          Discord Verdicts
        </Text>
        <View style={styles.chipRow}>
          {ALL_TYPES.map((type) => {
            const active = discordTypes.includes(type);
            return (
              <Pressable
                key={`dc-${type}`}
                onPress={() => toggleDiscordType(type)}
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
          Minimum Discord Score
        </Text>
        <View style={styles.chipRow}>
          {SCORE_THRESHOLDS.map((val) => {
            const active = discordMinScore === val;
            return (
              <Pressable
                key={`dc-score-${val}`}
                onPress={() => setDiscordMinScore(val)}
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
        <TextInput
          value={discordTickersDraft}
          onChangeText={setDiscordTickersDraft}
          placeholder="Optional tickers (comma-separated, e.g. NVDA, AAPL)"
          placeholderTextColor={palette.textTertiary}
          autoCapitalize="characters"
          style={{
            borderRadius: 10,
            borderWidth: StyleSheet.hairlineWidth,
            borderColor: palette.surfaceBorder,
            backgroundColor: palette.surfaceOpaque,
            color: palette.textPrimary,
            paddingHorizontal: 12,
            paddingVertical: 9,
            fontSize: 13,
            marginBottom: 10,
          }}
        />
        <Pressable
          onPress={handleSaveDiscord}
          disabled={discordBusy}
          style={[styles.primaryBtn, { backgroundColor: palette.accent }]}
        >
          <Text style={styles.primaryBtnText}>Save Discord Alert Settings</Text>
        </Pressable>
        <Pressable
          onPress={handleTestDiscord}
          disabled={discordBusy}
          style={[
            styles.primaryBtn,
            {
              backgroundColor: palette.surfaceElevated,
              borderColor: palette.surfaceBorder,
              borderWidth: StyleSheet.hairlineWidth,
            },
          ]}
        >
          <Text style={[styles.primaryBtnText, { color: palette.textPrimary }]}>
            Send Test Discord Webhook
          </Text>
        </Pressable>
        {discordStatusMsg ? (
          <Text style={[styles.statusLine, { color: palette.textSecondary }]}>
            {discordStatusMsg}
          </Text>
        ) : null}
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
