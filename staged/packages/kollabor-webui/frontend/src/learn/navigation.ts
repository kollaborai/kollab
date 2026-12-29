import type { LearnTopicId } from "./catalog.ts";

export function learnHref(topicId?: LearnTopicId): string {
  const root = typeof window !== "undefined" && window.location.pathname.startsWith("/relay/v1/phone/") ? "/relay/v1/phone" : "";
  return topicId ? `${root}/learn?topic=${encodeURIComponent(topicId)}` : `${root}/learn`;
}

export function navigateToLearn(topicId?: LearnTopicId): void {
  if (typeof window === "undefined") return;
  window.history.pushState(null, "", learnHref(topicId));
  window.dispatchEvent(new PopStateEvent("popstate"));
}
