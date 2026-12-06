function validQueue(value) {
  return value && Number.isInteger(value.ordersInQueue) && value.ordersInQueue >= 0 &&
    Number.isInteger(value.estimatedWaitMinutes) && value.estimatedWaitMinutes >= 0;
}

export async function loadQueue(signal) {
  const response = await fetch('/api/queue', { signal, cache: 'no-store' });
  if (!response.ok) throw new Error('Queue estimate is temporarily unavailable.');
  const result = await response.json().catch(() => null);
  if (!validQueue(result)) throw new Error('Queue estimate is temporarily unavailable.');
  return result;
}
