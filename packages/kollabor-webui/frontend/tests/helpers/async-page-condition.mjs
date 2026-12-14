export async function waitForPageCondition(page, predicate, { arg, timeout = 30_000, interval = 50 } = {}) {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    const remaining = deadline - Date.now();
    let timeoutId;
    let result;
    try {
      result = await Promise.race([
        page.evaluate(predicate, arg),
        new Promise((_, reject) => {
          timeoutId = setTimeout(() => reject(new Error(
            `Timed out after ${timeout}ms waiting for an asynchronous page condition.`,
          )), remaining);
        }),
      ]);
    } finally {
      clearTimeout(timeoutId);
    }
    if (result) return result;
    await page.waitForTimeout(Math.min(interval, Math.max(0, deadline - Date.now())));
  }
  throw new Error(`Timed out after ${timeout}ms waiting for an asynchronous page condition.`);
}
