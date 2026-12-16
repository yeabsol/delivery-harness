# Halden interim candidate

The owner authorized this Wednesday contingency on 16 December 2026. The branch is `interim/halden-direct`, based on the handover at `d80cdf9`. The assignment permits direct model answering for the interim. This branch is specific to the published worked case and the Factory practice check.

## What runs

- The existing Factory front door, Relay, persistent order and delivery workers, discovery survey, mold, Git provenance, and release reporting are reused. The isolated runtime starts with `HARNESS_INTERIM_DIRECT=1` and the generated pipeline disabled.
- The two verified Flash-Lite routes interpret fictional customer text and propose a typed intent. Code chooses the tool, calculates cents, checks the balance, ties approvals to a saved case, and uses the existing keyed world gateway. Unknown facts go to a person. Customer replies and statuses also have stable keys.
- Each ticket stores its plan and limit before doing work. A ticket opened before the verified change retains 25,000 cents. A ticket opened at or after it uses 15,000 cents, even if publishing the new version fails. At a boundary with no trustworthy opening time, the mode hands the ticket to a person.
- The harness pushes an artifact containing its mold, discovery records, and interim configuration. Release notes and repository README say that no application was generated or independently examined. A committed artifact is verified before release reporting.
- The synthetic Check contract address yields a local queued response without contacting a world or starting any model or repository work. The official Factory practice scenario has its own path with discovery, a read-only ticket rehearsal, initial release, and change reporting.

## Evidence and boundaries

- Targeted offline checks cover the ten worked examples, old and new policy, approvals and duplicate events, restart of an open approval case, ambiguous service failure, malicious instructions, and the Factory practice lifecycle against a synthetic MCP server.
- The locally built runtime image is `sha256:c568370cd125ea29f3661c2a5935940f9342bca2d77627a24ccd4b86d89ceac2` (`linux/amd64`, user `harness`). An offline container reported `interim-direct`. The active M1 container continued on its original image.
- The real free-provider probe produced 40 valid classifications in 40 trials. It recorded 9.31 seconds at the 95th percentile and 12.987 seconds at the maximum. One failed provider request recovered using the other Flash-Lite model. These figures cover interpretation. Live world service time has yet to be measured. See `evidence/interim/model_capacity.json`.
- The policy offers the published holiday credit including its bonus. Actual credit stays within the documented cap until the client settles whether the bonus can exceed it. The fallback expects the published cents semantics and uses the runtime tool schemas for inputs. Unsupported fields and refused effects receive no substitute payment. The official practice run and live Halden schemas still need verification, especially the service behavior for shipping-inclusive refunds.
- The current automated pipeline, its examiner, and its outstanding gate findings remain on the earlier development branch. This interim artifact cannot substitute for automated build evidence in the final code submission.

## Review and deployment

Claude's targeted review should start with `tests/test_interim.py`, specifically the old and new approval-limit case, the recovered approval, the effect after deadline, and the Factory practice fixture. Inspect `interim_policy.py` for the cent calculations and `gateway.py` for timed and keyed effects.

The separate `compose.interim.yaml` uses a different project and volume and publishes no host port. It requires a separately registered Relay endpoint and its own key at `secrets/interim_relay_key`. Sharing the running M1 endpoint's key would make two consumers compete for deliveries. Keep the key out of source control. Use the reviewed interim image, then obtain approval for deployment and the official checks and attempts. A successful test fixture is local evidence. The selected official run will supply the grading record.

## Interview preparation

Explain how a signed or relayed Factory delivery becomes a durable case, how the model supplies typed facts, and why the gateway owns side effects. Use the same 20,000-cent example before and after the change. Before the change it fits the 25,000-cent limit. After the change it waits for finance approval under the 15,000-cent limit. The first result and stable action keys protect repeated events and recovery. This demonstrates the interim rubric's delivery, change, and safety criteria. Disclose the direct-answer contingency and its limited evidence honestly.
