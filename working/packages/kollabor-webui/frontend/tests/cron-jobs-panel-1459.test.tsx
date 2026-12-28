import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import type { EngineApi, HubCronJobsView } from "../src/api";
import { CronJobsBody, CronJobsPanel } from "../src/components/panels/CronJobsPanel";

const emptyView: HubCronJobsView = {
  count: 0,
  jobs: [],
  agents_responded: [],
  agents_unavailable: [],
  agents_errors: {},
};

test("the empty state does not direct Web UI users to an agent terminal", () => {
  const html = renderToStaticMarkup(<CronJobsBody view={emptyView} />);

  expect(html).toContain("No scheduled jobs");
  expect(html).not.toMatch(/terminal|\/hub cron/i);
});

test("the read-only panel does not direct Web UI users to an agent terminal", () => {
  const html = renderToStaticMarkup(<CronJobsPanel api={{} as EngineApi} />);

  expect(html).toContain("Read-only");
  expect(html).not.toMatch(/terminal|\/hub cron/i);
});
