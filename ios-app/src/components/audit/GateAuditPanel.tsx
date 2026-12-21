import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { GateCheckResult } from '@/types/api';
import { useAppTheme } from '@/theme/useAppTheme';
import { LiquidGlassSurface } from '@/components/glass/LiquidGlassSurface';

const GATE_ORDER = [
  'credibility',
  'novelty',
  'reaction',
  'volume',
  'liquidity',
  'risk_safety',
];

interface GateAuditPanelProps {
  gateAudit: Record<string, GateCheckResult>;
}

export function GateAuditPanel({ gateAudit }: GateAuditPanelProps) {
  const palette = useAppTheme();
  const orderedGates = GATE_ORDER.map((k) => gateAudit[k]).filter(Boolean);

  return (
    <LiquidGlassSurface style={styles.container}>
      <Text style={[styles.title, { color: palette.textPrimary }]}>
        6-Gate Verification Audit
      </Text>
      {orderedGates.map((gate) => {
        const barColor = gate.passed ? palette.buy : palette.bearish;
        const pct = Math.round(Math.max(0, Math.min(1, gate.score)) * 100);
        return (
          <View key={gate.gate} style={[styles.row, { borderTopColor: palette.divider }]}>
            <View style={styles.rowHeader}>
              <Text style={[styles.gateLabel, { color: palette.textPrimary }]}>
                {gate.label}
              </Text>
              <Text style={[styles.status, { color: barColor }]}>
                {gate.passed ? 'PASS' : 'BLOCKED'} • {pct}%
              </Text>
            </View>
            <View style={[styles.track, { backgroundColor: palette.backgroundSecondary }]}>
              <View
                style={[styles.fill, { width: `${pct}%`, backgroundColor: barColor }]}
              />
            </View>
            <Text style={[styles.detail, { color: palette.textSecondary }]}>
              {gate.detail}
            </Text>
          </View>
        );
      })}
    </LiquidGlassSurface>
  );
}

const styles = StyleSheet.create({
  container: {
    padding: 16,
    marginBottom: 14,
  },
  title: {
    fontSize: 16,
    fontWeight: '700',
    marginBottom: 8,
  },
  row: {
    paddingTop: 10,
    marginTop: 10,
    borderTopWidth: StyleSheet.hairlineWidth,
  },
  rowHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    marginBottom: 6,
  },
  gateLabel: {
    fontSize: 13,
    fontWeight: '700',
  },
  status: {
    fontSize: 12,
    fontWeight: '800',
    fontVariant: ['tabular-nums'],
  },
  track: {
    height: 6,
    borderRadius: 3,
    overflow: 'hidden',
    marginBottom: 6,
  },
  fill: {
    height: 6,
    borderRadius: 3,
  },
  detail: {
    fontSize: 12,
    lineHeight: 17,
  },
});
