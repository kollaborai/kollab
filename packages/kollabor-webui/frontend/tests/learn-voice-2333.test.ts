import assert from "node:assert/strict";
import { test } from "node:test";
import { getLearnTopic } from "../src/learn/catalog.ts";

const workflow = (id: string) => getLearnTopic("voice").workflows.find((one) => one.id === id)!;

test("the voice lesson tells muting and ending a talk apart (#2333)", () => {
  const { steps } = workflow("start-and-stop-voice");
  const at = (words: RegExp) => steps.findIndex((step) => words.test(step.action));
  const [talk, mute, end] = [at(/^Speak a request/), at(/press the microphone again to mute it\. Press it once more to go on/), at(/^Run \/voice off/)];
  assert.ok(talk >= 0 && talk < mute && mute < end, `${[talk, mute, end]}`);
  assert.match(steps[mute].expect ?? "", /no sound leaves your computer or phone\. The talk goes on/);
  assert.match(steps[end].action, /the X beside the microphone in the Web UI, to end the talk\. The terminal has no mute\./);
  assert.match(steps[end].expect ?? "", /lets go of the microphone and stops speaking/);
});

test("the voice lesson lets a server hear and speak without a terminal (#3685)", () => {
  const { entry, steps, recovery } = workflow("voice-on-a-server");
  assert.deepEqual([entry.ui, entry.command], [["Settings", "Voice", "Runs On"], undefined]);
  const words = [...steps, ...(recovery ?? [])].map((one) => one.action).join(" ");
  for (const button of ["Change", "Choose Where It Runs", "Your Own Server", "Online Service", "Test", "Automatic", "Remove"]) assert.ok(words.includes(button), button);
  assert.doesNotMatch(words, /\/voice|terminal|install|config/i);
});
