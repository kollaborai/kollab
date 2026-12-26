// Runs before each Vitest file.
import { vi } from "vitest";
import { patient } from "./patient-waits";

vi.waitFor = patient(vi.waitFor);
vi.waitUntil = patient(vi.waitUntil);
