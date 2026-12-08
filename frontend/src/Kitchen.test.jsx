import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import Kitchen from './Kitchen.jsx';
import { loadMenu, restockItem } from './menu-api.js';
import { emailStudent, loadOrders, updateOrderStatus } from './order-api.js';

vi.mock('./CrowdMeter.jsx', () => ({ CrowdMeter: () => null, CrowdMeterControls: () => null }));
vi.mock('./order-api.js', () => ({
  loadOrders: vi.fn(),
  updateOrderStatus: vi.fn(),
  emailStudent: vi.fn(),
}));

vi.mock('./menu-api.js', () => ({
  loadMenu: vi.fn(),
  restockItem: vi.fn(),
}));

const ID = '0a1b2c3d-0000-4000-8000-000000000001';
const order = {
  id: ID, status: 'Received', swipes: 1, createdAt: '2026-10-20T16:00:00+00:00',
  studentEmail: 'student@vanderbilt.edu',
  items: [{ id: 'burger', name: 'Pub Burger', swipeType: 'Entry', quantity: 1 }],
};

const burger = { id: 'pub-burger', name: 'Pub Burger', category: 'Grill Main', swipeType: 'Entry', available: false, stockCount: 0 };

beforeEach(() => {
  loadOrders.mockReset();
  updateOrderStatus.mockReset();
  emailStudent.mockReset();
  loadMenu.mockReset();
  restockItem.mockReset();
  loadMenu.mockResolvedValue([]);
});

describe('Kitchen orders', () => {
  it('lists every order and saves a new status', async () => {
    loadOrders.mockResolvedValue({ orders: [order] });
    updateOrderStatus.mockResolvedValue({ order: { ...order, status: 'Preparing' } });
    const user = userEvent.setup();
    render(<Kitchen email="kitchen@puborder.test" onSignOut={vi.fn()} />);

    expect(await screen.findByRole('heading', { name: 'Orders' })).toBeInTheDocument();
    expect(screen.getByText('Pub Burger × 1')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Received' })).toHaveAttribute('aria-pressed', 'true');

    await user.click(screen.getByRole('button', { name: 'Preparing' }));

    expect(updateOrderStatus).toHaveBeenCalledWith(ID, 'Preparing');
    expect(await screen.findByRole('button', { name: 'Preparing' })).toHaveAttribute('aria-pressed', 'true');
  });

  it('keeps meals scheduled for later apart from open orders, soonest pickup first (US-35)', async () => {
    const inHours = (hours) => new Date(Date.now() + hours * 60 * 60 * 1000).toISOString();
    const id = (n) => `${n}a1b2c3d-0000-4000-8000-000000000001`;
    loadOrders.mockResolvedValue({ orders: [
      { ...order, id: id(2), scheduledFor: inHours(48) },
      { ...order, id: id(3), scheduledFor: inHours(3) },
      { ...order, id: id(4), scheduledFor: inHours(0.25) },
      order,
    ] });
    render(<Kitchen email="kitchen@puborder.test" onSignOut={vi.fn()} />);

    const later = await screen.findByRole('region', { name: 'Scheduled for later' });
    const open = screen.getByRole('region', { name: 'Open' });
    expect([...later.querySelectorAll('strong')].map((node) => node.textContent))
      .toEqual(['Order #3A1B2C3D', 'Order #2A1B2C3D']);
    expect([...open.querySelectorAll('strong')].map((node) => node.textContent))
      .toEqual(['Order #4A1B2C3D', 'Order #0A1B2C3D']);
  });

  it('moves a cancelled order out of the open queue with no status buttons (US23)', async () => {
    loadOrders.mockResolvedValue({ orders: [{ ...order, status: 'Cancelled' }] });
    render(<Kitchen email="kitchen@puborder.test" onSignOut={vi.fn()} />);

    expect(await screen.findByRole('heading', { name: 'Closed' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Open' })).not.toBeInTheDocument();
    expect(screen.getByText('Cancelled')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Preparing' })).not.toBeInTheDocument();
  });

  it('tells a student account it cannot change status', async () => {
    loadOrders.mockResolvedValue({ orders: [order] });
    updateOrderStatus.mockResolvedValue({ forbidden: true });
    const user = userEvent.setup();
    render(<Kitchen email="student@vanderbilt.edu" onSignOut={vi.fn()} />);

    await screen.findByText('Pub Burger × 1');
    await user.click(screen.getByRole('button', { name: 'Ready for pickup' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('This account cannot change order status.');
  });

  it('restocks a menu item to the default amount', async () => {
    loadOrders.mockResolvedValue({ orders: [] });
    loadMenu.mockResolvedValue([burger]);
    restockItem.mockResolvedValue({ item: { id: 'pub-burger', available: true, stockCount: 10 } });
    const user = userEvent.setup();
    render(<Kitchen email="kitchen@puborder.test" onSignOut={vi.fn()} />);

    await user.click(await screen.findByRole('button', { name: 'Restock to 10' }));

    expect(restockItem).toHaveBeenCalledWith('pub-burger');
    expect(await screen.findByText(/Stock: 10/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Restock to 10' })).toBeEnabled();
  });

  it('refreshes stock while the page is open, so an item that sells out can be restocked', async () => {
    loadOrders.mockResolvedValue({ orders: [] });
    loadMenu.mockResolvedValueOnce([{ ...burger, stockCount: 10 }])
      .mockResolvedValueOnce([{ ...burger, available: false, stockCount: 0 }]);
    render(<Kitchen email="kitchen@puborder.test" onSignOut={vi.fn()} />);
    expect(await screen.findByText(/Stock: 10/)).toBeInTheDocument();

    act(() => { document.dispatchEvent(new Event('visibilitychange')); });

    expect(await screen.findByText(/Stock: 0/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Restock to 10' })).toBeEnabled();
  });

  it('emails the current status to the student on the order', async () => {
    loadOrders.mockResolvedValue({ orders: [order] });
    emailStudent.mockResolvedValue({ delivered: true });
    const user = userEvent.setup();
    render(<Kitchen email="kitchen@puborder.test" onSignOut={vi.fn()} />);

    await user.click(await screen.findByRole('button', { name: 'Email student' }));

    expect(emailStudent).toHaveBeenCalledWith(ID);
    expect(await screen.findByRole('button', { name: 'Email sent' })).toBeInTheDocument();
  });

  it('offers a new email after the order moves to another status', async () => {
    loadOrders.mockResolvedValue({ orders: [order] });
    emailStudent.mockResolvedValue({ delivered: true });
    updateOrderStatus.mockResolvedValue({ order: { ...order, status: 'Preparing' } });
    const user = userEvent.setup();
    render(<Kitchen email="kitchen@puborder.test" onSignOut={vi.fn()} />);

    await user.click(await screen.findByRole('button', { name: 'Email student' }));
    expect(await screen.findByRole('button', { name: 'Email sent' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Preparing' }));
    await user.click(await screen.findByRole('button', { name: 'Email student' }));

    expect(emailStudent).toHaveBeenCalledTimes(2);
    expect(emailStudent).toHaveBeenNthCalledWith(2, ID);
    expect(await screen.findByRole('button', { name: 'Email sent' })).toBeInTheDocument();
  });
});
