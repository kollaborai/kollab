declare global {
  interface Window {
    __KOLLAB_BACK__?: () => boolean;
  }
}

// Closed Radix layers stay for their exit animation, and the code editor keeps its find bar with aria-hidden.
const OPEN_LAYERS = [
  '[role="dialog"]:not([data-state="closed"], [aria-hidden="true"])',
  '[role="alertdialog"]:not([data-state="closed"])',
  '[role="menu"][data-state="open"]',
  '[role="listbox"][data-state="open"]',
].join();

/**
 * Answers the Android back button (#3401). `MainActivity.kt` asks on every press and sends the app to the background
 * when the answer is false. One press closes one layer. With none open, `leaveView` says whether it left a page or view.
 */
export function answerBackButton(leaveView: () => boolean): () => void {
  const goBack = () => {
    if (document.getElementById("phone-biometric-lock-title")) return false;
    const layer = [...document.querySelectorAll<HTMLElement>(OPEN_LAYERS)].at(-1);
    // Never send Escape without a layer: in the message box it stops the agent.
    if (!layer) return leaveView();
    const stepUp = [...layer.querySelectorAll<HTMLElement>('button[aria-label^="Back to"]')]
      .filter((button) => button.getClientRects().length > 0)
      .at(-1);
    if (stepUp) stepUp.click();
    else {
      const focused = document.activeElement;
      (focused && layer.contains(focused) ? focused : layer).dispatchEvent(
        new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }),
      );
    }
    return true;
  };
  window.__KOLLAB_BACK__ = goBack;
  return () => {
    if (window.__KOLLAB_BACK__ === goBack) delete window.__KOLLAB_BACK__;
  };
}
