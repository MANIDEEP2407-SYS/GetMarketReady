# ADR 0010: Findings are fixed only when a person asks, and a re-audit decides the outcome

Status: accepted (Milestone 8)

## Context

The brief asks for an improvement loop: findings are selected, fixed, audited again and compared. It also asks to "avoid endless autonomous modification loops", to use "human approval checkpoints", and never to "silently change production applications". Milestone 8's acceptance is "each selected finding ends as resolved, not resolved or regressed, with evidence".

The hard part is the word *resolved*. A finding can be missing from the second audit because it was fixed. It can also be missing because an agent failed, a check was skipped, or the file that holds it could not be read.

## Decision

1. **A cycle links one completed audit, the findings a person chose from it, and one follow-up audit.** The database enforces the shape: chosen findings must belong to the baseline audit, the follow-up must be a different audit of the same workspace, and an application has at most one open cycle.
2. **Every step is a person's action.** Choosing findings, sending the fix, starting the re-audit and cancelling each need `edit`. No step starts another, so no loop runs by itself. An application may have at most 20 cycles, of at most 25 findings each (`VIBE_IMPROVEMENT_MAX_CYCLES`, `VIBE_IMPROVEMENT_MAX_FINDINGS`).
3. **The Builder fixes only apps it made.** The request is drafted from the chosen findings (title, recommendation, file and line) and the person edits it before sending. The fix goes through the Builder's existing change step, so it has the same file rules, budget and versions (ADR 0009). The re-audit needs a version newer than the one the fix started from. For any other app, the owner changes the code and replaces the source. Fix branches and pull requests (G3) need the GitHub App and stay planned.
4. **Some findings cannot be chosen.** A finding that rests only on a language model's opinion cannot be re-checked, so a "resolved" would mean nothing. Findings already ruled out cannot be chosen either.
5. **Outcomes are computed from stored findings and coverage. No model takes part.** For each chosen finding, the first rule that matches decides:

   | Outcome | Rule |
   |---|---|
   | Regressed | The follow-up found it again, with a higher severity or a stronger standing (for example, unconfirmed and now confirmed) |
   | Not resolved | The follow-up found it again; or the same rule now matches somewhere the baseline did not, so the problem may have moved |
   | Not checked again | Not found, but the same agent did not complete, did not repeat a kind of check the baseline ran, or (for a finding in source code) could not read some source |
   | Resolved | Not found, and none of the above |

   "Not checked again" is a fourth outcome, beyond the three in the acceptance text. Without it, those findings would have to be called resolved or not resolved without evidence for either.
6. **What could not be read is recorded.** The source profile now lists each source file that was skipped as too large or not plain text, with the reason. A source that could not be opened and a reading stopped at the size limit count as well. Files that neither audit could read are left out, because they changed nothing. The audit comparison from Milestone 6 uses the same rule.
7. **Each outcome shows what it rests on.** It stores the checks of the baseline, the follow-up run, what was missing or unreadable, the hash of the source examined, and, when something was found, the follow-up's findings and evidence.
8. **The cycle also reports other changes.** *New* findings are listed only for agents whose baseline run made the same kinds of check and read the same files, because otherwise they may have been there before. *Came back* lists findings that an earlier cycle resolved.
9. **Outcomes are written when the follow-up completes**, in the worker, after the audit itself is saved. An error there cannot damage or undo the audit.

## Consequences

- "Resolved" is a claim about what the audit's own checks can see. A fix that hides code from the rules, for example by moving it into a folder the audit skips (`node_modules`, `dist`), would also read as resolved. The report of the follow-up lists how much was skipped.
- One large new file, such as a bundled script, is enough to turn source findings into "not checked again". That is strict on purpose, and the note names the file.
- Kinds of check are compared by name with counts ignored. Renaming a check in the code makes older baselines "not checked again" instead of wrongly resolved.
- If deciding the outcomes fails, or the worker stops right after the audit completes, the cycle stays open and can only be cancelled and started again. Nothing retries it yet.
