import React from 'react';
import { render } from '@testing-library/react-native';
import { GateAuditPanel } from '@/components/audit/GateAuditPanel';
import { GateCheckResult } from '@/types/api';

const audit: Record<string, GateCheckResult> = {
  credibility: { gate: 'credibility', label: 'Source Credibility', passed: true, score: 0.94, weight: 0.18, detail: 'Verified Reuters' },
  novelty: { gate: 'novelty', label: 'News Novelty', passed: true, score: 0.92, weight: 0.17, detail: 'Fresh breaking item' },
  reaction: { gate: 'reaction', label: 'Market Reaction', passed: true, score: 0.88, weight: 0.2, detail: 'Early move +3.2%' },
  volume: { gate: 'volume', label: 'Volume Confirmation', passed: false, score: 0.4, weight: 0.15, detail: 'RVOL 0.85x below 1.50x' },
  liquidity: { gate: 'liquidity', label: 'Liquidity & Spread', passed: true, score: 0.95, weight: 0.15, detail: 'Tight spread 0.02%' },
  risk_safety: { gate: 'risk_safety', label: 'Risk & Dilution Guard', passed: true, score: 0.95, weight: 0.15, detail: 'No dilution detected' },
};

describe('GateAuditPanel', () => {
  it('renders all 6 verification gates with PASS and BLOCKED statuses', async () => {
    const { getByText, getAllByText } = await render(<GateAuditPanel gateAudit={audit} />);
    expect(getByText('Source Credibility')).toBeTruthy();
    expect(getByText('News Novelty')).toBeTruthy();
    expect(getByText('Market Reaction')).toBeTruthy();
    expect(getByText('Volume Confirmation')).toBeTruthy();
    expect(getByText('Liquidity & Spread')).toBeTruthy();
    expect(getByText('Risk & Dilution Guard')).toBeTruthy();
    expect(getAllByText(/PASS/).length).toBe(5);
    expect(getAllByText(/BLOCKED/).length).toBe(1);
    expect(getByText('BLOCKED • 40%')).toBeTruthy();
  });
});
