# Settlement handoff for Claude Code

Frozen commit `2ab979889b5aa4de019d21a8677da6634e8128a9` on `codex/settlement-dedup`, parent `0f1238ab2e37ea0d7c4988b400a8e46469553ecb`.

- **Official requirement.** Factory contract v1 names `refund_id` in the `refund.settled` webhook. Relay acknowledges durable intake with an empty output.
- **Implementation.** Settlement notifications with the same refund ID share the first delivery and its stored outcome within a product. The alias and pending work are written in the same transaction. A restart resumes the original work. On an existing volume, the first previously recorded delivery for that refund supplies the outcome. Other refund IDs create distinct deliveries.
- **PASS.** 9 targeted tests, 63 deselected in 19.47 seconds. Tests cover same refund with a new webhook ID, distinct refunds, restart, reuse of an existing receipt and recovery of ordinary deliveries. Tests ran in an existing image with networking disabled.
- **NOT TESTED.** Full suite and hosted Sim Hours. The deployment preparation requested for attempt 1 still targets the parent `0f1238a`, which does not contain this correction.
