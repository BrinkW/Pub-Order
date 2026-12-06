import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, expect, it, vi } from 'vitest';
import { CrowdMeter, CrowdMeterControls, QueueEstimate } from './CrowdMeter.jsx';
import { loadCrowd, setCrowdLevel } from './crowd-api.js';
import { loadQueue } from './queue-api.js';

vi.mock('./crowd-api.js', () => ({
  CROWD_LEVELS: ['low', 'moderate', 'busy'],
  loadCrowd: vi.fn(),
  setCrowdLevel: vi.fn(),
}));
vi.mock('./queue-api.js', () => ({ loadQueue: vi.fn() }));

beforeEach(() => {
  loadCrowd.mockReset();
  setCrowdLevel.mockReset();
  loadQueue.mockReset();
  loadQueue.mockResolvedValue({ ordersInQueue: 0, estimatedWaitMinutes: 0 });
});

it('shows the number of active orders and estimated wait', async () => {
  loadQueue.mockResolvedValue({ ordersInQueue: 3, estimatedWaitMinutes: 15 });

  render(<QueueEstimate />);

  expect(await screen.findByRole('heading', { name: '3 orders in line' })).toBeInTheDocument();
  expect(screen.getByText('Estimated wait: about 15 minutes')).toBeInTheDocument();
});

it('shows no wait when the kitchen queue is empty', async () => {
  render(<QueueEstimate />);

  expect(await screen.findByRole('heading', { name: 'No orders in line' })).toBeInTheDocument();
  expect(screen.getByText('Estimated wait: no wait right now')).toBeInTheDocument();
});

it('keeps the menu usable when the queue estimate is unavailable', async () => {
  loadQueue.mockRejectedValue(new Error('Queue estimate is temporarily unavailable.'));

  render(<QueueEstimate />);

  expect(await screen.findByRole('heading', { name: 'Estimate unavailable' })).toBeInTheDocument();
  expect(screen.getByText('Check back in a moment.')).toBeInTheDocument();
});

it('shows students the latest staff-reported level', async () => {
  loadCrowd.mockResolvedValue({ level: 'moderate', updatedAt: '2026-11-11T14:00:00Z' });

  render(<CrowdMeter />);

  expect(await screen.findByRole('heading', { name: 'Moderate' })).toBeInTheDocument();
  expect(screen.getByText(/Staff update at/)).toBeInTheDocument();
});

it('lets staff choose the level that matches what they see', async () => {
  loadCrowd.mockResolvedValue({ level: 'low', updatedAt: '2026-11-11T13:00:00Z' });
  setCrowdLevel.mockResolvedValue({ crowd: { level: 'busy', updatedAt: '2026-11-11T14:00:00Z' } });
  const user = userEvent.setup();

  render(<CrowdMeterControls />);
  await user.click(await screen.findByRole('button', { name: 'Busy' }));

  expect(setCrowdLevel).toHaveBeenCalledWith('busy');
  expect(await screen.findByRole('button', { name: 'Busy' })).toHaveAttribute('aria-pressed', 'true');
});
