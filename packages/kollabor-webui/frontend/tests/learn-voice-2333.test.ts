import assert from "node:assert/strict";
import { test } from "node:test";
import { getLearnTopic } from "../src/learn/catalog.ts";

const workflow = (id: string) => getLearnTopic("voice").workflows.find((one) => one.id === id)!;

test("the voice lesson begins at the microphone, and tells muting and ending a talk apart (#2333)", () => {
  const { steps, recovery } = workflow("start-and-stop-voice");
  const [start, talk, mute, end, ...rest] = steps;
  assert.match(start.action, /^Press the microphone in the message box/);
  assert.match(talk.expect ?? "", /answers out loud/);
  assert.match(mute.action, /^Press the microphone again to mute it\. Press it once more to go on\.$/);
  assert.match(mute.expect ?? "", /no sound leaves your computer or phone\. The talk goes on/);
  assert.match(end.action, /^Press the X beside the microphone to end the talk\.$/);
  assert.match(end.expect ?? "", /lets go of the microphone and stops speaking/);
  assert.deepEqual(rest, []);
  assert.doesNotMatch([...steps, ...(recovery ?? [])].map((one) => one.action).join(" "), /terminal|type \/voice/i);
});

test("the voice lesson lets a server hear and speak without a terminal (#3685)", () => {
  const { entry, steps, recovery } = workflow("voice-on-a-server");
  assert.deepEqual([entry.ui, entry.command], [["Settings", "Voice", "Runs On"], undefined]);
  const words = [...steps, ...(recovery ?? [])].map((one) => one.action).join(" ");
  for (const button of ["Change", "Choose Where It Runs", "Your Own Server", "Online Service", "Test", "Automatic", "Remove"]) assert.ok(words.includes(button), button);
  assert.doesNotMatch(words, /\/voice|terminal|install|config/i);
});
