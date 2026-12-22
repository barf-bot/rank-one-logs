# AoE debuff trigger counts

Use this when the question is who caused an AoE debuff to trigger, rather than who received the most applications.

1. Query raw `Debuffs` events for the exact encounter fight IDs and ability ID. Do not use the report-wide default when a manifest contains several bosses.
2. Keep only `applydebuff`; ignore `removedebuff`, which ends a root rather than creating a trigger.
3. Group events by `fight` and `sourceID`, then sort each group by `timestamp`.
4. Split a group when the gap between consecutive apply events exceeds the chosen burst window. Start with 100 ms and inspect the resulting groups; events from different `sourceID` values remain separate even when timestamps coincide.
5. Count the resulting groups as triggers. Multiple `targetID` rows in one group are one AoE trigger. Do not require a self-target event because an already-rooted source may not receive a new application.
6. Inspect multi-target groups and duplicate targets before finalizing the window. If distinct triggers from one source fall inside it, split them using removal events or a smaller window.
7. State whether the result covers all pulls or one pull.

WCL debuff bands are useful for uptime, but overlapping bands can merge; do not use their band count as the trigger count. Validate the final count with a second raw-event query filtered to the relevant ability ID.
