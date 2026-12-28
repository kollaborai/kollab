# Persistence contracts

Kollab treats a missing optional state file differently from an unreadable,
malformed, or invalid one. Failed reads and writes reach the caller as errors;
ordinary updates preserve unknown original data. A successful atomic replacement
makes complete new contents visible but does not by itself promise power-loss
durability.

Read the [Agent State Persistence Contracts](../specs/951-persistence-contracts.md)
for the scoped store inventory, recovery and locking rules, failure-injection
matrix, linked issue coverage, and stores still awaiting audit.
