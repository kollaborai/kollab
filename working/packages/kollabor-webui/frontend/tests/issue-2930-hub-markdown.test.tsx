// @vitest-environment jsdom
import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { HubNoteView, WelcomeContext } from "../src/components/Thread";
import { RecoveredChatPart } from "../src/chat-stream-parts";

function renderNote(text: string): string {
  return renderToStaticMarkup(
    <WelcomeContext.Provider value={{ name: "lapis" }}>
      <HubNoteView from="ruby" to="">
        {text}
      </HubNoteView>
    </WelcomeContext.Provider>,
  );
}

test("hub notes render markdown like assistant messages", () => {
  const html = renderNote("**bold** and `code`\n\n- one\n- two");

  expect(html).toContain("<strong");
  expect(html).toContain("<code");
  expect(html).toContain("<ul");
  expect(html).toContain("<li");
  expect(html).not.toContain("**bold**");
  expect(html).not.toContain("`code`");
});

test("plain-text hub notes still render with line breaks", () => {
  const html = renderNote("hello everyone\nsecond line");

  expect(html).toContain("hello everyone");
  expect(html).toContain("second line");
  expect(html).toContain("whitespace-pre-wrap");
  expect(html).not.toContain("**");
});

test("recovered hub-note parts render markdown", () => {
  const html = renderToStaticMarkup(
    <RecoveredChatPart
      part={{ type: "hub-note", from: "peer", to: "", text: "**bold** recovered", observed: true }}
      sessionId="session-1"
    />,
  );

  expect(html).toContain("<strong");
  expect(html).toContain("bold</strong> recovered");
  expect(html).toContain("Hub message fields");
});
