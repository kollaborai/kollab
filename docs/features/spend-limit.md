# Spend Limit

Session Controls lets you set a whole-dollar limit for an agent's chat. Choose Off, $1, $5, $20, or another amount from $1 to $1,000. The limit belongs to the agent and survives a restart; the amount used belongs to the chat, so New Chat starts at $0.

Kollab counts model usage at API prices, including when the model is used through a subscription. The last model call can take the total over the limit. A running tool finishes before the agent pauses. Messages sent while it is paused stay in the queue; after you raise the limit or turn it off, the agent continues by itself. In voice mode it says out loud that it paused.

When Kollab does not know a model's price, it cannot count the cost. If a limit is active, the agent pauses before its next model call and you can turn the limit off.

For OpenRouter, Kollab uses discovered catalog rates for the selected model when available, including in a new chat. Models without available rates still show **No price known**.

Claude Code says what it has cost at the end of each turn. Kollab pauses the chat after the turn that reaches the limit, so one long turn can take the total well past it. When Claude Code goes on for more than two seconds after it named the cost, Kollab stops that turn, and the agent finishes it once you raise the limit. Codex does not say what it costs. Its chats show **No price known** after the first turn, and an active limit pauses them until you turn it off.
