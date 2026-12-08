// Kitchen staff see every order and move it between Received, Preparing, Ready, and Collected.
import { useEffect, useRef, useState } from 'react';
import { loadMenu, restockItem } from './menu-api.js';
import { CrowdMeterControls } from './CrowdMeter.jsx';
import PubHeader from './PubHeader.jsx';
import { emailStudent, loadOrders, updateOrderStatus } from './order-api.js';
import { CANCELLED, ORDER_STATUSES, formatPlacedAt, formatScheduledFor, isLaterPickup, isOpenOrder, shortOrderId, stepLabel, swipeLabel } from './order-status.js';

export default function Kitchen({ email, onSignOut }) {
  const [orders, setOrders] = useState([]);
  const [state, setState] = useState('loading');
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [savingId, setSavingId] = useState('');
  const [rowError, setRowError] = useState('');
  const [emailedStatus, setEmailedStatus] = useState('');
  const [menu, setMenu] = useState([]);
  const [menuError, setMenuError] = useState('');
  const [now, setNow] = useState(() => Date.now());
  const heading = useRef(null);
  // Bumped by every restock, so a menu refresh that started before it can't undo it.
  const menuChanges = useRef(0);

  // A scheduled order moves from "Scheduled for later" to "Open" as its pickup gets close.
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 60 * 1000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setState('loading'); setError(''); setMenuError('');
    loadOrders(controller.signal).then((result) => {
      if (controller.signal.aborted) return;
      if (result.signInRequired) { setState('signIn'); return; }
      setOrders(result.orders); setState('ready');
    }).catch((failure) => {
      if (controller.signal.aborted) return;
      setError(failure.message); setState('error');
    });
    function refreshMenu(background) {
      const changes = menuChanges.current;
      loadMenu(controller.signal).then((items) => {
        if (controller.signal.aborted || changes !== menuChanges.current) return;
        setMenu(items); setMenuError('');
      }).catch((failure) => {
        if (!controller.signal.aborted && !background) setMenuError(failure.message);
      });
    }
    refreshMenu(false);
    // Students' orders use up stock, so keep the counts current while the page is open.
    const timer = setInterval(() => refreshMenu(true), 10000);
    function onVisible() {
      if (!document.hidden) refreshMenu(true);
    }
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      controller.abort();
      clearInterval(timer);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, [attempt]);

  useEffect(() => { if (state !== 'loading') heading.current?.focus(); }, [state]);

  async function changeStatus(order, status) {
    if (order.status === status || savingId) return;
    setSavingId(order.id); setRowError('');
    try {
      const result = await updateOrderStatus(order.id, status);
      if (result.signInRequired) { setState('signIn'); return; }
      if (result.forbidden) { setRowError('This account cannot change order status.'); return; }
      if (result.notFound) { setRowError('That order is no longer available.'); return; }
      setOrders((current) => current.map((item) => (item.id === result.order.id ? result.order : item)));
    } catch (failure) {
      setRowError(failure.message);
    } finally {
      setSavingId('');
    }
  }

  async function restock(item) {
    if (savingId) return;
    setSavingId(item.id); setRowError('');
    try {
      const result = await restockItem(item.id);
      if (result.signInRequired) { setState('signIn'); return; }
      if (result.forbidden) { setRowError('This account cannot change the menu.'); return; }
      if (result.notFound) { setRowError('That item is no longer on the menu.'); return; }
      menuChanges.current += 1;
      setMenu((current) => current.map((entry) => (entry.id === result.item.id ? { ...entry, ...result.item } : entry)));
    } catch (failure) {
      setRowError(failure.message);
    } finally {
      setSavingId('');
    }
  }

  async function notifyStudent(order) {
    if (savingId) return;
    setSavingId(order.id); setRowError(''); setEmailedStatus('');
    try {
      const result = await emailStudent(order.id);
      if (result.signInRequired) { setState('signIn'); return; }
      if (result.forbidden) { setRowError('This account cannot email students.'); return; }
      if (result.notFound) { setRowError('That order is no longer available.'); return; }
      if (result.noEmail) { setRowError('This order does not have a student email address.'); return; }
      setEmailedStatus(`${order.id}:${order.status}`);
    } catch (failure) {
      setRowError(failure.message);
    } finally {
      setSavingId('');
    }
  }

  const open = orders.filter((order) => isOpenOrder(order) && !isLaterPickup(order, now));
  const later = orders.filter((order) => isLaterPickup(order, now))
    .sort((a, b) => Date.parse(a.scheduledFor) - Date.parse(b.scheduledFor));
  const closed = orders.filter((order) => !isOpenOrder(order));

  return (
    <div className="menu-page order-page">
      <PubHeader email={email}>
        <button className="menu-text-button" onClick={onSignOut}>Sign out</button>
      </PubHeader>
      <main className="menu-content order-content">
        <section className="order-hero">
          <p className="menu-eyebrow">Kitchen</p>
          <h1 ref={heading} tabIndex={-1}>Orders</h1>
          <p>Update an order’s status, or restock a menu item to its default amount.</p>
        </section>

        <CrowdMeterControls />

        {state === 'loading' && <p role="status">Loading orders…</p>}
        {state === 'signIn' && <div className="order-message"><p>Sign in with the kitchen account to update orders.</p></div>}
        {state === 'error' && <div className="order-message" role="alert">
          <p>{error}</p>
          <button className="menu-add" onClick={() => setAttempt((n) => n + 1)}>Try again</button>
        </div>}
        {state === 'ready' && orders.length === 0 && <div className="order-message"><p>No orders yet.</p></div>}
        {state === 'ready' && open.length > 0 && <OrderGroup title="Open" orders={open} savingId={savingId} emailedStatus={emailedStatus} onChangeStatus={changeStatus} onNotify={notifyStudent} />}
        {state === 'ready' && later.length > 0 && <OrderGroup title="Scheduled for later" orders={later} savingId={savingId} emailedStatus={emailedStatus} onChangeStatus={changeStatus} onNotify={notifyStudent} />}
        {state === 'ready' && closed.length > 0 && <OrderGroup title="Closed" orders={closed} savingId={savingId} emailedStatus={emailedStatus} onChangeStatus={changeStatus} onNotify={notifyStudent} />}
        {menuError && <p className="order-refresh-error" role="alert">{menuError}</p>}
        {menu.length > 0 && <MenuStock items={menu} savingId={savingId} onRestock={restock} />}
        {rowError && <p className="order-refresh-error" role="alert">{rowError}</p>}
      </main>
    </div>
  );
}

