# Spend Limit

Session Controls lets you set a whole-dollar limit for an agent's chat. Choose Off, $1, $5, $20, or another amount from $1 to $1,000. The limit belongs to the agent and survives a restart; the amount used belongs to the chat, so New Chat starts at $0.

Kollab counts model usage at API prices, including when the model is used through a subscription. The last model call can take the total over the limit. A running tool finishes before the agent pauses. Messages sent while it is paused stay in the queue; after you raise the limit or turn it off, the agent continues by itself.

When Kollab does not know a model's price, it cannot count the cost. If a limit is active, the agent pauses before its next model call and you can turn the limit off.


Claude Code reports its own cost at the end of a turn. Kollab pauses after the turn that reaches the limit, so the turn can take the total past it. Codex does not report a cost, so its session shows No price known after its first turn.
