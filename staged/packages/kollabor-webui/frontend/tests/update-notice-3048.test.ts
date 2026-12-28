import { describe, expect, it } from "vitest";

import { shouldShowUpdateNotice, type UpdateNoticeInput } from "../src/update-notice";

const pageLoad: UpdateNoticeInput = {
  status: null,
  releaseVersion: null,
  dismissedVersion: null,
  snoozedVersion: null,
  snoozedUntil: null,
  checkRequested: false,
  checking: false,
};

describe("update notice on page load (issue 3048)", () => {
  it("stays hidden when the newest check says the install is current", () => {
    expect(shouldShowUpdateNotice({ ...pageLoad, status: "current" })).toBe(false);
  });

  it("stays hidden when the passive check failed", () => {
    expect(shouldShowUpdateNotice({ ...pageLoad, status: "failed" })).toBe(false);
  });

  it("stays hidden when update checks are off", () => {
    expect(shouldShowUpdateNotice({ ...pageLoad, status: "disabled" })).toBe(false);
  });

  it("shows a release the user has not closed or put off", () => {
    expect(shouldShowUpdateNotice({ ...pageLoad, status: "available", releaseVersion: "0.35.0" })).toBe(true);
  });

  it("stays hidden for the release the user closed", () => {
    expect(
      shouldShowUpdateNotice({ ...pageLoad, status: "available", releaseVersion: "0.35.0", dismissedVersion: "0.35.0" }),
    ).toBe(false);
  });

  it("shows a newer release after an older one was closed", () => {
    expect(
      shouldShowUpdateNotice({ ...pageLoad, status: "available", releaseVersion: "0.36.0", dismissedVersion: "0.35.0" }),
    ).toBe(true);
  });

  it("stays hidden for the release the user put off, until its time passes", () => {
    expect(
      shouldShowUpdateNotice({
        ...pageLoad,
        status: "available",
        releaseVersion: "0.35.0",
        snoozedVersion: "0.35.0",
        snoozedUntil: Date.now() / 1000 + 60,
      }),
    ).toBe(false);
  });

  it("shows the release again after its put-off deadline", () => {
    expect(shouldShowUpdateNotice({
      ...pageLoad,
      status: "available",
      releaseVersion: "0.35.0",
      snoozedVersion: "0.35.0",
      snoozedUntil: Date.now() / 1000 - 1,
    })).toBe(true);
  });

  it("shows a newer release even while an older one is put off", () => {
    expect(
      shouldShowUpdateNotice({ ...pageLoad, status: "available", releaseVersion: "0.36.0", snoozedVersion: "0.35.0" }),
    ).toBe(true);
  });
});

describe("update notice after a manual Check Again", () => {
  it("shows a current result so the click has a visible answer", () => {
    expect(shouldShowUpdateNotice({ ...pageLoad, status: "current", checkRequested: true })).toBe(true);
  });

  it("shows a failed result", () => {
    expect(shouldShowUpdateNotice({ ...pageLoad, status: "failed", checkRequested: true })).toBe(true);
  });

  it("shows update checks are off when asked", () => {
    expect(shouldShowUpdateNotice({ ...pageLoad, status: "disabled", checkRequested: true })).toBe(true);
  });

  it("shows a release that was put off, because the user asked for the result", () => {
    expect(
      shouldShowUpdateNotice({
        ...pageLoad,
        status: "available",
        releaseVersion: "0.35.0",
        snoozedVersion: "0.35.0",
        checkRequested: true,
      }),
    ).toBe(true);
  });

  it("does not re-show a release the user closed, even when a manual check reports it", () => {
    expect(
      shouldShowUpdateNotice({
        ...pageLoad,
        status: "available",
        releaseVersion: "0.35.0",
        dismissedVersion: "0.35.0",
        checkRequested: true,
      }),
    ).toBe(false);
  });

  it("shows nothing while there is no result yet", () => {
    expect(shouldShowUpdateNotice({ ...pageLoad, checkRequested: true })).toBe(false);
  });

  it("shows while the check is running", () => {
    expect(shouldShowUpdateNotice({ ...pageLoad, checking: true })).toBe(true);
  });
});
