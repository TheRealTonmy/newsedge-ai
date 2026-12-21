import React from 'react';
import { render } from '@testing-library/react-native';
import { SignalCard } from '@/components/cards/SignalCard';
import { TradingSignal } from '@/types/api';

const baseSignal: TradingSignal = {
  id: 'sig-1',
  article_id: 'art-1',
  catalyst_id: 'cat-1',
  market_snapshot_id: 'snap-1',
  symbol: 'NVDA',
  company_name: 'NVIDIA Corporation',
  headline: 'NVIDIA Reports Record Revenue Beat',
  source_name: 'Reuters',
  source_url: 'https://example.com/nvda',
  signal_type: 'BUY',
  composite_score: 91.2,
  confidence_tier: 'HIGH',
  catalyst_type: 'EARNINGS_BEAT_RAISE',
  catalyst_direction: 'BULLISH',
  materiality_score: 92,
  credibility_score: 0.96,
  novelty_score: 0.98,
  reaction_score: 0.92,
  volume_score: 0.88,
  liquidity_score: 0.96,
  risk_safety_score: 0.95,
  gate_passed_all: true,
  gate_audit: {
    credibility: { gate: 'credibility', label: 'Source Credibility', passed: true, score: 0.96, weight: 0.18, detail: 'ok' },
    novelty: { gate: 'novelty', label: 'News Novelty', passed: true, score: 0.98, weight: 0.17, detail: 'ok' },
    reaction: { gate: 'reaction', label: 'Market Reaction', passed: true, score: 0.92, weight: 0.2, detail: 'ok' },
    volume: { gate: 'volume', label: 'Volume Confirmation', passed: true, score: 0.88, weight: 0.15, detail: 'ok' },
    liquidity: { gate: 'liquidity', label: 'Liquidity & Spread', passed: true, score: 0.96, weight: 0.15, detail: 'ok' },
    risk_safety: { gate: 'risk_safety', label: 'Risk & Dilution Guard', passed: true, score: 0.95, weight: 0.15, detail: 'ok' },
  },
  primary_reason: 'All 6 gates passed.',
  reasoning_summary: 'Fresh beat.',
  key_facts: ['Record beat'],
  risk_factors: [],
  has_dilution_risk: false,
  has_regulatory_risk: false,
  has_going_concern_risk: false,
  last_price: 148.5,
  day_change_pct: 3.41,
  price_move_5m_pct: 2.1,
  price_move_30m_pct: 3.4,
  rvol: 2.6,
  bid_ask_spread_pct: 0.027,
  avg_daily_dollar_volume_20d: 5000000000,
  market_session: 'regular',
  advisory_only: true,
  is_synthetic: false,
  data_source_label: null,
  created_at: new Date().toISOString(),
};

describe('SignalCard', () => {
  it('renders live signal without synthetic banner and shows 6/6 gates and advisory label', async () => {
    const { getByText, queryByText } = await render(
      <SignalCard signal={baseSignal} onPress={() => undefined} />
    );
    expect(getByText('$NVDA')).toBeTruthy();
    expect(getByText('BUY')).toBeTruthy();
    expect(getByText('6/6')).toBeTruthy();
    expect(getByText('Advisory Only')).toBeTruthy();
    expect(queryByText('[SYNTHETIC TEST DATA]')).toBeNull();
  });

  it('renders unmistakable [SYNTHETIC TEST DATA] banner for synthetic fixtures', async () => {
    const synSignal: TradingSignal = {
      ...baseSignal,
      is_synthetic: true,
      data_source_label: '[SYNTHETIC TEST DATA]',
    };
    const { getByText } = await render(
      <SignalCard signal={synSignal} onPress={() => undefined} />
    );
    expect(getByText('[SYNTHETIC TEST DATA]')).toBeTruthy();
  });
});
