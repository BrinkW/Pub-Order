import { useEffect, useId, useRef, useState } from 'react';
import { checkoutErrors, getCartSummary } from './cart.js';
import { placeOrder, reviewCart } from './menu-api.js';

const MINUTE = 60 * 1000;
// The server takes pickup 10 minutes to 7 days ahead. Asking for 15 leaves time to place the order.
const pickupWindow = (now) => ({
  earliest: new Date(Math.ceil((now + 15 * MINUTE) / MINUTE) * MINUTE),
  latest: new Date(Math.floor((now + 7 * 24 * 60 * MINUTE) / MINUTE) * MINUTE),
});
const pickupProblem = (scheduled, { earliest, latest }) => (!scheduled || scheduled < earliest || scheduled > latest)
  ? 'Choose a pickup time from 15 minutes to 7 days from now.' : '';

const localInput = (date) => {
  const shifted = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
  return shifted.toISOString().slice(0, 16);
};

export default function Checkout({ cart, catalog, onBack, onSignIn, onAcceptChanges, onSchedule, onEnsureCheckoutKey, onOrderPlaced }) {
  const [checking, setChecking] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const [signInRequired, setSignInRequired] = useState(false);
  const [placing, setPlacing] = useState(false);
  const [closedProblem, setClosedProblem] = useState('');
  const [refusedKey, setRefusedKey] = useState(''); // a checkout key the server answered with 409
  const [scheduleMode, setScheduleMode] = useState(cart.scheduledFor ? 'later' : 'asap');
  // The window moves with the clock, so a time that was fine when checkout opened can become too soon.
  const [now, setNow] = useState(() => Date.now());
  const activeRequest = useRef(0); // the latest review; a newer one makes older answers stale
  const placeRequest = useRef(0); // the latest Place order; menu refreshes don't touch it
  const heading = useRef(null);
  const problemTitle = useId();
  useEffect(() => { heading.current?.focus(); }, []);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 30 * 1000);
    return () => clearInterval(timer);
  }, []);
  const summary = getCartSummary(cart, catalog);
  const errors = checkoutErrors(cart, catalog);
  const { earliest, latest } = pickupWindow(now);
  const scheduled = cart.scheduledFor ? new Date(cart.scheduledFor) : null;
  // A checkout key means this exact cart was already sent, and any change to it drops the key.
  // Resending it is a retry: the server returns the saved order before it checks the menu,
  // stock or pickup time. That order may have used up the last of an item, so the browser's
  // own checks must not block the retry; they apply again once the server refuses the key.
  const resend = Boolean(cart.checkoutKey) && cart.checkoutKey !== refusedKey;
  const retrying = resend && Boolean(scheduled);
  const scheduleError = scheduleMode === 'later' && !retrying ? pickupProblem(scheduled, { earliest, latest }) : '';
  const blockingErrors = resend ? [] : errors;
  const menuIssues = resend ? [] : result?.issues || [];
  // Adding a checkout key doesn't change the meal, so it must not reset the review.
  const meal = JSON.stringify([cart.swipes, cart.items, cart.reviewedTypes, cart.customizations]);

  function reviewCurrent() {
    if (checkoutErrors(cart, catalog).length) { setChecking(false); return; }
    const request = ++activeRequest.current;
    setClosedProblem('');
    setChecking(true); setResult(null); setError(''); setSignInRequired(false);
    reviewCart(cart, catalog).then((review) => {
      if (request !== activeRequest.current) return null;
      if (review.signInRequired) { setSignInRequired(true); return null; }
      setResult(review);
      return review;
    }).catch((failure) => {
      if (request === activeRequest.current) setError(failure.message);
      return null;
    }).finally(() => {
      if (request === activeRequest.current) setChecking(false);
    });
  }

  useEffect(() => {
    // Only the review resets here. An order that is saving keeps `placing` (and the pickup
    // controls locked) until its own request finishes, even when the menu refreshes meanwhile.
    setResult(null); setError(''); setSignInRequired(false);
    reviewCurrent();
    return () => { activeRequest.current += 1; };
    // Review again whenever the meal or the menu changes. The checkout key is not part of the meal.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [meal, catalog]);

  async function submit() {
    if (placing || signInRequired) return;
    if (!resend && (checking || errors.length || (result && !result.canSubmit))) return;
    if (scheduleMode === 'later' && !retrying) {
      // Check against the clock now, not the last timer tick.
      const current = Date.now();
      setNow(current);
      if (pickupProblem(scheduled, pickupWindow(current))) return;
    }
    let review = result?.canSubmit ? result : null;
    if (!review && !resend) {
      const request = ++activeRequest.current;
      setClosedProblem('');
      setChecking(true); setError(''); setSignInRequired(false);
      try {
        const next = await reviewCart(cart, catalog);
        if (request !== activeRequest.current) return;
        if (next.signInRequired) { setSignInRequired(true); return; }
        setResult(next);
        if (!next.canSubmit) return;
        review = next;
      } catch (failure) {
        if (request === activeRequest.current) setError(failure.message);
        return;
      } finally {
        if (request === activeRequest.current) setChecking(false);
      }
    }
    const keyed = onEnsureCheckoutKey ? onEnsureCheckoutKey() : cart;
    const request = ++placeRequest.current;
    activeRequest.current += 1; // an older review answer must not replace this order's outcome
    setClosedProblem('');
    setPlacing(true); setError(''); setSignInRequired(false);
    try {
      const outcome = await placeOrder(keyed, catalog);
      if (outcome.order) {
        // A saved order must reach Menu even if Back unmounts this review.
        onOrderPlaced?.(outcome.order, keyed.checkoutKey);
        return;
      }
      if (request !== placeRequest.current) return;
      // The server refused this key, so no order was saved with it: check the cart normally again.
      if (outcome.issues) setRefusedKey(keyed.checkoutKey || '');
      const latest = outcome.issues ? await reviewCart(keyed, catalog) : outcome;
      if (request !== placeRequest.current) return;
      if (latest.signInRequired) setSignInRequired(true);
      else setResult(latest);
    } catch (failure) {
      if (request === placeRequest.current) setError(failure.message);
    } finally {
      if (request === placeRequest.current) setPlacing(false);
    }
  }

  const cannotPlace = placing || Boolean(scheduleError) || signInRequired ||
    (!resend && (checking || errors.length > 0 || Boolean(result && !result.canSubmit) || (!result?.canSubmit && !error)));
  const problemKey = JSON.stringify([blockingErrors, error, signInRequired, menuIssues]);
  const hasProblem = blockingErrors.length > 0 || Boolean(error) || signInRequired || menuIssues.length > 0;
  const showProblem = hasProblem && !checking && !placing && closedProblem !== problemKey;

  useEffect(() => {
    if (!showProblem) return undefined;
    function onKey(event) {
      if (event.key === 'Escape') setClosedProblem(problemKey);
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [showProblem, problemKey]);

  const partName = { Entry: 'Entrée', Side: 'Side', Drink: 'Drink' };
  return <section className="checkout-review" aria-labelledby="checkout-title">
    <h2 id="checkout-title" ref={heading} tabIndex={-1}>Look over your order</h2>
    <p>Each meal swipe needs an entrée and a drink. A side is optional. This uses {cart.swipes} meal {cart.swipes === 1 ? 'swipe' : 'swipes'}.</p>
    <ul className="menu-cart-items">
      {summary.items.map((item) => <li key={item.id}><strong>{item.name}{item.quantity > 1 ? ` × ${item.quantity}` : ''}</strong><span>{partName[item.swipeType] || item.swipeType}{item.customization ? ` · ${item.customization}` : ''}</span></li>)}
    </ul>
    <div className="menu-subtotal"><span>Total</span><strong>{cart.swipes} meal {cart.swipes === 1 ? 'swipe' : 'swipes'}</strong></div>
    {/* Changing the time gives the cart a new checkout key, so it is locked while an order is saving. */}
    <fieldset className="checkout-schedule" disabled={placing}>
      <legend>Pickup time</legend>
      <label><input type="radio" name="pickup-time" checked={scheduleMode === 'asap'} onChange={() => { setScheduleMode('asap'); onSchedule?.(null); }} /> As soon as possible</label>
      <label><input type="radio" name="pickup-time" checked={scheduleMode === 'later'} onChange={() => setScheduleMode('later')} /> Schedule for later</label>
      {scheduleMode === 'later' && <label className="checkout-schedule-time" htmlFor="scheduled-for">
        Date and time
        <input
          id="scheduled-for"
          type="datetime-local"
          min={localInput(earliest)}
          max={localInput(latest)}
          value={scheduled && !Number.isNaN(scheduled.getTime()) ? localInput(scheduled) : ''}
          aria-invalid={Boolean(scheduleError)}
          aria-describedby={scheduleError ? 'schedule-error' : undefined}
          onChange={(event) => onSchedule?.(event.target.value ? new Date(event.target.value).toISOString() : null)}
        />
      </label>}
      {scheduleError && <p id="schedule-error" className="checkout-schedule-error">{scheduleError}</p>}
    </fieldset>
    {showProblem && <div className="customize-backdrop" onMouseDown={() => setClosedProblem(problemKey)}>
      <section className="customize-dialog order-problem" role="dialog" aria-modal="true" aria-labelledby={problemTitle} onMouseDown={(event) => event.stopPropagation()}>
        <h2 id={problemTitle}>{signInRequired && blockingErrors.length === 0 && !error && !menuIssues.length ? 'Sign in to continue' : 'This order needs a change'}</h2>
        {blockingErrors.length > 0 && <ul role="alert">{blockingErrors.map((message) => <li key={message}>{message}</li>)}</ul>}
        {error && <p role="alert">{error}</p>}
        {signInRequired && <p role="alert">Sign in to continue. Your cart will stay here.</p>}
        {menuIssues.length > 0 && <div role="alert"><h3>The menu changed</h3><ul>{menuIssues.map((issue, i) => <li key={i}>{issue.message}</li>)}</ul></div>}
        <div className="customize-actions">
          <button type="button" className="menu-text-button" onClick={() => setClosedProblem(problemKey)}>Close</button>
          {signInRequired && <button className="menu-add" onClick={onSignIn}>Sign in and keep cart</button>}
          {menuIssues.length > 0 && <button className="menu-add" onClick={() => onAcceptChanges(result)}>Update my order</button>}
        </div>
      </section>
    </div>}
    <div className="checkout-actions">
      <button className="menu-text-button" onClick={onBack}>Back</button>
      <button className="menu-add" disabled={cannotPlace} onClick={submit}>{placing ? 'Placing order…' : 'Place order'}</button>
    </div>
  </section>;
}