function MenuStock({ items, savingId, onRestock }) {
  return (
    <section className="order-group" aria-labelledby="kitchen-menu">
      <h2 id="kitchen-menu">Menu</h2>
      <ul className="order-list">
        {items.map((item) => <li key={item.id} className="order-row">
          <div className="order-row-main">
            <strong>{item.name}</strong>
            <span className="order-row-meta">{item.category} · {item.swipeType} · Stock: {item.stockCount}</span>
          </div>
          <button
            type="button"
            className="menu-add"
            disabled={Boolean(savingId)}
            onClick={() => onRestock(item)}
          >
            Restock to 10
          </button>
        </li>)}
      </ul>
    </section>
  );
}

function OrderGroup({ title, orders, savingId, emailedStatus, onChangeStatus, onNotify }) {
  const id = `kitchen-${title.toLowerCase().replace(/\s+/g, '-')}`;
  return (
    <section className="order-group" aria-labelledby={id}>
      <h2 id={id}>{title}</h2>
      <ul className="order-list">
        {orders.map((order) => <li key={order.id} className={`order-row order-row-${order.status.toLowerCase()}`}>
          <div className="order-row-main">
            <strong>Order #{shortOrderId(order.id)}</strong>
            <span>{order.items.map((item) => `${item.name} × ${item.quantity}`).join(', ')}</span>
            <span className="order-row-meta">{swipeLabel(order.swipes)}{order.createdAt ? ` · ${formatPlacedAt(order.createdAt)}` : ''}{order.scheduledFor ? ` · Pickup ${formatScheduledFor(order.scheduledFor)}` : ''}</span>
            {order.status !== CANCELLED && <div className="kitchen-status" role="group" aria-label={`Status for order ${shortOrderId(order.id)}`}>
              {ORDER_STATUSES.map((status) => (
                <button
                  key={status}
                  type="button"
                  className="menu-add"
                  aria-pressed={order.status === status}
                  disabled={Boolean(savingId)}
                  onClick={() => onChangeStatus(order, status)}
                >
                  {stepLabel(status)}
                </button>
              ))}
            </div>}
            {order.studentEmail ? <div className="kitchen-notification">
              <span>Student notification: {order.studentEmail}</span>
              <button
                type="button"
                className="menu-add"
                disabled={Boolean(savingId)}
                onClick={() => onNotify(order)}
              >
                {emailedStatus === `${order.id}:${order.status}` ? 'Email sent' : 'Email student'}
              </button>
            </div> : null}
          </div>
          <span className="order-chip">{stepLabel(order.status)}</span>
        </li>)}
      </ul>
    </section>
  );
}
