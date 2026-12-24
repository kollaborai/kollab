// Run with node tests/agent-dock-browser-acceptance.mjs from the frontend.
import assert from "node:assert/strict";
import { chromium } from "playwright-core";
import { makeFixtures, openPage, openVite, streamSnapshot } from "./learn-browser-acceptance.mjs";

const { server, baseUrl } = await openVite();
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH, args: ["--enable-unsafe-swiftshader"] });
try {
  // A real renderer and loss/restore cycle. Drawing the hats alone has far less
  // coverage and an opaque clear color fills corners that should be transparent.
  const probe = await browser.newPage({ reducedMotion: "reduce" });
  await probe.route("**/atlas.html", (r) => r.fulfill({ contentType: "text/html", body: "<body></body>" }));
  await probe.goto(baseUrl + "/atlas.html");
  const coverage = await probe.evaluate(async () => {
    const { gemEngine } = await import("/src/components/gems/gem-engine.ts");
    const canvases = ["opal", "jade", "pearl", "ruby", "amber"].map((gem) => {
      const canvas = document.body.appendChild(document.createElement("canvas"));
      canvas.style.width = "130px";
      const props = { gem, size: 76, hat: "elf", fur: "shaggy", state: "idle", season: "none", live: true };
      if (!gemEngine.mount(canvas, props)) throw Error("WebGL unavailable");
      gemEngine.update(canvas, props);
      return canvas;
    });
    const sample = async () => {
      // IntersectionObserver makes the first frame eligible asynchronously.
      const deadline = performance.now() + 15000;
      while ([...gemEngine.avatars].some((avatar) => !avatar.visible || avatar.dirty)) {
        if (performance.now() > deadline) throw Error("Renderer did not paint every visible mascot");
        await new Promise(requestAnimationFrame);
      }
      return canvases.map((c) => {
        const pixels = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
        return pixels.reduce((n, x, i) => n + Number(i % 4 === 3 && x > 60), 0);
      });
    };
    const before = await sample();
    const gl = gemEngine.renderer.getContext();
    const ext = gl.getExtension("WEBGL_lose_context");
    const once = (type) => new Promise((resolve) => gl.canvas.addEventListener(type, resolve, { once: true }));
    const lost = once("webglcontextlost");
    ext.loseContext();
    await lost;
    await new Promise(requestAnimationFrame);
    const ready = once("webglcontextrestored");
    ext.restoreContext();
    await ready;
    const after = await sample();
    // Reduced motion paints on demand. When two actions arrive together the last
    // one must be visible without a pointer move or a later presence update.
    const [avatar] = gemEngine.avatars;
    gemEngine.update(avatar.canvas, { ...avatar.props, activity: "reading" });
    gemEngine.update(avatar.canvas, { ...avatar.props, activity: "speaking" });
    await sample();
    const finalActivity = avatar.activity;
    canvases.forEach((c) => gemEngine.unmount(c));
    return { before, after, finalActivity, clipped: gl.isEnabled(gl.SCISSOR_TEST) };
  });
  console.log("Atlas coverage", coverage);
  assert.ok(coverage.clipped);
  assert.equal(coverage.finalActivity, "speaking");
  coverage.before.forEach((n, i) => assert.ok(n > 1500 && Math.abs(coverage.after[i] / n - 1) < 0.25));
  await probe.close();

  const names = ["Opal", "Jade", "Pearl"];
  const models = ["private-model/" + "long-model-id-".repeat(5) + "latest", "private-model", undefined];
  const sessions = names.map((name, i) => ({
    session_id: "test-" + name, identity: name.toLowerCase(), name, instance: "test-" + i,
    agent: "coder", active: true, workspace: "/demo/studio", model: models[i],
    acp_waiting: name === "Pearl",
    profile: i === 1 ? "codex-cli" : "default", provider: ["openrouter", "acp", "anthropic"][i],
  }));
  const poolEntries = sessions.map(({ identity }, i) => ({
    name: identity, display_name: names[i], avatar: { kind: "gem" }, agent: "coder", active: true, pool: true,
  }));
  const fixtures = makeFixtures({ sessions, poolEntries });
  fixtures.network.networks[0].devices[0].workspaces[0].agents[0].acp_waiting = true;
  const view = await openPage(browser, baseUrl, fixtures, {
    viewport: { width: 1440, height: 940 }, reducedMotion: "reduce",
  });
  const { page } = view;
  await page.route("**/agents/bundles*", (route) => route.fulfill({ json: { bundles: [{ name: "coder", type: "build" }] } }));
  await page.route("**/agent-types*", (route) => route.fulfill({ json: { types: [{ slug: "build", name: "Build Specialist" }] } }));
  page.on("pageerror", (error) => console.error(error.message));
  await page.goto(baseUrl);
  const agent = (name) => page.locator('[data-dock-key][aria-label="' + name + '"]');
  const portrait = (name) => agent(name).locator("[data-room-target]");
  await agent("Jade").getByAltText("Codex").waitFor();
  const card = page.locator('.dock-tag[data-state$="open"] .dock-type').first();
  const checkModel = async (name) => {
    const model = page.locator('.dock-tag[data-state$="open"] > .dock-tooltip .dock-model');
    const expected = models[names.indexOf(name)];
    assert.deepEqual(await model.allTextContents(), expected ? [expected] : []);
    if (!expected) return;
    assert.ok(await model.evaluate((el) => {
      const style = getComputedStyle(el);
      return parseFloat(style.fontSize) < parseFloat(getComputedStyle(el.closest(".dock-tooltip")).fontSize) &&
        Number(style.fontWeight) >= 700 && el.scrollWidth <= el.clientWidth && el.scrollHeight <= el.clientHeight;
    }), "small, bold model name must wrap without clipping");
  };
  assert.equal(await page.locator("[data-agent-type-glyph]").count(), 0);
  await page.waitForFunction(() => {
    const row = document.querySelector('[data-dock-key][aria-label="Jade"]');
    const ids = row?.getAttribute("aria-describedby")?.split(" ") ?? [];
    return document.getElementById(ids[0])?.textContent === "Build Specialist" &&
      ids.slice(1).some((id) => document.getElementById(id)?.textContent?.includes("reorder"));
  });
  await agent("Jade").focus();
  await card.waitFor();
  assert.equal(await card.evaluate((el) => el.closest(".dock-tag").dataset.state), "instant-open");
  assert.equal(await card.innerText(), "Build Specialist");
  await checkModel("Jade");
  await page.keyboard.press("Escape");
  assert.ok(!(await agent("Jade").innerText()).includes("private-model"));
  const size = () => agent("Jade").locator("[data-mascot-spot]").evaluate((el) => el.offsetWidth);
  const base = await size();
  await portrait("Jade").hover();
  await page.mouse.wheel(0, -100);
  await page.waitForFunction((w) => document.querySelector('[data-mascot-spot="sidebar"]').offsetWidth > w, base);
  assert.ok(await size() > base);
  await page.mouse.wheel(0, 300);
  await page.waitForFunction((w) => document.querySelector('[data-mascot-spot="sidebar"]').offsetWidth === w, base);
  const drag = async (from, to, kind, surface = page) => {
    const a = await from.boundingBox();
    const b = await to.boundingBox();
    await surface.mouse.move(a.x + a.width / 2, a.y + a.height / 2);
    await surface.mouse.down();
    await surface.mouse.move(a.x + a.width / 2 + 12, a.y + a.height / 2 - 8, { steps: 4 });
    await surface.mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps: 12 });
    await surface.mouse.move(b.x + b.width / 2 + 1, b.y + b.height / 2);
    await surface.locator("[data-dock-drop=" + kind + "]").waitFor({ timeout: 6000 });
    await surface.mouse.up();
  };
  await drag(agent("Jade"), page.locator("[data-sidebar=header]"), "pin");
  await agent("Jade").locator(".dock-star").waitFor();
  await drag(agent("Opal"), portrait("Jade"), "room");
  await page.getByLabel("Room Name").waitFor();
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  for (const name of ["Opal", "Pearl"]) {
    await agent(name).click({ button: "right" });
    await page.getByRole("menuitem", { name: "Pin Agent", exact: true }).click();
    await page.locator('[data-pin=true][aria-label="' + name + '"]').waitFor();
  }
  // A portrait's centre still pairs agents even with live insert previews.
  const label = agent("Jade").locator(".dock-name");
  const before = await label.boundingBox();
  await portrait("Jade").hover();
  await card.waitFor();
  assert.equal(await card.evaluate((el) => el.closest(".dock-tag").dataset.state), "delayed-open");
  assert.equal(await card.innerText(), "Build Specialist");
  await checkModel("Jade");
  assert.deepEqual(await label.boundingBox(), before, "hover must not shift the pin label");
  const shelf = await page.locator("[data-pin-shelf]").boundingBox();
  assert.ok((await card.boundingBox()).x > shelf.x + shelf.width, "card hides adjacent pins");
  // A card floats past the other pins. Moving toward it across a row
  // should switch cards immediately, including when a pin is skipped.
  for (const name of ["Pearl", "Opal", "Pearl"]) {
    await portrait(name).hover();
    const next = page.locator('.dock-tag[data-state$="open"]').filter({ hasText: name });
    await next.waitFor();
    assert.equal(await next.getAttribute("data-state"), "instant-open");
    assert.equal(await page.locator(".dock-tag:visible").count(), 1);
    await checkModel(name);
  }
  // Hold both SSE streams open. Lose the first response from only one
  // session, then verify the browser retries that recipient with the same id.
  const installRoomStreams = (target, pair) => target.evaluate((members) => {
    const original = window.fetch.bind(window);
    window.roomPosts = [];
    window.roomStops = [];
    window.memberships = [];
    // Send an in-progress snapshot on each real store before finishRoom replaces it.
    window.startRoomTools = (id) => {
      for (const entry of members) {
        const tool = entry.session.name === "Jade" ? "terminal" : "file_read";
        const turn_id = "turn-" + id;
        const event = structuredClone(entry.event);
        const data = event.data;
        data.inputs.push({ id, turn_id, state: "started" });
        data.turns.push({ turn_id, state: "running", input_ids: [id] });
        const created_at = new Date(1700000000000 + event.seq).toISOString();
        data.rows.push({ id, turn_id, seq: ++event.seq, created_at, kind: "input", role: "user",
          status: "completed", parts: [{ type: "text", text: "Check both sides" }] });
        data.rows.push({ id: "tool-" + id, turn_id, seq: ++event.seq, created_at, kind: "tool", role: "assistant",
          status: "running", parts: [{ type: "tool-call", tool_call_id: "call", tool_name: tool, args: {} }] });
        data.next_seq = event.seq + 1;
        entry.event.seq = event.seq;
        entry.publish(event);
      }
    };
    window.finishRoom = (id, target, outcome = "completed", contribution = target + " answered") => {
      const entry = members.find(({ session }) => session.session_id === target);
      const turn_id = "turn-" + id;
      const event = entry.event;
      const data = event.data;
      const message = window.roomPosts.find((post) => post.target === target && post.body.id === id);
      data.inputs.push({ id, turn_id, state: "ended", outcome });
      data.turns.push({ turn_id, state: "ended", input_ids: [id] });
      for (const role of ["user", "assistant"]) {
        const user = role === "user";
        const seq = ++event.seq;
        data.rows.push({
          id: user ? id : "reply-" + id, seq, role, turn_id,
          kind: user ? "input" : "reply", status: "completed",
          parts: [{ type: "text", text: user ? message.body.text : "private text for the user" },
            ...(user ? (message.body.attachments ?? []).map(({ data_url }) => ({ type: "image", url: data_url })) : [])],
          created_at: new Date(1700000000000 + seq).toISOString(),
        });
      }
      if (contribution && outcome === "completed") {
        data.rows.push({ ...data.rows.at(-1), id: "room-post-" + id, seq: ++event.seq,
          parts: [{ type: "text", text: contribution }] });
      }
      event.seq++;
      data.next_seq = event.seq + 1;
      entry.publish();
    };
    window.fetch = async (input, init) => {
      const request = new Request(input, init);
      const path = new URL(request.url).pathname;
      const entry = members.find(({ session }) => path.includes("/sessions/" + session.session_id));
      if (!entry) return original(input, init);
      if (path.endsWith("/room-stop")) {
        window.roomStops.push(await request.json());
        return Response.json({ stopped: true });
      }
      if (path.endsWith("/room-membership")) {
        const data = await request.json();
        window.memberships.push(data);
        return Response.json({ joined: data.name !== null });
      }
      if (path.endsWith("/stream")) {
        return new Response(new ReadableStream({
          start(controller) {
            entry.publish = (event = entry.event) => controller.enqueue(new TextEncoder().encode("data: " + JSON.stringify(event) + "\n\n"));
            entry.publish();
          },
        }), { headers: { "Content-Type": "text/event-stream" } });
      }
      if (path.endsWith("/inputs")) {
        const target = entry.session.session_id;
        window.roomPosts.push({ target, body: await request.json() });
        if (target === "test-Opal" && window.roomPosts.filter((post) => post.target === target).length === 1) {
          return Response.json({ detail: "Unavailable" }, { status: 503 });
        }
        return Response.json({}, { status: 202 });
      }
      // The live engine includes instance only on the roster.
      if (path.endsWith("/" + entry.session.session_id)) return Response.json({ ...entry.session, instance: undefined });
      return original(input, init);
    };
  }, pair.map((session) => ({ session, event: streamSnapshot(session.session_id, []) })));
  await installRoomStreams(page, sessions.slice(0, 2));
  await drag(agent("Jade"), portrait("Opal"), "room");
  await page.getByLabel("Room Name").waitFor();
  assert.equal(await page.getByLabel("Second Agent").inputValue(), await agent("Opal").getAttribute("data-dock-key"));
  await page.getByLabel("Room Name").fill("Review");
  await page.getByRole("button", { name: "Create Room" }).click();
  const room = page.locator(".dock-room");
  await room.waitFor();
  const roomView = page.getByRole("region", { name: "Room", exact: true });
  const actions = roomView.getByRole("button", { name: "Room Actions" });
  const closeView = roomView.getByRole("button", { name: "Close Room View" });
  assert.equal(await roomView.getByText(/^(Edit Room|Close)$/).count(), 0);
  assert.equal(await actions.innerText(), "");
  assert.equal(await closeView.innerText(), "");
  await actions.click();
  await page.getByRole("menuitem", { name: "Rename Room" }).click();
  assert.equal(await page.getByLabel("Room Name").inputValue(), "Review");
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  await actions.click();
  await page.getByRole("menuitem", { name: "Remove Room" }).click();
  await page.getByRole("button", { name: "Confirm Removal" }).waitFor();
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  await roomView.getByRole("heading", { name: "Review" }).first().waitFor();
  const composer = page.getByLabel("Message Both Agents");
  await composer.fill("Unsent draft");
  const panel = page.getByRole("complementary", { name: "Session Controls" });
  await panel.waitFor({ timeout: 5000 });
  const member = (name) => panel.getByRole("button", { name: "Controls for " + name });
  for (const name of ["Opal", "Jade"]) {
    await member(name).click();
    assert.equal(await member(name).getAttribute("aria-pressed"), "true");
    for (const label of ["Chat", "Trajectory", "Code Editor", "Git", "Terminal", "Gallery"]) {
      assert.ok(await panel.getByRole("button", { name: label, exact: true }).isVisible(), label);
    }
    assert.equal(await panel.getByRole("button", { name: "New Chat" }).count(), 0);
    const media = page.waitForRequest((r) => new URL(r.url()).pathname.endsWith("/media"));
    await panel.getByRole("button", { name: "Gallery", exact: true }).click();
    assert.equal(new URL((await media).url()).searchParams.get("session_id"), "test-" + name);
    await panel.getByRole("button", { name: "Chat", exact: true }).click();
    assert.equal(await composer.inputValue(), "Unsent draft");
  }
  const sendRoom = roomView.getByRole("button", { name: "Send", exact: true });
  const extraStatus = roomView.getByText(/^(Both agents can reply|Stop exchange|Conversation active)$/i);
  assert.equal(await extraStatus.count(), 0);
  assert.ok(await sendRoom.locator("svg").isVisible());
  assert.ok(await composer.evaluate(el => !!el.closest('[data-slot="aui_composer-shell"]')));
  assert.equal(await page.evaluate(() => window.roomPosts.length), 0);
  await composer.fill("/quit");
  assert.ok(await sendRoom.isDisabled());
  await composer.press("Enter");
  assert.equal(await composer.inputValue(), "/quit");
  await composer.fill("Check both sides");
  const [chooser] = await Promise.all([
    page.waitForEvent("filechooser"), roomView.getByRole("button", { name: "Add Attachment" }).click(),
  ]);
  const png = await agent("Jade").screenshot();
  await chooser.setFiles({ name: "jade.png", mimeType: "image/png", buffer: png });
  await roomView.locator(".aui-composer-attachments img").first().waitFor();
  await sendRoom.click();
  const retry = page.getByRole("button", { name: "Retry", exact: true });
  await retry.waitFor();
  assert.match(await page.getByRole("alert").filter({ has: retry }).innerText(), /Opal/);
  await retry.click();
  await retry.waitFor({ state: "hidden" });
  await page.waitForFunction(() => window.roomPosts.length >= 3);
  const posts = await page.evaluate(() => window.roomPosts);
  assert.equal(posts.length, 3);
  assert.ok(posts.every(({ body }) => body.attachments?.[0]?.data_url === "data:image/png;base64," + png.toString("base64")));
  assert.equal(new Set(posts.map((post) => post.body.id)).size, 1);
  const exchange = posts[0].body.room_exchange;
  assert.match(exchange, /^exchange-[a-f0-9]{24}$/);
  assert.ok(posts.every((post) => post.body.room_exchange === exchange));
  assert.match(posts[0].body.id, /^web-room-[a-f0-9]{24}-[a-f0-9]{24}$/);
  assert.deepEqual(posts[2], posts.slice(0, 2).find((post) => post.target === "test-Opal"));
  for (const { target, body } of posts) {
    assert.equal(body.text, "Check both sides");
    assert.equal(body.room_peer, target === "test-Opal" ? "test-Jade" : "test-Opal");
  }
  const finish = (id, target, outcome, contribution) =>
    page.evaluate((args) => window.finishRoom(...args), [id, target, outcome, contribution]);
  const log = page.getByRole("log");
  const question = posts[0].body.id;
  // Check the renderer's actual inputs, not just the two buttons or a shared busy flag.
  const roomActivities = (where = '[data-slot="kollab_composer-gem"]') => page.evaluate(async (selector) => {
    const { gemEngine } = await import("/src/components/gems/gem-engine.ts");
    const portraits = [...gemEngine.avatars].filter(({ canvas }) => canvas.closest(selector));
    return Object.fromEntries(portraits.map(({ props }) => [props.gem, props.activity ?? null]));
  }, where);
  await page.evaluate((id) => window.startRoomTools(id), question);
  await member("Jade").getByText("Working").waitFor();
  await member("Opal").getByText("Working").waitFor();
  assert.deepEqual(await roomActivities(), { jade: "typing", opal: "reading" });
  assert.deepEqual(await roomActivities(".dock-room"), { jade: "typing", opal: "reading" });
  await finish(question, "test-Jade");
  await log.getByText("test-Jade answered").waitFor();
  assert.deepEqual(await roomActivities(), { jade: null, opal: "reading" });
  assert.deepEqual(await roomActivities(".dock-room"), { jade: null, opal: "reading" });
  await log.getByAltText("Recovered chat image").waitFor();
  assert.equal(await page.evaluate(() => window.roomPosts.length), 3);
  await finish(question, "test-Opal", "completed", "**Opal answered** ![remote](/should-not-load.png)");
  await log.locator("strong").filter({ hasText: "Opal answered" }).waitFor();
  assert.deepEqual(await roomActivities(), { jade: null, opal: null });
  assert.deepEqual(await roomActivities(".dock-room"), { jade: null, opal: null });
  assert.equal(await log.locator("img[src*=should-not-load]").count(), 0);
  for (let i = 1; i <= 5; i++) {
    await page.waitForFunction((n) => window.roomPosts.length >= n, 3 + i);
    const pending = await page.evaluate(() => window.roomPosts.slice(3));
    assert.ok(pending.every(({ body }) => !body.attachments));
    assert.equal(pending.length, i, "only one pending invitation");
    const { target, body } = pending.at(-1);
    const follow = question + "-reply-" + i;
    assert.deepEqual(body, { id: follow, text: "Room follow-up", room_exchange: exchange,
      room_peer: target === "test-Opal" ? "test-Jade" : "test-Opal" });
    if (i > 1) assert.notEqual(target, pending.at(-2).target);
    await finish(follow, target, "completed", i === 5 ? null : "Idea " + i);
  }
  await page.getByRole("button", { name: "Stop room replies" }).waitFor({ state: "hidden" });
  assert.equal(await log.getByText("to Opal", { exact: true }).count(), 2);
  assert.equal(await log.getByText("to Jade", { exact: true }).count(), 2);
  assert.equal(await log.locator("article").count(), 7);
  assert.equal(await log.getByText("private text for the user").count(), 0);
  assert.equal(await log.getByText("Quote", { exact: true }).count(), 0);
  assert.equal(await log.getByText("Room follow-up").count(), 0);
  assert.equal(await roomView.locator('[data-slot="kollab_composer-gem"]').count(), 2);
  for (const reason of ["stop", "cancelled"]) {
    await composer.fill("No more replies " + reason);
    await sendRoom.click();
    const stop = page.getByRole("button", { name: "Stop room replies" });
    await stop.waitFor();
    assert.equal(await extraStatus.count(), 0);
    assert.equal(await sendRoom.count(), 0);
    assert.ok(await stop.locator("svg").isVisible());
    assert.ok(await stop.evaluate((button) => !!button.closest('[data-slot="aui_composer-shell"]')));
    await page.waitForFunction((reason) => window.roomPosts.length >= (reason === "stop" ? 10 : 12), reason);
    if (reason === "stop") await stop.click();
    if (reason === "stop") {
      await page.waitForFunction(() => window.roomStops.filter((stop) =>
        stop.exchange === window.roomPosts.at(-1).body.room_exchange).length === 2);
    }
    const id = await page.evaluate(() => window.roomPosts.at(-1).body.id);
    await finish(id, "test-Opal");
    await finish(id, "test-Jade", reason === "stop" ? "completed" : "cancelled");
    await stop.waitFor({ state: "hidden" });
  }
  assert.equal(await page.evaluate(() => window.roomPosts.length), 12);
  await agent("Pearl").click();
  await page.locator('[data-dock-key][aria-label="Pearl"][data-active=true]').waitFor();
  await room.click();
  await log.locator("article").nth(11).waitFor();
  assert.equal(await page.evaluate(() => window.roomPosts.length), 12, "reopening cannot trigger another turn");
  await composer.fill("Close while the agents work");
  await sendRoom.click();
  await page.waitForFunction(() => window.roomPosts.length === 14);
  await closeView.click();
  await roomView.waitFor({ state: "detached" });
  await page.locator('[data-dock-key][aria-label="Pearl"][data-active=true]').waitFor();
  await page.waitForFunction(() => window.roomStops.filter((stop) =>
    stop.exchange === window.roomPosts.at(-1).body.room_exchange).length === 2);
  assert.equal(await page.evaluate(() => JSON.stringify(localStorage).includes(window.roomPosts.at(-1).body.room_exchange)), false);
  const menu = page.getByRole("button", { name: "Actions for Review", exact: true });
  assert.equal(await menu.evaluate((button) => getComputedStyle(button).opacity), "1", "room menu visible before hover");
  await menu.click();
  await page.getByRole("menuitem", { name: "Rename Room" }).click();
  await page.getByRole("heading", { name: "Rename Room" }).waitFor();
  assert.equal(await page.getByLabel("Room Name").inputValue(), "Review");
  await page.getByLabel("Room Name").fill("Release Review");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  const roomActions = page.getByRole("button", { name: "Actions for Release Review" });
  for (const action of ["Cancel", "Confirm Removal"]) {
    if (action === "Cancel") await room.click({ button: "right" });
    else await roomActions.click();
    await page.getByRole("menuitem", { name: "Remove Room" }).click();
    await page.getByRole("button", { name: action, exact: true }).click();
    assert.equal(await agent("Pearl").getAttribute("data-active"), "true");
  }
  await room.waitFor({ state: "detached" });
  await page.waitForFunction(() => window.memberships.filter((m) => m.name === null).length === 2);
  assert.deepEqual(await page.evaluate(() => window.memberships.filter((m) => m.name === "Release Review").map((m) => m.peer).sort()), ["test-Jade", "test-Opal"]);
  assert.equal(await page.evaluate(() => localStorage.getItem("kollab.sidebar.rooms")), "[]");
  assert.ok(!fixtures.requests.some((r) => r.method === "DELETE" || r.endpoint.endsWith("/inputs")));

  // The visible gap and saved order must agree when moving to the right,
  // including when the user releases in the gutter between two buttons.
  const grid = page.locator(".dock-grid");
  const jade = await agent("Jade").boundingBox();
  const opal = await agent("Opal").boundingBox();
  const pearl = await agent("Pearl").boundingBox();
  const y = jade.y + jade.height / 2;
  await page.mouse.move(jade.x + jade.width / 2, y);
  await page.mouse.down();
  await page.mouse.move((opal.x + opal.width + pearl.x) / 2, y, { steps: 14 });
  const slot = grid.locator("[data-pin-slot]");
  await page.waitForFunction((x) => {
    const cell = document.querySelector(".dock-grid [data-pin-slot]");
    return cell && Math.abs(cell.getBoundingClientRect().x - x) < 1;
  }, opal.x);
  assert.ok(Math.abs((await agent("Opal").boundingBox()).x - jade.x) < 1);
  assert.ok(Math.abs((await slot.boundingBox()).x - opal.x) < 1);
  assert.deepEqual(await slot.evaluate((el) => {
    const style = getComputedStyle(el);
    return [style.boxShadow, style.backgroundImage, style.borderLeftWidth];
  }), ["none", "none", "0px"]);
  await page.mouse.up();
  await slot.waitFor({ state: "detached" });
  await agent("Opal").locator(".dock-star").waitFor();
  assert.deepEqual(await grid.locator("[data-pin=true]").evaluateAll((els) => els.map((el) => el.ariaLabel)),
    ["Opal", "Jade", "Pearl"]);
  for (const name of ["Opal", "Pearl"]) {
    await agent(name).click({ button: "right" });
    await page.getByRole("menuitem", { name: "Unpin Agent" }).click();
    await page.locator('[data-pin=true][aria-label="' + name + '"]').waitFor({ state: "detached" });
  }
  await agent("Opal").click({ button: "right" });
  assert.equal(await page.locator('[data-sidebar=header] button[aria-label="Sidebar Settings"]').count(), 0);
  await page.getByRole("menuitem", { name: "Sidebar Settings" }).click();
  const settings = page.getByRole("tabpanel", { name: "Sidebar Settings" });
  await settings.getByRole("group", { name: "Preview" }).waitFor();
  const switches = ["Agent Names", "Last Activity", "Provider Icons", "Model Names", "Dock Motion"];
  const defaults = [true, true, true, false, true];
  const widths = settings.getByRole("group", { name: "Pins per row" });
  const columns = (name) => widths.getByRole("button", { name, exact: true });
  assert.equal(await columns("Auto").getAttribute("aria-pressed"), "true");
  await columns("4").click();
  assert.equal(await columns("4").getAttribute("aria-pressed"), "true");
  const display = () => Promise.all(switches.map((name) => settings.getByRole("switch", { name }).isChecked()));
  assert.deepEqual(await display(), defaults);
  for (const name of switches) await settings.getByRole("switch", { name }).click();
  assert.deepEqual(await display(), defaults.map((v) => !v));
  const preview = settings.getByRole("group", { name: "Preview" });
  assert.equal(await preview.locator(".dock-name, .dock-provider").count(), 0);
  assert.equal(await preview.getAttribute("data-dock-motion"), "false");
  assert.ok((await preview.innerText()).includes("private-model"));
  await settings.getByRole("button", { name: "Reset Display" }).click();
  assert.deepEqual(await display(), defaults);
  assert.equal(await columns("Auto").getAttribute("aria-pressed"), "true");
  assert.equal(await page.getByRole("switch", { name: "Type Symbols" }).count(), 0);
  await page.getByRole("switch", { name: "Model Names" }).click();
  await page.getByRole("switch", { name: "Provider Icons" }).click();
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await settings.getByText("Saved on this device.").waitFor();
  await page.keyboard.press("Escape");
  await settings.waitFor({ state: "detached" });
  await page.locator('button[title="/demo/studio"]').click();
  await page.reload();
  await agent("Jade").locator(".dock-star").waitFor();
  assert.equal(await agent("Jade").locator(".dock-provider").count(), 0);
  assert.ok((await agent("Jade").innerText()).includes("private-model"));
  await agent("Jade").focus();
  await card.waitFor();
  await checkModel("Jade");
  await page.keyboard.press("Escape");
  assert.equal(await agent("Opal").count(), 0);
  const folder = page.locator('button[title="/demo/studio"]');
  const waiting = '.dock-stack .dock-signal[aria-label="Waiting for Approval"]';
  await folder.locator(waiting).waitFor();
  const local = page.locator('[data-sidebar=group-label]').filter({ hasText: "This Computer" });
  await local.click();
  await local.locator(waiting).waitFor();
  const device = page.locator("[data-sidebar-device=remote-build]");
  await device.getByRole("button", { name: "Toggle remote-build" }).click();
  await device.locator(waiting).waitFor();
  const network = page.locator('[data-sidebar=group-label]').filter({ hasText: "Learn Test Hub" });
  await network.click();
  await network.locator(waiting).waitFor();
  await page.getByRole("button", { name: "Find Agent" }).click();
  await page.getByRole("searchbox").fill("Opal");
  await agent("Opal").waitFor();
  await page.getByRole("searchbox").fill("Build Specialist");
  await agent("Jade").waitFor();
  assert.equal(await page.locator("[data-dock-key]").count(), 3);
  assert.equal(await page.locator(".dock-search [role=status]").textContent(), "3 matches");
  await page.keyboard.press("ArrowDown");
  assert.ok(await agent("Opal").evaluate((el) => el === document.activeElement));
  await card.waitFor();
  assert.equal(await card.innerText(), "Build Specialist");
  await page.keyboard.press("ArrowDown");
  assert.ok(await agent("Jade").evaluate((el) => el === document.activeElement));
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("ArrowUp");
  assert.ok(await page.getByRole("searchbox").evaluate((el) => el === document.activeElement));
  await page.keyboard.press("Escape");
  assert.equal(await page.getByRole("searchbox").count(), 0);
  assert.equal(await local.getAttribute("aria-expanded"), "false");
  assert.deepEqual(view.pageErrors, []);
  assert.deepEqual(view.consoleErrors, []);
  assert.equal(view.externalRequests.length, 0);
  await view.context.close();

  // Two full rows at the minimum desktop width, even with a saved wheel size.
  const roster = [...names, "Ruby", "Amber", "Garnet", "Onyx"].map((name) => ({
    ...sessions[0], name, session_id: "test-" + name, instance: name, identity: name.toLowerCase(),
  }));
  const compact = await openPage(browser, baseUrl, makeFixtures({
    sessions: roster,
    poolEntries: roster.map((s) => ({ ...poolEntries[0], name: s.identity, display_name: s.name })),
  }), {
    viewport: { width: 1440, height: 720 }, reducedMotion: "reduce",
  });
  const small = compact.page;
  await small.addInitScript((keys) => {
    localStorage.setItem("kollab.sidebar.width", "220");
    localStorage.setItem("kollab.mascot-size.pinned", "103");
    localStorage.setItem("kollab.sidebar.dock", JSON.stringify({ pins: keys }));
  }, roster.slice(0, 6).map((s) => JSON.stringify(["pos", s.workspace, s.identity])));
  await small.goto(baseUrl);
  await small.locator("[data-pin=true]").nth(5).waitFor();
  const pins = small.locator("[data-pin-shelf]");
  await small.evaluate(() => document.fonts.ready);
  assert.ok(await pins.evaluate((el) => el.scrollHeight <= el.clientHeight + 1), "six pins must fit");
  // A diagonal approach crosses an insertion gap first. The original
  // portrait must remain the room partner even if its tile slides away.
  const partner = pins.locator('[data-dock-key][aria-label=Pearl]');
  await drag(pins.locator('[data-dock-key][aria-label=Amber]'), partner.locator("[data-room-target]"), "room", small);
  assert.equal(await small.getByLabel("Second Agent").inputValue(), await partner.getAttribute("data-dock-key"));
  await small.getByRole("button", { name: "Cancel", exact: true }).click();
  const onyx = small.locator('[data-dock-key][aria-label=Onyx]');
  await onyx.click({ button: "right" });
  await small.getByRole("menuitem", { name: "Pin Agent", exact: true }).click();
  await small.waitForFunction(() => {
    const item = document.querySelector("[data-pin=true][aria-label=Onyx]");
    const shelf = item?.closest("[data-pin-shelf]");
    return shelf && shelf.scrollTop > 0 && item.getBoundingClientRect().bottom <= shelf.getBoundingClientRect().bottom + 1;
  });
  await onyx.click({ button: "right" });
  await small.getByRole("menuitem", { name: "Make Primary" }).click();
  await onyx.locator(".dock-star").waitFor();
  assert.equal(await pins.evaluate((el) => el.scrollTop), 0);
  assert.deepEqual(compact.pageErrors, []);
  assert.deepEqual(compact.consoleErrors, []);
  assert.deepEqual(compact.externalRequests, []);
  await compact.context.close();
  // The composer starts at the bottom even in a new chat. Hold back the
  // snapshot and watch every frame, from selection through the handoff.
  const motion = await openPage(browser, baseUrl, makeFixtures({ sessions: roster, poolEntries:
    roster.map((s) => ({ ...poolEntries[0], name: s.identity, display_name: s.name })),
  }), { viewport: { width: 1440, height: 940 }, reducedMotion: "no-preference" });
  const dock = motion.page;
  await dock.addInitScript((keys) => {
    if (localStorage.getItem("kollab.sidebar.dock")) return;
    localStorage.setItem("kollab.sidebar.width", "266");
    localStorage.setItem("kollab.sidebar.dock", JSON.stringify({ pins: keys }));
  }, roster.slice(0, 3).map((s) => JSON.stringify(["pos", s.workspace, s.identity])));
  await dock.goto(baseUrl);
  const tile = (name) => dock.locator('[data-dock-key][aria-label="' + name + '"]');
  await tile("Ruby").waitFor();
  await dock.evaluate(() => document.fonts.ready);
  for (const [name, spot] of [["Jade", "greeting"], ["Pearl", "composer"]]) {
    await dock.evaluate(({ name, snapshot }) => {
      const original = window.fetch;
      const gem = name.toLowerCase();
      window.early = [];
      window.hops = new Set();
      window.releaseSnapshot = undefined;
      window.fetch = async (input, init) => {
        const path = new URL(new Request(input, init).url).pathname;
        if (!path.endsWith("/sessions/test-" + name + "/stream")) return original(input, init);
        window.fetch = original;
        return new Response(new ReadableStream({
          start(controller) {
            window.releaseSnapshot = () => controller.enqueue(new TextEncoder().encode("data: " + JSON.stringify(snapshot) + "\n\n"));
          },
        }), { headers: { "Content-Type": "text/event-stream" } });
      };
      function sample() {
        const jump = document.querySelector(".dock-jump");
        if (jump?.dataset.jumping) window.hops.add(jump.dataset.jumping);
        const target = document.querySelector('[data-slot="aui_thread-viewport"] [data-mascot-spot][data-gem="' + gem + '"]');
        if (target && getComputedStyle(target).opacity !== "0") {
          if (!jump && window.hops.size) return;
          window.early.push(target.dataset.mascotSpot);
        }
        window.frame = requestAnimationFrame(sample);
      }
      sample();
    }, { name, snapshot: streamSnapshot("test-" + name, spot === "greeting" ? [] : [{ role: "user", content: "Hello" }]) });
    await tile(name).click();
    await dock.waitForFunction(() => window.releaseSnapshot && document.querySelector(".dock-jump"));
    await dock.evaluate(async () => {
      await new Promise(requestAnimationFrame);
      window.releaseSnapshot();
    });
    await dock.locator('[data-thread-ready] [data-mascot-spot="' + spot + '"]').waitFor();
    await dock.locator(".dock-jump").waitFor({ state: "detached" });
    assert.deepEqual(await dock.evaluate(() => {
      cancelAnimationFrame(window.frame);
      return [window.early, [...window.hops], getComputedStyle(document.querySelector("[data-thread-ready] [data-mascot-spot]")).opacity];
    }), [[], [spot], "1"]);
  }

  await dock.emulateMedia({ reducedMotion: "reduce" });
  const board = dock.locator(".dock-grid");
  const hole = board.locator("[data-pin-slot]");
  const arrangement = () => board.locator("[data-pin=true]").evaluateAll((pins) => {
    const rows = new Map();
    for (const pin of pins) {
      const y = pin.getBoundingClientRect().top;
      if (!rows.has(y)) rows.set(y, []);
      rows.get(y).push(pin.ariaLabel);
    }
    return [...rows.values()];
  });
  const movePin = async (name, anchor, side) => {
    const from = await tile(name).boundingBox();
    const to = await tile(anchor).boundingBox();
    const x = to.x + (side === "before" ? 5 : side === "after" ? to.width - 5 : to.width / 2);
    const y = to.y + (side === "below" ? to.height + 4 : to.height / 2);
    await dock.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
    await dock.mouse.down();
    await dock.mouse.move(x, y, { steps: 16 });
    await hole.waitFor();
    const preview = await hole.boundingBox();
    await dock.mouse.up();
    await hole.waitFor({ state: "detached" });
    const result = await tile(name).boundingBox();
    assert.ok(Math.abs(result.x - preview.x) < 1 && Math.abs(result.y - preview.y) < 1, name + " landed in the wrong slot");
  };
  await movePin("Ruby", "Pearl", "after");
  assert.deepEqual(await arrangement(), [["Opal", "Jade", "Pearl", "Ruby"]]);
  await movePin("Ruby", "Pearl", "below");
  assert.deepEqual(await arrangement(), [["Opal", "Jade", "Pearl"], ["Ruby"]]);
  await movePin("Pearl", "Ruby", "after");
  const twoByTwo = [["Opal", "Jade"], ["Ruby", "Pearl"]];
  assert.deepEqual(await arrangement(), twoByTwo);
  await movePin("Amber", "Opal", "after");
  const mixed = [["Opal", "Amber", "Jade"], ["Ruby", "Pearl"]];
  assert.deepEqual(await arrangement(), mixed);
  await dock.reload();
  await board.locator("[data-pin=true]").nth(4).waitFor();
  assert.deepEqual(await arrangement(), mixed);

  // A slow engine must not make Hide, Show or Show All seem inert. The
  // user can restore a pin before the first write has even returned.
  const writes = [];
  const deliveries = Array.from({ length: 5 }, () => Promise.withResolvers());
  await dock.route(/\/sidebar\/(hide|unhide)$/, (route) => {
    deliveries[writes.length].resolve(route);
    writes.push(route.request().postDataJSON());
  });
  const hidePin = async (name) => {
    const from = await tile(name).boundingBox();
    await dock.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
    await dock.mouse.down();
    await dock.mouse.move(from.x + from.width / 2 + 15, from.y + from.height / 2, { steps: 4 });
    await dock.mouse.move(590, from.y + from.height / 2, { steps: 13 });
    await dock.getByText("Release to hide").waitFor();
    await dock.mouse.up();
    await tile(name).waitFor({ state: "detached" });
  };
  const hiddenButton = dock.locator("[data-sidebar-hide-target]");
  // Dragging past the right edge can auto-scroll even an overflow-hidden
  // shelf. Row order alone won't catch all the pins sliding sideways.
  const pinShelf = dock.locator("[data-pin-shelf]");
  await dock.evaluate(() => document.fonts.ready);
  const pinBoxes = () => board.locator("[data-pin=true]").evaluateAll((pins) =>
    pins.map((pin) => pin.getBoundingClientRect().toJSON()));
  const beforeHide = await pinBoxes();
  assert.equal(await pinShelf.evaluate((el) => el.scrollWidth - el.clientWidth), 0, "pin shelf has horizontal scroll range");
  await hidePin("Ruby");
  await hiddenButton.click();
  await dock.getByRole("button", { name: "Show Ruby" }).click();
  await tile("Ruby").waitFor();
  assert.deepEqual(await arrangement(), mixed);
  assert.deepEqual(await pinBoxes(), beforeHide, "Show must restore the exact pin positions");
  await dock.keyboard.press("Escape");
  await hidePin("Jade");
  await hidePin("Opal");
  await hiddenButton.click();
  await dock.getByRole("button", { name: "Show All" }).click();
  await dock.getByText("No hidden agents.").waitFor();
  assert.deepEqual(await arrangement(), mixed);
  assert.deepEqual(await pinBoxes(), beforeHide, "Show All must restore the exact pin positions");
  assert.equal(writes.length, 1);
  let hidden = [];
  for (const delivery of deliveries) {
    const route = await delivery.promise;
    const body = route.request().postDataJSON();
    hidden = body.all ? [] : body.label ? [...hidden, body] : hidden.filter((entry) => entry.key !== body.key);
    await route.fulfill({ json: { hidden } });
  }
  assert.equal(writes[0].key, writes[1].key);
  assert.equal(writes[4].all, true);
  assert.deepEqual(await arrangement(), mixed);
  await dock.keyboard.press("Escape");
  await dock.evaluate(() => {
    const fetch = window.fetch;
    window.fetch = (input, init) => {
      if (new URL(new Request(input, init).url).pathname.endsWith("/sidebar/hide")) {
        return Promise.reject(new Error("Test write failed"));
      }
      return fetch(input, init);
    };
  });
  await tile("Ruby").click({ button: "right" });
  await dock.getByRole("menuitem", { name: "Hide Agent" }).click();
  await dock.getByRole("alert").filter({ hasText: "Test write failed" }).waitFor();
  await tile("Ruby").waitFor();
  assert.deepEqual(await arrangement(), mixed, "failed hide must restore its original pin slot");

  // A slow direct chat must not keep the next room member's mascot hidden.
  await dock.emulateMedia({ reducedMotion: "no-preference" });
  await dock.evaluate(() => {
    const original = window.fetch;
    window.fetch = async (input, init) => {
      const path = new URL(new Request(input, init).url).pathname;
      if (!path.endsWith("/sessions/test-Jade/stream")) return original(input, init);
      window.fetch = original;
      return new Response(new ReadableStream(), { headers: { "Content-Type": "text/event-stream" } });
    };
  });
  await tile("Jade").click();
  await dock.locator(".dock-jump").waitFor({ state: "attached" });
  await installRoomStreams(dock, roster.filter((s) => s.name === "Pearl" || s.name === "Opal"));
  await tile("Pearl").click({ button: "right" });
  await dock.getByRole("menuitem", { name: "New Room" }).click();
  await dock.getByLabel("Second Agent").selectOption(await tile("Opal").getAttribute("data-dock-key"));
  await dock.getByRole("button", { name: "Create Room" }).click();
  await dock.getByLabel("Message Both Agents").waitFor();
  assert.equal(await dock.locator(".dock-jump").count(), 0, "Opening a room must cancel pending mascot handoffs");
  await dock.getByRole("button", { name: "Open Direct Chat" }).click();
  const direct = dock.locator('[data-thread-ready] [data-mascot-spot][data-gem="pearl"]').first();
  await direct.waitFor({ state: "attached" });
  assert.equal(await direct.evaluate((spot) => getComputedStyle(spot).opacity), "1");
  assert.deepEqual(motion.pageErrors, []);
  assert.deepEqual(motion.consoleErrors, []);
  await motion.context.close();
  console.log("Passed graphics restore, hover delay, labels, providers, resizing, single mascot landings, mixed pin rows, drag to hide, Show, Show All and failed writes, rooms and menus, settings, folded alerts, keyboard search and compact pins.");
} finally {
  await browser.close();
  await server.close();
}
