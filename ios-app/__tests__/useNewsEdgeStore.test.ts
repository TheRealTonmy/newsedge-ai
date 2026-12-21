import { useNewsEdgeStore } from '@/store/useNewsEdgeStore';
import { NewsArticle, TradingSignal } from '@/types/api';

const makeSignal = (id: string, isSynthetic: boolean): TradingSignal => ({
  id,
  article_id: 'a-1',
  catalyst_id: 'c-1',
  market_snapshot_id: null,
  symbol: 'AAPL',
  company_name: 'Apple Inc.',
  headline: 'Test headline',
  source_name: 'Reuters',
  source_url: null,
  signal_type: 'WATCH',
  composite_score: 60,
  confidence_tier: 'MEDIUM',
  catalyst_type: 'OTHER',
  catalyst_direction: 'NEUTRAL',
  materiality_score: 50,
  credibility_score: 0.9,
  novelty_score: 0.9,
  reaction_score: 0.5,
  volume_score: 0.5,
  liquidity_score: 0.9,
  risk_safety_score: 0.9,
  gate_passed_all: false,
  gate_audit: {},
  primary_reason: 'Pending tape confirmation.',
  reasoning_summary: 'Summary.',
  key_facts: [],
  risk_factors: [],
  has_dilution_risk: false,
  has_regulatory_risk: false,
  has_going_concern_risk: false,
  last_price: null,
  day_change_pct: null,
  price_move_5m_pct: null,
  price_move_30m_pct: null,
  rvol: null,
  bid_ask_spread_pct: null,
  avg_daily_dollar_volume_20d: null,
  market_session: null,
  advisory_only: true,
  is_synthetic: isSynthetic,
  data_source_label: isSynthetic ? '[SYNTHETIC TEST DATA]' : null,
  created_at: new Date().toISOString(),
});

const makeArticle = (id: string, isSynthetic: boolean): NewsArticle => ({
  id,
  provider: isSynthetic ? 'synthetic_fixture' : 'benzinga',
  external_id: id,
  url: null,
  headline: 'Test wire article',
  teaser: null,
  author: null,
  source_name: 'Benzinga',
  source_credibility_tier: 2,
  source_credibility_score: 0.8,
  published_at: new Date().toISOString(),
  ingested_at: new Date().toISOString(),
  story_cluster_id: null,
  cluster_article_count: 1,
  novelty_score: 0.9,
  is_recap: false,
  is_synthetic: isSynthetic,
  data_source_label: isSynthetic ? '[SYNTHETIC TEST DATA]' : null,
  tickers: [],
});

describe('useNewsEdgeStore', () => {
  beforeEach(() => {
    useNewsEdgeStore.setState({
      includeSynthetic: false,
      signals: [],
      news: [],
    });
  });

  it('rejects synthetic items when includeSynthetic is false and deduplicates live IDs', () => {
    const store = useNewsEdgeStore.getState();
    store.upsertSignal(makeSignal('syn-1', true));
    store.upsertNews(makeArticle('syn-art-1', true));
    expect(useNewsEdgeStore.getState().signals).toHaveLength(0);
    expect(useNewsEdgeStore.getState().news).toHaveLength(0);

    store.upsertSignal(makeSignal('live-1', false));
    store.upsertSignal(makeSignal('live-1', false));
    expect(useNewsEdgeStore.getState().signals).toHaveLength(1);
  });

  it('accepts synthetic items when opted in and scrubs them immediately when disabled', () => {
    const store = useNewsEdgeStore.getState();
    store.setIncludeSynthetic(true);
    store.upsertSignal(makeSignal('live-1', false));
    store.upsertSignal(makeSignal('syn-1', true));
    store.upsertNews(makeArticle('live-art-1', false));
    store.upsertNews(makeArticle('syn-art-1', true));

    expect(useNewsEdgeStore.getState().signals).toHaveLength(2);
    expect(useNewsEdgeStore.getState().news).toHaveLength(2);

    store.setIncludeSynthetic(false);
    expect(useNewsEdgeStore.getState().signals.map((s) => s.id)).toEqual(['live-1']);
    expect(useNewsEdgeStore.getState().news.map((n) => n.id)).toEqual(['live-art-1']);
  });
});
